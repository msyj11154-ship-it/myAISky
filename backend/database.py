"""SQLite 기상 로그 저장소. DB 파일(weather_logs.db)은 실행 시 자동으로 만들어진다."""

import sqlite3
from contextlib import closing
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "weather_logs.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS weather_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    temperature REAL NOT NULL,
    condition   TEXT NOT NULL,
    timestamp   TEXT NOT NULL
)
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """테이블이 없으면 만든다. 이미 있으면 아무 일도 하지 않는다."""
    with closing(_connect()) as conn, conn:
        conn.execute(SCHEMA)


def insert_log(temperature: float, condition: str, timestamp: str) -> dict:
    """값은 모두 ?(바인딩) 자리표시자로 넘겨 SQL 인젝션을 막는다."""
    with closing(_connect()) as conn, conn:
        cur = conn.execute(
            "INSERT INTO weather_logs (temperature, condition, timestamp) VALUES (?, ?, ?)",
            (temperature, condition, timestamp),
        )
        row = conn.execute(
            "SELECT id, temperature, condition, timestamp FROM weather_logs WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
    return dict(row)


def list_logs(limit: int = 50) -> list[dict]:
    """최신순으로 limit 개를 돌려준다."""
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT id, temperature, condition, timestamp FROM weather_logs "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]
