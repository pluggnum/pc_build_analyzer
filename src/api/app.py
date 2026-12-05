"""FastAPI-приложение. Запуск: ``make dev`` или ``uvicorn src.api.app:app``.

Этап 1: эндпоинты ядра — заглушки с кодом 501; их подключают по мере сдачи
A2-01 (compat) и A3 (scoring, optimizer).
"""

from __future__ import annotations

from typing import Any, NoReturn

from fastapi import APIRouter, FastAPI, HTTPException, status

from src.api.schemas import (
    AnalysisResultOut,
    AnalyzeRequest,
    CompatCheckRequest,
    CompatReportOut,
    ErrorOut,
    HealthOut,
    OptimizeRequest,
    OptimizeResponse,
    UpgradeRequest,
    UpgradeResponse,
)

VERSION = "0.1.0"

NOT_IMPLEMENTED: dict[int | str, dict[str, Any]] = {
    status.HTTP_501_NOT_IMPLEMENTED: {"model": ErrorOut, "description": "Ещё не реализовано"},
}


def _not_implemented(owner: str) -> NoReturn:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=f"Не реализовано: ждёт задачу {owner}",
    )


app = FastAPI(
    title="PC Build Analyzer API",
    version=VERSION,
    description="Совместимость, анализ, апгрейд и «дешёвый максимум» для сборок ПК. "
    "Цены в рублях.",
)

v1 = APIRouter(prefix="/api/v1")


@app.get("/health", response_model=HealthOut, tags=["service"])
def health() -> HealthOut:
    return HealthOut(version=VERSION)


@v1.post(
    "/compat/check",
    response_model=CompatReportOut,
    responses=NOT_IMPLEMENTED,
    tags=["compat"],
    summary="Проверка совместимости сборки",
)
def compat_check(req: CompatCheckRequest) -> CompatReportOut:
    _not_implemented("A2-01")


@v1.post(
    "/analyze",
    response_model=AnalysisResultOut,
    responses=NOT_IMPLEMENTED,
    tags=["analysis"],
    summary="Оценка по сценариям и узкое место",
)
def analyze(req: AnalyzeRequest) -> AnalysisResultOut:
    _not_implemented("A3")


@v1.post(
    "/upgrade",
    response_model=UpgradeResponse,
    responses=NOT_IMPLEMENTED,
    tags=["analysis"],
    summary="1–3 замены с наибольшим приростом на рубль",
)
def upgrade(req: UpgradeRequest) -> UpgradeResponse:
    _not_implemented("A3")


@v1.post(
    "/optimize",
    response_model=OptimizeResponse,
    responses=NOT_IMPLEMENTED,
    tags=["analysis"],
    summary="«Дешёвый максимум» по бюджету или уровню",
)
def optimize(req: OptimizeRequest) -> OptimizeResponse:
    _not_implemented("A3")


app.include_router(v1)
