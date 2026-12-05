"""Все поиски для подбора сборок одной командой.
python tools/search_all.py data/open-db > found_all.txt
"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from find_component import search

# (категория, запрос, фильтры, зачем)
QUERIES = [
    ("cpu", "i3-12100F", {}, "unbalanced: слабый CPU"),
    ("motherboard", "B650", {"form_factor": "MICROATX", "ram_type": "DDR5", "socket": "AM5"}, "balanced: плата AM5"),
    ("motherboard", "B660", {"socket": "LGA1700", "ram_type": "DDR4"}, "unbalanced/incompatible: плата LGA1700"),
    ("gpu", "RTX 4060 Ti", {}, "balanced: GPU"),
    ("gpu", "RTX 4090", {}, "unbalanced/incompatible: длинная GPU"),
    ("psu", "", {"wattage": "650", "form_factor": "ATX"}, "balanced: БП 650 Вт"),
    ("psu", "", {"wattage": "450", "form_factor": "ATX"}, "unbalanced: слабый БП"),
    ("ram", "", {"ram_type": "DDR5", "capacity_gb": "32", "modules": "2", "speed_mhz": "6000"}, "balanced: RAM 2x16 DDR5"),
    ("ram", "", {"ram_type": "DDR4", "capacity_gb": "8", "modules": "1"}, "unbalanced: 8 ГБ DDR4"),
    ("storage", "", {"capacity_gb": "1000"}, "balanced: накопитель 1 ТБ"),
    ("case", "Mid Tower", {"form_factor": "MICROATX"}, "balanced: корпус"),
    ("case", "Mini ITX", {"form_factor": "MINIITX", "max_gpu_length_mm": "300"}, "incompatible: тесный корпус"),
    ("cooler", "", {"supported_sockets": "AM5", "water_cooled": "False"}, "balanced: воздушный кулер AM5"),
    ("cooler", "AM3", {}, "incompatible: кулер без AM5"),
]

root = sys.argv[1] if len(sys.argv) > 1 else "data/open-db"
for cat, query, where, why in QUERIES:
    items, total = search(root, cat, query, only_ok=True, where=where, limit=5)
    print(f"\n##### {cat} '{query}' {where}  [{why}]  (всего {total})")
    for cid, name, specs in items:
        print(f"{cid}  {name}\n      {specs}")