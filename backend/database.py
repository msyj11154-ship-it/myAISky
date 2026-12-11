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
);
-- 같은 관측 시각은 한 번만 저장한다 (새로고침할 때마다 중복 적재되지 않도록)
CREATE UNIQUE INDEX IF NOT EXISTS ux_weather_logs_timestamp ON weather_logs(timestamp);
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """테이블과 인덱스가 없으면 만든다. 이미 있으면 아무 일도 하지 않는다."""
    with closing(_connect()) as conn, conn:
        conn.executescript(SCHEMA)


def save_weather(temperature: float, condition: str, timestamp: str) -> bool:
    """기상 로그를 INSERT 한다. 같은 timestamp 가 이미 있으면 건너뛰고 False 를 돌려준다.
    값은 모두 ?(바인딩) 자리표시자로 넘겨 SQL 인젝션을 막는다."""
    with closing(_connect()) as conn, conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO weather_logs (temperature, condition, timestamp) VALUES (?, ?, ?)",
            (temperature, condition, timestamp),
        )
    return cur.rowcount == 1


def recent_temperatures(limit: int = 6) -> list[float]:
    """최근 limit 개 기온을 시간 오름차순으로 돌려준다 (온도 추이 그래프용)."""
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT temperature FROM weather_logs ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [float(r["temperature"]) for r in reversed(rows)]


def list_logs(limit: int = 50) -> list[dict]:
    """최신순으로 limit 개를 돌려준다."""
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT id, temperature, condition, timestamp FROM weather_logs "
            "ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]
