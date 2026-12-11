"""기상청 공공데이터 API로 서울(격자 nx=55, ny=127)의 현재 기온과 날씨 상태를 가져온다.

- 초단기실황(getUltraSrtNcst): 기온(T1H), 습도(REH), 풍속(WSD), 강수형태(PTY)
- 초단기예보(getUltraSrtFcst): 하늘상태(SKY). 실황 API에는 하늘상태가 없어서 예보에서 가져온다.

인증키는 환경 변수 KMA_SERVICE_KEY 또는 프로젝트 루트의 .env 파일에서 읽는다.
"""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))  # 한국은 연중 UTC+9 (서머타임 없음)
BASE_URL = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0"
NX, NY = 55, 127
LOCATION = "서울 (기상청 격자 55, 127)"

PTY_LABEL = {"1": "비", "2": "비/눈", "3": "눈", "5": "빗방울", "6": "빗방울/눈날림", "7": "눈날림"}
SKY_LABEL = {"1": "맑음", "3": "구름많음", "4": "흐림"}

# 공공데이터포털 resultCode 중 인증·권한 관련 코드 (키 만료·미등록·IP 미등록·활용 권한 없음 등)
KMA_AUTH_CODES = {"20", "30", "31", "32", "33"}
KMA_NO_DATA_CODE = "03"  # NODATA_ERROR: 해당 시각 자료 없음 (재시도 대상)

# 폴백 응답에서 습도·풍속은 캐시에 저장되지 않아 알 수 없다. 거짓 값 대신 이 값으로 표시한다.
UNKNOWN_HUMIDITY = -1
UNKNOWN_WIND = -1.0


class Weather(BaseModel):
    location: str
    observed_at: datetime
    temperature: float
    humidity: int
    wind: float
    condition: str
    hourly: list[float]
    # 추가 필드(기본값 있음): 기존 클라이언트는 무시해도 된다.
    stale: bool = False  # True 면 기상청 호출이 실패해 DB 에 남은 과거 관측값을 돌려준 것
    note: str | None = None  # 폴백 사유 등 사람이 읽을 설명


class KmaError(Exception):
    """기상청 호출·파싱 실패. category 는 auth / network / api / empty / parse / config 중 하나.
    메시지에는 요청 URL 이나 인증키를 넣지 않는다."""

    def __init__(self, category: str, status: int, message: str):
        super().__init__(message)
        self.category = category
        self.status = status
        self.message = message


def _service_key() -> str:
    """환경 변수를 우선 보고, 없으면 .env 파일에서 KMA_SERVICE_KEY 를 읽는다. 키 값은 로그에 남기지 않는다."""
    key = os.environ.get("KMA_SERVICE_KEY", "").strip()
    env_file = ROOT / ".env"
    if not key and env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == "KMA_SERVICE_KEY":
                key = value.strip().strip("\"'")
                break
    if not key:
        raise KmaError("config", 500, "KMA_SERVICE_KEY 가 없습니다. .env 파일 또는 환경 변수를 확인하세요.")
    return key


