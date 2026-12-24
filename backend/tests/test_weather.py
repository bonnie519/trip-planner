"""天气链路: get_weather 真的解析 REST 结果 + resolve_weather 的来源/降级可见

背景(IMPROVEMENTS.md P0-3): 原 `get_weather()` 直接 `return []`, 真正能用的实现躺在
从未被调用的 `get_weather1()` 里 —— 于是"确定性天气"从未生效, 且没人发现。
所以这里对"机制是否存在"和"失败时是否诚实"都做了断言。
"""

import pytest

from app.models.schemas import WeatherInfo
from app.services.amap_service import AmapService
from app.services.weather import (
    SOURCE_AGENT,
    SOURCE_AMAP,
    SOURCE_NONE,
    AmapWeatherProvider,
    resolve_weather,
)


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


FORECAST_PAYLOAD = {
    "status": "1",
    "info": "OK",
    "forecasts": [{
        "city": "北京市",
        "casts": [
            {
                "date": "2025-06-01",
                "dayweather": "晴",
                "nightweather": "多云",
                "daytemp": "28",
                "nighttemp": "18",
                "daywind": "南",
                "daypower": "1-3",
            },
            {
                "date": "2025-06-02",
                "dayweather": "雷阵雨",
                "nightweather": "小雨",
                "daytemp": "24",
                "nighttemp": "17",
                "daywind": "东",
                "daypower": "3-4",
            },
        ],
    }],
}

LIVE_PAYLOAD = {
    "status": "1",
    "info": "OK",
    "lives": [{
        "reporttime": "2025-06-01 10:00:00",
        "weather": "小雨",
        "temperature": "19",
        "winddirection": "北",
        "windpower": "≤3",
    }],
}


def raw_service():
    """不跑 __init__(不启动 MCP 子进程), 只测 get_weather 的解析逻辑"""
    return AmapService.__new__(AmapService)


class TestGetWeatherParsesRestPayload:
    def test_forecast_is_parsed_not_dropped(self, monkeypatch):
        monkeypatch.setattr(
            "app.services.amap_service.requests.get",
            lambda *a, **k: FakeResponse(FORECAST_PAYLOAD),
        )
        weather = raw_service().get_weather("北京")
        assert len(weather) == 2  # 反证: 原实现这里恒为 []
        assert isinstance(weather[0], WeatherInfo)
        assert weather[0].date == "2025-06-01"
        assert weather[0].day_weather == "晴"
        assert weather[0].day_temp == 28
        assert weather[1].day_weather == "雷阵雨"

    def test_live_payload_is_fallback(self, monkeypatch):
        monkeypatch.setattr(
            "app.services.amap_service.requests.get",
            lambda *a, **k: FakeResponse(LIVE_PAYLOAD),
        )
        weather = raw_service().get_weather("北京")
        assert len(weather) == 1
        assert weather[0].date == "2025-06-01"
        assert weather[0].day_weather == "小雨"

    def test_status_error_returns_empty(self, monkeypatch):
        monkeypatch.setattr(
            "app.services.amap_service.requests.get",
            lambda *a, **k: FakeResponse({"status": "0", "info": "INVALID_USER_KEY"}),
        )
        assert raw_service().get_weather("北京") == []

    def test_network_exception_propagates_to_caller(self, monkeypatch):
        def boom(*a, **k):
            raise ConnectionError("network down")

        monkeypatch.setattr("app.services.amap_service.requests.get", boom)
        # get_weather 自身把异常交给上层(weather.resolve_weather 兜住), 这里断言"不会静默返回缓存"
        with pytest.raises(ConnectionError):
            raw_service().get_weather("北京")

    def test_missing_key_raises(self, monkeypatch):
        from app.config import settings

        monkeypatch.setattr(settings, "amap_api_key", "")
        with pytest.raises(ValueError):
            raw_service().get_weather("北京")

    def test_get_weather1_no_longer_exists(self):
        # 反证: 曾经"能用的那份实现"藏在 get_weather1 里且从未被调用
        assert not hasattr(AmapService, "get_weather1")


class StubProvider:
    def __init__(self, items=None, raises=False):
        self.items = items or []
        self.raises = raises
        self.calls = []

    def fetch(self, city):
        self.calls.append(city)
        if self.raises:
            raise RuntimeError("boom")
        return self.items


class TestResolveWeather:
    def test_amap_wins_over_agent(self):
        item = WeatherInfo(date="2025-06-01", day_weather="晴")
        res = resolve_weather(StubProvider([item]), "北京", agent_weather=[{"date": "2025-06-01", "day_weather": "编的"}])
        assert res.source == SOURCE_AMAP
        assert res.items[0].day_weather == "晴"
        assert res.notices == []
        assert res.degraded is False

    def test_falls_back_to_agent_with_visible_notice(self):
        res = resolve_weather(
            StubProvider([]),
            "北京",
            agent_weather=[{"date": "2025-06-01", "day_weather": "多云", "night_weather": "晴"}],
        )
        assert res.source == SOURCE_AGENT
        assert res.items[0].day_weather == "多云"
        assert res.notices and "高德" in res.notices[0]
        assert res.degraded is True

    def test_none_when_everything_empty(self):
        res = resolve_weather(StubProvider([]), "北京", agent_weather=[])
        assert res.source == SOURCE_NONE
        assert res.items == []
        assert res.degraded is True
        assert any("天气" in n for n in res.notices)

    def test_provider_exception_is_swallowed(self):
        res = resolve_weather(StubProvider(raises=True), "北京")
        assert res.source == SOURCE_NONE

    def test_agent_payload_with_garbage_entries_is_dropped(self):
        res = resolve_weather(None, "北京", agent_weather=[{"bad": "shape"}, "junk", {"date": "2025-06-01"}])
        assert len(res.items) == 1
        assert res.source == SOURCE_AGENT

    def test_no_provider_uses_agent(self):
        res = resolve_weather(None, "北京", agent_weather=[{"date": "2025-06-01", "day_weather": "晴"}])
        assert res.source == SOURCE_AGENT

    def test_as_dicts_is_json_ready(self):
        res = resolve_weather(StubProvider([WeatherInfo(date="2025-06-01", day_weather="晴")]), "北京")
        payload = res.as_dicts()
        assert isinstance(payload[0], dict)
        assert payload[0]["day_weather"] == "晴"


class TestAmapWeatherProvider:
    def test_wraps_service(self):
        class Svc:
            def __init__(self):
                self.called = []

            def get_weather(self, city):
                self.called.append(city)
                return [WeatherInfo(date="2025-06-01", day_weather="晴")]

        svc = Svc()
        items = AmapWeatherProvider(svc).fetch("北京")
        assert svc.called == ["北京"]
        assert len(items) == 1

    def test_service_exception_returns_empty(self):
        class Svc:
            def get_weather(self, city):
                raise RuntimeError("down")

        assert AmapWeatherProvider(Svc()).fetch("北京") == []
