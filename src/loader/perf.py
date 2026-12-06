"""Индексы производительности из data/perf_index.json (A1-01, п. 6).

CPU ищется по названию модели, GPU — по чипу (`GPU.chipset`) с учётом объёма памяти.
Шкала: 100 = эталон (CPU — Ryzen 5 7600, GPU — RTX 4060), см. `_meta` в файле.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from src.loader.errors import LoaderError
from src.models import CPU, GPU

# Чипы с размером памяти в названии, которые нельзя приравнивать к базовой версии:
# RTX 3050 6 GB заметно слабее 8-гигабайтной (меньше ядер и шина 96 бит).
_NO_STRIP = {"geforce rtx 3050 6gb", "geforce rtx 3060 8gb"}
_GHZ_TAIL = re.compile(r"\s\d+(\.\d+)?\s*ghz.*$")
_SIZE_TAIL = re.compile(r"^(.*) (\d+)gb$")


def _canon(s: str) -> str:
    s = s.lower().replace("™", "").replace("®", "")
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"(\d) gb\b", r"\1gb", s)  # "8 GB" -> "8gb"
    return s


def cpu_key(name: str) -> str:
    """'Intel Core i3 12100F' / 'Intel Core i3-12100F' -> 'intel core i3 12100f';
    'AMD Ryzen 5 3600 OEM/Tray' -> 'amd ryzen 5 3600';
    'AMD Ryzen 7 5800X3D 3.4 GHz 8-Core AM4' -> 'amd ryzen 7 5800x3d'."""
    s = _canon(name).replace("oem/tray", "")
    s = _GHZ_TAIL.sub("", s)
    s = s.replace("-", " ")
    return re.sub(r"\s+", " ", s).strip()


def gpu_keys(chipset: str, vram_gb: Optional[float]) -> list[str]:
    """Кандидаты ключа индекса по порядку приоритета."""
    base = _canon(chipset)
    for junk in (" lhr", " gddr6x"):
        base = base.replace(junk, "")
    if base.startswith("arc "):
        base = "intel " + base
    m = _SIZE_TAIL.match(base)
    if m:
        return [base] if base in _NO_STRIP else [base, m.group(1)]
    if vram_gb:
        return [f"{base} {int(vram_gb)}gb", base]
    return [base]


@dataclass
class PerfIndex:
    cpu: dict[str, dict[str, Any]] = field(default_factory=dict)  # cpu_key -> запись
    gpu: dict[str, dict[str, Any]] = field(default_factory=dict)  # canon(chipset) -> запись
    meta: dict[str, Any] = field(default_factory=dict)

    def for_cpu(self, cpu: CPU) -> Optional[dict[str, Any]]:
        return self.cpu.get(cpu_key(cpu.name))

    def for_gpu(self, gpu: GPU) -> Optional[dict[str, Any]]:
        if not gpu.chipset:
            return None
        for key in gpu_keys(gpu.chipset, gpu.vram_gb):
            if key in self.gpu:
                return self.gpu[key]
        return None

    def apply(self, comp: object) -> bool:
        """Проставляет индекс компоненту. True, если индекс найден."""
        if isinstance(comp, CPU):
            ce = self.for_cpu(comp)
            if ce is None:
                return False
            comp.perf_single, comp.perf_multi = ce["perf_single"], ce["perf_multi"]
            return True
        if isinstance(comp, GPU):
            ge = self.for_gpu(comp)
            if ge is None:
                return False
            comp.perf_score = ge["perf_gaming"]
            return True
        return False


def load_perf_index(path: str | Path | None) -> PerfIndex:
    """Пустой индекс, если path=None или файла нет."""
    if path is None or not Path(path).exists():
        return PerfIndex()
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise LoaderError(f"Битый JSON в {path}: {e}") from e
    if not isinstance(raw, dict) or not isinstance(raw.get("cpu"), dict):
        raise LoaderError(f"{path}: ожидается объект с ключами cpu и gpu")
    idx = PerfIndex(meta=raw.get("_meta", {}))
    for name, entry in raw["cpu"].items():
        idx.cpu[cpu_key(name)] = {"name": name, **entry}
    for name, entry in raw.get("gpu", {}).items():
        idx.gpu[_canon(name)] = {"name": name, **entry}
    return idx
