from __future__ import annotations
import json
import re
import sys
from pathlib import Path
from src.models import Build, Issue, Severity
from src.loader import opendb
from src.loader.errors import LoaderError
from src.loader.overrides import load_overrides, apply_overrides, load_prices
from src.loader.perf import load_perf_index

CATEGORIES = {
    "cpu": ("cpu", opendb.parse_cpu),
    "gpu": ("gpu", opendb.parse_gpu),
    "motherboard": ("motherboard", opendb.parse_motherboard),
    "ram": ("ram", opendb.parse_ram),
    "psu": ("psu", opendb.parse_psu),
    "storage": ("storage", opendb.parse_storage),
    "case": ("pccase", opendb.parse_case),
    "cooler": ("cpucooler", opendb.parse_cooler),
}
LIST_KEYS = ("ram", "storage")
_ID_RE = re.compile(r"^[A-Za-z0-9._\-]+$")   # защита от ../ в id


def category_dir(root: Path, cat_dir: str) -> Path:
    """Папка категории; имя ищется без учёта регистра."""
    if root.is_dir():
        for child in root.iterdir():
            if child.is_dir() and child.name.lower() == cat_dir.lower():
                return child
    return root / cat_dir


def find_catalog_root(root: str | Path) -> Path:
    """Если в root нет папок категорий, ищет на один уровень глубже
    (например data/open-db/open-db/cpu)."""
    root = Path(root)
    known = {d.lower() for d, _ in CATEGORIES.values()}

    def has_cats(p: Path) -> bool:
        return p.is_dir() and any(c.is_dir() and c.name.lower() in known for c in p.iterdir())

    if has_cats(root):
        return root
    if root.is_dir():
        for child in root.iterdir():
            if has_cats(child):
                return child
    return root


def _read_json(path: Path) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError as e:
        raise LoaderError(f"Файл не найден: {path}") from e
    except json.JSONDecodeError as e:
        raise LoaderError(f"Битый JSON в {path}: {e}") from e
    if not isinstance(data, dict):
        raise LoaderError(f"{path}: корень должен быть объектом")
    return data


def _find_component(catalog_root: Path, cat_dir: str, opendb_id) -> dict:
    if not isinstance(opendb_id, str) or not _ID_RE.match(opendb_id):
        raise LoaderError(f"Некорректный id компонента: {opendb_id!r}")
    file_path = category_dir(catalog_root, cat_dir) / f"{opendb_id}.json"
    if not file_path.exists():
        raise LoaderError(f"Компонент id='{opendb_id}' не найден в '{cat_dir}'")
    return _read_json(file_path)


def load_build(catalog_root, overrides_path, build_path,
               perf_index_path=None, prices_path=None) -> Build:
    """Сборка из JSON. perf_index.json и prices.json по умолчанию ищутся рядом
    с overrides_path; если их нет, индексы и цены не проставляются."""
    catalog_root = find_catalog_root(catalog_root)
    ov_dir = Path(overrides_path).parent
    perf = load_perf_index(perf_index_path or ov_dir / "perf_index.json")
    prices = load_prices(prices_path or ov_dir / "prices.json")
    if not catalog_root.is_dir():
        raise LoaderError(f"Каталог open-db не найден: {catalog_root}")
    overrides, ov_warnings = load_overrides(overrides_path)
    spec = _read_json(Path(build_path))

    build = Build()
    build.load_warnings.extend(ov_warnings)

    for key, value in spec.items():
        if key.startswith("_"):          # _names и прочие служебные
            continue
        if key not in CATEGORIES:
            build.load_warnings.append(Issue(Severity.WARNING, "UNKNOWN_BUILD_KEY",
                                             f"Неизвестный ключ в build: '{key}'"))
            continue
        if not value:
            continue
        cat_dir, parser = CATEGORIES[key]
        if key in LIST_KEYS:
            ids = value if isinstance(value, list) else [value]
            for cid in ids:
                data = _find_component(catalog_root, cat_dir, cid)
                getattr(build, key).append(parser(data, cid, build.load_warnings))
        else:
            if isinstance(value, list):
                raise LoaderError(f"'{key}' должен быть одним id, получен список")
            data = _find_component(catalog_root, cat_dir, value)
            setattr(build, key, parser(data, value, build.load_warnings))

    for comp in build._all():
        perf.apply(comp)
        if comp.id in prices:
            comp.price = prices[comp.id]
    apply_overrides(build, overrides)
    return build


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print("Использование: python -m src.loader.base <catalog_root> <overrides> <build>")
        sys.exit(1)
    try:
        b = load_build(*sys.argv[1:4])
    except LoaderError as e:
        print(f"Ошибка загрузки: {e}")
        sys.exit(2)
    print("Build загружен")
    print(f"CPU: {b.cpu.name if b.cpu else '—'} | GPU: {b.gpu.name if b.gpu else '—'}")
    print(f"Цена: {b.total_price} {b.currency} (известно: {b.known_price}, без цены: {b.missing_prices})")
    print(f"RAM: {b.total_ram_gb} ГБ")
    for w in b.load_warnings:
        print(f"  [{w.severity.value}] {w.code}: {w.message}")