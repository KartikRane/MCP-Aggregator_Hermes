from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class StepResultsDB:
    """SQLite persistence for intermediate stage outputs and compressed summaries."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS step_results (
                    run_id TEXT NOT NULL,
                    stage_id TEXT NOT NULL,
                    stage_name TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    summary_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, stage_id)
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_step_results_run
                ON step_results (run_id, created_at)
                """
            )

    def save_result(
        self,
        run_id: str,
        stage_id: str,
        stage_name: str,
        result: dict[str, Any],
        summary: dict[str, Any],
    ) -> None:
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO step_results (
                    run_id, stage_id, stage_name, result_json, summary_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id, stage_id) DO UPDATE SET
                    stage_name = excluded.stage_name,
                    result_json = excluded.result_json,
                    summary_json = excluded.summary_json,
                    created_at = excluded.created_at
                """,
                (
                    run_id,
                    stage_id,
                    stage_name,
                    json.dumps(result, ensure_ascii=True),
                    json.dumps(summary, ensure_ascii=True),
                    created_at,
                ),
            )

    def get_result(self, run_id: str, stage_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT result_json
                FROM step_results
                WHERE run_id = ? AND stage_id = ?
                """,
                (run_id, stage_id),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["result_json"])

    def list_results(self, run_id: str) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT stage_id, result_json
                FROM step_results
                WHERE run_id = ?
                ORDER BY created_at
                """,
                (run_id,),
            ).fetchall()
        return {row["stage_id"]: json.loads(row["result_json"]) for row in rows}

    def list_summaries(self, run_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT stage_id, stage_name, summary_json, created_at
                FROM step_results
                WHERE run_id = ?
                ORDER BY created_at
                """,
                (run_id,),
            ).fetchall()
        return [
            {
                "stage_id": row["stage_id"],
                "stage_name": row["stage_name"],
                "summary": json.loads(row["summary_json"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
