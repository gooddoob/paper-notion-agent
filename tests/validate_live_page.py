"""Pull a live Notion page via API and run the validator on it.

Lets us check a page that's already published (no local blocks file needed).
Usage: python tests/validate_live_page.py <page_id>
"""

import io
import re
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validator.validator import validate, FAIL, WARN

ROOT = Path(__file__).resolve().parents[1]


def load_env(path):
    env = {}
    if path.exists():
        for ln in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$", ln)
            if m:
                env[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return env


def fetch_all(page_id, token, version):
    """Recursively fetch every block into one flat list."""
    H = {"Authorization": f"Bearer {token}", "Notion-Version": version}
    out = []

    def walk(block_id):
        cursor = None
        while True:
            url = f"https://api.notion.com/v1/blocks/{block_id}/children?page_size=100"
            if cursor:
                url += f"&start_cursor={cursor}"
            r = requests.get(url, headers=H, timeout=30)
            if r.status_code == 429:
                time.sleep(float(r.headers.get("Retry-After", "1"))); continue
            r.raise_for_status()
            data = r.json()
            for b in data["results"]:
                out.append(b)
                if b.get("has_children") and b.get("type") != "image":
                    walk(b["id"])
            if data.get("has_more"):
                cursor = data["next_cursor"]
            else:
                break

    walk(page_id)
    return out


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    if len(sys.argv) < 2:
        print("Usage: python tests/validate_live_page.py <page_id>")
        sys.exit(2)
    page_id = sys.argv[1].replace("-", "")
    env = load_env(ROOT / ".env")
    token = env.get("NOTION_API_KEY")
    version = env.get("NOTION_VERSION", "2022-06-28")
    if not token:
        print("NO NOTION_API_KEY"); sys.exit(2)

    blocks = fetch_all(page_id, token, version)
    findings = validate(blocks)
    fails = [f for f in findings if f.level == FAIL]
    warns = [f for f in findings if f.level == WARN]

    print(f"=== live page {page_id} ===")
    print(f"blocks fetched: {len(blocks)}")
    print(f"FAIL={len(fails)}  WARN={len(warns)}\n")
    for f in fails[:20]:
        print(" ", f)
    if len(fails) > 20:
        print(f"  … +{len(fails)-20} more FAIL")
    print()
    print(">>> PUBLISH BLOCKED" if fails else ">>> publish allowed (clean)")


if __name__ == "__main__":
    main()
