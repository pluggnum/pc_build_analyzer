"""Правила совместимости (агент A2).

Каждое правило — функция ``(Build) -> list[Issue]``, зарегистрированная
декоратором ``@rule(CODE)``. Общие соглашения:

* компонента нет в сборке — правило молчит (сборка просто неполная);
* данных не хватает — одно ``info`` «Не удалось проверить: …» с кодом правила,
  но никогда не ``error`` (ТЗ, «Дополнения после ревью A4-01»);
* сообщения короткие и с цифрами.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Optional

from src.compat.power import power_breakdown
from src.models import CPU, GPU, PSU, Build, Issue, Severity

RuleFn = Callable[[Build], list[Issue]]

RULES: dict[str, RuleFn] = {}

PSU_HEADROOM = 0.20  # запас мощности БП, ниже — warning
ADAPTER_W_PER_8PIN = 150  # 12VHPWR через переходник: один 8-pin на 150 Вт
SMALL_PSU_FORM_FACTORS = {"SFX", "SFXL"}


def rule(code: str) -> Callable[[RuleFn], RuleFn]:
    """Регистрирует правило в RULES под кодом ``code``."""

    def deco(fn: RuleFn) -> RuleFn:
        if code in RULES:
            raise ValueError(f"Правило {code} уже зарегистрировано")
        RULES[code] = fn
        return fn

    return deco


# --- помощники -----------------------------------------------------------------


def _n(x: float) -> str:
    """336.0 -> '336', 37.5 -> '37.5'."""
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


def _err(code: str, msg: str, *ids: str) -> list[Issue]:
    return [Issue(Severity.ERROR, code, msg, list(ids))]


def _warn(code: str, msg: str, *ids: str) -> list[Issue]:
    return [Issue(Severity.WARNING, code, msg, list(ids))]


def _unknown(code: str, what: str, *ids: str) -> list[Issue]:
    return [Issue(Severity.INFO, code, f"Не удалось проверить: {what}", list(ids))]


def _ddr(v: Optional[str]) -> Optional[str]:
    """'DDR5' / 'ddr5-6000' -> 'DDR5'; иначе None."""
    if not v:
        return None
    m = re.search(r"DDR\d", v.upper())
    return m.group(0) if m else None


# --- сокеты --------------------------------------------------------------------


@rule("SOCKET_MISMATCH")
def socket_mismatch(b: Build) -> list[Issue]:
    cpu, mb = b.cpu, b.motherboard
    if cpu is None or mb is None:
        return []
    code = "SOCKET_MISMATCH"
    if not cpu.socket or not mb.socket:
        return _unknown(code, "нет сокета процессора или платы", cpu.id, mb.id)
    if cpu.socket != mb.socket:
        return _err(
            code,
            f"Процессор под сокет {cpu.socket}, а плата — {mb.socket}",
            cpu.id,
            mb.id,
        )
    return []


@rule("COOLER_SOCKET")
def cooler_socket(b: Build) -> list[Issue]:
    cooler = b.cooler
    if cooler is None:
        return []
    code = "COOLER_SOCKET"
    holders = [c for c in (b.cpu, b.motherboard) if c is not None]
    if not holders:
        return []
    with_socket = [c for c in holders if c.socket]
    src = with_socket[0] if with_socket else holders[0]
    socket = src.socket
    if not socket or not cooler.supported_sockets:
        return _unknown(code, "нет сокета или списка сокетов кулера", cooler.id, src.id)
    if socket not in cooler.supported_sockets:
        return _err(
            code,
            f"Кулер не поддерживает сокет {socket}: "
            f"только {', '.join(cooler.supported_sockets)}",
            cooler.id,
            src.id,
        )
    return []


# --- память --------------------------------------------------------------------


@rule("MEMORY_TYPE")
def memory_type(b: Build) -> list[Issue]:
    if not b.ram:
        return []
    code = "MEMORY_TYPE"
    out: list[Issue] = []
    unknown: list[str] = []
    mb = b.motherboard
    mb_type = _ddr(mb.ram_type) if mb else None
    cpu_types = [t for t in (_ddr(x) for x in b.cpu.memory_types) if t] if b.cpu else []
    if mb is not None and mb_type is None:
        unknown.append(mb.id)
    for r in b.ram:
        rt = _ddr(r.ram_type)
        if rt is None:
            unknown.append(r.id)
            continue
        if mb is not None and mb_type is not None and rt != mb_type:
            out += _err(code, f"Память {rt}, а плата поддерживает {mb_type}", r.id, mb.id)
        if b.cpu is not None and cpu_types and rt not in cpu_types:
            out += _err(
                code,
                f"Память {rt}, а процессор поддерживает {', '.join(cpu_types)}",
                r.id,
                b.cpu.id,
            )
    if unknown and not out:
        out += _unknown(code, "не указан тип памяти", *unknown)
    return out


@rule("RAM_SLOTS")
def ram_slots(b: Build) -> list[Issue]:
    mb = b.motherboard
    if mb is None or not b.ram:
        return []
    code = "RAM_SLOTS"
    if mb.ram_slots is None:
        return _unknown(code, "нет числа слотов ОЗУ у платы", mb.id)
    count = b.ram_modules_count  # неизвестное число планок считается за 1 — нижняя оценка
    ids = [r.id for r in b.ram]
    if count > mb.ram_slots:
        return _err(code, f"Планок ОЗУ {count}, а слотов на плате {mb.ram_slots}", mb.id, *ids)
    no_modules = [r.id for r in b.ram if r.modules is None]
    if no_modules:
        return _unknown(code, "не указано число планок в комплекте", *no_modules)
    return []


@rule("RAM_CAPACITY")
def ram_capacity(b: Build) -> list[Issue]:
    mb = b.motherboard
    if mb is None or not b.ram:
        return []
    code = "RAM_CAPACITY"
    if mb.max_ram_gb is None:
        return _unknown(code, "нет максимального объёма ОЗУ у платы", mb.id)
    total = b.total_ram_gb
    ids = [r.id for r in b.ram]
    if total > mb.max_ram_gb:
        return _err(code, f"ОЗУ {total} ГБ, а плата держит до {mb.max_ram_gb} ГБ", mb.id, *ids)
    no_cap = [r.id for r in b.ram if r.capacity_gb is None]
    if no_cap:
        return _unknown(code, "не указан объём памяти", *no_cap)
    return []


# --- корпус --------------------------------------------------------------------


@rule("FORM_FACTOR")
def form_factor(b: Build) -> list[Issue]:
    mb, case = b.motherboard, b.case
    if mb is None or case is None:
        return []
    code = "FORM_FACTOR"
    if not mb.form_factor or not case.form_factor:
        return _unknown(code, "нет форм-фактора платы или списка у корпуса", mb.id, case.id)
    if mb.form_factor not in case.form_factor:
        return _err(
            code,
            f"Плата {mb.form_factor} не влезет: корпус под {', '.join(case.form_factor)}",
            mb.id,
            case.id,
        )
    return []


@rule("PSU_FORM_FACTOR")
def psu_form_factor(b: Build) -> list[Issue]:
    psu, case = b.psu, b.case
    if psu is None or case is None:
        return []
    code = "PSU_FORM_FACTOR"
    if not psu.form_factor or not case.psu_form_factors:
        return _unknown(code, "нет форм-фактора БП или списка у корпуса", psu.id, case.id)
    ff, allowed = psu.form_factor, case.psu_form_factors
    if ff in allowed:
        return []
    if ff in SMALL_PSU_FORM_FACTORS and "ATX" in allowed:
        return _warn(
            code,
            f"БП {ff} в корпус под ATX встанет только с переходной рамкой",
            psu.id,
            case.id,
        )
    return _err(code, f"БП {ff} не влезет: корпус под {', '.join(allowed)}", psu.id, case.id)


@rule("GPU_LENGTH")
def gpu_length(b: Build) -> list[Issue]:
    gpu, case = b.gpu, b.case
    if gpu is None or case is None:
        return []
    code = "GPU_LENGTH"
    if gpu.length_mm is None or case.max_gpu_length_mm is None:
        return _unknown(code, "нет длины видеокарты или лимита корпуса", gpu.id, case.id)
    if gpu.length_mm > case.max_gpu_length_mm:
        return _err(
            code,
            f"Видеокарта {_n(gpu.length_mm)} мм не влезет: "
            f"корпус до {_n(case.max_gpu_length_mm)} мм",
            gpu.id,
            case.id,
        )
    return []


@rule("COOLER_HEIGHT")
def cooler_height(b: Build) -> list[Issue]:
    cooler, case = b.cooler, b.case
    if cooler is None or case is None:
        return []
    code = "COOLER_HEIGHT"
    if cooler.water_cooled:
        # Высота башни у СЖО не важна, а поддержку радиатора корпусом контракт не описывает.
        size = f" {cooler.radiator_mm} мм" if cooler.radiator_mm else ""
        return _unknown(code, f"место под радиатор СЖО{size} в корпусе", cooler.id, case.id)
    if cooler.height_mm is None or case.max_cooler_height_mm is None:
        return _unknown(code, "нет высоты кулера или лимита корпуса", cooler.id, case.id)
    if cooler.height_mm > case.max_cooler_height_mm:
        return _err(
            code,
            f"Кулер {_n(cooler.height_mm)} мм не влезет: "
            f"корпус до {_n(case.max_cooler_height_mm)} мм",
            cooler.id,
            case.id,
        )
    return []


# --- питание -------------------------------------------------------------------


@rule("PSU_WATTAGE")
def psu_wattage(b: Build) -> list[Issue]:
    psu = b.psu
    if psu is None:
        return []
    code = "PSU_WATTAGE"
    if psu.wattage is None:
        return _unknown(code, "нет мощности БП", psu.id)
    need, unknown = power_breakdown(b)
    w = psu.wattage
    if w < need:
        return _err(code, f"БП {_n(w)} Вт, а сборка потребляет около {need} Вт", psu.id)
    if w < need * (1 + PSU_HEADROOM):
        margin = round((w / need - 1) * 100) if need else 0
        return _warn(
            code,
            f"Запас БП {margin}%: {_n(w)} Вт при потреблении около {need} Вт, "
            f"нужно от {math.ceil(need * (1 + PSU_HEADROOM))} Вт",
            psu.id,
        )
    if unknown:
        return _unknown(code, "нет TDP процессора или видеокарты, оценка неполная", *unknown)
    return []


def _adapter_8pins(gpu: GPU) -> int:
    """Сколько 8-pin нужно для переходника на 12VHPWR: по 150 Вт на разъём, минимум 2."""
    if gpu.tdp is None:
        return 2
    return max(2, math.ceil(gpu.tdp / ADAPTER_W_PER_8PIN))


def _psu_connectors_12vhpwr(gpu: GPU, psu: PSU) -> list[Issue]:
    code = "PSU_CONNECTORS"
    if psu.has_12vhpwr:
        return []
    if psu.has_12vhpwr is None:
        return _unknown(code, "есть ли у БП разъём 12VHPWR", psu.id, gpu.id)
    need = _adapter_8pins(gpu)
    if psu.pcie_8pin is None:
        return _unknown(code, "число разъёмов 8-pin у БП", psu.id, gpu.id)
    if psu.pcie_8pin >= need:
        return _warn(
            code,
            f"У БП нет 12VHPWR: видеокарту подключать через переходник на {need}×8-pin",
            psu.id,
            gpu.id,
        )
    return _err(
        code,
        f"У БП нет 12VHPWR и только {psu.pcie_8pin}×8-pin, "
        f"для переходника нужно {need}",
        psu.id,
        gpu.id,
    )


@rule("PSU_CONNECTORS")
def psu_connectors(b: Build) -> list[Issue]:
    gpu, psu = b.gpu, b.psu
    if gpu is None or psu is None:
        return []
    code = "PSU_CONNECTORS"
    if gpu.needs_12vhpwr:
        return _psu_connectors_12vhpwr(gpu, psu)
    if gpu.pcie_8pin is None:
        return _unknown(code, "какие разъёмы питания нужны видеокарте", gpu.id)
    if gpu.pcie_8pin == 0:
        return []
    if psu.pcie_8pin is None:
        return _unknown(code, "число разъёмов 8-pin у БП", psu.id, gpu.id)
    if psu.pcie_8pin < gpu.pcie_8pin:
        return _err(
            code,
            f"Видеокарте нужно {gpu.pcie_8pin}×8-pin, а у БП {psu.pcie_8pin}",
            psu.id,
            gpu.id,
        )
    return []


# --- прочее --------------------------------------------------------------------


@rule("NO_VIDEO_OUTPUT")
def no_video_output(b: Build) -> list[Issue]:
    cpu: Optional[CPU] = b.cpu
    if b.gpu is not None or cpu is None:
        return []
    code = "NO_VIDEO_OUTPUT"
    if cpu.has_igpu is None:
        return _unknown(code, "есть ли у процессора встроенная графика", cpu.id)
    if not cpu.has_igpu:
        return _err(code, "Нет видеокарты, а у процессора нет встроенной графики", cpu.id)
    return []


@rule("M2_SLOTS")
def m2_slots(b: Build) -> list[Issue]:
    mb = b.motherboard
    if mb is None or not b.storage:
        return []
    code = "M2_SLOTS"
    # M.2 SATA тоже занимает слот M.2; NVMe без форм-фактора считаем M.2.
    m2 = [s for s in b.storage if s.form_factor == "M.2" or (s.form_factor is None and s.nvme)]
    unknown = [s.id for s in b.storage if s.form_factor is None and s.nvme is None]
    if m2 and mb.m2_slots is None:
        return _unknown(code, "нет числа слотов M.2 у платы", mb.id)
    if mb.m2_slots is not None and len(m2) > mb.m2_slots:
        return _err(
            code,
            f"Накопителей M.2 {len(m2)}, а слотов на плате {mb.m2_slots}",
            mb.id,
            *[s.id for s in m2],
        )
    if unknown:
        return _unknown(code, "не указан форм-фактор накопителя", *unknown)
    return []


@rule("COOLER_TDP")
def cooler_tdp(b: Build) -> list[Issue]:
    cpu, cooler = b.cpu, b.cooler
    if cpu is None or cooler is None:
        return []
    code = "COOLER_TDP"
    if cooler.tdp_rating is None or cpu.tdp is None:
        return _unknown(code, "нет рассеиваемой мощности кулера или TDP процессора", cooler.id)
    if cooler.tdp_rating < cpu.tdp:
        return _warn(
            code,
            f"Кулер рассчитан на {_n(cooler.tdp_rating)} Вт, "
            f"а TDP процессора {_n(cpu.tdp)} Вт",
            cooler.id,
            cpu.id,
        )
    return []
