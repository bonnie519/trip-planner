"""端到端冒烟: 用假 Agent 跑通四层流水线(不联网, 不调 LLM)

目的: 保证"请求态显式化 / 天气解析 / 降级"这些重构没有把主流程改坏 ——
Agent 边界(`_collect_*` / `_run_layer2`)用桩替换, Layer 3/4 与天气解析用真实实现。
"""

import json

import pytest

from app.agents.context import DEGRADE_ROUTE_FAILED
from app.models.schemas import TripPlan

from conftest import FakeAmapService, make_planner


ATTRACTIONS = [
    {"name": "故宫", "address": "景山前街4号", "location": {"longitude": 116.397, "latitude": 39.918},
     "visit_duration": 180, "description": "明清皇宫", "ticket_price": 60},
    {"name": "天坛", "address": "天坛路甲1号", "location": {"longitude": 116.410, "latitude": 39.882},
     "visit_duration": 120, "description": "祭天建筑", "ticket_price": 15},
    {"name": "颐和园", "address": "新建宫门路19号", "location": {"longitude": 116.273, "latitude": 39.999},
     "visit_duration": 180, "description": "皇家园林", "ticket_price": 30},
]

HOTELS = [
    {"name": "前门客栈", "address": "前门大街", "location": {"longitude": 116.397, "latitude": 39.899},
     "price_range": "300-500", "estimated_cost": 400},
]

SKELETON = {
    "overall_suggestions": "按区域就近安排, 减少折返。",
    "days": [
        {
            "date": "2025-06-01",
            "day_index": 0,
            "description": "故宫 + 天坛",
            "transportation": "公共交通",
            "accommodation": "经济型酒店",
            "hotel": {"name": "前门客栈", "address": "前门大街",
                      "location": {"longitude": 116.397, "latitude": 39.899}},
            "nodes": [
                {"type": "attraction", "name": "故宫", "address": "景山前街4号",
                 "location": {"longitude": 116.397, "latitude": 39.918},
                 "visit_duration": 180, "description": "明清皇宫", "ticket_price": 60},
                {"type": "meal", "meal_type": "lunch", "name": "午餐",
                 "address": "王府井", "location": {"longitude": 116.411, "latitude": 39.915},
                 "estimated_cost": 60},
                {"type": "attraction", "name": "天坛", "address": "天坛路甲1号",
                 "location": {"longitude": 116.410, "latitude": 39.882},
                 "visit_duration": 120, "description": "祭天建筑", "ticket_price": 15},
            ],
        }
    ],
}


def build_planner(amap=None):
    amap = amap or FakeAmapService(
        weather=[{"date": "2025-06-01", "day_weather": "晴", "night_weather": "多云",
                  "day_temp": "28", "night_temp": "18"}]
    )
    planner = make_planner(amap)
    planner._collect_attractions_and_weather = lambda request: {
        "attractions": json.dumps(ATTRACTIONS, ensure_ascii=False),
        "weather": "[]",
    }
    planner._collect_hotels = lambda request, attractions: json.dumps(HOTELS, ensure_ascii=False)
    planner._run_layer2 = lambda request, candidates: json.loads(json.dumps(SKELETON))
    planner._collect_restaurants_for_skeleton = lambda skeleton, request, weather: []
    planner._merge_restaurants = lambda skeleton, restaurants: skeleton
    return planner, amap


class ProgressRecorder:
    def __init__(self):
        self.events = []

    def __call__(self, percent, status):
        self.events.append((percent, status))

    @property
    def percents(self):
        return [p for p, _ in self.events]


