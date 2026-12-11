from datetime import datetime
from pathlib import Path

import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE = Path(__file__).resolve().parent
app = FastAPI(title="myAISky")
app.mount("/images", StaticFiles(directory=BASE / "images"), name="images")


class Weather(BaseModel):
    location: str
    observed_at: datetime
    temperature: float
    humidity: int
    wind: float
    condition: str
    hourly: list[float]


def condition(code: int) -> str:
    if code == 0:
        return "맑음"
    if code <= 3:
        return "구름"
    if code <= 48:
        return "안개"
    if code in (71, 73, 75, 77, 85, 86):
        return "눈"
    if code >= 95:
        return "뇌우"
    return "비"


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(BASE / "index.html")


def fetch_current_weather() -> Weather:
    """Open-Meteo(공개 날씨 API, 키 불필요)에서 동국대 인근 현재 기상을 가져온다."""
    try:
        response = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": 37.5584, "longitude": 127.0002,
                "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
                "hourly": "temperature_2m", "timezone": "Asia/Seoul", "forecast_days": 1,
            }, timeout=(3, 7),
        )
        response.raise_for_status()
        data = response.json()
        current = data["current"]
        hour = datetime.fromisoformat(current["time"]).hour
        return Weather(
            location="서울 · 동국대 인근", observed_at=current["time"],
            temperature=current["temperature_2m"], humidity=current["relative_humidity_2m"],
            wind=current["wind_speed_10m"], condition=condition(current["weather_code"]),
            hourly=data["hourly"]["temperature_2m"][max(0, hour - 5):hour + 1],
        )
    except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(502, "공개 날씨 데이터를 불러오지 못했습니다.") from exc


@app.get("/api/weather", response_model=Weather)
def weather():
    return fetch_current_weather()


if __name__ == "__main__":
    import uvicorn

    print("myAISky 서버 실행 명령어 (PowerShell):")
    print("    py -m pip install -r requirements.txt")
    print("    py -m uvicorn app:app --reload")
    print("브라우저: http://127.0.0.1:8000/   날씨 API: http://127.0.0.1:8000/api/weather")
    uvicorn.run(app, host="127.0.0.1", port=8000)
