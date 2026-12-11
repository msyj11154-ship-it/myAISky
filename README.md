# myAISky · 1교시

AI Weather & Agent Monitoring Dashboard

## 폴더 구조

```
myAISky/
├─ backend/                FastAPI 백엔드
│  ├─ main.py              앱 진입점 (uvicorn backend.main:app)
│  ├─ weather.py           기상청(KMA) 초단기실황·예보 조회
│  ├─ database.py          SQLite 기상 로그 (weather_logs.db 자동 생성)
│  └─ __init__.py
├─ frontend/               웹 대시보드 (백엔드가 그대로 서빙)
│  ├─ index.html
│  └─ images/sky.jpg
├─ run.bat                 서버 즉시 실행 (Windows)
├─ requirements.txt
└─ 1교시-실습-프롬프트.txt
```

## 실행

처음 한 번만 패키지를 설치합니다 (PowerShell, 프로젝트 루트에서).

    py -m pip install -r requirements.txt

서버 실행은 `run.bat` 더블클릭 또는 아래 명령으로 합니다.

    run.bat
    py -m uvicorn backend.main:app --reload

브라우저: http://127.0.0.1:8000/

`py`가 없으면 `python`을 사용하세요. 외부 날씨 조회에는 인터넷 연결이 필요하며 API 키는 필요하지 않습니다.

## API

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/weather` | 현재 기상 조회 (저장하지 않음) |
| POST | `/api/weather/logs` | 현재 기상을 조회해 SQLite에 저장 (201) |
| GET | `/api/weather/logs?limit=50` | 저장된 로그를 최신순으로 조회 (limit 1~500) |

## SQLite

- 파일: `backend/weather_logs.db` (서버 시작 시 없으면 자동 생성, git에서 제외)
- 테이블 `weather_logs`: `id INTEGER PK`, `temperature REAL`, `condition TEXT`, `timestamp TEXT`
- `timestamp` 는 날씨 관측 시각(ISO 8601)입니다.
- 모든 값은 바인딩 파라미터로 전달합니다.
