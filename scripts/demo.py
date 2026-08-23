"""Run a local API demo without starting a network server."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

from app.config import Settings
from app.main import create_app


async def main() -> None:
    settings = Settings(
        database_path=Path("data/demo.db"),
        checkpoint_path=Path("data/demo-checkpoints.db"),
        project_root=Path.cwd(),
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://demo") as client:
            session = (await client.post("/api/sessions", json={"title": "Atlas Demo"})).json()
            accepted = (
                await client.post(
                    f"/api/sessions/{session['id']}/messages",
                    json={"message": "计算 12 * 7", "execution_mode": "react"},
                )
            ).json()
            runtime = app.state.runtime
            await runtime.wait_run(accepted["run_id"])
            run = (await client.get(f"/api/runs/{accepted['run_id']}")).json()
            events = (await client.get(f"/api/runs/{accepted['run_id']}/events")).json()
            print(json.dumps({"session": session, "run": run, "event_types": [e["event_type"] for e in events]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
