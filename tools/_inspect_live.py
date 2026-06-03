import argparse
import os, re, sys, io, json, time
from collections import Counter
import requests

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def load_env(path):
    env = {}
    if os.path.exists(path):
        for ln in open(path, encoding='utf-8', errors='ignore'):
            m = re.match(r'\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$', ln)
            if m:
                env[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return env

env = load_env(os.path.join(ROOT, '.env'))
TOKEN = env.get('NOTION_API_KEY') or os.environ.get('NOTION_API_KEY')
VERSION = env.get('NOTION_VERSION', '2022-06-28')

parser = argparse.ArgumentParser(description='Inspect a live Notion page by page id.')
parser.add_argument('page_id', help='Notion page id to inspect')
args = parser.parse_args()
PAGE = args.page_id.replace('-', '')

if not TOKEN:
    print('NO NOTION_API_KEY found'); sys.exit(1)

H = {'Authorization': f'Bearer {TOKEN}', 'Notion-Version': VERSION}

def get(url):
    for _ in range(4):
        r = requests.get(url, headers=H, timeout=30)
        if r.status_code == 429:
            time.sleep(float(r.headers.get('Retry-After', '1'))); continue
        return r
    return r

# page meta
pr = get(f'https://api.notion.com/v1/pages/{PAGE}')
print('page status:', pr.status_code)
if pr.status_code == 200:
    props = pr.json().get('properties', {})
    title = ''
    for v in props.values():
        if v.get('type') == 'title':
            title = ''.join(t.get('plain_text', '') for t in v['title'])
    print('page title:', repr(title))
    print('page url  :', pr.json().get('url'))
else:
    print(pr.text[:300]); sys.exit(1)

types = Counter()
headings = []
eq_expressions = []
img_count = 0
dollar_leftover = []
ctrl_hits = 0
all_text = []

def rich_to_text(rt):
    return ''.join(x.get('plain_text', '') for x in rt or [])

def walk(block_id, depth=0):
    global img_count, ctrl_hits
    cursor = None
    while True:
        url = f'https://api.notion.com/v1/blocks/{block_id}/children?page_size=100'
        if cursor: url += f'&start_cursor={cursor}'
        r = get(url)
        if r.status_code != 200:
            print('  ! children fetch fail', r.status_code, r.text[:120]); return
        data = r.json()
        for b in data['results']:
            t = b['type']
            types[t] += 1
            payload = b.get(t, {})
            rt = payload.get('rich_text')
            if rt:
                txt = rich_to_text(rt)
                all_text.append(txt)
                if re.search(r'\$[^\$]{1,80}\$', txt): dollar_leftover.append(txt[:80])
                if any(ord(c) < 32 and c not in '\n\t' for c in txt) or any(0xE000 <= ord(c) <= 0xF8FF for c in txt): ctrl_hits += 1
                # inline equations inside rich_text
                for x in rt:
                    if x.get('type') == 'equation':
                        eq_expressions.append(('inline', x['equation']['expression']))
            if t in ('heading_1', 'heading_2', 'heading_3'):
                headings.append((t, rich_to_text(rt)))
            if t == 'equation':
                eq_expressions.append(('block', payload.get('expression', '')))
            if t == 'image':
                img_count += 1
            if b.get('has_children') and t not in ('image',):
                walk(b['id'], depth + 1)
        if data.get('has_more'):
            cursor = data['next_cursor']
        else:
            break

walk(PAGE)

print('\n=== LIVE BLOCK TYPES ===')
for k, v in types.most_common():
    print(f'  {k:16} {v}')
print(f'  (total top-level walk) images={img_count}')

print('\n=== HEADINGS ===')
for t, h in headings:
    print(f'  [{t}] {h[:70]}')

print(f'\n=== INLINE/BLOCK EQUATIONS ({len(eq_expressions)}) ===')
for kind, e in eq_expressions[:25]:
    print(f'  ({kind}) {e[:80]}')
if len(eq_expressions) > 25:
    print(f'  ... +{len(eq_expressions)-25} more')

print('\n=== NOISE CHECKS ===')
print('  literal $...$ leftover:', len(dollar_leftover))
for d in dollar_leftover[:5]: print('     ', repr(d))
print('  control/private-glyph hits:', ctrl_hits)
print('  "Article " prefix hits:', sum(1 for t in all_text if 'Article Moving' in t))
print('  total text blocks:', len(all_text))
