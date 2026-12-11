"""myAISky FastAPI 서버 진입점.

실행: 프로젝트 루트에서 `uvicorn backend.main:app --reload` (또는 run.bat)
"""

import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import database
from .weather import Weather, fetch_current_weather

ROOT = Path(__file__).resolve().parent.parent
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


@app.get("/api/weather", response_model=Weather)
def weather():
    return fetch_current_weather()


@app.post("/api/weather/logs", response_model=WeatherLog, status_code=201)
def save_weather_log():
    """현재 기상을 받아와 weather_logs 테이블에 한 줄 적재하고, 저장된 행을 돌려준다."""
    current = fetch_current_weather()
    try:
        return database.insert_log(
            temperature=current.temperature,
            condition=current.condition,
            timestamp=current.observed_at.isoformat(),
        )
    except sqlite3.Error as exc:
        raise HTTPException(500, "기상 로그를 저장하지 못했습니다.") from exc


@app.get("/api/weather/logs", response_model=list[WeatherLog])
def read_weather_logs(
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
):
    """저장된 기상 로그를 최신순으로 조회한다."""
    try:
        return database.list_logs(limit=limit)
    except sqlite3.Error as exc:
        raise HTTPException(500, "기상 로그를 조회하지 못했습니다.") from exc
