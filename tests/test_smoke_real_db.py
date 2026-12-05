"""Smoke-тест на реальной базе. Пропускается, если data/open-db отсутствует."""
from pathlib import Path
import pytest
from src.loader.base import load_build, find_catalog_root, CATEGORIES, category_dir

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "open-db"
BUILDS = ROOT / "data" / "builds"
OVERRIDES = ROOT / "data" / "manual_overrides.json"


def _db_available() -> bool:
    if not DB.is_dir():
        return False
    return category_dir(find_catalog_root(DB), CATEGORIES["cpu"][0]).is_dir()


pytestmark = pytest.mark.skipif(not _db_available(), reason="data/open-db отсутствует")


def _load(name):
    return load_build(DB, OVERRIDES, BUILDS / f"{name}.json")


def test_balanced_loads_without_warnings():
    b = _load("balanced")
    assert b.load_warnings == []
    assert b.total_price is not None and b.missing_prices == []
    assert b.cpu and b.gpu and b.motherboard and b.psu and b.case and b.cooler
    assert b.ram and b.storage


def test_unbalanced_loads_without_warnings():
    b = _load("unbalanced")
    assert b.load_warnings == []
    assert b.total_ram_gb == 8
    assert b.cpu.perf_score < b.gpu.perf_score


def test_incompatible_is_read_completely():
    b = _load("incompatible")
    assert b.load_warnings == []
    assert b.cpu.socket != b.motherboard.socket            # AM5 против LGA1700
    assert b.ram[0].ram_type != b.motherboard.ram_type     # DDR5 против DDR4
    assert b.gpu.length_mm > b.case.max_gpu_length_mm      # 356 > 295
    assert b.cooler.height_mm > b.case.max_cooler_height_mm  # 165 > 150
    assert b.estimated_power_draw > b.psu.wattage          # 565 > 450