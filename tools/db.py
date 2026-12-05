"""Утилиты по данным (A1). Запуск из корня репозитория:

  python -m tools.db find <категория> [слова] [--working] [--ok] [--where поле=значение] [--limit N]
  python -m tools.db show <категория> <opendb_id>
  python -m tools.db coverage            покрытие полей: в данных null или парсер не понял формат
  python -m tools.db sockets             сокеты CPU, плат и кулеров (для SOCKET_ALIASES)
  python -m tools.db working             размер рабочего каталога по категориям
  python -m tools.db perf-missing        CPU/GPU актуальных сокетов без индекса производительности
  python -m tools.db prices              покрытие цен: рабочий каталог и сборки из data/builds

Категории: cpu, gpu, motherboard, ram, psu, storage, case, cooler.
Каждая команда печатает результат и пишет его в reports/<команда>.txt (reports/ не в git).
Общие флаги: --db (data/open-db), --overrides (data/manual_overrides.json), --no-cache.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections import Counter
from contextlib import redirect_stdout
from dataclasses import asdict
from pathlib import Path
from typing import Any

from src.loader.base import CATEGORIES, category_dir, find_catalog_root
from src.loader.catalog import WORKING_SOCKETS, Catalog, load_catalog
from src.models import CPU, GPU

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"

# Поля, по которым считаем покрытие. Для кулеров часть полей имеет смысл только для типа:
# высота — у воздушных, радиатор — у СЖО (см. CONDITIONAL).
REQUIRED: dict[str, list[str]] = {
    "cpu": ["socket", "tdp", "cores", "threads", "memory_types", "boost_ghz"],
    "gpu": ["chipset", "length_mm", "tdp", "vram_gb"],
    "motherboard": [
        "socket",
        "form_factor",
        "ram_type",
        "ram_slots",
        "max_ram_gb",
        "chipset",
        "m2_slots",
    ],
    "ram": ["ram_type", "capacity_gb", "modules", "speed_mhz", "cas_latency"],
    "psu": ["wattage", "form_factor"],
    "storage": ["capacity_gb", "form_factor"],
    "case": ["form_factor", "psu_form_factors", "max_gpu_length_mm", "max_cooler_height_mm"],
    "cooler": ["supported_sockets", "water_cooled", "height_mm", "radiator_mm", "tdp_rating"],
}
CONDITIONAL = {
    ("cooler", "height_mm"): ("воздушные", lambda c: c.water_cooled is False),
    ("cooler", "radiator_mm"): ("СЖО", lambda c: c.water_cooled is True),
}
# Поле модели -> путь в JSON open-db (для разделения «null в данных» / «парсер не понял»).
RAW_PATH = {
    "case": {
        "psu_form_factors": "supported_power_supply_form_factors",
        "max_gpu_length_mm": "max_video_card_length",
        "max_cooler_height_mm": "max_cpu_cooler_height",
        "form_factor": "supported_motherboard_form_factors",
    },
    "cooler": {
        "height_mm": "height",
        "radiator_mm": "radiator_size",
        "supported_sockets": "cpu_sockets",
        "water_cooled": "water_cooled",
    },
    "gpu": {"length_mm": "length", "tdp": "tdp", "vram_gb": "memory", "chipset": "chipset"},
    "cpu": {
        "socket": "socket",
        "tdp": "specifications.tdp",
        "cores": "cores.total",
        "boost_ghz": "clocks.performance.boost",
    },
    "motherboard": {"m2_slots": "m2_slots", "chipset": "chipset", "max_ram_gb": "memory.max"},
    "ram": {"cas_latency": "cas_latency", "modules": "modules.quantity"},
    "psu": {"form_factor": "form_factor"},
    "storage": {"form_factor": "form_factor"},
}


def _empty(v: Any) -> bool:
    return v is None or v == [] or v == ""


def _raw(d: Any, path: str) -> Any:
    for k in path.split("."):
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def _catalog(args: argparse.Namespace) -> Catalog:
    return load_catalog(args.db, args.overrides, cache_dir=None if args.no_cache else ".cache")


def _match(value: Any, target: str) -> bool:
    for x in value if isinstance(value, list) else [value]:
        if x is None:
            continue
        try:
            if float(x) == float(target):
                return True
        except (TypeError, ValueError):
            pass
        if str(x).upper() == target.upper():
            return True
    return False


def cmd_find(args: argparse.Namespace) -> None:
    cat = _catalog(args)
    tokens = " ".join(args.query).lower().split()
    where = dict(w.split("=", 1) for w in args.where)
    found = []
    for comp in cat.items(args.category, working=args.working):
        d = asdict(comp)  # type: ignore[call-overload]
        if not all(t in f"{comp.name} {comp.id}".lower() for t in tokens):
            continue
        if args.ok and any(
            _empty(d.get(f))
            for f in REQUIRED[args.category]
            if (args.category, f) not in CONDITIONAL and f != "tdp_rating"
        ):
            continue
        if any(not _match(d.get(k), v) for k, v in where.items()):
            continue
        found.append(d)
    found.sort(key=lambda d: (d.get("price") is None, len(d["name"])))
    print(f"Найдено: {len(found)}")
    for d in found[: args.limit]:
        specs = {k: v for k, v in d.items() if k not in ("id", "name") and not _empty(v)}
        print(f"{d['id']}  {d['name']}\n      {specs}")


def cmd_show(args: argparse.Namespace) -> None:
    folder = category_dir(find_catalog_root(args.db), CATEGORIES[args.category][0])
    fp = folder / f"{args.id}.json"
    if not fp.exists():
        sys.exit(f"Файл не найден: {fp}")
    raw = json.loads(fp.read_text(encoding="utf-8"))
    raw.pop("identifiers", None)
    print(json.dumps(raw, indent=2, ensure_ascii=False))
    comp = _catalog(args).get(args.category, args.id)
    print("\nМодель после загрузчика:")
    print(json.dumps(asdict(comp), indent=2, ensure_ascii=False))  # type: ignore[call-overload]


def cmd_coverage(args: argparse.Namespace) -> None:
    root = find_catalog_root(args.db)
    cat = _catalog(args)
    print(f"Корень: {root}")
    print("Папки:", sorted(p.name for p in root.iterdir() if p.is_dir()))
    for key, (cat_dir, _) in CATEGORIES.items():
        comps = cat.components[key]
        working = cat.working[key]
        print(f"\n=== {key} ({cat_dir}): {len(comps)} позиций, в рабочем каталоге {len(working)}")
        print(f"    {'поле':22} {'всё':>14} {'рабочий':>14}   null в данных / парсер не понял")
        raws: dict[str, dict[str, Any]] = {}
        folder = category_dir(root, cat_dir)
        if key in RAW_PATH:
            for cid in comps:
                raws[cid] = json.loads((folder / f"{cid}.json").read_text(encoding="utf-8"))
        for f in REQUIRED[key]:
            label, pred = CONDITIONAL.get((key, f), ("", lambda c: True))
            pool = [c for c in comps.values() if pred(c)]
            wpool = [c for c in pool if c.id in working]
            have = sum(1 for c in pool if not _empty(getattr(c, f)))
            whave = sum(1 for c in wpool if not _empty(getattr(c, f)))
            split = ""
            if f in RAW_PATH.get(key, {}):
                miss = [c for c in pool if _empty(getattr(c, f))]
                lost = [c for c in miss if not _empty(_raw(raws[c.id], RAW_PATH[key][f]))]
                lost_vals = Counter(str(_raw(raws[c.id], RAW_PATH[key][f])) for c in lost)
                split = f"{len(miss) - len(lost)} / {len(lost)}"
                if lost:
                    split += f"  {dict(lost_vals.most_common(3))}"
            name = f"{f} ({label})" if label else f
            print(
                f"    {name:22} {_pct(have, len(pool)):>14} {_pct(whave, len(wpool)):>14}   {split}"
            )


def _pct(a: int, n: int) -> str:
    return f"{a}/{n} {100 * a / n:5.1f}%" if n else "—"


def cmd_sockets(args: argparse.Namespace) -> None:
    cat = _catalog(args)
    cpu = Counter(getattr(c, "socket", None) for c in cat.items("cpu"))
    mb = Counter(getattr(c, "socket", None) for c in cat.items("motherboard"))
    cool: Counter[str] = Counter()
    for c in cat.items("cooler"):
        cool.update(getattr(c, "supported_sockets", []))
    for title, cnt in (("CPU", cpu), ("Платы", mb), ("Кулеры", cool)):
        print(f"{title}: {dict(cnt.most_common())}")
    only = (set(cpu) | set(mb)) - set(cool) - {None}
    print(f"Сокеты CPU/плат без единого кулера: {sorted(str(s) for s in only)}")


def cmd_working(args: argparse.Namespace) -> None:
    cat = _catalog(args)
    print(f"Фильтр: сокеты {sorted(WORKING_SOCKETS)}; память DDR4/DDR5; GPU и CPU — с индексом.")
    for key, (total, working) in cat.counts().items():
        print(f"  {key:12} {working:6} из {total}")


def cmd_perf_missing(args: argparse.Namespace) -> None:
    cat = _catalog(args)
    cpus = [
        c
        for c in cat.items("cpu")
        if isinstance(c, CPU) and c.socket in WORKING_SOCKETS and c.perf_single is None
    ]
    print(f"CPU актуальных сокетов без индекса: {len(cpus)}")
    for c in sorted(cpus, key=lambda c: c.name):
        print(f"  {c.socket}  {c.name}")
    chips = Counter(
        (g.chipset, g.vram_gb)
        for g in cat.items("gpu")
        if isinstance(g, GPU) and g.perf_score is None
    )
    print(f"\nЧипы GPU без индекса: {len(chips)} (карт: {sum(chips.values())})")
    for (chip, vram), n in chips.most_common():
        print(f"  {n:4}  {chip} ({vram} ГБ)")


def cmd_prices(args: argparse.Namespace) -> None:
    cat = _catalog(args)
    print("Цены в рабочем каталоге:")
    for key in CATEGORIES:
        items = cat.items(key, working=True)
        priced = sum(1 for c in items if c.price is not None)
        print(f"  {key:12} {priced:4} из {len(items)}")
    print("\nСборки data/builds без цены:")
    for fp in sorted((ROOT / "data" / "builds").glob("*.json")):
        spec = json.loads(fp.read_text(encoding="utf-8"))
        missing = []
        for key, val in spec.items():
            if key.startswith("_") or key not in CATEGORIES:
                continue
            for cid in val if isinstance(val, list) else [val]:
                comp = cat.get(key, cid)
                if comp is None or comp.price is None:
                    missing.append(f"{key}:{comp.name if comp else cid}")
        print(f"  {fp.stem:22} {', '.join(missing) or 'все с ценой'}")


COMMANDS = {
    "find": cmd_find,
    "show": cmd_show,
    "coverage": cmd_coverage,
    "sockets": cmd_sockets,
    "working": cmd_working,
    "perf-missing": cmd_perf_missing,
    "prices": cmd_prices,
}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="python -m tools.db",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--db", default="data/open-db")
    ap.add_argument("--overrides", default="data/manual_overrides.json")
    ap.add_argument("--no-cache", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find")
    f.add_argument("category", choices=list(CATEGORIES))
    f.add_argument("query", nargs="*")
    f.add_argument("--working", action="store_true", help="только рабочий каталог")
    f.add_argument("--ok", action="store_true", help="только с заполненными ключевыми полями")
    f.add_argument("--where", action="append", default=[], metavar="поле=значение")
    f.add_argument("--limit", type=int, default=10)
    s = sub.add_parser("show")
    s.add_argument("category", choices=list(CATEGORIES))
    s.add_argument("id")
    for name in ("coverage", "sockets", "working", "perf-missing", "prices"):
        sub.add_parser(name)
    args = ap.parse_args(argv)

    buf = io.StringIO()
    with redirect_stdout(buf):
        COMMANDS[args.cmd](args)
    text = buf.getvalue()
    sys.stdout.write(text)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / f"{args.cmd}.txt").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
