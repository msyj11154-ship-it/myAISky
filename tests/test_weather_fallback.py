"""기상청 호출 실패 시 예외 분류와 DB 캐시 폴백을 검증한다.

실제 기상청 호출과 실제 인증키는 쓰지 않는다. requests.get 을 모킹하고,
DB 는 임시 파일을 쓴다. 실행: 프로젝트 루트에서 `py -m unittest tests.test_weather_fallback`
"""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import requests

from backend import database, main, weather
from backend.weather import KmaError, Weather

FAKE_KEY = "TEST-KEY-NOT-REAL-0000"
KST = timezone(timedelta(hours=9))


class FakeResponse:
    """requests.Response 의 필요한 부분만 흉내 낸다. 4xx/5xx 는 실제처럼 HTTPError 를 낸다."""

    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def kma_payload(items, code="00", msg="NORMAL_SERVICE"):
    return {"response": {"header": {"resultCode": code, "resultMsg": msg},
                         "body": {"items": {"item": items}}}}


NCST_ITEMS = [
    {"category": "T1H", "obsrValue": "21.5"},
    {"category": "REH", "obsrValue": "40"},
    {"category": "WSD", "obsrValue": "2.3"},
    {"category": "PTY", "obsrValue": "0"},
]
FCST_ITEMS = [{"category": "SKY", "fcstDate": "20991231", "fcstTime": "1200", "fcstValue": "3"}]


def route(ncst=None, fcst=None):
    """URL 경로에 따라 다른 응답을 돌려주는 requests.get 대역을 만든다. 값이 예외면 그대로 던진다."""

    def fake_get(url, params=None, timeout=None):
        branch = fcst if url.endswith("getUltraSrtFcst") else ncst
        if isinstance(branch, BaseException):
            raise branch
        return branch

    return fake_get


class WeatherTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_weather_logs.db"
        patches = [
            mock.patch.object(database, "DB_PATH", self.db_path),
            mock.patch.dict(os.environ, {"KMA_SERVICE_KEY": FAKE_KEY}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        database.init_db()

    def tearDown(self):
        self._tmp.cleanup()

    def row_count(self):
        # sqlite3 의 with 문은 연결을 닫지 않으므로 closing 으로 감싼다 (Windows 에서 임시 파일 삭제가 막히지 않도록)
        with closing(sqlite3.connect(self.db_path)) as conn:
            return conn.execute("SELECT COUNT(*) FROM weather_logs").fetchone()[0]

    def seed_cache(self, timestamp="2026-12-10T10:00:00+09:00", temperature=5.0, condition="맑음"):
        database.save_weather(temperature=temperature, condition=condition, timestamp=timestamp)


class FetchCurrentWeatherTest(WeatherTestBase):
    """weather.py: 호출·파싱 계층이 실패를 KmaError 로 분류하는지 확인한다."""

    def fetch_with(self, ncst, fcst=None):
        with mock.patch("backend.weather.requests.get", side_effect=route(ncst, fcst or FakeResponse(payload=kma_payload(FCST_ITEMS)))):
            return weather.fetch_current_weather()

    def test_normal_response_returns_fresh_weather(self):
        result = self.fetch_with(FakeResponse(payload=kma_payload(NCST_ITEMS)))
        self.assertIsInstance(result, Weather)
        self.assertEqual(result.temperature, 21.5)
        self.assertEqual(result.humidity, 40)
        self.assertEqual(result.wind, 2.3)
        self.assertEqual(result.condition, "구름많음")
        self.assertFalse(result.stale)
        self.assertIsNone(result.note)

    def test_http_403_is_classified_as_auth_without_key(self):
        with self.assertRaises(KmaError) as ctx:
            self.fetch_with(FakeResponse(status_code=403, text=f"Forbidden {FAKE_KEY}"))
        self.assertEqual(ctx.exception.category, "auth")
        self.assertEqual(ctx.exception.status, 502)
        self.assertNotIn(FAKE_KEY, ctx.exception.message)

    def test_http_401_is_classified_as_auth(self):
        with self.assertRaises(KmaError) as ctx:
            self.fetch_with(FakeResponse(status_code=401))
        self.assertEqual(ctx.exception.category, "auth")

    def test_auth_result_code_is_classified_as_auth(self):
        # 공공데이터포털 resultCode 30 = 등록되지 않은 서비스키
        with self.assertRaises(KmaError) as ctx:
            self.fetch_with(FakeResponse(payload=kma_payload([], code="30", msg="SERVICE_KEY_IS_NOT_REGISTERED_ERROR")))
        self.assertEqual(ctx.exception.category, "auth")

    def test_timeout_is_classified_as_network(self):
        with self.assertRaises(KmaError) as ctx:
            self.fetch_with(requests.Timeout("read timed out"))
        self.assertEqual(ctx.exception.category, "network")

    def test_connection_error_is_classified_as_network(self):
        with self.assertRaises(KmaError) as ctx:
            self.fetch_with(requests.ConnectionError(f"failed to connect ?serviceKey={FAKE_KEY}"))
        self.assertEqual(ctx.exception.category, "network")
        self.assertNotIn(FAKE_KEY, ctx.exception.message)

    def test_non_json_body_is_classified_as_parse(self):
        with self.assertRaises(KmaError) as ctx:
            self.fetch_with(FakeResponse(status_code=200, payload=None, text="<html>"))
        self.assertEqual(ctx.exception.category, "parse")

    def test_missing_response_key_is_classified_as_parse(self):
        with self.assertRaises(KmaError) as ctx:
            self.fetch_with(FakeResponse(payload={"unexpected": 1}))
        self.assertEqual(ctx.exception.category, "parse")

    def test_missing_observation_category_is_classified_as_parse(self):
        items = [i for i in NCST_ITEMS if i["category"] != "T1H"]
        with self.assertRaises(KmaError) as ctx:
            self.fetch_with(FakeResponse(payload=kma_payload(items)))
        self.assertEqual(ctx.exception.category, "parse")

    def test_empty_items_string_does_not_crash(self):
        # KMA 는 자료가 없으면 items 를 "" 로 보낸다. 예전 코드는 AttributeError 로 터졌다.
        payload = {"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL_SERVICE"},
                                "body": {"items": ""}}}
        with self.assertRaises(KmaError) as ctx:
            self.fetch_with(FakeResponse(payload=payload))
        self.assertEqual(ctx.exception.category, "empty")

    def test_no_data_result_code_is_treated_as_empty(self):
        with self.assertRaises(KmaError) as ctx:
            self.fetch_with(FakeResponse(payload=kma_payload([], code="03", msg="NODATA_ERROR")))
        self.assertEqual(ctx.exception.category, "empty")

    def test_forecast_failure_degrades_sky_label_only(self):
        # 실황은 정상이고 예보만 403 이면 하늘상태만 '알 수 없음'이 된다.
        result = self.fetch_with(FakeResponse(payload=kma_payload(NCST_ITEMS)), fcst=FakeResponse(status_code=403))
        self.assertEqual(result.temperature, 21.5)
        self.assertEqual(result.condition, "알 수 없음")

    def test_missing_key_raises_config_error(self):
        with mock.patch.dict(os.environ, {"KMA_SERVICE_KEY": ""}), \
                mock.patch.object(weather, "ROOT", Path(self._tmp.name)):
            with self.assertRaises(KmaError) as ctx:
                weather.fetch_current_weather()
        self.assertEqual(ctx.exception.category, "config")


