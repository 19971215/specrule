"""审计留痕：每一次问答与判定都落库，保证可回溯。

这是"工程化"和"Demo"的分界线之一：任何一条结论都能还原出当时的输入、命中条文与结论。
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "audit.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    payload TEXT NOT NULL,
    result TEXT NOT NULL,
    latency_ms REAL NOT NULL
);
"""


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute(_SCHEMA)
    return conn


def log(actor: str, action: str, payload: Dict[str, Any], result: Any, latency_ms: float = 0.0) -> None:
    with _conn() as conn:
        conn.execute(
            "INSERT INTO audit_log (ts, actor, action, payload, result, latency_ms) VALUES (?,?,?,?,?,?)",
            (
                time.time(),
                actor,
                action,
                json.dumps(payload, ensure_ascii=False),
                json.dumps(result, ensure_ascii=False, default=str),
                latency_ms,
            ),
        )


def recent(limit: int = 20) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT id, ts, actor, action, payload, result, latency_ms FROM audit_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "id": r[0],
            "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r[1]),
                                  ),
            "actor": r[2],
            "action": r[3],
            "payload": json.loads(r[4]),
            "result": json.loads(r[5]),
            "latency_ms": r[6],
        }
        for r in rows
    ]
