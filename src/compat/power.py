"""Оценка энергопотребления сборки (агент A2).

Формула — сумма пиковых потреблений компонентов, в ваттах:

    P = TDP_CPU + TDP_GPU
        + 50 (плата: VRM, чипсет, периферия на плате)
        + 5 × число планок ОЗУ
        + накопители: NVMe 8, SATA SSD 5, HDD 10, тип неизвестен 8
        + 15 (вентиляторы, USB, подсветка)

Компонента нет в сборке — его слагаемое 0. TDP неизвестен — тоже 0, а id
компонента попадает в список «не учтено» (правило PSU_WATTAGE выдаёт info).
Числа надбавок — консервативные средние по типовым сборкам; запас по
пиковым нагрузкам GPU закладывается в правиле PSU_WATTAGE (20%).
"""

from __future__ import annotations

from src.models import Build, Storage

MOTHERBOARD_W = 50
RAM_MODULE_W = 5
STORAGE_NVME_W = 8
STORAGE_SSD_W = 5
STORAGE_HDD_W = 10
STORAGE_UNKNOWN_W = 8
FANS_MISC_W = 15


def _storage_w(s: Storage) -> int:
    if s.nvme:
        return STORAGE_NVME_W
    kind = (s.type or "").upper()
    if "HDD" in kind or (s.form_factor or "").startswith("3.5"):
        return STORAGE_HDD_W
    if "SSD" in kind:
        return STORAGE_NVME_W if s.form_factor == "M.2" else STORAGE_SSD_W
    return STORAGE_UNKNOWN_W


def power_breakdown(build: Build) -> tuple[int, list[str]]:
    """(оценка в ваттах, id компонентов с неизвестным TDP)."""
    unknown: list[str] = []
    total = 0.0
    for comp in (build.cpu, build.gpu):
        if comp is None:
            continue
        if comp.tdp is None:
            unknown.append(comp.id)
        else:
            total += comp.tdp
    if build.motherboard is not None:
        total += MOTHERBOARD_W
    total += RAM_MODULE_W * build.ram_modules_count
    total += sum(_storage_w(s) for s in build.storage)
    total += FANS_MISC_W
    return round(total), unknown


def estimate_power(build: Build, catalog: object | None = None) -> int:
    """Оценка пикового потребления сборки в ваттах (формула — в docstring модуля).

    ``catalog`` зарезервирован под каталог A1 и сейчас не используется:
    все нужные данные уже есть в моделях сборки.
    """
    return power_breakdown(build)[0]
