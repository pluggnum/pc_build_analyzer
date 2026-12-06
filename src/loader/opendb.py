from __future__ import annotations

import math
import re
from typing import Any, Optional

from src.models import CPU, GPU, PSU, RAM, Case, Cooler, Issue, Motherboard, Severity, Storage

FIELD_MISSING = "FIELD_MISSING"

# Дополнять после запуска tools/socket_report.py
# LGA1151V2 -> LGA1151 сливает два несовместимых поколения (упрощение).
SOCKET_ALIASES = {
    "STR4": "TR4",
    "LGA1151V2": "LGA1151",
    "LGA20113NARROW": "LGA20113",
}
# THINMINIITX -> MINIITX: плата того же размера, отличается только высотой
FORM_FACTOR_ALIASES = {"MATX": "MICROATX", "MINIATX": "MINIITX", "THINMINIITX": "MINIITX"}
# У БП «Mini-ITX» в open-db — это блоки Flex ATX (AP-MFATX, FSP270-60LE и т. п.), A1-01.
PSU_FORM_FACTOR_ALIASES = {"MINIITX": "FLEXATX"}
# Форм-фактор накопителя: 'M.2-2280' -> 'M.2', '2.5"' -> '2.5', '3.5"' -> '3.5'.
_STORAGE_FF = (("M.2", "M.2"), ("2.5", "2.5"), ("3.5", "3.5"))


def _get(d: Any, *keys, default=None) -> Any:
    """Безопасно достаёт вложенное значение по цепочке ключей."""
    for key in keys:
        if isinstance(d, dict) and key in d:
            d = d[key]
        else:
            return default
    return d


