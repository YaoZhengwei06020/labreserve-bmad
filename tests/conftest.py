"""Shared pytest fixtures for isolated SQLite test databases and deterministic clocks."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.clock import reset_clock
from app.db import init_db
from app.main import app


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Provide a fresh initialized SQLite database per test via LABRESERVE_DB_PATH."""
    path = tmp_path / "labreserve_test.db"
    monkeypatch.setenv("LABRESERVE_DB_PATH", str(path))
    init_db(path)
    yield path
    reset_clock()


@pytest.fixture()
def client(db_path: Path) -> Iterator[TestClient]:
    """Provide a FastAPI TestClient wired to the isolated temporary SQLite database."""
    with TestClient(app) as test_client:
        yield test_client
