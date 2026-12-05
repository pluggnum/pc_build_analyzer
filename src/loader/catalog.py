"""Загрузка всего каталога в память (A1-01, п. 4) и рабочий каталог (п. 5).

    cat = load_catalog("data/open-db", "data/manual_overrides.json")
    cat.cpu["6b03b443-..."]            # CPU по opendb_id
    cat.items("gpu", working=True)     # только рабочий каталог

Кеш: .cache/catalog-<ключ>.pkl. Ключ меняется при изменении файлов open-db (число и mtime
по категориям), правок, индексов, цен и кода загрузчика, так что устаревший кеш не читается.
"""

from __future__ import annotations

import hashlib
import json
import os
import pickle
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, cast

from src.loader import opendb
from src.loader.base import CATEGORIES, category_dir, find_catalog_root
from src.loader.errors import LoaderError
from src.loader.overrides import (
    CURRENCY,
    apply_override,
    load_overrides,
    load_prices,
    missing_warnings,
)
from src.loader.perf import PerfIndex, load_perf_index
from src.models import CPU, GPU, RAM, Component, Cooler, Issue, Motherboard, Severity

CACHE_VERSION = 1
WORKING_SOCKETS = frozenset({"AM4", "AM5", "LGA1700", "LGA1851"})
WORKING_RAM = frozenset({"DDR4", "DDR5"})
_LOADER_DIR = Path(opendb.__file__).parent


@dataclass
class Catalog:
    """Каталог компонентов по категориям: ключ категории (как в CATEGORIES) -> {id: модель}."""

    components: dict[str, dict[str, Component]] = field(default_factory=dict)
    working: dict[str, frozenset[str]] = field(default_factory=dict)
    warnings: list[Issue] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    currency: str = CURRENCY

    def __getattr__(self, name: str) -> dict[str, Component]:
        # cat.cpu, cat.gpu, ... — короткий доступ к категориям
        comps = self.__dict__.get("components", {})
        if name in comps:
            return comps[name]  # type: ignore[no-any-return]
        raise AttributeError(name)

    def get(self, category: str, cid: str) -> Optional[Component]:
        return self.components.get(category, {}).get(cid)

    def items(self, category: str, working: bool = False) -> list[Component]:
        comps = self.components.get(category, {})
        if not working:
            return list(comps.values())
        ids = self.working.get(category, frozenset())
        return [c for cid, c in comps.items() if cid in ids]

    def counts(self) -> dict[str, tuple[int, int]]:
        """Категория -> (всего, в рабочем каталоге)."""
        return {k: (len(v), len(self.working.get(k, ()))) for k, v in self.components.items()}


def is_working(category: str, comp: Component) -> bool:
    """Фильтр актуальности: флаг, исходные данные не удаляются."""
    if category == "cpu":
        assert isinstance(comp, CPU)
        return comp.socket in WORKING_SOCKETS and comp.perf_single is not None
    if category == "gpu":
        assert isinstance(comp, GPU)
        return comp.perf_score is not None
    if category == "motherboard":
        assert isinstance(comp, Motherboard)
        return comp.socket in WORKING_SOCKETS and comp.ram_type in WORKING_RAM
    if category == "ram":
        assert isinstance(comp, RAM)
        return comp.ram_type in WORKING_RAM
    if category == "cooler":
        assert isinstance(comp, Cooler)
        return bool(WORKING_SOCKETS.intersection(comp.supported_sockets))
    return True  # БП, накопители, корпуса — без фильтра


def _file_digest(path: Optional[Path]) -> str:
    if path is None or not path.exists():
        return "-"
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _cache_key(root: Path, extra: list[Optional[Path]]) -> str:
    h = hashlib.sha256(f"v{CACHE_VERSION}".encode())
    for key, (cat_dir, _) in CATEGORIES.items():
        folder = category_dir(root, cat_dir)
        n, latest = 0, 0
        if folder.is_dir():
            with os.scandir(folder) as it:
                for e in it:
                    if e.name.endswith(".json"):
                        n += 1
                        latest = max(latest, e.stat().st_mtime_ns)
        h.update(f"{key}:{n}:{latest};".encode())
    for p in extra:
        h.update(_file_digest(p).encode())
    for src in sorted(_LOADER_DIR.glob("*.py")):
        h.update(_file_digest(src).encode())
    h.update(_file_digest(Path(__file__).parents[1] / "models.py").encode())
    return h.hexdigest()[:20]


def _sibling(overrides_path: Path, name: str) -> Optional[Path]:
    p = overrides_path.parent / name
    return p if p.exists() else None


def load_catalog(
    catalog_root: str | Path,
    overrides_path: str | Path,
    perf_index_path: str | Path | None = None,
    prices_path: str | Path | None = None,
    cache_dir: str | Path | None = ".cache",
) -> Catalog:
    """Все компоненты 8 категорий в памяти.

    perf_index_path и prices_path по умолчанию берутся рядом с overrides_path
    (data/perf_index.json, data/prices.json). cache_dir=None отключает кеш.
    Битые файлы open-db не роняют загрузку: попадают в catalog.warnings.
    """
    root = find_catalog_root(catalog_root)
    if not root.is_dir():
        raise LoaderError(f"Каталог open-db не найден: {root}")
    ov_path = Path(overrides_path)
    perf_path = Path(perf_index_path) if perf_index_path else _sibling(ov_path, "perf_index.json")
    price_path = Path(prices_path) if prices_path else _sibling(ov_path, "prices.json")

    cache_file: Optional[Path] = None
    if cache_dir is not None:
        key = _cache_key(root, [ov_path, perf_path, price_path])
        cache_file = Path(cache_dir) / f"catalog-{key}.pkl"
        if cache_file.exists():
            try:
                with open(cache_file, "rb") as f:
                    cached = pickle.load(f)
                if isinstance(cached, Catalog):
                    return cached
            except Exception:  # битый кеш — просто пересобираем
                pass

    overrides, warnings = load_overrides(ov_path)
    perf: PerfIndex = load_perf_index(perf_path)
    prices = load_prices(price_path)

    cat = Catalog(warnings=warnings)
    for key, (cat_dir, parser) in CATEGORIES.items():
        folder = category_dir(root, cat_dir)
        comps: dict[str, Component] = {}
        working: set[str] = set()
        for fp in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            cid = fp.stem
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                cat.warnings.append(Issue(Severity.WARNING, "BAD_JSON",
                                          f"{key}/{fp.name}: {e}", [cid]))
                continue
            if not isinstance(data, dict):
                continue
            comp = cast(Component, parser(data, cid, None))
            perf.apply(comp)
            if cid in prices:
                comp.price = prices[cid]
            if cid in overrides:
                apply_override(comp, overrides[cid], cat.warnings)
            comps[cid] = comp
            if is_working(key, comp):
                working.add(cid)
        cat.components[key] = comps
        cat.working[key] = frozenset(working)

    cat.meta = {
        "root": str(root),
        "perf_index": str(perf_path) if perf_path else None,
        "prices": str(price_path) if price_path else None,
        "priced": sum(1 for v in cat.components.values() for c in v.values()
                      if c.price is not None),
    }
    if cache_file is not None:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_file.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            pickle.dump(cat, f, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(cache_file)
        for old in cache_file.parent.glob("catalog-*.pkl"):  # старые ключи больше не нужны
            if old != cache_file:
                old.unlink(missing_ok=True)
    return cat


def component_warnings(comp: Component) -> list[Issue]:
    """PRICE_MISSING / PERF_MISSING для одного компонента (для отчётов и API)."""
    out: list[Issue] = []
    missing_warnings(comp, out)
    return out