class TestHappyPath:
    def test_plan_has_days_routes_budget_and_weather(self, trip_request):
        planner, amap = build_planner()
        progress = ProgressRecorder()
        plan = planner.plan_trip(trip_request, progress_callback=progress)

        assert isinstance(plan, TripPlan)
        assert plan.degraded is False
        assert plan.notices == []
        assert len(plan.days) == 1
        day = plan.days[0]
        assert [a.name for a in day.attractions] == ["故宫", "天坛"]
        assert day.routes, "Layer3 必须产出路线"
        moving = [r for r in day.routes if r.route_type not in ("arrival", "departure")]
        assert moving and all(r.distance > 0 for r in moving)
        assert plan.budget.total_attractions == 75
        assert plan.budget.total > 0

    def test_weather_comes_from_amap(self, trip_request):
        planner, amap = build_planner()
        plan = planner.plan_trip(trip_request)
        assert plan.weather_source == "amap"
        assert plan.weather_info[0].day_weather == "晴"
        assert amap.weather_calls == ["北京"]

    def test_progress_reaches_100(self, trip_request):
        planner, _ = build_planner()
        progress = ProgressRecorder()
        planner.plan_trip(trip_request, progress_callback=progress)
        assert progress.percents[0] > 0
        assert progress.percents[-1] == 100
        assert progress.percents == sorted(progress.percents)

    def test_no_request_state_left_on_singleton(self, trip_request):
        planner, _ = build_planner()
        planner.plan_trip(trip_request)
        assert not hasattr(planner, "_current_city")
        assert not hasattr(planner, "_last_weather")

    def test_second_request_does_not_reuse_first_weather(self, trip_request):
        amap = FakeAmapService(weather_by_city={
            "北京": [{"date": "2025-06-01", "day_weather": "晴"}],
            "上海": [{"date": "2025-06-01", "day_weather": "雨"}],
        })
        planner, _ = build_planner(amap)
        first = planner.plan_trip(trip_request)
        second = planner.plan_trip(trip_request.model_copy(update={"city": "上海"}))
        assert first.weather_info[0].day_weather == "晴"
        assert second.weather_info[0].day_weather == "雨"


class TestDegradedPath:
    def test_planner_exception_returns_honest_degraded_plan(self, trip_request):
        planner, amap = build_planner()
        amap.fail_routes = True

        def boom(request, candidates):
            raise ValueError("layer2 down")

        planner._run_layer2 = boom
        progress = ProgressRecorder()
        plan = planner.plan_trip(trip_request, progress_callback=progress)

        assert plan.days == []
        assert plan.degraded is True
        assert plan.degradation_reason == "planner_failed"
        assert plan.notices
        assert progress.percents[-1] == 100

    def test_route_failure_degrades_but_still_returns_plan(self, trip_request):
        planner, amap = build_planner(FakeAmapService(
            fail_routes=True,
            weather=[{"date": "2025-06-01", "day_weather": "晴"}],
        ))
        plan = planner.plan_trip(trip_request)
        assert plan.days, "路线失败但行程结构仍应保留"
        assert plan.degraded is True
        assert plan.degradation_reason == DEGRADE_ROUTE_FAILED
        assert any("估算" in n for n in plan.notices)

    def test_weather_missing_is_flagged(self, trip_request):
        planner, _ = build_planner(FakeAmapService(weather=[]))
        plan = planner.plan_trip(trip_request)
        assert plan.weather_source == "none"
        assert plan.degraded is True
        assert plan.weather_info == []


class TestReplanKeepsContext:
    def test_edit_mode_still_assembles_with_weather(self, trip_request):
        from app.models.schemas import ReplanRequest

        planner, amap = build_planner()
        plan = planner.plan_trip(trip_request)
        assert plan.weather_source == "amap"

        # 编辑行程模式: 顺序未变且无占位路线 -> 直接返回原计划(不重算)
        replanned = planner.replan_trip(ReplanRequest(trip_plan=plan, feedback="保持", mode="edit"))
        assert isinstance(replanned, TripPlan)
        assert len(replanned.days) == len(plan.days)

    def test_replan_does_not_leak_state(self, trip_request):
        planner, _ = build_planner()
        planner.plan_trip(trip_request)
        assert not hasattr(planner, "_current_city")
