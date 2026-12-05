"""Контракты после изменений 05.12.2026 (A4-01)."""

from src.models import (
    CPU,
    GPU,
    PSU,
    RAM,
    AnalysisResult,
    Build,
    Motherboard,
    Storage,
)


def test_new_fields_have_safe_defaults():
    cpu = CPU(id="c")
    assert cpu.has_igpu is False and cpu.boost_ghz is None
    assert cpu.perf_single is None and cpu.perf_multi is None
    gpu = GPU(id="g")
    assert gpu.chipset == "" and gpu.vram_gb is None
    assert gpu.pcie_8pin == 0 and gpu.needs_12vhpwr is False
    mb = Motherboard(id="m")
    assert mb.chipset is None and mb.m2_slots is None
    assert RAM(id="r").cas_latency is None
    psu = PSU(id="p")
    assert psu.pcie_8pin == 0 and psu.has_12vhpwr is False
    st = Storage(id="s")
    assert st.form_factor is None and st.nvme is False


def test_cpu_perf_score_is_alias_of_perf_single():
    cpu = CPU(id="c", perf_single=80.0, perf_multi=120.0)
    assert cpu.perf_score == 80.0
    cpu.perf_score = 70.0
    assert cpu.perf_single == 70.0 and cpu.perf_multi == 120.0


def test_build_currency_defaults_to_rub():
    assert Build().currency == "RUB"


def test_total_price():
    b = Build(cpu=CPU(id="c", price=100.0), gpu=GPU(id="g", price=None))
    assert b.total_price is None and b.known_price == 100.0
    b.gpu.price = 50.0
    assert b.total_price == 150.0
    assert Build().total_price == 0


def test_analysis_result_scores_and_bottleneck():
    r = AnalysisResult(build=Build())
    assert r.scores == {} and r.bottleneck is None and not r.has_errors
    assert not hasattr(r, "score")
