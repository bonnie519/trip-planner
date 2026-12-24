"""降级诚实化: 失败必须留下可断言的痕迹, 而不是"看起来正常"

对应 IMPROVEMENTS.md P0-4 / P1-4 的验收:
- 规划失败 → 不再编造景点, 而是 `degraded=True` + `days=[]` + `notices`;
- 路线失败 → 用 haversine 估算且标注"估算值", 绝不输出 0/0/0 的"完美路段";
- 天气不可用 → `weather_source="none"` 且带提示;
- 预算 → 降级路段也要计入交通费用(不能静默少算)。
"""

import pytest

from app.agents.context import (
    DEGRADE_PLANNER_FAILED,
    DEGRADE_ROUTE_FAILED,
    DEGRADE_WEATHER_UNAVAILABLE,
    PlanContext,
)
from app.agents.utils import haversine_meters
from app.models.schemas import TripPlan

from conftest import FakeAmapService, attraction_node, day_data, make_planner


def loc_of(planner, name="A"):
    return {"name": name, "address": "addr", "location": {"longitude": 116.5, "latitude": 39.9}}


class TestDegradedPlan:
    def test_does_not_fabricate_pois(self, planner, trip_request):
        plan = planner._degraded_plan(trip_request, DEGRADE_PLANNER_FAILED, RuntimeError("llm down"))
        assert plan.days == []                      # 反证: 原实现会造出 "北京景点1/2"
        assert plan.degraded is True
        assert plan.degradation_reason == DEGRADE_PLANNER_FAILED
        assert plan.weather_source == "none"
        assert plan.budget is None
        assert plan.notices and "生成失败" in plan.notices[0]

    def test_all_attraction_names_are_absent(self, planner, trip_request):
        plan = planner._degraded_plan(trip_request, DEGRADE_PLANNER_FAILED)
        names = [a.name for d in plan.days for a in d.attractions]
        assert names == []

    def test_error_detail_is_included(self, planner, trip_request):
        plan = planner._degraded_plan(trip_request, DEGRADE_PLANNER_FAILED, ValueError("bad json"))
        assert "ValueError" in plan.notices[0]

    def test_suggestion_is_honest(self, planner, trip_request):
        plan = planner._degraded_plan(trip_request, DEGRADE_PLANNER_FAILED)
        assert "抱歉" in plan.overall_suggestions

    def test_old_fallback_is_gone(self, planner):
        # 反证: 制造假数据的入口不能再存在
        assert not hasattr(planner, "_create_fallback_plan")


