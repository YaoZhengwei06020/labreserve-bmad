"""LabReserve FastAPI application entrypoint."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.auth import auth_router
from app.booking import booking_router
from app.db import init_db
from app.equipment import equipment_router

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Ensure frozen SQLite schema is initialized before serving requests."""
    init_db()
    yield


app = FastAPI(
    title="LabReserve",
    description="实验室共享设备预约管理系统",
    version="0.2.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Feature routers will be mounted below one line per module (RULE-10):
app.include_router(auth_router)          # Epic 1 - 郑焰
app.include_router(equipment_router)     # Epic 2 - 姚政伟
app.include_router(booking_router)     # Epic 3 - 刘昊文
# app.include_router(governance_router)  # Epic 4 - 罗永煌


@app.get("/health")
def health_check() -> dict[str, str]:
    """Process liveness endpoint for quick startup verification."""
    return {"status": "ok", "service": "labreserve"}
