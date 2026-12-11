"""myAISky FastAPI 서버 진입점.

실행: 프로젝트 루트에서 `uvicorn backend.main:app --reload` (또는 run.bat)
"""

import logging
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import database
from .weather import LOCATION, UNKNOWN_HUMIDITY, UNKNOWN_WIND, KmaError, Weather, fetch_current_weather

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("myaisky.weather")

# 폴백 사유별 사용자에게 보여줄 설명. 인증 오류는 사람이 키를 확인해야 한다는 점을 드러낸다.
FALLBACK_NOTE = {
    "auth": "기상청 인증 오류로 마지막 저장 관측값을 표시합니다 (인증키 확인 필요).",
    "network": "기상청 연결 실패로 마지막 저장 관측값을 표시합니다.",
    "empty": "기상청 관측 자료가 없어 마지막 저장 관측값을 표시합니다.",
}
FALLBACK_NOTE_DEFAULT = "기상청 응답 오류로 마지막 저장 관측값을 표시합니다."
FRONTEND = ROOT / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    database.init_db()
    yield


app = FastAPI(title="myAISky", lifespan=lifespan)
app.mount("/images", StaticFiles(directory=FRONTEND / "images"), name="images")


class WeatherLog(BaseModel):
    id: int
    temperature: float
    condition: str
    timestamp: str


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(FRONTEND / "index.html")


def _cached_weather(exc: KmaError) -> Weather:
    """기상청 호출이 실패하면 DB 의 가장 최근 성공 기록을 stale 표시와 함께 돌려준다.
    observed_at 은 그 값이 실제로 관측된 시각이므로 오래된 데이터가 현재 값처럼 보이지 않는다.
    DB 에도 기록이 없으면 원래 상태 코드로 오류를 돌려준다. 폴백 값은 DB 에 다시 저장하지 않는다."""
    try:
        rows = database.list_logs(limit=1)
        hourly = database.recent_temperatures(limit=6)
    except sqlite3.Error as db_exc:
        raise HTTPException(exc.status, exc.message) from db_exc
    if not rows:
        raise HTTPException(exc.status, exc.message) from exc
    row = rows[0]
    return Weather(
        location=LOCATION,
        observed_at=datetime.fromisoformat(row["timestamp"]),
        temperature=float(row["temperature"]),
        humidity=UNKNOWN_HUMIDITY,
        wind=UNKNOWN_WIND,
        condition=row["condition"],
        hourly=hourly,
        stale=True,
        note=FALLBACK_NOTE.get(exc.category, FALLBACK_NOTE_DEFAULT),
    )


@app.get("/api/weather", response_model=Weather)
def weather():
    """기상청에서 현재 기상을 가져와 weather_logs 에 INSERT 하고, 최근 기온 추이와 함께 돌려준다.
    기상청 호출이 실패하면 DB 의 마지막 성공 기록을 stale=true 로 돌려준다."""
    try:
        current = fetch_current_weather()
    except KmaError as exc:
        log.warning("기상청 호출 실패, 캐시 폴백 시도: category=%s", exc.category)
        return _cached_weather(exc)
    try:
        database.save_weather(
            temperature=current.temperature,
            condition=current.condition,
            timestamp=current.observed_at.isoformat(),
        )
        hourly = database.recent_temperatures(limit=6)
    except sqlite3.Error as exc:
        raise HTTPException(500, "기상 로그를 저장하지 못했습니다.") from exc
    return current.model_copy(update={"hourly": hourly})


@app.get("/api/weather/logs", response_model=list[WeatherLog])
def read_weather_logs(
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
):
    """저장된 기상 로그를 최신순으로 조회한다."""
    try:
        return database.list_logs(limit=limit)
    except sqlite3.Error as exc:
        raise HTTPException(500, "기상 로그를 조회하지 못했습니다.") from exc
