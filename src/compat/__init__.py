"""Правила совместимости и расчёт энергопотребления (агент A2).

Публичный интерфейс::

    from src.compat import check, estimate_power
    report = check(build)          # -> CompatReport
    watts = estimate_power(build)  # -> int
"""

from __future__ import annotations

from src.compat.power import estimate_power
from src.compat.rules import RULES
from src.models import Build, CompatReport, Issue, Severity

_ORDER = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}


def check(build: Build, catalog: object | None = None) -> CompatReport:
    """Прогоняет все правила из RULES и возвращает отчёт.

    Порядок issues: сначала error, потом warning, потом info; внутри уровня —
    порядок регистрации правил. ``catalog`` зарезервирован под каталог A1 и
    сейчас не используется.
    """
    issues: list[Issue] = []
    for fn in RULES.values():
        issues.extend(fn(build))
    issues.sort(key=lambda i: _ORDER[i.severity])
    return CompatReport(issues=issues, power_draw_w=estimate_power(build))


__all__ = ["RULES", "check", "estimate_power"]
