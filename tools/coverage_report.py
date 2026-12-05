"""Отчёт покрытия полей open-db.
Запуск из корня проекта: python tools/coverage_report.py data/open-db > coverage.txt
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.loader.base import CATEGORIES, category_dir, find_catalog_root

REQUIRED = {
    "cpu": ["socket", "tdp", "cores", "threads", "memory_types"],
    "gpu": ["length_mm", "tdp"],
    "motherboard": ["socket", "form_factor", "ram_type", "ram_slots", "max_ram_gb"],
    "ram": ["ram_type", "capacity_gb", "modules", "speed_mhz"],
    "psu": ["wattage", "form_factor"],
    "storage": ["capacity_gb"],
    "case": ["form_factor", "psu_form_factors", "max_gpu_length_mm", "max_cooler_height_mm"],
    "cooler": ["supported_sockets", "height_mm", "water_cooled", "radiator_mm"],
}
ENUM_FIELDS = {"cpu": ["socket", "memory_types"],
               "motherboard": ["socket", "form_factor", "ram_type"],
               "ram": ["ram_type"],
               "psu": ["form_factor"],
               "case": ["form_factor", "psu_form_factors"],
               "cooler": ["supported_sockets", "water_cooled"]}


def paths(d, prefix=""):
    if isinstance(d, dict):
        for k, v in d.items():
            yield from paths(v, f"{prefix}{k}.")
    else:
        yield prefix[:-1]


def main(root: Path):
    root = find_catalog_root(root)
    print(f"Корень каталога: {root}")
    print("Папки внутри:", sorted(p.name for p in root.iterdir() if p.is_dir()))
    for key, (cat_dir, parser) in CATEGORIES.items():
        folder = category_dir(root, cat_dir)
        files = sorted(folder.glob("*.json")) if folder.is_dir() else []
        print(f"\n=== {key} ({folder.name}): файлов {len(files)} ===")
        if not files:
            print("  ПАПКА ПУСТА ИЛИ НЕ НАЙДЕНА, сверьте имя с 'Папки внутри' выше")
            continue
        key_paths, present = Counter(), Counter()
        enums = {f: Counter() for f in ENUM_FIELDS.get(key, [])}
        complete = []
        for fp in files:
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                print(f"  битый JSON: {fp.name}")
                continue
            key_paths.update(set(paths(data)))
            warns = []
            comp = parser(data, fp.stem, warns)
            ok = not warns          # так же, как считает загрузчик и find_component --ok
            for f in REQUIRED[key]:
                v = getattr(comp, f)
                if v is not None and v != []:
                    present[f] += 1
            for f in enums:
                v = getattr(comp, f)
                for x in (v if isinstance(v, list) else [v]):
                    enums[f][x] += 1
            if ok:
                complete.append(fp.stem)
        n = len(files)
        print("  Покрытие полей модели:")
        for f in REQUIRED[key]:
            print(f"    {f:24} {present[f]:5}/{n} ({100 * present[f] / n:5.1f}%)")
        print(f"  Полностью заполнены: {len(complete)}  примеры: {complete[:5]}")
        for f, c in enums.items():
            print(f"  Значения {f}: {dict(c.most_common(15))}")
        print("  Топ путей ключей в JSON:")
        for p, c in key_paths.most_common(25):
            print(f"    {p:40} {c}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))