class TestEstimateSegment:
    def test_distance_comes_from_haversine(self, planner):
        ctx = PlanContext(city="北京")
        origin = {"name": "A", "address": "", "location": {"longitude": 116.40, "latitude": 39.90}}
        dest = {"name": "B", "address": "", "location": {"longitude": 116.50, "latitude": 40.00}}
        seg = planner._estimate_segment(origin, dest, "公共交通", ctx=ctx)
        expected = haversine_meters(116.40, 39.90, 116.50, 40.00)
        assert seg.distance == pytest.approx(expected, rel=1e-3)
        assert seg.distance > 0
        assert seg.duration > 0                     # 反证: 原实现是 0
        assert "估算" in (seg.note or "")
        assert "估算" in seg.description

    def test_marks_context_degraded(self, planner):
        ctx = PlanContext(city="北京")
        origin = {"name": "A", "location": {"longitude": 116.4, "latitude": 39.9}}
        dest = {"name": "B", "location": {"longitude": 116.5, "latitude": 40.0}}
        planner._estimate_segment(origin, dest, "公共交通", ctx=ctx, cause="timeout")
        assert ctx.degraded is True
        assert ctx.degradation_reason == DEGRADE_ROUTE_FAILED
        assert "timeout" in ctx.notices[0]

    @pytest.mark.parametrize("transportation,max_minutes", [
        ("步行", 200),
        ("公共交通", 60),
        ("打车", 40),
    ])
    def test_duration_respects_mode_speed(self, planner, transportation, max_minutes):
        origin = {"name": "A", "location": {"longitude": 116.40, "latitude": 39.90}}
        dest = {"name": "B", "location": {"longitude": 116.50, "latitude": 40.00}}
        seg = planner._estimate_segment(origin, dest, transportation)
        assert seg.duration <= max_minutes * 60

    def test_walking_costs_nothing(self, planner):
        origin = {"name": "A", "location": {"longitude": 116.40, "latitude": 39.90}}
        dest = {"name": "B", "location": {"longitude": 116.50, "latitude": 40.00}}
        seg = planner._estimate_segment(origin, dest, "步行")
        assert seg.cost == 0
        assert seg.route_type == "walking"

    def test_taxi_cost_is_estimated(self, planner):
        origin = {"name": "A", "location": {"longitude": 116.40, "latitude": 39.90}}
        dest = {"name": "B", "location": {"longitude": 116.60, "latitude": 40.00}}
        seg = planner._estimate_segment(origin, dest, "打车")
        assert seg.route_type == "taxi"
        assert seg.cost > 13

    def test_missing_coordinates_is_reported_not_hidden(self, planner):
        seg = planner._estimate_segment({"name": "A"}, {"name": "B"}, "公共交通")
        assert seg.distance == 0
        assert "缺少坐标" in seg.description
        assert "估算" in (seg.note or "")


class TestRouteFailureIsHonest:
    def _build(self, planner):
        nodes = [
            attraction_node("景点A", 116.40, 39.90),
            attraction_node("景点B", 116.50, 40.00),
        ]
        return day_data(nodes=nodes)

    def test_all_routes_degraded_when_amap_down(self):
        amap = FakeAmapService(fail_routes=True)
        planner = make_planner(amap)
        ctx = PlanContext(city="北京")
        with_plan = day_data(nodes=[attraction_node("景点A", 116.40, 39.90),
                                    attraction_node("景点B", 116.50, 40.00)])
        day_plans = planner._calculate_routes_for_days(
            [with_plan], city="北京", transportation="公共交通", total_days=1, ctx=ctx
        )
        routes = [r for d in day_plans for r in d.routes]
        assert routes
        assert all(r.distance > 0 for r in routes)
        assert all(r.duration > 0 for r in routes)
        assert all("估算" in (r.note or "") for r in routes)
        assert ctx.degraded is True
        assert ctx.degradation_reason == DEGRADE_ROUTE_FAILED

    def test_degraded_plan_keeps_notices_and_flag(self):
        amap = FakeAmapService(fail_routes=True)
        planner = make_planner(amap)
        ctx = PlanContext(city="北京")
        from app.models.schemas import TripRequest

        request = TripRequest(
            city="北京", start_date="2025-06-01", end_date="2025-06-01", travel_days=1,
            transportation="公共交通", accommodation="经济型酒店",
        )
        day_plans = planner._calculate_routes_for_days(
            [day_data(nodes=[attraction_node("A", 116.4, 39.9), attraction_node("B", 116.5, 40.0)])],
            city="北京", transportation="公共交通", total_days=1, ctx=ctx,
        )
        plan = planner._assemble_plan(day_plans, {"overall_suggestions": "s"}, request, ctx=ctx)
        assert plan.degraded is True
        assert plan.degradation_reason == DEGRADE_ROUTE_FAILED
        assert plan.notices
        # 降级路段也要进预算, 不能静默少算
        assert plan.budget.total_transportation > 0

    def test_healthy_route_has_no_notice(self):
        amap = FakeAmapService()
        planner = make_planner(amap)
        ctx = PlanContext(city="北京")
        day_plans = planner._calculate_routes_for_days(
            [day_data(nodes=[attraction_node("A", 116.4, 39.9), attraction_node("B", 116.5, 40.0)])],
            city="北京", transportation="公共交通", total_days=1, ctx=ctx,
        )
        routes = [r for d in day_plans for r in d.routes]
        assert routes and all(r.distance > 0 for r in routes)
        assert ctx.degraded is False
        assert ctx.notices == []


