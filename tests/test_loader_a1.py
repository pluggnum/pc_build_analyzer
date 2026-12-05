"""Загрузчик после A1-01: новые поля, индексы, цены, правки, каталог с кешем."""

import json
import time

import pytest

from src.loader import opendb
from src.loader.catalog import Catalog, is_working, load_catalog
from src.loader.errors import LoaderError
from src.loader.overrides import apply_override, load_overrides, load_prices, missing_warnings
from src.loader.perf import PerfIndex, cpu_key, gpu_keys, load_perf_index
from src.models import CPU, GPU, PSU, Cooler, Motherboard, Storage


def test_cpu_new_fields():
    data = {
        "socket": "AM5",
        "clocks": {"performance": {"boost": 5.1}},
        "specifications": {"integratedGraphics": {"model": "AMD Radeon Graphics"}},
    }
    c = opendb.parse_cpu(data, "x")
    assert c.has_igpu and c.boost_ghz == 5.1
    none = opendb.parse_cpu(
        {
            "specifications": {"integratedGraphics": {"model": "None"}},
            "clocks": {"performance": {"boost": 0}},
        },
        "y",
    )
    assert none.has_igpu is False and none.boost_ghz is None
    assert opendb.parse_cpu({}, "z").has_igpu is None  # нет ключа — нет данных


def test_gpu_connectors_and_memory():
    g = opendb.parse_gpu(
        {
            "chipset": "GeForce RTX 4060 Ti 8 GB",
            "memory": 8,
            "power_connectors": {
                "pcie_8_pin": 1,
                "pcie_6_pin": 1,
                "pcie_12VHPWR": 0,
                "pcie_12V_2x6": 1,
            },
        },
        "g",
    )
    assert g.chipset == "GeForce RTX 4060 Ti 8 GB" and g.vram_gb == 8
    assert g.pcie_8pin == 2 and g.needs_12vhpwr
    empty = opendb.parse_gpu({}, "e")
    assert empty.pcie_8pin is None and empty.needs_12vhpwr is None and empty.chipset is None


ZERO_PC = {"pcie_8_pin": 0, "pcie_6_pin": 0, "pcie_12VHPWR": 0, "pcie_12V_2x6": 0}


@pytest.mark.parametrize(
    "tdp,expected",
    [(75, (0, False)), (50, (0, False)), (115, (None, None)), (None, (None, None))],
)
def test_gpu_zero_connectors(tdp, expected):
    g = opendb.parse_gpu({"tdp": tdp, "power_connectors": ZERO_PC}, "g")
    assert (g.pcie_8pin, g.needs_12vhpwr) == expected


@pytest.mark.parametrize(
    "conn,watt,expected",
    [
        ({"eps_8_pin": 1, "pcie_6_plus_2_pin": 4, "pcie_12vhpwr": 1}, 850, (4, True)),
        ({"eps_8_pin": 1, "pcie_6_plus_2_pin": 2, "pcie_12vhpwr": 0}, 550, (2, False)),
        ({"eps_8_pin": 0, "pcie_6_plus_2_pin": 2, "pcie_12vhpwr": 0}, 550, (None, None)),
        ({"eps_8_pin": 1, "pcie_6_plus_2_pin": 0, "pcie_12vhpwr": 0}, 450, (None, None)),
        ({"eps_8_pin": 1, "pcie_6_plus_2_pin": 0, "pcie_12vhpwr": 1}, 1000, (None, True)),
        ({"eps_8_pin": 1, "pcie_6_plus_2_pin": 0, "pcie_12vhpwr": 0}, 300, (0, False)),
        ({"eps_8_pin": 1}, 500, (None, None)),
        (None, 500, (None, None)),
    ],
)
def test_psu_zero_connectors(conn, watt, expected):
    p = opendb.parse_psu({"wattage": watt, "connectors": conn}, "p")
    assert (p.pcie_8pin, p.has_12vhpwr) == expected


def test_board_ram_psu_storage_fields():
    m = opendb.parse_motherboard(
        {"chipset": "AMD B650", "m2_slots": [{"key": "M"}, {"key": "E"}]}, "m"
    )
    assert m.chipset == "AMD B650" and m.m2_slots == 1
    assert opendb.parse_motherboard({}, "m0").m2_slots is None
    assert opendb.parse_ram({"cas_latency": 30}, "r").cas_latency == 30
    p = opendb.parse_psu(
        {
            "form_factor": "Mini-ITX",
            "connectors": {"eps_8_pin": 1, "pcie_6_plus_2_pin": 4, "pcie_12vhpwr": 1},
        },
        "p",
    )
    assert p.form_factor == "FLEXATX" and p.pcie_8pin == 4 and p.has_12vhpwr
    s = opendb.parse_storage({"form_factor": "M.2-2280", "nvme": True}, "s")
    assert s.form_factor == "M.2" and s.nvme
    assert opendb.parse_storage({"form_factor": '2.5"'}, "s2").form_factor == "2.5"
    assert opendb.parse_storage({"form_factor": "mSATA"}, "s3").form_factor is None
    assert opendb.parse_storage({}, "s4").nvme is None


