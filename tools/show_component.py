"""python tools/show_component.py <catalog_root> <category> <id>"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.loader.base import CATEGORIES, category_dir, find_catalog_root

if len(sys.argv) != 4:
    sys.exit(__doc__)

root, cat, cid = sys.argv[1:4]
if cat not in CATEGORIES:
    sys.exit(f"Категории: {', '.join(CATEGORIES)}")
fp = category_dir(find_catalog_root(root), CATEGORIES[cat][0]) / f"{cid}.json"
if not fp.exists():
    sys.exit(f"Файл не найден: {fp}")
d = json.loads(fp.read_text(encoding="utf-8"))
d.pop("identifiers", None)
print(json.dumps(d, indent=2, ensure_ascii=False))