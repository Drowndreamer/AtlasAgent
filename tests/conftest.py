from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app


@pytest_asyncio.fixture
async def client(tmp_path: Path):
    settings = Settings(
        database_path=tmp_path / "atlas.db",
        checkpoint_path=tmp_path / "checkpoints.db",
        project_root=tmp_path,
        context_token_limit=512,
        max_runtime_seconds=10,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            yield http
