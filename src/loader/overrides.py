"""Ручные правки (data/manual_overrides.json) и цены (data/prices.json).

Приоритет источников при загрузке компонента:
open-db → perf_index.json → prices.json → manual_overrides.json (ручное побеждает).

manual_overrides.json:
    {"_meta": {...}, "<opendb_id>": {"<поле модели>": значение, "_source": "..."}}
Можно задать любое поле модели компонента, кроме id. Ключи с "_" — служебные.
Цена в правках — только в рублях. Индексы CPU — perf_single / perf_multi
(синоним perf_score не принимается).
"""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path
from typing import Any

from src.loader.errors import LoaderError
from src.models import CPU, GPU, Build, Issue, Severity

PRICE_MISSING = "PRICE_MISSING"
PERF_MISSING = "PERF_MISSING"
OVERRIDE_INVALID = "OVERRIDE_INVALID"
OVERRIDE_UNKNOWN_FIELD = "OVERRIDE_UNKNOWN_FIELD"
OVERRIDE_CURRENCY = "OVERRIDE_CURRENCY"
CURRENCY = "RUB"


def _read(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise LoaderError(f"Битый JSON в {path}: {e}") from e
    if not isinstance(raw, dict):
        raise LoaderError(f"{path}: корень должен быть объектом")
    return raw


def load_overrides(path: str | Path) -> tuple[dict[str, Any], list[Issue]]:
    """Возвращает (overrides, warnings). Проверка полей — при применении, когда известен тип."""
    warnings: list[Issue] = []
    p = Path(path)
    if not p.exists():
        warnings.append(
            Issue(
                Severity.WARNING, "OVERRIDES_FILE_MISSING", f"Файл переопределений не найден: {p}"
            )
        )
        return {"_meta": {}}, warnings
    raw = _read(p)
    meta_raw = raw.get("_meta")
    meta: dict[str, Any] = meta_raw if isinstance(meta_raw, dict) else {}
    clean: dict[str, Any] = {"_meta": meta}
    currency = str(meta.get("currency", CURRENCY))
    for cid, data in raw.items():
        if cid.startswith("_"):
            continue
        if not isinstance(data, dict):
            warnings.append(
                Issue(
                    Severity.WARNING, OVERRIDE_INVALID, f"{cid}: запись должна быть объектом", [cid]
                )
            )
            continue
        entry = {k: v for k, v in data.items() if not k.startswith("_")}
        if "price" in entry and currency != CURRENCY:
            warnings.append(
                Issue(
                    Severity.WARNING,
                    OVERRIDE_CURRENCY,
                    f"{cid}: цена в {currency} проигнорирована, нужны {CURRENCY}",
                    [cid],
                )
            )
            entry.pop("price")
        clean[cid] = entry
    return clean, warnings


def load_prices(path: str | Path | None) -> dict[str, float]:
    """opendb_id -> цена в рублях. Пустой словарь, если файла нет."""
    if path is None or not Path(path).exists():
        return {}
    raw = _read(Path(path))
    items = raw.get("items", {})
    if not isinstance(items, dict):
        raise LoaderError(f"{path}: 'items' должен быть объектом")
    out: dict[str, float] = {}
    for cid, e in items.items():
        price = e.get("price") if isinstance(e, dict) else None
        if isinstance(price, (int, float)) and not isinstance(price, bool) and price > 0:
            out[cid] = float(price)
    return out


def _check(value: Any, type_str: str) -> bool:
    t = type_str.replace("Optional[", "").rstrip("]")
    if value is None:
        return "Optional" in type_str
    if t.startswith("list"):
        return isinstance(value, list) and all(isinstance(x, str) for x in value)
    if t == "bool":
        return isinstance(value, bool)
    if t in ("float", "int"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            return False
        return t == "float" or float(value).is_integer()
    if t == "str":
        return isinstance(value, str)
    return False


def _field_types(comp: object) -> dict[str, str]:
    """Имя поля -> строка аннотации ('Optional[float]', 'list[str]', ...).
    В models.py включены отложенные аннотации, так что f.type — уже строка."""
    return {f.name: str(f.type) for f in fields(comp)}  # type: ignore[arg-type]


def apply_override(comp: object, data: dict[str, Any], warnings: list[Issue]) -> None:
    cid = getattr(comp, "id", "?")
    types = _field_types(comp)
    for key, value in data.items():
        if key in types and key != "id":
            key_type = types[key]
        else:
            warnings.append(
                Issue(
                    Severity.WARNING,
                    OVERRIDE_UNKNOWN_FIELD,
                    f"{cid}: у {type(comp).__name__} нет поля '{key}'",
                    [cid],
                )
            )
            continue
        if key == "name" and not value:
            continue
        if not _check(value, key_type):
            warnings.append(
                Issue(
                    Severity.WARNING,
                    OVERRIDE_INVALID,
                    f"{cid}: {key}={value!r} не подходит под {key_type}",
                    [cid],
                )
            )
            continue
        if isinstance(value, int) and not isinstance(value, bool) and "float" in key_type:
            value = float(value)
        setattr(comp, key, value)


def missing_warnings(comp: object, warnings: list[Issue]) -> None:
    cid = getattr(comp, "id", "?")
    if getattr(comp, "price", None) is None:
        warnings.append(
            Issue(Severity.WARNING, PRICE_MISSING, f"{cid}: нет цены в prices.json", [cid])
        )
    perf = (
        comp.perf_single
        if isinstance(comp, CPU)
        else comp.perf_score
        if isinstance(comp, GPU)
        else 0.0
    )
    if perf is None:
        warnings.append(
            Issue(
                Severity.WARNING,
                PERF_MISSING,
                f"{cid}: нет индекса производительности в perf_index.json",
                [cid],
            )
        )


def apply_overrides(build: Build, overrides: dict[str, Any]) -> None:
    """Совместимость со старым API: применяет правки к сборке и пишет предупреждения."""
    build.currency = CURRENCY
    for comp in build._all():
        apply_override(comp, overrides.get(comp.id, {}), build.load_warnings)
        missing_warnings(comp, build.load_warnings)
