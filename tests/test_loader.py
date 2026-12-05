import json
from pathlib import Path
import pytest
from src.loader import opendb
from src.loader.base import load_build
from src.loader.errors import LoaderError
from src.models import Severity

FX = Path(__file__).parent / "fixtures"
CAT = FX / "catalog"


def _load(name):
    return json.loads((CAT / name).read_text(encoding="utf-8"))


def test_numeric_helpers():
    assert opendb._num("65") == 65.0 and opendb._num("6,5") == 6.5
    assert opendb._num(None) is None and opendb._num("abc") is None
    assert opendb._num(True) is None
    assert opendb._int("6") == 6 and opendb._int(6.5) is None


def test_normalize_socket():
    assert opendb.normalize_socket("LGA 1700") == "LGA1700"
    assert opendb.normalize_socket("Socket AM5") == "AM5"
    assert opendb.normalize_socket(None) is None


def test_form_factor_and_socket_aliases():
    assert opendb.normalize_form_factor("Mini-ITX") == opendb.normalize_form_factor("Mini ITX") == "MINIITX"
    assert opendb.normalize_form_factor("Micro ATX") == "MICROATX"
    assert opendb.normalize_socket("sTR4") == "TR4"


def test_parse_each_category():
    assert opendb.parse_cpu(_load("cpu/cpu-ok.json"), "cpu-ok").socket == "LGA1700"
    assert opendb.parse_gpu(_load("gpu/gpu-ok.json"), "gpu-ok").length_mm == 300
    assert opendb.parse_motherboard(_load("motherboard/mb-ok.json"), "mb-ok").ram_slots == 4
    ram = opendb.parse_ram(_load("ram/ram-ok.json"), "ram-ok")
    assert ram.capacity_gb == 32 and ram.modules == 2
    assert opendb.parse_psu(_load("psu/psu-ok.json"), "psu-ok").wattage == 650
    assert opendb.parse_storage(_load("storage/ssd-ok.json"), "ssd-ok").capacity_gb == 1000
    case = opendb.parse_case(_load("pccase/case-ok.json"), "case-ok")
    assert case.form_factor == ["ATX", "MICROATX", "MINIITX"]
    assert case.case_type == "ATX Mid Tower"
    cooler = opendb.parse_cooler(_load("cpucooler/cooler-ok.json"), "cooler-ok")
    assert cooler.height_mm == 155 and cooler.water_cooled is False


def test_broken_cpu_gives_warnings_not_crash():
    w = []
    cpu = opendb.parse_cpu(_load("cpu/cpu-broken.json"), "cpu-broken", w)
    assert cpu.socket is None and cpu.tdp is None
    assert cpu.cores == 6                 # строка "6" приводится к числу
    assert cpu.name == "cpu-broken"       # null name -> id
    assert {i.code for i in w} == {opendb.FIELD_MISSING}
    assert len(w) == 2                    # socket, tdp


def test_load_build_ok_with_overrides():
    b = load_build(CAT, FX / "overrides.json", FX / "build_ok.json")
    codes = {w.code for w in b.load_warnings}
    assert "UNKNOWN_BUILD_KEY" in codes          # 'bogus'; '_names' игнорируется
    assert "OVERRIDE_INVALID" in codes           # price=-5, perf=150
    assert "PRICE_MISSING" in codes
    assert b.currency == "USD"
    assert b.cpu.price == 200 and b.cpu.perf_score == 60
    assert b.gpu.perf_score is None              # невалидное отброшено
    assert b.total_price is None                 # цена есть не у всех
    assert b.known_price == 200
    assert b.total_ram_gb == 32 and b.ram_modules_count == 2
    assert b.total_storage_gb == 1000


def test_missing_overrides_file_is_warning():
    b = load_build(CAT, FX / "nope.json", FX / "build_ok.json")
    assert any(w.code == "OVERRIDES_FILE_MISSING" and w.severity == Severity.WARNING
               for w in b.load_warnings)


def test_unknown_id_raises():
    with pytest.raises(LoaderError):
        load_build(CAT, FX / "overrides.json", FX / "build_unknown_id.json")


def test_path_traversal_id_rejected(tmp_path):
    spec = tmp_path / "b.json"
    spec.write_text('{"cpu": "../gpu/gpu-ok"}', encoding="utf-8")
    with pytest.raises(LoaderError):
        load_build(CAT, FX / "overrides.json", spec)
        
def test_socket_aliases_from_real_data():
    assert opendb.normalize_socket("LGA1151V2") == "LGA1151"
    assert opendb.normalize_socket("2x LGA2011") == "LGA2011"
    assert opendb.normalize_socket("LGA20113 Narrow") == "LGA20113"