def _num(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if (isinstance(v, float) and math.isnan(v)) else float(v)
    if isinstance(v, str):
        try:
            x = float(v.strip().replace(",", "."))
        except ValueError:
            return None
        return None if math.isnan(x) else x
    return None


def _int(v: Any) -> Optional[int]:
    x = _num(v)
    if x is None or math.isinf(x) or x != int(x):
        return None
    return int(x)


def _str(v: Any) -> Optional[str]:
    return v.strip() if isinstance(v, str) and v.strip() else None


def _as_list(v: Any) -> list[str]:
    if v is None:
        return []
    items = v if isinstance(v, list) else [v]
    return [s.strip() for s in items if isinstance(s, str) and s.strip()]


def normalize_socket(v: Any) -> Optional[str]:
    """'LGA 1700' / 'Socket LGA-1700' -> 'LGA1700'; 'sTR4' -> 'TR4';
    '2x LGA2011' (двухсокетная плата) -> 'LGA2011'."""
    s = _str(v)
    if s is None:
        return None
    s = re.sub(r"(?i)^socket\s*", "", s)
    s = re.sub(r"[\s\-_]", "", s).upper()
    s = re.sub(r"^\d+X", "", s)  # префикс 2X у двухсокетных плат
    return SOCKET_ALIASES.get(s, s)


def normalize_form_factor(v: Any) -> Optional[str]:
    """'Micro ATX' / 'Mini-ITX' / 'Mini ITX' -> 'MICROATX' / 'MINIITX'."""
    s = _str(v)
    if s is None:
        return None
    s = re.sub(r"[^A-Z0-9]", "", s.upper())
    return FORM_FACTOR_ALIASES.get(s, s)


def _ff_list(v: Any) -> list[str]:
    out = [normalize_form_factor(x) for x in _as_list(v)]
    return [x for x in out if x]


def _ddr_list(v: Any) -> list[str]:
    out = []
    for s in _as_list(v):
        m = re.match(r"(?i)DDR\d", s)
        if m and m.group(0).upper() not in out:
            out.append(m.group(0).upper())
    return out


def _missing(warnings, cid: str, label: str, value) -> None:
    """Если value пустое, записывает FIELD_MISSING."""
    if warnings is None:
        return
    if value is None or value == []:
        warnings.append(
            Issue(
                Severity.WARNING, FIELD_MISSING, f"{cid}: нет или некорректно поле '{label}'", [cid]
            )
        )


def _name(data: dict, cid: str) -> str:
    return _str(_get(data, "metadata", "name")) or cid


def parse_cpu(data: dict, opendb_id: str, warnings: list | None = None) -> CPU:
    c = CPU(
        id=opendb_id,
        name=_name(data, opendb_id),
        socket=normalize_socket(data.get("socket")),
        tdp=_num(_get(data, "specifications", "tdp")),
        cores=_int(_get(data, "cores", "total")),
        threads=_int(_get(data, "cores", "threads")),
        memory_types=_ddr_list(_get(data, "specifications", "memory", "types")),
        has_igpu=_has_igpu(_get(data, "specifications", "integratedGraphics", "model")),
        boost_ghz=_pos(_get(data, "clocks", "performance", "boost")),
    )
    _missing(warnings, opendb_id, "socket", c.socket)
    _missing(warnings, opendb_id, "specifications.tdp", c.tdp)
    _missing(warnings, opendb_id, "cores.total", c.cores)
    return c


def parse_gpu(data: dict, opendb_id: str, warnings: list | None = None) -> GPU:
    tdp = _num(data.get("tdp"))
    pins, hpwr = _gpu_power(data.get("power_connectors"), tdp)
    # БП отдаёт разъёмы 6+2: каждый закрывает и 8-pin, и 6-pin карты.
    g = GPU(
        id=opendb_id,
        name=_name(data, opendb_id),
        chipset=_str(data.get("chipset")),
        length_mm=_pos(data.get("length")),
        tdp=tdp,
        vram_gb=_pos(data.get("memory")),
        pcie_8pin=pins,
        needs_12vhpwr=hpwr,
    )
    _missing(warnings, opendb_id, "length", g.length_mm)
    _missing(warnings, opendb_id, "tdp", g.tdp)
    return g


def parse_motherboard(data: dict, opendb_id: str, warnings: list | None = None) -> Motherboard:
    m = Motherboard(
        id=opendb_id,
        name=_name(data, opendb_id),
        socket=normalize_socket(data.get("socket")),
        form_factor=normalize_form_factor(data.get("form_factor")),
        ram_type=_str(_get(data, "memory", "ram_type")),
        ram_slots=_int(_get(data, "memory", "slots")),
        max_ram_gb=_int(_get(data, "memory", "max")),
        chipset=_str(data.get("chipset")),
        m2_slots=_m2_count(data.get("m2_slots")),
    )
    for label, val in (
        ("socket", m.socket),
        ("form_factor", m.form_factor),
        ("memory.ram_type", m.ram_type),
        ("memory.slots", m.ram_slots),
        ("memory.max", m.max_ram_gb),
    ):
        _missing(warnings, opendb_id, label, val)
    return m


def parse_ram(data: dict, opendb_id: str, warnings: list | None = None) -> RAM:
    r = RAM(
        id=opendb_id,
        name=_name(data, opendb_id),
        ram_type=_str(data.get("ram_type")),
        capacity_gb=_int(data.get("capacity")),
        modules=_int(_get(data, "modules", "quantity")),
        speed_mhz=_int(data.get("speed")),
        cas_latency=_int(data.get("cas_latency")),
    )
    _missing(warnings, opendb_id, "ram_type", r.ram_type)
    _missing(warnings, opendb_id, "capacity", r.capacity_gb)
    return r


def parse_psu(data: dict, opendb_id: str, warnings: list | None = None) -> PSU:
    wattage = _num(data.get("wattage"))
    pins, hpwr = _psu_power(data.get("connectors"), wattage)
    p = PSU(
        id=opendb_id,
        name=_name(data, opendb_id),
        wattage=wattage,
        efficiency=_str(data.get("efficiency_rating")),
        form_factor=_psu_ff(data.get("form_factor")),
        pcie_8pin=pins,
        has_12vhpwr=hpwr,
    )
    _missing(warnings, opendb_id, "wattage", p.wattage)
    return p


def parse_storage(data: dict, opendb_id: str, warnings: list | None = None) -> Storage:
    s = Storage(
        id=opendb_id,
        name=_name(data, opendb_id),
        type=_str(data.get("storage_type")),
        capacity_gb=_int(data.get("capacity")),
        form_factor=_storage_ff(data.get("form_factor"), data.get("interface")),
        nvme=data["nvme"] if isinstance(data.get("nvme"), bool) else None,
    )
    _missing(warnings, opendb_id, "capacity", s.capacity_gb)
    return s


def parse_case(data: dict, opendb_id: str, warnings: list | None = None) -> Case:
    c = Case(
        id=opendb_id,
        name=_name(data, opendb_id),
        case_type=_str(data.get("form_factor")),
        form_factor=_ff_list(data.get("supported_motherboard_form_factors")),
        psu_form_factors=_ff_list(data.get("supported_power_supply_form_factors")),
        max_gpu_length_mm=_pos(data.get("max_video_card_length")),
        max_cooler_height_mm=_pos(data.get("max_cpu_cooler_height")),
    )
    _missing(warnings, opendb_id, "supported_motherboard_form_factors", c.form_factor)
    _missing(warnings, opendb_id, "max_video_card_length", c.max_gpu_length_mm)
    _missing(warnings, opendb_id, "max_cpu_cooler_height", c.max_cooler_height_mm)
    return c


def parse_cooler(data: dict, opendb_id: str, warnings: list | None = None) -> Cooler:
    sockets = [normalize_socket(s) for s in (data.get("cpu_sockets") or [])]
    uniq = list(dict.fromkeys(s for s in sockets if s))  # без дублей, порядок сохранён
    wc = data.get("water_cooled")
    c = Cooler(
        id=opendb_id,
        name=_name(data, opendb_id),
        supported_sockets=uniq,
        height_mm=_pos(data.get("height")),
        water_cooled=wc if isinstance(wc, bool) else None,
        radiator_mm=_int(data.get("radiator_size")),
    )
    _missing(warnings, opendb_id, "cpu_sockets", c.supported_sockets)
    if c.water_cooled is not True:  # у AIO высота может отсутствовать
        _missing(warnings, opendb_id, "height", c.height_mm)
    return c


def _pos(v: Any) -> Optional[float]:
    """Положительное число или None (нули и отрицательные значения в open-db это мусор)."""
    x = _num(v)
    return x if x is not None and x > 0 else None


def _has_igpu(model: Any) -> Optional[bool]:
    """В open-db отсутствие iGPU записано строкой "None"; нет ключа — нет данных (None)."""
    s = _str(model)
    if s is None:
        return None
    return s.lower() != "none"


# Нули в разъёмах питания open-db часто означают «не заполнено». Правила ТЗ
# («Дополнения после ревью A1-01 и A2-01»): загрузчик превращает такие нули в None.
GPU_SLOT_POWER_W = 75  # до 75 Вт карта питается от слота, 0 разъёмов — настоящий 0
PSU_MIN_PCIE_W = 450  # блок от 450 Вт без разъёмов PCIe — данных нет


def _gpu_power(pc: Any, tdp: Optional[float]) -> tuple[Optional[int], Optional[bool]]:
    """(pcie_8pin, needs_12vhpwr) видеокарты. pcie_8pin = 8-pin + 6-pin: разъём БП 6+2
    закрывает любой из них."""
    if not isinstance(pc, dict):
        return None, None
    pins = (_int(pc.get("pcie_8_pin")) or 0) + (_int(pc.get("pcie_6_pin")) or 0)
    hpwr = (_int(pc.get("pcie_12VHPWR")) or 0) + (_int(pc.get("pcie_12V_2x6")) or 0)
    if pins == 0 and hpwr == 0:
        if tdp is not None and tdp <= GPU_SLOT_POWER_W:
            return 0, False
        return None, None
    return pins, hpwr > 0


def _psu_power(conn: Any, wattage: Optional[float]) -> tuple[Optional[int], Optional[bool]]:
    """(pcie_8pin, has_12vhpwr) блока питания. EPS 8-pin есть у любого ATX-блока:
    0 EPS — разъёмы не заполнены вовсе."""
    if not isinstance(conn, dict) or not _int(conn.get("eps_8_pin")):
        return None, None
    pins = _int(conn.get("pcie_6_plus_2_pin"))
    hpwr = _int(conn.get("pcie_12vhpwr"))
    has_hpwr = None if hpwr is None else hpwr > 0
    if pins is None or (pins == 0 and wattage is not None and wattage >= PSU_MIN_PCIE_W):
        # 0 PCIe у мощного блока — пробел в данных; 12VHPWR, если он указан, оставляем
        return None, (True if has_hpwr else None)
    return pins, has_hpwr


def _m2_count(v: Any) -> Optional[int]:
    """m2_slots в open-db — список слотов. Слоты Key E (под Wi-Fi) не считаем."""
    if not isinstance(v, list):
        return None
    return sum(
        1 for slot in v if not (isinstance(slot, dict) and str(slot.get("key", "")).upper() == "E")
    )


def _psu_ff(v: Any) -> Optional[str]:
    ff = normalize_form_factor(v)
    return PSU_FORM_FACTOR_ALIASES.get(ff, ff) if ff else None


def _storage_ff(ff: Any, interface: Any) -> Optional[str]:
    for raw in (_str(ff), _str(interface)):
        if raw is None:
            continue
        for prefix, norm in _STORAGE_FF:
            if raw.upper().startswith(prefix.upper()):
                return norm
    return None
