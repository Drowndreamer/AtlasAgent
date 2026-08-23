"""Application repositories for sessions, messages, runs, events and checkpoints."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.storage.database import Database


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


class Repository:
    def __init__(self, database: Database):
        self.db = database

    async def create_session(self, title: str = "新会话") -> dict[str, Any]:
        session_id = new_id("session")
        now = utc_now()
        await self.db.execute(
            """INSERT INTO sessions
               (id, thread_id, title, status, summary, created_at, updated_at, token_estimate)
               VALUES (?, ?, ?, 'active', NULL, ?, ?, 0)""",
            (session_id, session_id, title.strip()[:200] or "新会话", now, now),
        )
        return await self.get_session(session_id)  # type: ignore[return-value]

    async def get_session(self, session_id: str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM sessions WHERE id = ?", (session_id,))

    async def list_sessions(self, limit: int = 100) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM sessions ORDER BY updated_at DESC LIMIT ?", (max(1, min(limit, 500)),)
        )

    async def update_session(self, session_id: str, **fields: Any) -> None:
        allowed = {"title", "status", "summary", "token_estimate"}
        updates = [(key, value) for key, value in fields.items() if key in allowed]
        if not updates:
            return
        updates.append(("updated_at", utc_now()))
        assignments = ", ".join(f"{key} = ?" for key, _ in updates)
        await self.db.execute(
            f"UPDATE sessions SET {assignments} WHERE id = ?",
            [value for _, value in updates] + [session_id],
        )

    async def delete_session(self, session_id: str) -> bool:
        result = await self.db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        return result > 0

    async def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        turn_index: int | None = None,
        tool_name: str | None = None,
        tool_call_id: str | None = None,
        token_estimate: int | None = None,
        is_summary: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if turn_index is None:
            row = await self.db.fetchone(
                "SELECT COALESCE(MAX(turn_index), 0) AS value FROM messages WHERE session_id = ?",
                (session_id,),
            )
            turn_index = int(row["value"] if row else 0)
        message_id = new_id("message")
        content = str(content)
        estimate = token_estimate if token_estimate is not None else max(1, len(content) // 4)
        await self.db.execute(
            """INSERT INTO messages
               (id, session_id, role, content, turn_index, tool_name, tool_call_id,
                token_estimate, is_summary, metadata, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                message_id,
                session_id,
                role,
                content,
                turn_index,
                tool_name,
                tool_call_id,
                estimate,
                int(is_summary),
                json.dumps(metadata or {}, ensure_ascii=False),
                utc_now(),
            ),
        )
        row = await self.db.fetchone("SELECT * FROM messages WHERE id = ?", (message_id,))
        return self._decode_row(row or {})

    async def list_messages(self, session_id: str, *, limit: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at ASC, id ASC"
        parameters: list[Any] = [session_id]
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(max(1, limit))
        rows = await self.db.fetchall(sql, parameters)
        return [self._decode_row(row) for row in rows]

    async def create_run(self, session_id: str, execution_mode: str) -> dict[str, Any]:
        run_id = new_id("run")
        now = utc_now()
        await self.db.execute(
            """INSERT INTO runs
               (id, session_id, status, execution_mode, iteration_count,
                prompt_tokens, completion_tokens, started_at)
               VALUES (?, ?, 'running', ?, 0, 0, 0, ?)""",
            (run_id, session_id, execution_mode, now),
        )
        return await self.get_run(run_id)  # type: ignore[return-value]

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM runs WHERE id = ?", (run_id,))

    async def list_runs(self, session_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM runs WHERE session_id = ? ORDER BY started_at DESC LIMIT ?",
            (session_id, max(1, min(limit, 200))),
        )

    async def update_run(self, run_id: str, **fields: Any) -> None:
        allowed = {
            "status",
            "iteration_count",
            "prompt_tokens",
            "completion_tokens",
            "stop_reason",
            "error_message",
            "finished_at",
        }
        updates = [(key, value) for key, value in fields.items() if key in allowed]
        if not updates:
            return
        assignments = ", ".join(f"{key} = ?" for key, _ in updates)
        await self.db.execute(
            f"UPDATE runs SET {assignments} WHERE id = ?",
            [value for _, value in updates] + [run_id],
        )

    async def append_event(self, run_id: str, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        row = await self.db.fetchone(
            "SELECT COALESCE(MAX(sequence), 0) AS value FROM events WHERE run_id = ?", (run_id,)
        )
        sequence = int(row["value"] if row else 0) + 1
        event_id = await self._insert_event(run_id, sequence, event_type, payload)
        return {
            "id": event_id,
            "run_id": run_id,
            "sequence": sequence,
            "event_type": event_type,
            "payload": payload,
        }

    async def _insert_event(
        self, run_id: str, sequence: int, event_type: str, payload: dict[str, Any]
    ) -> int:
        async with self.db.connection() as connection:
            cursor = await connection.execute(
                """INSERT INTO events (run_id, sequence, event_type, payload, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    run_id,
                    sequence,
                    event_type,
                    json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                    utc_now(),
                ),
            )
            await connection.commit()
            return int(cursor.lastrowid or 0)

    async def list_events(self, run_id: str, after: int = 0) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM events WHERE run_id = ? AND sequence > ? ORDER BY sequence ASC",
            (run_id, after),
        )
        return [
            {
                **row,
                "payload": json.loads(row["payload"]),
            }
            for row in rows
        ]

    async def save_checkpoint(self, session_id: str, state: dict[str, Any]) -> None:
        now = utc_now()
        await self.db.execute(
            """INSERT INTO checkpoints (session_id, thread_id, state_json, updated_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(session_id) DO UPDATE SET
                 state_json = excluded.state_json,
                 thread_id = excluded.thread_id,
                 updated_at = excluded.updated_at""",
            (session_id, session_id, json.dumps(state, ensure_ascii=False), now),
        )

    async def get_checkpoint(self, session_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT * FROM checkpoints WHERE session_id = ?", (session_id,))
        if not row:
            return None
        row["state"] = json.loads(row.pop("state_json"))
        return row

    async def get_latest_run(self, session_id: str) -> dict[str, Any] | None:
        return await self.db.fetchone(
            "SELECT * FROM runs WHERE session_id = ? ORDER BY started_at DESC LIMIT 1", (session_id,)
        )

    @staticmethod
    def _decode_row(row: dict[str, Any]) -> dict[str, Any]:
        if "metadata" in row:
            row["metadata"] = json.loads(row["metadata"] or "{}")
        return row
