"""Тесты движка совместимости (A2-01).

На каждое правило: «срабатывает», «не срабатывает» и «не хватает данных → info».
Сборки собираются из моделей в коде; реальные сборки из data/builds — в конце файла.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from src.compat import RULES, check, estimate_power
from src.compat.power import power_breakdown
from src.compat.rules import rule
from src.models import (
    CPU,
    GPU,
    PSU,
    RAM,
    Build,
    Case,
    Cooler,
    Motherboard,
    Severity,
    Storage,
)

ROOT = Path(__file__).resolve().parents[1]
OPENDB = ROOT / "data" / "open-db"
OVERRIDES = ROOT / "data" / "manual_overrides.json"
BUILDS = ROOT / "data" / "builds"

ALL_CODES = {
    "SOCKET_MISMATCH",
    "COOLER_SOCKET",
    "MEMORY_TYPE",
    "RAM_SLOTS",
    "RAM_CAPACITY",
    "FORM_FACTOR",
    "PSU_FORM_FACTOR",
    "GPU_LENGTH",
    "COOLER_HEIGHT",
    "PSU_WATTAGE",
    "PSU_CONNECTORS",
    "NO_VIDEO_OUTPUT",
    "M2_SLOTS",
    "COOLER_TDP",
}


def good_build() -> Build:
    """Полностью известная корректная сборка: ни одной issue."""
    return Build(
        cpu=CPU(
            id="cpu", socket="AM5", tdp=65, memory_types=["DDR5"], has_igpu=True
        ),
        gpu=GPU(id="gpu", length_mm=250, tdp=160, pcie_8pin=1, needs_12vhpwr=False),
        motherboard=Motherboard(
            id="mb",
            socket="AM5",
            form_factor="MICROATX",
            ram_type="DDR5",
            ram_slots=4,
            max_ram_gb=128,
            m2_slots=2,
        ),
        ram=[RAM(id="ram", ram_type="DDR5", capacity_gb=32, modules=2)],
        psu=PSU(id="psu", wattage=650, form_factor="ATX", pcie_8pin=2, has_12vhpwr=False),
        storage=[Storage(id="ssd", type="SSD", form_factor="M.2", nvme=True)],
        case=Case(
            id="case",
            form_factor=["ATX", "MICROATX", "MINIITX"],
            psu_form_factors=["ATX"],
            max_gpu_length_mm=330,
            max_cooler_height_mm=165,
        ),
        cooler=Cooler(
            id="cooler",
            supported_sockets=["AM4", "AM5"],
            height_mm=155,
            water_cooled=False,
            tdp_rating=180,
        ),
    )


def run(code: str, b: Build) -> list[tuple[Severity, str]]:
    return [(i.severity, i.message) for i in RULES[code](b)]


def sev(code: str, b: Build) -> list[Severity]:
    return [i.severity for i in RULES[code](b)]


E, W, INF = Severity.ERROR, Severity.WARNING, Severity.INFO


# --- движок ------------------------------------------------------------------------


def test_all_rules_registered() -> None:
    assert set(RULES) == ALL_CODES


def test_good_build_is_clean() -> None:
    r = check(good_build())
    assert r.issues == []
    assert r.status == "ok" and r.ok
    assert r.power_draw_w == estimate_power(good_build())


def test_empty_build_is_silent() -> None:
    r = check(Build())
    assert r.issues == []
    assert r.power_draw_w == 15  # только вентиляторы и мелочи


def test_issues_sorted_by_severity() -> None:
    b = good_build()
    b.case = replace(b.case, max_gpu_length_mm=200)  # error
    b.psu = replace(b.psu, wattage=350)  # warning
    b.cooler = replace(b.cooler, tdp_rating=None)  # info
    sevs = [i.severity for i in check(b).issues]
    assert sevs == [E, W, INF]
    assert check(b).status == "error"


def test_duplicate_rule_rejected() -> None:
    with pytest.raises(ValueError):
        rule("SOCKET_MISMATCH")(lambda b: [])


def test_issue_has_component_ids() -> None:
    b = good_build()
    b.motherboard.socket = "LGA1700"
    (issue,) = RULES["SOCKET_MISMATCH"](b)
    assert issue.component_ids == ["cpu", "mb"]


# --- энергопотребление ---------------------------------------------------------


def test_estimate_power_formula() -> None:
    # 65 + 160 + 50 (плата) + 2×5 (ОЗУ) + 8 (NVMe) + 15 = 308
    assert estimate_power(good_build()) == 308


def test_estimate_power_storage_kinds() -> None:
    b = Build(
        storage=[
            Storage(id="hdd", type="HDD"),
            Storage(id="hdd35", form_factor="3.5"),
            Storage(id="sata", type="SSD", form_factor="2.5"),
            Storage(id="m2sata", type="SSD", form_factor="M.2"),
            Storage(id="nvme", nvme=True),
            Storage(id="unknown"),
        ]
    )
    assert estimate_power(b) == 15 + 10 + 10 + 5 + 8 + 8 + 8


def test_estimate_power_unknown_tdp() -> None:
    b = good_build()
    b.gpu.tdp = None
    watts, unknown = power_breakdown(b)
    assert watts == 308 - 160
    assert unknown == ["gpu"]


# --- SOCKET_MISMATCH -----------------------------------------------------------


def test_socket_mismatch() -> None:
    b = good_build()
    assert run("SOCKET_MISMATCH", b) == []
    b.motherboard.socket = "LGA1700"
    assert run("SOCKET_MISMATCH", b) == [(E, "Процессор под сокет AM5, а плата — LGA1700")]
    b.cpu.socket = None
    assert sev("SOCKET_MISMATCH", b) == [INF]


def test_socket_mismatch_incomplete_build() -> None:
    b = good_build()
    b.motherboard = None
    assert run("SOCKET_MISMATCH", b) == []


# --- COOLER_SOCKET -------------------------------------------------------------


def test_cooler_socket() -> None:
    b = good_build()
    assert run("COOLER_SOCKET", b) == []
    b.cooler.supported_sockets = ["LGA1700"]
    assert run("COOLER_SOCKET", b) == [(E, "Кулер не поддерживает сокет AM5: только LGA1700")]
    b.cooler.supported_sockets = []
    assert sev("COOLER_SOCKET", b) == [INF]


def test_cooler_socket_from_motherboard() -> None:
    b = good_build()
    b.cpu = None
    b.cooler.supported_sockets = ["LGA1700"]
    (issue,) = RULES["COOLER_SOCKET"](b)
    assert issue.severity == E and issue.component_ids == ["cooler", "mb"]


def test_cooler_socket_no_sockets_anywhere() -> None:
    b = good_build()
    b.cpu.socket = None
    b.motherboard.socket = None
    assert sev("COOLER_SOCKET", b) == [INF]
    b.cpu, b.motherboard = None, None
    assert run("COOLER_SOCKET", b) == []
    b.cooler = None
    assert run("COOLER_SOCKET", b) == []


# --- MEMORY_TYPE ---------------------------------------------------------------


def test_memory_type_vs_motherboard() -> None:
    b = good_build()
    assert run("MEMORY_TYPE", b) == []
    b.motherboard.ram_type = "DDR4"
    assert run("MEMORY_TYPE", b) == [(E, "Память DDR5, а плата поддерживает DDR4")]


def test_memory_type_vs_cpu() -> None:
    b = good_build()
    b.motherboard = None
    b.ram[0].ram_type = "DDR4"
    assert run("MEMORY_TYPE", b) == [(E, "Память DDR4, а процессор поддерживает DDR5")]


def test_memory_type_normalized() -> None:
    b = good_build()
    b.ram[0].ram_type = "ddr5-6000"
    assert run("MEMORY_TYPE", b) == []


def test_memory_type_unknown() -> None:
    b = good_build()
    b.ram[0].ram_type = None
    assert sev("MEMORY_TYPE", b) == [INF]
    b = good_build()
    b.motherboard.ram_type = "unknown"
    assert sev("MEMORY_TYPE", b) == [INF]
    b.ram = []
    assert run("MEMORY_TYPE", b) == []


# --- RAM_SLOTS -----------------------------------------------------------------


def test_ram_slots() -> None:
    b = good_build()
    assert run("RAM_SLOTS", b) == []
    b.ram.append(RAM(id="ram2", ram_type="DDR5", capacity_gb=48, modules=4))
    assert run("RAM_SLOTS", b) == [(E, "Планок ОЗУ 6, а слотов на плате 4")]


def test_ram_slots_unknown() -> None:
    b = good_build()
    b.ram[0].modules = None
    assert sev("RAM_SLOTS", b) == [INF]
    b.motherboard.ram_slots = None
    assert sev("RAM_SLOTS", b) == [INF]
    b.motherboard = None
    assert run("RAM_SLOTS", b) == []


# --- RAM_CAPACITY --------------------------------------------------------------


def test_ram_capacity() -> None:
    b = good_build()
    assert run("RAM_CAPACITY", b) == []
    b.ram[0].capacity_gb = 192
    assert run("RAM_CAPACITY", b) == [(E, "ОЗУ 192 ГБ, а плата держит до 128 ГБ")]


def test_ram_capacity_unknown() -> None:
    b = good_build()
    b.ram[0].capacity_gb = None
    assert sev("RAM_CAPACITY", b) == [INF]
    b.motherboard.max_ram_gb = None
    assert sev("RAM_CAPACITY", b) == [INF]
    b.ram = []
    assert run("RAM_CAPACITY", b) == []


# --- FORM_FACTOR ---------------------------------------------------------------


def test_form_factor() -> None:
    b = good_build()
    assert run("FORM_FACTOR", b) == []
    b.case.form_factor = ["MINIITX"]
    assert run("FORM_FACTOR", b) == [(E, "Плата MICROATX не влезет: корпус под MINIITX")]
    b.case.form_factor = []
    assert sev("FORM_FACTOR", b) == [INF]
    b.case = None
    assert run("FORM_FACTOR", b) == []


# --- PSU_FORM_FACTOR -----------------------------------------------------------


def test_psu_form_factor() -> None:
    b = good_build()
    assert run("PSU_FORM_FACTOR", b) == []
    b.case.psu_form_factors = ["SFX"]
    assert run("PSU_FORM_FACTOR", b) == [(E, "БП ATX не влезет: корпус под SFX")]


def test_psu_form_factor_sfx_in_atx_case() -> None:
    b = good_build()
    b.psu.form_factor = "SFX"
    assert sev("PSU_FORM_FACTOR", b) == [W]


def test_psu_form_factor_unknown() -> None:
    b = good_build()
    b.case.psu_form_factors = []
    assert sev("PSU_FORM_FACTOR", b) == [INF]
    b.psu = None
    assert run("PSU_FORM_FACTOR", b) == []


# --- GPU_LENGTH ----------------------------------------------------------------


def test_gpu_length() -> None:
    b = good_build()
    assert run("GPU_LENGTH", b) == []
    b.gpu.length_mm = 330  # ровно по лимиту — влезает
    assert run("GPU_LENGTH", b) == []
    b.gpu.length_mm = 336
    b.case.max_gpu_length_mm = 320
    assert run("GPU_LENGTH", b) == [(E, "Видеокарта 336 мм не влезет: корпус до 320 мм")]


def test_gpu_length_fractional_and_unknown() -> None:
    b = good_build()
    b.gpu.length_mm = 330.5
    assert run("GPU_LENGTH", b) == [(E, "Видеокарта 330.5 мм не влезет: корпус до 330 мм")]
    b.case.max_gpu_length_mm = None
    assert sev("GPU_LENGTH", b) == [INF]
    b.gpu = None
    assert run("GPU_LENGTH", b) == []


# --- COOLER_HEIGHT -------------------------------------------------------------


def test_cooler_height() -> None:
    b = good_build()
    assert run("COOLER_HEIGHT", b) == []
    b.cooler.height_mm = 170
    assert run("COOLER_HEIGHT", b) == [(E, "Кулер 170 мм не влезет: корпус до 165 мм")]
    b.cooler.height_mm = None
    assert sev("COOLER_HEIGHT", b) == [INF]
    b.case = None
    assert run("COOLER_HEIGHT", b) == []


def test_cooler_height_aio() -> None:
    b = good_build()
    b.cooler.water_cooled = True
    b.cooler.height_mm = 999  # для СЖО высота не проверяется
    b.cooler.radiator_mm = 360
    assert run("COOLER_HEIGHT", b) == [
        (INF, "Не удалось проверить: место под радиатор СЖО 360 мм в корпусе")
    ]


# --- PSU_WATTAGE ---------------------------------------------------------------


def test_psu_wattage_ok_warning_error() -> None:
    b = good_build()  # 308 Вт
    assert run("PSU_WATTAGE", b) == []
    b.psu.wattage = 350  # запас 14%
    assert run("PSU_WATTAGE", b) == [
        (W, "Запас БП 14%: 350 Вт при потреблении около 308 Вт, нужно от 370 Вт")
    ]
    b.psu.wattage = 300
    assert run("PSU_WATTAGE", b) == [(E, "БП 300 Вт, а сборка потребляет около 308 Вт")]


def test_psu_wattage_boundary_20_percent() -> None:
    b = good_build()
    b.psu.wattage = 370  # 308 × 1.2 = 369.6
    assert run("PSU_WATTAGE", b) == []


def test_psu_wattage_unknown() -> None:
    b = good_build()
    b.gpu.tdp = None
    assert sev("PSU_WATTAGE", b) == [INF]
    b.psu.wattage = 100  # нижняя оценка уже больше — error
    assert sev("PSU_WATTAGE", b) == [E]
    b.psu.wattage = None
    assert sev("PSU_WATTAGE", b) == [INF]
    b.psu = None
    assert run("PSU_WATTAGE", b) == []


# --- PSU_CONNECTORS ------------------------------------------------------------


def test_psu_connectors_8pin() -> None:
    b = good_build()
    assert run("PSU_CONNECTORS", b) == []
    b.gpu.pcie_8pin = 3
    assert run("PSU_CONNECTORS", b) == [(E, "Видеокарте нужно 3×8-pin, а у БП 2")]
    b.gpu.pcie_8pin = 0  # карта без доп. питания
    b.psu.pcie_8pin = None
    assert run("PSU_CONNECTORS", b) == []


def test_psu_connectors_unknown() -> None:
    b = good_build()
    b.gpu.pcie_8pin = None
    assert sev("PSU_CONNECTORS", b) == [INF]
    b = good_build()
    b.psu.pcie_8pin = None
    assert sev("PSU_CONNECTORS", b) == [INF]
    b.gpu = None
    assert run("PSU_CONNECTORS", b) == []


def test_psu_connectors_12vhpwr() -> None:
    b = good_build()
    b.gpu.needs_12vhpwr = True
    b.gpu.tdp = 450  # переходник на 3×8-pin
    b.psu.has_12vhpwr = True
    assert run("PSU_CONNECTORS", b) == []
    b.psu.has_12vhpwr = False
    b.psu.pcie_8pin = 2
    assert run("PSU_CONNECTORS", b) == [
        (E, "У БП нет 12VHPWR и только 2×8-pin, для переходника нужно 3")
    ]
    b.psu.pcie_8pin = 4
    assert run("PSU_CONNECTORS", b) == [
        (W, "У БП нет 12VHPWR: видеокарту подключать через переходник на 3×8-pin")
    ]


def test_psu_connectors_12vhpwr_unknown() -> None:
    b = good_build()
    b.gpu.needs_12vhpwr = True
    b.gpu.tdp = None  # минимум 2×8-pin
    b.psu.has_12vhpwr = None
    assert sev("PSU_CONNECTORS", b) == [INF]
    b.psu.has_12vhpwr = False
    b.psu.pcie_8pin = None
    assert sev("PSU_CONNECTORS", b) == [INF]
    b.psu.pcie_8pin = 2
    assert sev("PSU_CONNECTORS", b) == [W]


# --- NO_VIDEO_OUTPUT -----------------------------------------------------------


def test_no_video_output() -> None:
    b = good_build()
    assert run("NO_VIDEO_OUTPUT", b) == []
    b.gpu = None
    assert run("NO_VIDEO_OUTPUT", b) == []  # есть встройка
    b.cpu.has_igpu = False
    assert run("NO_VIDEO_OUTPUT", b) == [
        (E, "Нет видеокарты, а у процессора нет встроенной графики")
    ]
    b.cpu.has_igpu = None
    assert sev("NO_VIDEO_OUTPUT", b) == [INF]
    b.cpu = None
    assert run("NO_VIDEO_OUTPUT", b) == []


# --- M2_SLOTS ------------------------------------------------------------------


def test_m2_slots() -> None:
    b = good_build()
    b.storage = [Storage(id=f"m2-{i}", form_factor="M.2") for i in range(2)]
    assert run("M2_SLOTS", b) == []
    b.storage.append(Storage(id="nvme-no-ff", nvme=True))  # NVMe без форм-фактора = M.2
    b.storage.append(Storage(id="sata", form_factor="2.5", nvme=False))
    assert run("M2_SLOTS", b) == [(E, "Накопителей M.2 3, а слотов на плате 2")]


def test_m2_slots_unknown() -> None:
    b = good_build()
    b.storage = [Storage(id="x")]
    assert sev("M2_SLOTS", b) == [INF]
    b = good_build()
    b.motherboard.m2_slots = None
    assert sev("M2_SLOTS", b) == [INF]
    b.storage = [Storage(id="hdd", form_factor="3.5", nvme=False)]
    assert run("M2_SLOTS", b) == []  # M.2 нет — слоты не важны
    b.storage = []
    assert run("M2_SLOTS", b) == []


# --- COOLER_TDP ----------------------------------------------------------------


def test_cooler_tdp() -> None:
    b = good_build()
    assert run("COOLER_TDP", b) == []
    b.cooler.tdp_rating = 50
    assert run("COOLER_TDP", b) == [
        (W, "Кулер рассчитан на 50 Вт, а TDP процессора 65 Вт")
    ]
    b.cooler.tdp_rating = None
    assert sev("COOLER_TDP", b) == [INF]
    b.cooler = None
    assert run("COOLER_TDP", b) == []


# --- реальные сборки из data/builds --------------------------------------------

# Ожидаемые коды error для существующих сборок. Когда A1 добавит в JSON
# поле _expected_codes, ожидания берутся оттуда (см. test_builds_expected_codes).
KNOWN_BUILDS = {
    "balanced.json": set(),
    "unbalanced.json": set(),
    "incompatible.json": {
        "SOCKET_MISMATCH",
        "MEMORY_TYPE",
        "GPU_LENGTH",
        "COOLER_HEIGHT",
        "PSU_WATTAGE",
    },
}

needs_db = pytest.mark.skipif(not OPENDB.is_dir(), reason="нет снимка data/open-db")


def _load(path: Path) -> Build:
    from src.loader.base import load_build

    return load_build(OPENDB, OVERRIDES, path)


@needs_db
@pytest.mark.parametrize("name", sorted(KNOWN_BUILDS))
def test_known_builds(name: str) -> None:
    report = check(_load(BUILDS / name))
    errors = {i.code for i in report.issues if i.severity == Severity.ERROR}
    assert errors == KNOWN_BUILDS[name]


@needs_db
@pytest.mark.parametrize("path", sorted(BUILDS.glob("*.json")), ids=lambda p: p.name)
def test_builds_expected_codes(path: Path) -> None:
    import json

    spec = json.loads(path.read_text(encoding="utf-8"))
    expected = spec.get("_expected_codes")
    if expected is None:
        pytest.skip("в сборке нет _expected_codes")
    report = check(_load(path))
    errors = {i.code for i in report.issues if i.severity == Severity.ERROR}
    assert errors == set(expected)
