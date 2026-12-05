"""Pydantic-схемы на границе API.

Источник правды — dataclass-модели в ``src/models.py``. Схемы ответа повторяют их поля
и строятся из dataclass через ``from_model`` (``from_attributes``), поэтому ядро
ничего не знает о Pydantic. Схемы запросов принадлежат API и описывают вход.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.models import AnalysisResult, Build, Issue, Severity

# ---------------------------------------------------------------- общие типы


class Scenario(str, Enum):
    GAMING_1080P = "gaming_1080p"
    GAMING_1440P = "gaming_1440p"
    GAMING_4K = "gaming_4k"
    WORKSTATION = "workstation"
    OFFICE = "office"


class _FromModel(BaseModel):
    """База для схем, которые строятся из dataclass-моделей."""

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def from_model(cls, obj: Any) -> Self:
        return cls.model_validate(obj, from_attributes=True)


# ---------------------------------------------------------------- запросы


class BuildIn(BaseModel):
    """Сборка в формате ``data/builds/*.json``: категория → opendb_id."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "cpu": "6b03b443-7b22-491c-b301-7e2a285359df",
                "motherboard": "011e1664-de3e-4923-9e24-1ba2dbb138e6",
                "ram": ["2ef15a8f-7756-4e97-acb8-cfa88646ef4b"],
                "gpu": "744e2224-973f-448c-a8e6-c550c53e98a9",
                "psu": "14d2c507-c0de-4cad-83f8-f114a7dddf68",
                "storage": ["8b0eaa63-006e-4c5c-b9aa-d4b0b29ebea1"],
                "case": "86816bd7-32e5-4493-a219-c70e72d4dec6",
                "cooler": "4711e542-d394-4e7c-9043-2fbe45afc6cc",
            }
        },
    )

    cpu: Optional[str] = None
    gpu: Optional[str] = None
    motherboard: Optional[str] = None
    ram: list[str] = Field(default_factory=list)
    psu: Optional[str] = None
    storage: list[str] = Field(default_factory=list)
    case: Optional[str] = None
    cooler: Optional[str] = None


class CompatCheckRequest(BaseModel):
    build: BuildIn


class AnalyzeRequest(BaseModel):
    build: BuildIn
    scenarios: list[Scenario] = Field(default_factory=lambda: list(Scenario))


class UpgradeRequest(BaseModel):
    build: BuildIn
    budget_rub: float = Field(gt=0)
    scenario: Scenario
    max_suggestions: int = Field(default=3, ge=1, le=3)


class OptimizeRequest(BaseModel):
    budget_rub: Optional[float] = Field(default=None, gt=0)
    scenario: Scenario
    min_score: Optional[float] = Field(
        default=None, gt=0, description="Режим «минимальная цена для заданного уровня»"
    )

    @model_validator(mode="after")
    def _budget_or_level(self) -> Self:
        if (self.budget_rub is None) == (self.min_score is None):
            raise ValueError("Укажите ровно одно: budget_rub или min_score")
        return self


# ---------------------------------------------------------------- ответы


class IssueOut(_FromModel):
    severity: Severity
    code: str
    message: str
    component_ids: list[str] = Field(default_factory=list)


class BalanceNoteOut(_FromModel):
    category: str
    message: str
    impact: float = 0.0


class _ComponentOut(_FromModel):
    id: str
    name: str = ""
    price: Optional[float] = None


class CPUOut(_ComponentOut):
    socket: Optional[str] = None
    tdp: Optional[float] = None
    cores: Optional[int] = None
    threads: Optional[int] = None
    memory_types: list[str] = Field(default_factory=list)
    has_igpu: bool = False
    boost_ghz: Optional[float] = None
    perf_single: Optional[float] = None
    perf_multi: Optional[float] = None


class GPUOut(_ComponentOut):
    chipset: str = ""
    length_mm: Optional[float] = None
    tdp: Optional[float] = None
    vram_gb: Optional[float] = None
    pcie_8pin: int = 0
    needs_12vhpwr: bool = False
    perf_score: Optional[float] = None


class MotherboardOut(_ComponentOut):
    socket: Optional[str] = None
    chipset: Optional[str] = None
    form_factor: Optional[str] = None
    ram_type: Optional[str] = None
    ram_slots: Optional[int] = None
    max_ram_gb: Optional[int] = None
    m2_slots: Optional[int] = None


class RAMOut(_ComponentOut):
    ram_type: Optional[str] = None
    capacity_gb: Optional[int] = None
    modules: Optional[int] = None
    speed_mhz: Optional[int] = None
    cas_latency: Optional[int] = None


class PSUOut(_ComponentOut):
    wattage: Optional[float] = None
    efficiency: Optional[str] = None
    form_factor: Optional[str] = None
    pcie_8pin: int = 0
    has_12vhpwr: bool = False


class StorageOut(_ComponentOut):
    type: Optional[str] = None
    capacity_gb: Optional[int] = None
    form_factor: Optional[str] = None
    nvme: bool = False


class CaseOut(_ComponentOut):
    case_type: Optional[str] = None
    form_factor: list[str] = Field(default_factory=list)
    psu_form_factors: list[str] = Field(default_factory=list)
    max_gpu_length_mm: Optional[float] = None
    max_cooler_height_mm: Optional[float] = None


class CoolerOut(_ComponentOut):
    supported_sockets: list[str] = Field(default_factory=list)
    height_mm: Optional[float] = None
    water_cooled: Optional[bool] = None
    radiator_mm: Optional[int] = None
    tdp_rating: Optional[float] = None


class BuildOut(_FromModel):
    cpu: Optional[CPUOut] = None
    gpu: Optional[GPUOut] = None
    motherboard: Optional[MotherboardOut] = None
    ram: list[RAMOut] = Field(default_factory=list)
    psu: Optional[PSUOut] = None
    storage: list[StorageOut] = Field(default_factory=list)
    case: Optional[CaseOut] = None
    cooler: Optional[CoolerOut] = None
    currency: str = "RUB"
    load_warnings: list[IssueOut] = Field(default_factory=list)
    # вычисляемые свойства Build
    total_price: Optional[float] = None
    known_price: float = 0.0
    missing_prices: list[str] = Field(default_factory=list)

    @classmethod
    def from_build(cls, build: Build) -> BuildOut:
        return cls.from_model(build)


class CompatReportOut(BaseModel):
    """Ответ проверки совместимости. Форму CompatReport в ядре задаёт A2-01."""

    ok: bool
    issues: list[IssueOut] = Field(default_factory=list)
    power_draw_w: Optional[int] = None

    @classmethod
    def from_issues(cls, issues: list[Issue], power_draw_w: Optional[int] = None) -> Self:
        return cls(
            ok=not any(i.severity == Severity.ERROR for i in issues),
            issues=[IssueOut.from_model(i) for i in issues],
            power_draw_w=power_draw_w,
        )


class AnalysisResultOut(_FromModel):
    build: BuildOut
    issues: list[IssueOut] = Field(default_factory=list)
    balance_notes: list[BalanceNoteOut] = Field(default_factory=list)
    scores: dict[str, float] = Field(default_factory=dict)
    bottleneck: Optional[str] = None
    total_price: Optional[float] = None
    power_draw: float = 0.0
    has_errors: bool = False

    @classmethod
    def from_result(cls, result: AnalysisResult) -> AnalysisResultOut:
        return cls.from_model(result)


class UpgradeSuggestionOut(BaseModel):
    """Черновик: окончательную форму задаст ADR A3-01."""

    replace_id: Optional[str] = None
    with_id: str
    price_rub: float
    score_gain: float
    explanation: str


class UpgradeResponse(BaseModel):
    suggestions: list[UpgradeSuggestionOut] = Field(default_factory=list)


class OptimizeResponse(BaseModel):
    """Черновик: окончательную форму задаст ADR A3-01."""

    build: BuildOut
    scores: dict[str, float] = Field(default_factory=dict)
    explanation: str = ""


class HealthOut(BaseModel):
    status: str = "ok"
    version: str


class ErrorOut(BaseModel):
    detail: str