def _call(operation: str, base_date: str, base_time: str) -> list[dict]:
    key = _service_key()
    try:
        response = requests.get(
            f"{BASE_URL}/{operation}",
            params={
                "serviceKey": key, "pageNo": 1, "numOfRows": 100, "dataType": "JSON",
                "base_date": base_date, "base_time": base_time, "nx": NX, "ny": NY,
            },
            timeout=(3, 7),
        )
    except requests.Timeout as exc:
        # 예외 메시지에는 요청 URL(키 포함)이 들어갈 수 있어서 원문을 노출하지 않는다.
        raise KmaError("network", 502, "기상청 응답 시간이 초과되었습니다.") from exc
    except requests.RequestException as exc:
        raise KmaError("network", 502, "기상청에 연결하지 못했습니다.") from exc

    # HTTP 403·401 은 키 만료·미등록·활용 권한 문제일 가능성이 크다. 코드로 고칠 수 없다.
    if response.status_code in (401, 403):
        raise KmaError("auth", 502, f"기상청 인증 실패 (HTTP {response.status_code}). 인증키 상태를 확인하세요.")
    try:
        response.raise_for_status()
        body = response.json()["response"]
        header = body["header"]
        # 자료가 없으면 KMA 가 items 를 "" 로 보내므로 문자열이면 빈 목록으로 취급한다.
        items_node = (body.get("body") or {}).get("items") or {}
        items = items_node.get("item", []) if isinstance(items_node, dict) else []
    except (requests.RequestException, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise KmaError("parse", 502, "기상청 응답 형식이 올바르지 않습니다.") from exc

    code = str(header.get("resultCode"))
    if code != "00":
        msg = header.get("resultMsg", "알 수 없음")
        if code in KMA_AUTH_CODES:
            raise KmaError("auth", 502, f"기상청 인증 오류: {msg}")
        if code == KMA_NO_DATA_CODE:
            return []
        raise KmaError("api", 502, f"기상청 API 응답 오류: {msg}")
    return items if isinstance(items, list) else [items]


def _ncst_candidates(now: datetime) -> list[tuple[str, str]]:
    """실황은 매시 40분 이후에 준비된다. 아직이면 직전 시각을 쓰고, 비면 한 시간 더 과거를 본다."""
    latest = now if now.minute >= 40 else now - timedelta(hours=1)
    latest = latest.replace(minute=0, second=0, microsecond=0)
    return [((t).strftime("%Y%m%d"), t.strftime("%H00")) for t in (latest, latest - timedelta(hours=1))]


def _fcst_base(now: datetime) -> tuple[str, str]:
    """초단기예보는 매시 30분 발표, 45분 이후 조회 가능."""
    t = now if now.minute >= 45 else now - timedelta(hours=1)
    return t.strftime("%Y%m%d"), t.strftime("%H30")


def _sky_label(now: datetime, observed_at: datetime) -> str:
    """하늘상태는 부가 정보다. 예보 호출이 실패해도 실황 값은 살리고 '알 수 없음'으로 둔다."""
    base_date, base_time = _fcst_base(now)
    try:
        items = [i for i in _call("getUltraSrtFcst", base_date, base_time) if i.get("category") == "SKY"]

        def key(item: dict) -> str:
            return item["fcstDate"] + item["fcstTime"]

        target = observed_at.strftime("%Y%m%d%H%M")
        upcoming = [i for i in items if key(i) >= target]
        pick = min(upcoming or items, key=key, default=None)
        return SKY_LABEL.get(pick["fcstValue"], "알 수 없음") if pick else "알 수 없음"
    except (KmaError, KeyError, TypeError, AttributeError):
        return "알 수 없음"


def fetch_current_weather() -> Weather:
    """서울 현재 기온·습도·풍속·날씨 상태를 기상청 API에서 가져온다.
    실패하면 KmaError 를 던지고, 폴백 처리(캐시 응답)는 main.py 가 맡는다."""
    now = datetime.now(KST)
    items: list[dict] = []
    for base_date, base_time in _ncst_candidates(now):
        items = _call("getUltraSrtNcst", base_date, base_time)
        if items:
            break
    if not items:
        raise KmaError("empty", 502, "기상청에 현재 관측 데이터가 없습니다.")
    try:
        values = {i["category"]: i["obsrValue"] for i in items}
        observed_at = datetime.strptime(base_date + base_time, "%Y%m%d%H%M").replace(tzinfo=KST)
        temperature = float(values["T1H"])
        humidity = round(float(values["REH"]))
        wind = float(values["WSD"])
        pty = str(int(float(values["PTY"])))
    except (KeyError, TypeError, ValueError) as exc:
        raise KmaError("parse", 502, "기상청 실황 데이터 형식이 올바르지 않습니다.") from exc

    if pty != "0":  # 비·눈 등 강수가 있으면 강수 형태가 우선
        condition = PTY_LABEL.get(pty, "강수")
    else:
        condition = _sky_label(now, observed_at)

    return Weather(
        location=LOCATION, observed_at=observed_at, temperature=temperature,
        humidity=humidity, wind=wind, condition=condition, hourly=[],
    )
