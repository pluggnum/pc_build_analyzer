"""Smoke-тесты на реальной базе. Пропускаются, если data/open-db отсутствует."""

import json
from pathlib import Path

import pytest

from src.loader.base import CATEGORIES, category_dir, find_catalog_root, load_build
from src.loader.catalog import load_catalog

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "open-db"
BUILDS = ROOT / "data" / "builds"
OVERRIDES = ROOT / "data" / "manual_overrides.json"
PRICE_CODES = {"PRICE_MISSING"}


def _db_available() -> bool:
    if not DB.is_dir():
        return False
    return category_dir(find_catalog_root(DB), CATEGORIES["cpu"][0]).is_dir()


pytestmark = pytest.mark.skipif(not _db_available(), reason="data/open-db отсутствует")


def _load(name):
    return load_build(DB, OVERRIDES, BUILDS / f"{name}.json")


def _non_price(b):
    return [w for w in b.load_warnings if w.code not in PRICE_CODES]


@pytest.mark.parametrize("name", sorted(p.stem for p in BUILDS.glob("*.json")))
def test_every_build_loads_without_data_warnings(name):
    b = _load(name)
    assert _non_price(b) == [], [w.message for w in _non_price(b)]
    assert b.cpu and b.motherboard and b.psu and b.case and b.cooler and b.ram and b.storage
    assert b.currency == "RUB"


@pytest.mark.parametrize("name", ["office", "gaming_1080p", "gaming_4k", "workstation"])
def test_correct_builds_are_fully_priced(name):
    b = _load(name)
    assert b.missing_prices == [] and b.total_price and b.total_price > 0


def test_build_files_have_ten_plus_and_expected_errors():
    files = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in BUILDS.glob("*.json")}
    assert len(files) >= 10
    assert all("_expected_codes" in v for v in files.values())
    broken = {k: tuple(v["_expected_codes"]) for k, v in files.items() if k.startswith("broken_")}
    assert all(len(codes) == 1 for codes in broken.values())
    assert {c[0] for c in broken.values()} == {
        "SOCKET_MISMATCH",
        "MEMORY_TYPE",
        "GPU_LENGTH",
        "PSU_WATTAGE",
        "FORM_FACTOR",
    }


def test_broken_builds_break_exactly_what_they_claim():
    s = _load("broken_socket")
    assert s.cpu.socket != s.motherboard.socket
    m = _load("broken_memory_type")
    assert m.ram[0].ram_type != m.motherboard.ram_type
    g = _load("broken_gpu_length")
    assert g.gpu.length_mm > g.case.max_gpu_length_mm
    p = _load("broken_psu_wattage")
    assert p.cpu.tdp + p.gpu.tdp > p.psu.wattage
    assert p.gpu.pcie_8pin <= p.psu.pcie_8pin and not p.gpu.needs_12vhpwr
    f = _load("broken_form_factor")
    assert f.motherboard.form_factor not in f.case.form_factor


def test_unbalanced_build():
    b = _load("unbalanced")
    assert b.total_ram_gb == 8
    assert b.cpu.perf_single is not None and b.gpu.perf_score is not None


def test_incompatible_is_read_completely():
    b = _load("incompatible")
    assert _non_price(b) == []
    assert b.cpu.socket != b.motherboard.socket  # AM5 против LGA1700
    assert b.ram[0].ram_type != b.motherboard.ram_type  # DDR5 против DDR4
    assert b.gpu.length_mm > b.case.max_gpu_length_mm  # 356 > 295
    assert b.cooler.height_mm > b.case.max_cooler_height_mm  # 165 > 150


def test_full_catalog_and_working_subset(tmp_path):
    cat = load_catalog(DB, OVERRIDES, cache_dir=tmp_path)
    counts = cat.counts()
    assert counts["cpu"][0] >= 700 and counts["gpu"][0] >= 3800
    assert 150 <= counts["cpu"][1] < counts["cpu"][0]
    assert all(
        c.socket in {"AM4", "AM5", "LGA1700", "LGA1851"} for c in cat.items("cpu", working=True)
    )
    assert all(c.perf_score is not None for c in cat.items("gpu", working=True))
    assert cat.cpu["6b03b443-7b22-491c-b301-7e2a285359df"].perf_single == 100.0  # эталон
    assert cat.meta["priced"] >= 150
