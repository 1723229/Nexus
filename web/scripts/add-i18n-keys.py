"""Add translation keys to src/i18n/translation.json: English and Chinese written, other languages the English text.

Usage: python scripts/add-i18n-keys.py keys.json   (a map of KEY to [english, simplified chinese])
Refuses a key that already exists.
"""

import json
import sys

PATH = "src/i18n/translation.json"

with open(PATH, encoding="utf-8") as handle:
    data = json.load(handle)
languages = list(data["LOGIN$TITLE"].keys())

with open(sys.argv[1], encoding="utf-8") as handle:
    wanted = json.load(handle)

for key, (english, chinese) in wanted.items():
    if key in data:
        raise SystemExit(f"{key} already exists")
    entry = {language: english for language in languages}
    entry["zh-CN"] = chinese
    data[key] = entry

with open(PATH, "w", encoding="utf-8", newline="\n") as handle:
    handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")

print(f"added {len(wanted)} keys")
