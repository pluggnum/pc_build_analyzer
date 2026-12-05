import json
from pathlib import Path

import pytest

INDEX = json.loads(
    (Path(__file__).resolve().parents[1] / "data" / "perf_index.json").read_text(encoding="utf-8")
)


def test_baselines_are_100():
    cpu = INDEX["cpu"][INDEX["_meta"]["baseline"]["cpu"]]
    gpu = INDEX["gpu"][INDEX["_meta"]["baseline"]["gpu"]]
    assert cpu["perf_single"] == cpu["perf_multi"] == 100.0
    assert gpu["perf_gaming"] == 100.0
    assert set(gpu["by_resolution"].values()) == {100.0}


@pytest.mark.parametrize("kind", ["cpu", "gpu"])
def test_every_entry_has_source_or_estimate(kind):
    for name, e in INDEX[kind].items():
        assert e["source"], name
        assert e.get("url") or e.get("urls"), name
        if e["estimated"]:
            assert e.get("estimate_method"), name


def test_cpu_values_complete_and_positive():
    for name, e in INDEX["cpu"].items():
        assert e["socket"] in {"AM4", "AM5", "LGA1700", "LGA1851"}, name
        assert e["perf_single"] > 0 and e["perf_multi"] > 0, name


def test_gpu_values_complete_and_positive():
    for name, e in INDEX["gpu"].items():
        assert set(e["by_resolution"]) == {"1080p", "1440p", "4k"}, name
        assert all(v and v > 0 for v in e["by_resolution"].values()), name
        assert e["perf_gaming"] == e["by_resolution"]["1440p"], name


@pytest.mark.parametrize(
    "slower,faster",
    [
        ("AMD Ryzen 5 7600", "AMD Ryzen 5 7600X"),
        ("AMD Ryzen 5 5600", "AMD Ryzen 5 5600X"),
        ("Intel Core i5-12400F", "Intel Core i5-13400F"),
        ("Intel Core i5-13600K", "Intel Core i5-14600K"),
    ],
)
def test_cpu_known_order(slower, faster):
    c = INDEX["cpu"]
    assert c[faster]["perf_multi"] > c[slower]["perf_multi"]


@pytest.mark.parametrize(
    "slower,faster",
    [
        ("GeForce RTX 4060", "GeForce RTX 4060 Ti 8GB"),
        ("GeForce RTX 4060 Ti 8GB", "GeForce RTX 4070"),
        ("GeForce RTX 4070", "GeForce RTX 4070 Super"),
        ("Radeon RX 7600", "Radeon RX 7700 XT"),
        ("GeForce RTX 2060", "GeForce RTX 3060 12GB"),
        ("GeForce GTX 1650", "GeForce GTX 1660"),
    ],
)
def test_gpu_known_order(slower, faster):
    g = INDEX["gpu"]
    assert g[faster]["perf_gaming"] > g[slower]["perf_gaming"]