class WeatherEndpointTest(WeatherTestBase):
    """main.py: /api/weather 가 정상 응답·캐시 폴백·오류를 올바르게 돌려주는지 확인한다."""

    def call_endpoint(self, ncst=None, fcst=None):
        fcst = fcst or FakeResponse(payload=kma_payload(FCST_ITEMS))
        with mock.patch("backend.weather.requests.get", side_effect=route(ncst, fcst)):
            return main.weather()

    def test_normal_response_saves_row_and_is_not_stale(self):
        result = self.call_endpoint(ncst=FakeResponse(payload=kma_payload(NCST_ITEMS)))
        self.assertFalse(result.stale)
        self.assertIsNone(result.note)
        self.assertEqual(result.temperature, 21.5)
        self.assertEqual(self.row_count(), 1)
        self.assertEqual(result.hourly, [21.5])

    def test_403_with_cache_returns_stale_cached_value(self):
        self.seed_cache(timestamp="2026-12-10T10:00:00+09:00", temperature=5.0, condition="맑음")
        before = self.row_count()
        result = self.call_endpoint(ncst=FakeResponse(status_code=403))

        self.assertTrue(result.stale)
        self.assertIn("인증", result.note)
        self.assertEqual(result.temperature, 5.0)
        self.assertEqual(result.condition, "맑음")
        # 오래된 값은 실제 관측 시각을 그대로 드러낸다 (현재 시각으로 바꾸지 않는다).
        self.assertEqual(result.observed_at, datetime(2026, 12, 10, 10, 0, tzinfo=KST))
        # 습도·풍속은 캐시에 없으므로 알 수 없음 값을 쓴다.
        self.assertEqual(result.humidity, weather.UNKNOWN_HUMIDITY)
        self.assertEqual(result.wind, weather.UNKNOWN_WIND)
        # 폴백 응답은 DB 에 다시 저장하지 않는다.
        self.assertEqual(self.row_count(), before)

    def test_timeout_with_cache_returns_stale_network_note(self):
        self.seed_cache()
        result = self.call_endpoint(ncst=requests.Timeout("slow"))
        self.assertTrue(result.stale)
        self.assertIn("연결 실패", result.note)

    def test_parse_error_with_cache_falls_back(self):
        self.seed_cache()
        result = self.call_endpoint(ncst=FakeResponse(payload={"bad": True}))
        self.assertTrue(result.stale)
        self.assertIn("응답 오류", result.note)

    def test_error_without_cache_returns_original_status(self):
        from fastapi import HTTPException

        with self.assertRaises(HTTPException) as ctx:
            self.call_endpoint(ncst=FakeResponse(status_code=403))
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertNotIn(FAKE_KEY, str(ctx.exception.detail))

    def test_fallback_response_keeps_original_schema_fields(self):
        self.seed_cache()
        result = self.call_endpoint(ncst=FakeResponse(status_code=403))
        keys = set(result.model_dump().keys())
        for field in ("location", "observed_at", "temperature", "humidity", "wind", "condition", "hourly"):
            self.assertIn(field, keys)
        # 추가 필드만 늘었는지 확인
        self.assertEqual(keys - {"location", "observed_at", "temperature", "humidity", "wind",
                                 "condition", "hourly", "stale", "note"}, set())

    def test_logs_endpoint_schema_unchanged(self):
        self.seed_cache()
        rows = main.read_weather_logs(limit=5)
        self.assertEqual(len(rows), 1)
        self.assertEqual(set(rows[0].keys()), {"id", "temperature", "condition", "timestamp"})


if __name__ == "__main__":
    unittest.main()
