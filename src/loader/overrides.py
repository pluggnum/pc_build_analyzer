from __future__ import annotations
import json
from pathlib import Path
from src.models import Build, Issue, Severity
from src.loader.errors import LoaderError

PRICE_MISSING = "PRICE_MISSING"
PERF_MISSING = "PERF_MISSING"
PERF_REQUIRED = ("cpu", "gpu")   # perf_score нужен только им

def load_overrides(path: str | Path) -> tuple[dict, list[Issue]]:
    """Возвращает (overrides, warnings). Ключи, начинающиеся с '_', — служебные."""
    warnings: list[Issue] = []
    p = Path(path)
    if not p.exists():
        warnings.append(Issue(Severity.WARNING, "OVERRIDES_FILE_MISSING",
                              f"Файл переопределений не найден: {p}"))
        return {"_meta": {}}, warnings
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise LoaderError(f"Битый JSON в {p}: {e}") from e
    if not isinstance(raw, dict):
        raise LoaderError(f"{p}: корень должен быть объектом")

    clean: dict = {"_meta": raw.get("_meta") if isinstance(raw.get("_meta"), dict) else {}}
    for cid, data in raw.items():
        if cid.startswith("_"):
            continue
        if not isinstance(data, dict):
            warnings.append(Issue(Severity.WARNING, "OVERRIDE_INVALID",
                                  f"{cid}: запись должна быть объектом", [cid]))
            continue
        entry: dict = {}
        price, perf = data.get("price"), data.get("perf_score")
        if price is not None:
            if isinstance(price, (int, float)) and not isinstance(price, bool) and price >= 0:
                entry["price"] = float(price)
            else:
                warnings.append(Issue(Severity.WARNING, "OVERRIDE_INVALID",
                                      f"{cid}: price={price!r} вне допустимого", [cid]))
        if perf is not None:
            if isinstance(perf, (int, float)) and not isinstance(perf, bool) and 0 <= perf <= 100:
                entry["perf_score"] = float(perf)
            else:
                warnings.append(Issue(Severity.WARNING, "OVERRIDE_INVALID",
                                      f"{cid}: perf_score={perf!r} вне 0..100", [cid]))
        if isinstance(data.get("name"), str):
            entry["name"] = data["name"]
        clean[cid] = entry
    return clean, warnings

def apply_overrides(build: Build, overrides: dict) -> None:
    """Мутирует build; предупреждения добавляет в build.load_warnings."""
    build.currency = str(overrides.get("_meta", {}).get("currency", ""))
    for comp in build._all():
        data = overrides.get(comp.id, {})
        if "price" in data:
            comp.price = data["price"]
        if "perf_score" in data and hasattr(comp, "perf_score"):
            comp.perf_score = data["perf_score"]
        if data.get("name") and (not comp.name or comp.name == comp.id):
            comp.name = data["name"]
        if comp.price is None:
            build.load_warnings.append(Issue(Severity.WARNING, PRICE_MISSING,
                f"{comp.id}: нет цены в manual_overrides", [comp.id]))
        if hasattr(comp, "perf_score") and comp.perf_score is None:
            build.load_warnings.append(Issue(Severity.WARNING, PERF_MISSING,
                f"{comp.id}: нет perf_score в manual_overrides", [comp.id]))