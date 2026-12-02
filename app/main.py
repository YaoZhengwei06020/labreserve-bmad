"""LabReserve FastAPI application entrypoint."""

from fastapi import FastAPI

app = FastAPI(
    title="LabReserve",
    description="实验室共享设备预约管理系统",
    version="0.1.0",
)


@app.get("/health")
def health_check() -> dict[str, str]:
    """Process liveness endpoint for quick startup verification."""
    return {"status": "ok", "service": "labreserve"}
