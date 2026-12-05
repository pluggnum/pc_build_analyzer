"""python tools/socket_report.py data/open-db"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.loader.base import CATEGORIES, category_dir, find_catalog_root


def sockets(root, key):
    folder_name, parser = CATEGORIES[key]
    out = set()
    for fp in category_dir(root, folder_name).glob("*.json"):
        try:
            c = parser(json.loads(fp.read_text(encoding="utf-8")), fp.stem, None)
        except json.JSONDecodeError:
            continue
        if key == "cooler":
            out.update(c.supported_sockets)
        else:
            out.add(c.socket)
    out.discard(None)
    return out


if len(sys.argv) != 2:
    sys.exit(__doc__)

root = find_catalog_root(sys.argv[1])
cpu, mb, cooler = (sockets(root, k) for k in ("cpu", "motherboard", "cooler"))
print("Только у CPU (нет у плат):   ", sorted(cpu - mb))
print("Только у плат (нет у CPU):   ", sorted(mb - cpu))
print("Только у кулеров (нет у CPU):", sorted(cooler - cpu))
print("У CPU, но нет у кулеров:     ", sorted(cpu - cooler))