@pytest.mark.parametrize(
    "name,key",
    [
        ("Intel Core i3 12100F", "intel core i3 12100f"),
        ("Intel Core i9-14900K", "intel core i9 14900k"),
        ("AMD Ryzen 5 3600 OEM/Tray", "amd ryzen 5 3600"),
        ("AMD Ryzen 7 5800X3D 3.4 GHz 8-Core AM4", "amd ryzen 7 5800x3d"),
        ("AMD Ryzen™ 5 7500F", "amd ryzen 5 7500f"),
    ],
)
def test_cpu_key(name, key):
    assert cpu_key(name) == key


def test_gpu_keys():
    assert gpu_keys("GeForce RTX 4060 Ti", 16) == [
        "geforce rtx 4060 ti 16gb",
        "geforce rtx 4060 ti",
    ]
    assert gpu_keys("GeForce RTX 3080 10 GB", 10) == ["geforce rtx 3080 10gb", "geforce rtx 3080"]
    assert gpu_keys("GeForce RTX 3050 6 GB", 6) == ["geforce rtx 3050 6gb"]
    assert gpu_keys("Arc A770", 16)[0] == "intel arc a770 16gb"
    assert gpu_keys("GeForce RTX 3070 LHR", 8)[-1] == "geforce rtx 3070"


def _index(tmp_path):
    p = tmp_path / "perf.json"
    p.write_text(
        json.dumps(
            {
                "_meta": {},
                "cpu": {"AMD Ryzen 5 7600": {"perf_single": 100, "perf_multi": 100}},
                "gpu": {
                    "GeForce RTX 4060 Ti 16GB": {"perf_gaming": 130},
                    "GeForce RTX 4060 Ti 8GB": {"perf_gaming": 125},
                },
            }
        ),
        encoding="utf-8",
    )
    return load_perf_index(p)


def test_perf_apply(tmp_path):
    idx = _index(tmp_path)
    cpu = CPU(id="c", name="AMD Ryzen 5 7600")
    assert idx.apply(cpu) and cpu.perf_single == 100 and cpu.perf_multi == 100
    g16 = GPU(id="g", chipset="GeForce RTX 4060 Ti", vram_gb=16)
    g8 = GPU(id="h", chipset="GeForce RTX 4060 Ti 8 GB", vram_gb=8)
    assert idx.apply(g16) and g16.perf_score == 130
    assert idx.apply(g8) and g8.perf_score == 125
    assert not idx.apply(GPU(id="z", chipset="Titan V")) and not idx.apply(PSU(id="p"))
    assert load_perf_index(None).cpu == {} and load_perf_index(tmp_path / "nope.json").gpu == {}


