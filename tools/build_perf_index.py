"""Сборка data/perf_index.json из data/perf_sources.json.

Запуск из корня репозитория:
    python -m tools.build_perf_index            # пишет data/perf_index.json
                                                # и reports/perf_index_check.md
    python -m tools.build_perf_index --check    # только сверка, файлы не пишет

Шкала: 100 = эталон (CPU — AMD Ryzen 5 7600, GPU — GeForce RTX 4060).
CPU: perf_single = PassMark Single Thread / ST(7600) * 100,
     perf_multi  = PassMark CPU Mark / Mark(7600) * 100.
GPU: by_resolution = значение карты / значение RTX 4060 в той же таблице * 100;
     perf_gaming = by_resolution["1440p"] (основная цифра для показа и ранжирования).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "data" / "perf_sources.json"
OUT_INDEX = ROOT / "data" / "perf_index.json"
OUT_REPORT = ROOT / "reports" / "perf_index_check.md"

CPU_BASELINE = "AMD Ryzen 5 7600"
GPU_BASELINE = "GeForce RTX 4060"
CHECK_ANCHOR_CPU = "AMD Ryzen 5 7600X"  # есть и в PassMark, и в Tom's Hardware
GAMING_ANCHOR_CPU = "AMD Ryzen 5 7600X"
RESOLUTIONS = ("1080p", "1440p", "4k")
DIVERGENCE_LIMIT = 0.15


def _r(x: float) -> float:
    return round(x, 1)


def build_cpu(src: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    flat: dict[str, tuple[str, int, int | None]] = {}
    for socket, models in src["cpu"].items():
        for name, (mark, single) in models.items():
            if name in flat:
                raise ValueError(f"CPU {name} дважды")
            flat[name] = (socket, mark, single)

    _, base_mark, base_single = flat[CPU_BASELINE]
    assert base_single is not None
    estimates = {k: v for k, v in src["cpu_estimates"].items() if not k.startswith("_")}
    url_multi = src["sources"]["passmark_multi"]["urls"]
    url_single = src["sources"]["passmark_single"]["urls"][0]

    out: dict[str, Any] = {}
    estimated_names: list[str] = []
    for name, (socket, mark, single) in sorted(flat.items()):
        entry: dict[str, Any] = {
            "socket": socket,
            "perf_single": None,
            "perf_multi": _r(mark / base_mark * 100),
            "raw": {"passmark_cpu_mark": mark, "passmark_single_thread": single},
            "source": "passmark",
            "urls": [*url_multi, url_single],
            "estimated": False,
        }
        if single is None:
            est = estimates.get(name)
            if est is None:
                raise ValueError(f"{name}: нет single thread и нет оценки")
            single = est["single"]
            entry["estimated"] = True
            entry["estimated_fields"] = ["perf_single"]
            entry["estimate_method"] = est["method"]
            estimated_names.append(name)
        entry["perf_single"] = _r(single / base_single * 100)
        entry["perf_gaming"] = None
        out[name] = entry

    # Игровой индекс по Tom's Hardware. 7600 в таблице TH нет: якорь — 7600X,
    # его положение относительно 7600 оценено по PassMark Single Thread.
    gaming = {k: v for k, v in src.get("th_cpu_gaming", {}).items() if not k.startswith("_")}
    if gaming:
        anchor = gaming[GAMING_ANCHOR_CPU]
        anchor_vs_base = out[GAMING_ANCHOR_CPU]["perf_single"] / 100
        url_g = src["sources"]["th_cpu_gaming"]["urls"][0]
        for name, pct in gaming.items():
            if name not in out:
                raise ValueError(f"{name}: есть в игровом рейтинге TH, нет в PassMark")
            e = out[name]
            e["perf_gaming"] = _r(pct / anchor * anchor_vs_base * 100)
            e["raw"]["th_gaming_1080p_pct"] = pct
            e["perf_gaming_source"] = "tomshardware-2026"
            e["urls"] = [*e["urls"], url_g]
        base = out[CPU_BASELINE]
        base["perf_gaming"] = 100.0
        base["estimated"] = True
        base["estimated_fields"] = [*base.get("estimated_fields", []), "perf_gaming"]
        base["estimate_method"] = (
            "эталон шкалы; в игровом рейтинге TH модели нет, положение 7600X "
            f"относительно 7600 взято по PassMark Single Thread (×{anchor_vs_base:.3f})"
        )
        estimated_names.append(CPU_BASELINE + " (perf_gaming)")
    return out, estimated_names


def _normalize(
    rows: dict[str, list[float | None]], base: str
) -> dict[str, dict[str, float | None]]:
    b = rows[base]
    res: dict[str, dict[str, float | None]] = {}
    for name, vals in rows.items():
        if name.startswith("_"):
            continue
        res[name] = {
            r: (None if v is None or bv is None else _r(v / bv * 100))
            for r, v, bv in zip(RESOLUTIONS, vals, b, strict=True)
        }
    return res


BRIDGE_MAX = 200.0  # мост считаем по картам до 2× RTX 4060: legacy-only карты все в этом диапазоне


def bridge_factors(
    cur: dict[str, dict[str, float | None]],
    leg: dict[str, dict[str, float | None]],
    suspect: dict[str, list[str]],
) -> dict[str, float]:
    """Медиана отношения TH 2026 / TH legacy по общим картам — для каждого разрешения."""
    factors: dict[str, float] = {}
    for r in RESOLUTIONS:
        ratios = sorted(
            c / lv
            for name in set(cur) & set(leg)
            if r not in suspect.get(name, [])
            and (c := cur[name][r]) is not None
            and (lv := leg[name][r]) is not None
            and lv <= BRIDGE_MAX
            and name != GPU_BASELINE
        )
        n = len(ratios)
        factors[r] = ratios[n // 2] if n % 2 else (ratios[n // 2 - 1] + ratios[n // 2]) / 2
    return factors


def _gpu_entry(res: dict[str, float | None], extra: dict[str, Any]) -> dict[str, Any]:
    """perf_1080p / perf_1440p / perf_4k + perf_gaming (= 1440p, для совместимости)."""
    return {
        "perf_1080p": res["1080p"],
        "perf_1440p": res["1440p"],
        "perf_4k": res["4k"],
        "perf_gaming": res["1440p"],
        **extra,
    }


def build_gpu(src: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    cur = _normalize(src["gpu_2026"], GPU_BASELINE)
    leg = _normalize(src["gpu_legacy"], GPU_BASELINE)
    suspect_src = {
        k: v for k, v in src.get("gpu_2026_suspect", {}).items() if not k.startswith("_")
    }
    suspect = {k: v["fields"] for k, v in suspect_src.items()}
    bf = bridge_factors(cur, leg, suspect)
    url_cur = src["sources"]["th_gpu_2026"]["urls"][0]
    url_leg = src["sources"]["th_gpu_legacy"]["urls"][0]

    out: dict[str, Any] = {}
    estimated_names: list[str] = []
    for name, by_res in cur.items():
        res = dict(by_res)
        entry: dict[str, Any] = {"source": "tomshardware-2026", "url": url_cur, "estimated": False}
        if name in suspect:
            fields = suspect[name]
            rejected = {}
            for r in fields:
                lv = leg.get(name, {}).get(r)
                if lv is None:
                    raise ValueError(f"{name} {r}: нет legacy-значения для замены")
                rejected[f"perf_{r}"] = res[r]
                res[r] = _r(lv * bf[r])
            entry["estimated"] = True
            entry["estimated_fields"] = [f"perf_{r}" for r in fields]
            entry["rejected_source_values"] = rejected
            entry["estimate_method"] = (
                f"значение TH 2026 отброшено ({suspect_src[name]['reason']}); "
                f"взято legacy × коэффициент моста"
            )
            estimated_names.append(name)
        out[name] = _gpu_entry(res, entry)
    for name, by_res in leg.items():
        if name in out:
            continue
        filled = {r: (None if v is None else _r(v * bf[r])) for r, v in by_res.items()}
        missing = [r for r in RESOLUTIONS if filled[r] is None]
        # Пропуск: относительная позиция как на соседнем разрешении, с поправкой на мост.
        for r in missing:
            for nb in ("1440p", "1080p", "4k"):
                if by_res[nb] is not None:
                    filled[r] = _r(by_res[nb] * bf[r])
                    break
        method = (
            "таблица legacy 2022–2024 (другой стенд и игры), "
            "нормирована на RTX 4060 той же таблицы "
            "и приведена к шкале 2026 медианным коэффициентом по общим картам: "
            + ", ".join(f"{r} ×{bf[r]:.2f}" for r in RESOLUTIONS)
        )
        if missing:
            method += (
                f"; {', '.join(missing)} — нет в таблице, взята позиция с соседнего разрешения"
            )
        out[name] = _gpu_entry(
            filled,
            {
                "source": "tomshardware-legacy",
                "url": url_leg,
                "estimated": True,
                "estimate_method": method,
            },
        )
        estimated_names.append(name)
    return dict(sorted(out.items())), estimated_names


def check_cpu(src: dict[str, Any], cpu: dict[str, Any]) -> list[str]:
    th = {k: v for k, v in src["th_cpu_check"].items() if not k.startswith("_")}
    a_multi, a_single = th[CHECK_ANCHOR_CPU]
    pm_a = cpu[CHECK_ANCHOR_CPU]["raw"]
    lines = []
    for name, (t_multi, t_single) in th.items():
        if name not in cpu:
            lines.append(f"| {name} | — | — | нет в индексе |")
            continue
        raw = cpu[name]["raw"]
        for kind, t, ta, p, pa in (
            ("multi", t_multi, a_multi, raw["passmark_cpu_mark"], pm_a["passmark_cpu_mark"]),
            (
                "single",
                t_single,
                a_single,
                raw["passmark_single_thread"],
                pm_a["passmark_single_thread"],
            ),
        ):
            if t is None or p is None:
                continue
            th_rel, pm_rel = t / ta, p / pa
            diff = pm_rel / th_rel - 1
            if abs(diff) > DIVERGENCE_LIMIT:
                lines.append(
                    f"| {name} | {kind} | PassMark {pm_rel * 100:.0f} "
                    f"vs TH {th_rel * 100:.0f} | {diff:+.0%} |"
                )
    return lines


def check_gpu(src: dict[str, Any]) -> list[str]:
    cur = _normalize(src["gpu_2026"], GPU_BASELINE)
    leg = _normalize(src["gpu_legacy"], GPU_BASELINE)
    suspect = {
        k: v["fields"] for k, v in src.get("gpu_2026_suspect", {}).items() if not k.startswith("_")
    }
    bf = bridge_factors(cur, leg, suspect)
    lines = [
        f"| коэффициенты моста | {', '.join(f'{r} ×{bf[r]:.2f}' for r in RESOLUTIONS)} | — | — |"
    ]
    for name in sorted(set(cur) & set(leg)):
        for r in RESOLUTIONS:
            c, lv = cur[name][r], leg[name][r]
            if c is None or lv is None:
                continue
            diff = c / (lv * bf[r]) - 1
            if abs(diff) > DIVERGENCE_LIMIT:
                mark = " (заменено)" if r in suspect.get(name, []) else ""
                lines.append(
                    f"| {name} | {r}{mark} | 2026: {c:.0f} "
                    f"vs legacy×мост: {lv * bf[r]:.0f} | {diff:+.0%} |"
                )
    return lines


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    src = json.loads(SOURCES.read_text(encoding="utf-8"))
    cpu, cpu_est = build_cpu(src)
    gpu, gpu_est = build_gpu(src)
    cpu_div = check_cpu(src, cpu)
    gpu_div = check_gpu(src)

    index = {
        "_meta": {
            "version": 2,
            "retrieved": src["retrieved"],
            "baseline": {"cpu": CPU_BASELINE, "gpu": GPU_BASELINE},
            "scale": "100 = эталон; больше — быстрее",
            "cpu_source": "PassMark (CPU Mark → perf_multi, Single Thread → perf_single)",
            "gpu_source": (
                "Tom's Hardware GPU Hierarchy 2026 (растеризация); TechPowerUp недоступен"
            ),
            "gpu_fields": (
                "perf_1080p, perf_1440p, perf_4k; perf_gaming = perf_1440p (временно, до A4-03)"
            ),
            "cpu_perf_gaming": (
                "игровой индекс TH 1080p, есть у ~30 моделей; якорь 7600X → 7600 по PassMark ST"
            ),
            "built_by": "tools/build_perf_index.py из data/perf_sources.json",
        },
        "cpu": cpu,
        "gpu": gpu,
    }

    report = [
        "# Проверка perf_index.json",
        "",
        f"Дата снимка источников: {src['retrieved']}. "
        f"CPU: {len(cpu)} моделей, GPU: {len(gpu)} чипов.",
        "",
        f"## CPU: PassMark против Tom's Hardware "
        f"(якорь {CHECK_ANCHOR_CPU}, порог {DIVERGENCE_LIMIT:.0%})",
        "",
        "| CPU | метрика | значения | расхождение |",
        "|---|---|---|---|",
        *(cpu_div or ["| — | — | расхождений нет | — |"]),
        "",
        "## GPU: TH 2026 против TH legacy, приведённой мостом (одни и те же карты, разные стенды)",
        "",
        "| GPU | разрешение | значения | расхождение |",
        "|---|---|---|---|",
        *(gpu_div or ["| — | — | расхождений нет | — |"]),
        "",
        "## estimated: true",
        "",
        "CPU: " + (", ".join(cpu_est) or "нет"),
        "",
        "GPU: " + (", ".join(gpu_est) or "нет"),
        "",
    ]

    print("\n".join(report))
    if not args.check:
        OUT_INDEX.write_text(
            json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        OUT_REPORT.parent.mkdir(exist_ok=True)
        OUT_REPORT.write_text("\n".join(report), encoding="utf-8")


if __name__ == "__main__":
    main()
