"""Поиск компонентов в open-db.

python tools/find_component.py <catalog_root> <category> <query> [--ok] [--limit N] [--where key=value ...]

Примеры:
  python tools/find_component.py data/open-db cpu "Ryzen 5 7600" --ok
  python tools/find_component.py data/open-db motherboard B650 --ok --where form_factor=MICROATX --where ram_type=DDR5
  python tools/find_component.py data/open-db psu "" --ok --where wattage=650 --limit 5
Все слова из query должны входить в название. Короткие названия идут первыми.
"""
import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.loader.base import CATEGORIES, category_dir, find_catalog_root

SKIP = {"id", "name", "price", "perf_score", "tdp_rating"}


def _match(value, target) -> bool:
    items = value if isinstance(value, list) else [value]
    for x in items:
        if x is None:
            continue
        try:
            if float(x) == float(target):
                return True
        except (TypeError, ValueError):
            pass
        if str(x).upper() == str(target).upper():
            return True
    return False


def search(root, cat, query, only_ok=True, where=None, limit=8):
    """Возвращает список (id, name, specs) и общее число совпадений."""
    folder_name, parser = CATEGORIES[cat]
    folder = category_dir(find_catalog_root(root), folder_name)
    tokens = query.lower().split()
    found = []
    for fp in sorted(folder.glob("*.json")):
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        name = (d.get("metadata") or {}).get("name") or ""
        hay = f"{name} {fp.stem}".lower()
        if not all(t in hay for t in tokens):
            continue
        warns = []
        comp = parser(d, fp.stem, warns)
        if only_ok and warns:
            continue
        specs = {k: v for k, v in asdict(comp).items() if k not in SKIP}
        if any(not _match(specs.get(k), v) for k, v in (where or {}).items()):
            continue
        found.append((fp.stem, name, specs))
    found.sort(key=lambda x: len(x[1]))
    return found[:limit], len(found)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("category", choices=list(CATEGORIES))
    ap.add_argument("query")
    ap.add_argument("--ok", action="store_true", help="только полностью заполненные")
    ap.add_argument("--limit", type=int, default=8)
    ap.add_argument("--where", action="append", default=[], help="key=value")
    a = ap.parse_args()
    where = dict(w.split("=", 1) for w in a.where if "=" in w)
    items, total = search(a.root, a.category, a.query, a.ok, where, a.limit)
    for cid, name, specs in items:
        print(f"{cid}  {name}\n      {specs}")
    print(f"\nпоказано {len(items)} из {total}")


if __name__ == "__main__":
    main()