def test_perf_index_bad_file(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{", encoding="utf-8")
    with pytest.raises(LoaderError):
        load_perf_index(p)
    p.write_text("[]", encoding="utf-8")
    with pytest.raises(LoaderError):
        load_perf_index(p)


def test_prices(tmp_path):
    p = tmp_path / "prices.json"
    p.write_text(
        json.dumps(
            {"items": {"a": {"price": 1000}, "b": {"price": 0}, "c": {"price": "x"}, "d": "bad"}}
        ),
        encoding="utf-8",
    )
    assert load_prices(p) == {"a": 1000.0}
    assert load_prices(None) == {} and load_prices(tmp_path / "none.json") == {}
    p.write_text(json.dumps({"items": []}), encoding="utf-8")
    with pytest.raises(LoaderError):
        load_prices(p)


def test_generic_override_fields():
    w = []
    cooler = Cooler(id="k")
    apply_override(
        cooler,
        {"tdp_rating": 220, "height_mm": "x", "bogus": 1, "name": "", "supported_sockets": ["AM5"]},
        w,
    )
    assert cooler.tdp_rating == 220.0 and cooler.supported_sockets == ["AM5"]
    assert cooler.height_mm is None
    assert {i.code for i in w} == {"OVERRIDE_INVALID", "OVERRIDE_UNKNOWN_FIELD"}
    mb = Motherboard(id="m")
    apply_override(mb, {"m2_slots": 2.5, "ram_slots": 4, "chipset": "B650"}, w)
    assert mb.m2_slots is None and mb.ram_slots == 4 and mb.chipset == "B650"
    s = Storage(id="s")
    apply_override(s, {"nvme": True, "capacity_gb": None}, w)
    assert s.nvme is True
    cpu = CPU(id="c")
    w.clear()
    apply_override(cpu, {"perf_score": 90, "perf_multi": 120}, w)  # синоним больше не принимается
    assert cpu.perf_single is None and cpu.perf_multi == 120
    assert [i.code for i in w] == ["OVERRIDE_UNKNOWN_FIELD"]


def test_overrides_currency_and_errors(tmp_path):
    p = tmp_path / "ov.json"
    p.write_text(
        json.dumps({"_meta": {"currency": "USD"}, "a": {"price": 10, "_source": "x"}, "b": 5}),
        encoding="utf-8",
    )
    ov, w = load_overrides(p)
    assert ov["a"] == {} and {i.code for i in w} == {"OVERRIDE_CURRENCY", "OVERRIDE_INVALID"}
    p.write_text("[1]", encoding="utf-8")
    with pytest.raises(LoaderError):
        load_overrides(p)
    p.write_text("{", encoding="utf-8")
    with pytest.raises(LoaderError):
        load_overrides(p)


def test_missing_warnings():
    w = []
    missing_warnings(CPU(id="c"), w)
    missing_warnings(PSU(id="p", price=1.0), w)
    assert [i.code for i in w] == ["PRICE_MISSING", "PERF_MISSING"]


def test_is_working():
    assert is_working("cpu", CPU(id="a", socket="AM5", perf_single=1))
    assert not is_working("cpu", CPU(id="b", socket="AM3", perf_single=1))
    assert not is_working("gpu", GPU(id="g"))
    assert is_working("motherboard", Motherboard(id="m", socket="LGA1700", ram_type="DDR4"))
    assert not is_working("motherboard", Motherboard(id="m", socket="LGA1700", ram_type="DDR3"))
    assert is_working("cooler", Cooler(id="k", supported_sockets=["LGA1851"]))
    assert is_working("psu", PSU(id="p"))


def _mini_db(tmp_path):
    root = tmp_path / "db"
    (root / "CPU").mkdir(parents=True)
    (root / "GPU").mkdir()
    (root / "CPU" / "c1.json").write_text(
        json.dumps({"socket": "AM5", "metadata": {"name": "AMD Ryzen 5 7600"}}), encoding="utf-8"
    )
    (root / "CPU" / "bad.json").write_text("{", encoding="utf-8")
    (root / "CPU" / "list.json").write_text("[]", encoding="utf-8")
    (root / "GPU" / "g1.json").write_text(
        json.dumps({"chipset": "GeForce RTX 4060 Ti", "memory": 16}), encoding="utf-8"
    )
    data = tmp_path / "data"
    data.mkdir()
    (data / "manual_overrides.json").write_text(
        json.dumps({"_meta": {"currency": "RUB"}, "g1": {"length_mm": 250}}), encoding="utf-8"
    )
    (data / "perf_index.json").write_text(
        json.dumps(
            {
                "cpu": {"AMD Ryzen 5 7600": {"perf_single": 100, "perf_multi": 100}},
                "gpu": {"GeForce RTX 4060 Ti 16GB": {"perf_gaming": 130}},
            }
        ),
        encoding="utf-8",
    )
    (data / "prices.json").write_text(
        json.dumps({"items": {"c1": {"price": 19000}}}), encoding="utf-8"
    )
    return root, data / "manual_overrides.json"


def test_load_catalog_and_cache(tmp_path):
    root, ov = _mini_db(tmp_path)
    cache = tmp_path / "cache"
    cat = load_catalog(root, ov, cache_dir=cache)
    assert isinstance(cat, Catalog)
    assert cat.cpu["c1"].perf_single == 100 and cat.cpu["c1"].price == 19000
    assert cat.gpu["g1"].perf_score == 130 and cat.gpu["g1"].length_mm == 250
    assert cat.counts() == {
        "cpu": (1, 1),
        "gpu": (1, 1),
        "motherboard": (0, 0),
        "ram": (0, 0),
        "psu": (0, 0),
        "storage": (0, 0),
        "case": (0, 0),
        "cooler": (0, 0),
    }
    assert [w.code for w in cat.warnings] == ["BAD_JSON"]
    assert cat.get("cpu", "nope") is None and cat.items("gpu", working=True)[0].id == "g1"
    with pytest.raises(AttributeError):
        cat.nothing  # noqa: B018
    assert len(list(cache.glob("catalog-*.pkl"))) == 1
    t = time.perf_counter()
    again = load_catalog(root, ov, cache_dir=cache)
    assert time.perf_counter() - t < 1.0 and again.cpu["c1"].price == 19000
    # изменение цен меняет ключ кеша, старый файл удаляется
    (ov.parent / "prices.json").write_text(
        json.dumps({"items": {"c1": {"price": 1}}}), encoding="utf-8"
    )
    assert load_catalog(root, ov, cache_dir=cache).cpu["c1"].price == 1
    assert len(list(cache.glob("catalog-*.pkl"))) == 1
    # битый кеш пересобирается
    for f in cache.glob("catalog-*.pkl"):
        f.write_bytes(b"junk")
    assert load_catalog(root, ov, cache_dir=cache).cpu["c1"].price == 1
    assert load_catalog(root, ov, cache_dir=None).cpu["c1"].price == 1


def test_load_catalog_missing_root(tmp_path):
    with pytest.raises(LoaderError):
        load_catalog(tmp_path / "none", tmp_path / "ov.json", cache_dir=None)


def test_perf_index_dataclass_defaults():
    assert PerfIndex().for_gpu(GPU(id="x")) is None
