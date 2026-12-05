"""Каркас API (A4-01): health, заглушки 501, валидация входа, конвертация dataclass → схема."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.app import app
from src.api.schemas import (
    AnalysisResultOut,
    BuildOut,
    CompatReportOut,
    OptimizeRequest,
)
from src.loader.base import load_build
from src.models import (
    CPU,
    GPU,
    RAM,
    AnalysisResult,
    Build,
    CompatReport,
    Issue,
    Severity,
    Storage,
)

FX = Path(__file__).parent / "fixtures"
client = TestClient(app)

BUILD = {"cpu": "cpu-ok", "gpu": "gpu-ok", "ram": ["ram-ok"]}
STUBS = [
    ("/api/v1/compat/check", {"build": BUILD}),
    ("/api/v1/analyze", {"build": BUILD}),
    ("/api/v1/upgrade", {"build": BUILD, "budget_rub": 20000, "scenario": "gaming_1440p"}),
    ("/api/v1/optimize", {"budget_rub": 100000, "scenario": "gaming_1080p"}),
]


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


@pytest.mark.parametrize(("path", "body"), STUBS)
def test_stubs_return_501(path, body):
    r = client.post(path, json=body)
    assert r.status_code == 501
    assert "Не реализовано" in r.json()["detail"]


def test_openapi_lists_four_core_endpoints():
    paths = client.get("/openapi.json").json()["paths"]
    assert {p for p in paths if p.startswith("/api/v1/")} == {p for p, _ in STUBS}


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/compat/check", {"build": {"cpu": "x", "bogus": "y"}}),  # лишний ключ
        ("/api/v1/upgrade", {"build": BUILD, "budget_rub": -1, "scenario": "office"}),
        ("/api/v1/analyze", {"build": BUILD, "scenarios": ["gaming_8k"]}),
        ("/api/v1/optimize", {"scenario": "office"}),  # нет ни бюджета, ни уровня
    ],
)
def test_invalid_input_is_422(path, body):
    assert client.post(path, json=body).status_code == 422


def test_optimize_needs_exactly_one_mode():
    OptimizeRequest(scenario="office", min_score=120)
    with pytest.raises(ValueError):
        OptimizeRequest(scenario="office", budget_rub=1, min_score=1)


def test_build_out_from_loaded_build():
    build = load_build(FX / "catalog", FX / "overrides.json", FX / "build_ok.json")
    out = BuildOut.from_build(build)
    assert out.cpu is not None and out.cpu.id == build.cpu.id
    assert out.cpu.perf_single == 60
    assert out.known_price == build.known_price
    assert out.total_price is None and out.missing_prices == build.missing_prices
    assert [w.code for w in out.load_warnings] == [w.code for w in build.load_warnings]
    assert "perf_score" not in out.cpu.model_dump()  # устаревший синоним не уходит в API


def test_analysis_result_out_roundtrip():
    build = Build(cpu=CPU(id="c", price=10.0), gpu=GPU(id="g", price=20.0))
    res = AnalysisResult(
        build=build,
        issues=[Issue(Severity.ERROR, "SOCKET_MISMATCH", "сокет", ["c"])],
        scores={"gaming_1080p": 95.0},
        bottleneck="cpu",
        total_price=30.0,
    )
    out = AnalysisResultOut.from_result(res)
    assert out.has_errors and out.bottleneck == "cpu"
    assert out.scores == {"gaming_1080p": 95.0}
    assert out.build.total_price == 30.0 and out.build.currency == "RUB"


def test_compat_report_out_from_report():
    warn = Issue(Severity.WARNING, "PSU_WATTAGE", "запас < 20%")
    err = Issue(Severity.ERROR, "GPU_LENGTH", "не влезет", ["g"])
    out = CompatReportOut.from_report(CompatReport(issues=[warn]))
    assert out.status == "warning" and out.ok
    out = CompatReportOut.from_report(CompatReport(issues=[warn, err], power_draw_w=500))
    assert out.status == "error" and not out.ok and out.power_draw_w == 500
    assert [i.code for i in out.issues] == ["PSU_WATTAGE", "GPU_LENGTH"]
    assert out.model_dump()["issues"][1]["component_ids"] == ["g"]
    assert CompatReportOut.from_report(CompatReport()).status == "ok"


def test_compat_report_out_in_openapi():
    schema = client.get("/openapi.json").json()["components"]["schemas"]["CompatReportOut"]
    assert {"status", "ok", "issues", "power_draw_w"} <= set(schema["properties"])
    assert schema["properties"]["status"]["enum"] == ["error", "warning", "ok"]


def test_build_out_lists():
    b = Build(ram=[RAM(id="r1", modules=2)], storage=[Storage(id="s1", nvme=True)])
    out = BuildOut.from_build(b)
    assert out.ram[0].modules == 2 and out.storage[0].nvme
    assert BuildOut.from_build(Build(storage=[Storage(id="s2")])).storage[0].nvme is None
