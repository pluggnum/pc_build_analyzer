"""Общий контракт проекта pc-build-analyzer."""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass
class CPU:
    id: str
    name: str = ""
    socket: Optional[str] = None
    tdp: Optional[float] = None
    cores: Optional[int] = None
    threads: Optional[int] = None
    memory_types: list[str] = field(default_factory=list)   # ["DDR4", "DDR5"]
    perf_score: Optional[float] = None
    price: Optional[float] = None


@dataclass
class GPU:
    id: str
    name: str = ""
    length_mm: Optional[float] = None
    tdp: Optional[float] = None
    perf_score: Optional[float] = None
    price: Optional[float] = None


@dataclass
class Motherboard:
    id: str
    name: str = ""
    socket: Optional[str] = None
    form_factor: Optional[str] = None      # нормализованный: MICROATX, MINIITX, ATX
    ram_type: Optional[str] = None
    ram_slots: Optional[int] = None
    max_ram_gb: Optional[int] = None
    price: Optional[float] = None


@dataclass
class RAM:
    id: str
    name: str = ""
    ram_type: Optional[str] = None
    capacity_gb: Optional[int] = None      # весь комплект
    modules: Optional[int] = None          # число планок в комплекте
    speed_mhz: Optional[int] = None
    price: Optional[float] = None


@dataclass
class PSU:
    id: str
    name: str = ""
    wattage: Optional[float] = None
    efficiency: Optional[str] = None
    form_factor: Optional[str] = None
    price: Optional[float] = None


@dataclass
class Storage:
    id: str
    name: str = ""
    type: Optional[str] = None
    capacity_gb: Optional[int] = None
    price: Optional[float] = None


@dataclass
class Case:
    id: str
    name: str = ""
    case_type: Optional[str] = None                         # "ATX Mid Tower", только для показа
    form_factor: list[str] = field(default_factory=list)    # поддерживаемые платы, нормализованные
    psu_form_factors: list[str] = field(default_factory=list)
    max_gpu_length_mm: Optional[float] = None
    max_cooler_height_mm: Optional[float] = None
    price: Optional[float] = None


@dataclass
class Cooler:
    id: str
    name: str = ""
    supported_sockets: list[str] = field(default_factory=list)
    height_mm: Optional[float] = None
    water_cooled: Optional[bool] = None
    radiator_mm: Optional[int] = None
    tdp_rating: Optional[float] = None
    price: Optional[float] = None


@dataclass
class Issue:
    severity: Severity
    code: str
    message: str
    component_ids: list[str] = field(default_factory=list)


@dataclass
class BalanceNote:
    category: str
    message: str
    impact: float = 0.0


@dataclass
class Build:
    cpu: Optional[CPU] = None
    gpu: Optional[GPU] = None
    motherboard: Optional[Motherboard] = None
    ram: list[RAM] = field(default_factory=list)
    psu: Optional[PSU] = None
    storage: list[Storage] = field(default_factory=list)
    case: Optional[Case] = None
    cooler: Optional[Cooler] = None
    currency: str = ""
    load_warnings: list[Issue] = field(default_factory=list)

    def _all(self) -> list:
        singles = [self.cpu, self.gpu, self.motherboard, self.psu, self.case, self.cooler]
        return [c for c in singles if c is not None] + list(self.ram) + list(self.storage)

    @property
    def missing_prices(self) -> list[str]:
        return [c.id for c in self._all() if c.price is None]

    @property
    def total_price(self) -> Optional[float]:
        """Сумма цен; None, если цена неизвестна хотя бы у одного компонента."""
        if self.missing_prices:
            return None
        return sum(c.price for c in self._all())

    @property
    def known_price(self) -> float:
        return sum(c.price for c in self._all() if c.price is not None)

    @property
    def total_ram_gb(self) -> int:
        return sum(r.capacity_gb or 0 for r in self.ram)

    @property
    def ram_modules_count(self) -> int:
        # если modules неизвестно, считаем комплект за 1 планку
        return sum((r.modules or 1) for r in self.ram)

    @property
    def total_storage_gb(self) -> int:
        return sum(s.capacity_gb or 0 for s in self.storage)

    @property
    def estimated_power_draw(self) -> float:
        cpu_tdp = self.cpu.tdp if self.cpu and self.cpu.tdp else 0.0
        gpu_tdp = self.gpu.tdp if self.gpu and self.gpu.tdp else 0.0
        return cpu_tdp + gpu_tdp + 50


@dataclass
class AnalysisResult:
    build: Build
    issues: list[Issue] = field(default_factory=list)
    balance_notes: list[BalanceNote] = field(default_factory=list)
    score: Optional[float] = None
    total_price: Optional[float] = None
    power_draw: float = 0.0

    @property
    def has_errors(self) -> bool:
        return any(i.severity == Severity.ERROR for i in self.issues)