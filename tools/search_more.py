"""python tools/search_more.py data/open-db > found_more.txt"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from find_component import search

root = sys.argv[1] if len(sys.argv) > 1 else "data/open-db"

print("##### слабые CPU: LGA1700, DDR4, до 4 ядер")
items, total = search(root, "cpu", "", only_ok=True, where={"socket": "LGA1700"}, limit=10**6)
weak = [i for i in items if (i[2]["cores"] or 99) <= 4 and "DDR4" in i[2]["memory_types"]]
print(f"(всего {len(weak)})")
for cid, name, specs in weak[:8]:
    print(f"{cid}  {name}\n      {specs}")

print("\n##### БП 850 Вт ATX")
items, total = search(root, "psu", "", only_ok=True, where={"wattage": "850", "form_factor": "ATX"}, limit=5)
print(f"(всего {total})")
for cid, name, specs in items:
    print(f"{cid}  {name}\n      {specs}")