class TestWeatherDegradationVisible:
    def _assemble(self, planner, ctx, trip_request):
        day_plans = planner._calculate_routes_for_days(
            [day_data(nodes=[attraction_node("A", 116.4, 39.9), attraction_node("B", 116.5, 40.0)])],
            city="北京", transportation="公共交通", total_days=1, ctx=ctx,
        )
        return planner._assemble_plan(day_plans, {"overall_suggestions": "s"}, trip_request, ctx=ctx)

    def test_weather_source_is_propagated(self, planner, trip_request):
        ctx = PlanContext(city="北京")
        ctx.set_weather([{"date": "2025-06-01", "day_weather": "雨", "night_weather": "雨"}], "agent")
        plan = self._assemble(planner, ctx, trip_request)
        assert plan.weather_source == "agent"
        assert plan.weather_info[0].day_weather == "雨"

    def test_weather_unavailable_is_flagged(self, planner, trip_request):
        ctx = PlanContext(city="北京")
        ctx.add_notice("天气数据不可用", DEGRADE_WEATHER_UNAVAILABLE)
        plan = self._assemble(planner, ctx, trip_request)
        assert plan.weather_source == "none"
        assert plan.degraded is True
        assert plan.degradation_reason == DEGRADE_WEATHER_UNAVAILABLE

    def test_rainy_weather_changes_no_driving_rule(self, planner):
        """雨天规则依赖 ctx 天气: 有雨 -> 触发打车偏好分支; 无雨 -> 不触发"""
        from app.agents.utils import is_rainy

        ctx = PlanContext(city="北京")
        ctx.set_weather([{"date": "2025-06-01", "day_weather": "暴雨", "night_weather": "雨"}], "amap")
        assert is_rainy(planner._get_weather_list(ctx), "2025-06-01") is True
        assert planner._get_weather_list(PlanContext(city="北京")) == []


class TestPlanContext:
    def test_notices_are_deduplicated(self):
        ctx = PlanContext(city="北京")
        ctx.add_notice("同一句")
        ctx.add_notice("同一句")
        assert ctx.notices == ["同一句"]

    def test_reasons_are_ordered_and_deduplicated(self):
        ctx = PlanContext(city="北京")
        ctx.add_notice("w", DEGRADE_WEATHER_UNAVAILABLE)
        ctx.add_notice("r", DEGRADE_ROUTE_FAILED)
        ctx.add_notice("r2", DEGRADE_ROUTE_FAILED)
        assert ctx.degradation_reasons == [DEGRADE_WEATHER_UNAVAILABLE, DEGRADE_ROUTE_FAILED]
        assert ctx.degradation_reason == DEGRADE_WEATHER_UNAVAILABLE

    def test_no_degradation_by_default(self):
        ctx = PlanContext(city="北京")
        assert ctx.degraded is False
        assert ctx.degradation_reason is None
        assert ctx.notices == []

    def test_request_id_is_unique(self):
        assert PlanContext(city="北京").request_id != PlanContext(city="北京").request_id


class TestPlanSchemaDefaults:
    def test_trip_plan_defaults_are_healthy(self):
        plan = TripPlan(
            city="北京", start_date="2025-06-01", end_date="2025-06-01",
            days=[], overall_suggestions="s",
        )
        assert plan.degraded is False
        assert plan.degradation_reason is None
        assert plan.notices == []
        assert plan.weather_source == "none"

    def test_notices_are_independent_per_instance(self):
        a = TripPlan(city="A", start_date="2025-06-01", end_date="2025-06-01", days=[], overall_suggestions="s")
        b = TripPlan(city="B", start_date="2025-06-01", end_date="2025-06-01", days=[], overall_suggestions="s")
        a.notices.append("x")
        assert b.notices == []
