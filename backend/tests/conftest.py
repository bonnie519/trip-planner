"""L0 单测公共设施: 全部离线, 不依赖网络/LLM/高德 MCP。

设计原则(与 IMPROVEMENTS.md §4 一致):
- 断言结构, 不断言文案;
- 每个"能力"测试都配一条"机制关掉就应该变红"的反证;
- 不 mock 掉被测逻辑本身(只替换外部 IO: 高德 REST / LLM Agent)。
"""

import os
import sys
from pathlib import Path

# 段间限速在测试里必须为 0, 否则 18 段就要空转 18 秒
os.environ.setdefault("ROUTE_THROTTLE_SECONDS", "0")

# 单测必须能在"零配置"环境下跑起来(CI / 新 clone 都没有 .env):
# AmapService.__init__ 与 get_settings() 会在 Key 为空时直接 ValueError。
# 这里填的全是假值, 测试里所有外部 IO 都被 monkeypatch 掉, 不会真的发出去。
for _k, _v in {
    "AMAP_API_KEY": "test-amap-web-service-key",
    "LLM_API_KEY": "sk-test-llm-key",
    "UNSPLASH_ACCESS_KEY": "test-unsplash-access-key",
    "UNSPLASH_SECRET_KEY": "test-unsplash-secret-key",
}.items():
    os.environ.setdefault(_k, _v)

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest  # noqa: E402

from app.agents.trip_planner_agent import MultiAgentTripPlanner  # noqa: E402
from app.models.schemas import Location, TripRequest  # noqa: E402


class FakeAmapService:
    """高德服务的可编程替身(只实现被测代码用到的方法)"""

    def __init__(
        self,
        distance: float = 3000.0,
        fail_routes: bool = False,
        weather=None,
        weather_by_city=None,
    ):
        self.distance = distance
        self.fail_routes = fail_routes
        self._weather = weather or []
        self._weather_by_city = weather_by_city or {}
        self.route_calls = []
        self.geocode_calls = []
        self.weather_calls = []

    # ---- 路线 ----
    def plan_route_by_coordinates(self, origin, destination, route_type="walking", city=None):
        self.route_calls.append({"route_type": route_type, "city": city})
        if self.fail_routes:
            raise RuntimeError("amap route unavailable")
        speed = {"walking": 1.2, "transit": 5.5, "driving": 8.3}.get(route_type, 5.5)
        info = {
            "distance": self.distance,
            "duration": int(self.distance / speed),
            "cost": 2.0 if route_type == "transit" else 0.0,
            "description": f"fake {route_type}",
            "transfer_details": None,
            "steps": [{"type": "bus", "name": "1路"}] if route_type == "transit" else [],
        }
        return info

    # ---- 天气 ----
    def get_weather(self, city):
        self.weather_calls.append(city)
        if self._weather_by_city:
            return list(self._weather_by_city.get(city, []))
        return list(self._weather)

    # ---- 地理编码 / POI ----
    def geocode(self, address, city=None):
        self.geocode_calls.append({"address": address, "city": city})
        # 城市不同 -> 坐标不同, 用于检测"请求态串台"
        base = {"北京": 116.4, "上海": 121.4, "广州": 113.2}.get(city, 100.0)
        return Location(longitude=base, latitude=39.9)

    def get_poi_detail(self, poi_id):
        return None

    def search_around_raw(self, location, keywords="", radius=2000):
        return []


def make_planner(amap_service=None, **attrs) -> MultiAgentTripPlanner:
    """绕过 __init__(不启动 Agent/MCP), 只装配被测方法需要的最小依赖"""
    planner = MultiAgentTripPlanner.__new__(MultiAgentTripPlanner)
    planner.amap_service = amap_service or FakeAmapService()
    planner._throttle = lambda: None  # 单测跳过节流
    for key, value in attrs.items():
        setattr(planner, key, value)
    return planner


@pytest.fixture
def amap():
    return FakeAmapService()


@pytest.fixture
def planner(amap):
    return make_planner(amap)


@pytest.fixture
def trip_request():
    return TripRequest(
        city="北京",
        start_date="2025-06-01",
        end_date="2025-06-03",
        travel_days=3,
        transportation="公共交通",
        accommodation="经济型酒店",
        preferences=["历史文化"],
        free_text_input="",
        arrival_time="09:00",
        departure_time="18:00",
    )


def attraction_node(name: str, lng: float, lat: float, **extra):
    node = {
        "type": "attraction",
        "name": name,
        "address": f"{name}地址",
        "location": {"longitude": lng, "latitude": lat},
        "visit_duration": 120,
        "description": f"{name}描述",
    }
    node.update(extra)
    return node


def day_data(nodes=None, day_index=0, date="2025-06-01", hotel=None, **extra):
    data = {
        "date": date,
        "day_index": day_index,
        "description": "测试日",
        "transportation": "公共交通",
        "accommodation": "经济型酒店",
        "nodes": nodes if nodes is not None else [
            attraction_node("景点A", 116.40, 39.90),
            attraction_node("景点B", 116.45, 39.92),
        ],
        "hotel": hotel if hotel is not None else {
            "name": "测试酒店",
            "address": "酒店地址",
            "location": {"longitude": 116.30, "latitude": 39.85},
        },
    }
    data.update(extra)
    return data
