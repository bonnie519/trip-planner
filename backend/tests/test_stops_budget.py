"""停靠点重建 / 预算 / 天气判定 / 交通方式解析"""

import pytest

from app.agents.utils import (
    compute_budget,
    estimate_taxi_cost,
    extract_day_stop_sequence,
    extract_route_attraction_names,
    haversine_meters,
    has_direct_transit,
    is_rainy,
    is_self_drive,
    make_arrival_segment,
    make_departure_segment,
    normalize_start_day,
    rebuild_stops,
    resolve_route_type,
)
from app.models.schemas import (
    Attraction,
    Budget,
    DayPlan,
    Hotel,
    Location,
    Meal,
    ReplanRequest,
    RouteSegment,
    TripPlan,
)


def loc(lng=116.4, lat=39.9):
    return Location(longitude=lng, latitude=lat)


def make_day(attractions=(), meals=(), routes=(), hotel=None, day_index=0):
    return DayPlan(
        date="2025-06-01",
        day_index=day_index,
        description="d",
        transportation="公共交通",
        accommodation="经济型",
        hotel=hotel,
        attractions=list(attractions),
        meals=list(meals),
        routes=list(routes),
    )


def attr(name, lng=116.4, lat=39.9, price=0):
    return Attraction(
        name=name,
        address=f"{name}地址",
        location=loc(lng, lat),
        visit_duration=120,
        description="d",
        ticket_price=price,
    )


def meal(name, mtype="lunch", cost=0, location=None):
    return Meal(type=mtype, name=name, location=location, estimated_cost=cost)


def segment(from_name, to_name, route_type="transit", distance=1000, duration=600, cost=0):
    return RouteSegment(
        from_name=from_name,
        to_name=to_name,
        from_location=loc(),
        to_location=loc(),
        route_type=route_type,
        distance=distance,
        duration=duration,
        cost=cost,
    )


class TestHaversine:
    def test_same_point_is_zero(self):
        assert haversine_meters(116.4, 39.9, 116.4, 39.9) == pytest.approx(0, abs=0.01)

    def test_known_distance_beijing_to_shanghai(self):
        # 北京(116.4,39.9) -> 上海(121.47,31.23) 约 1067 km
        km = haversine_meters(116.4, 39.9, 121.47, 31.23) / 1000
        assert 1050 < km < 1090

    def test_symmetry(self):
        a = haversine_meters(116.4, 39.9, 116.5, 40.0)
        b = haversine_meters(116.5, 40.0, 116.4, 39.9)
        assert a == pytest.approx(b, rel=1e-9)


class TestTaxiCost:
    @pytest.mark.parametrize("meters,expected", [
        (0, 13.0),
        (1500, 13.0),
        (3000, 13.0),
        (5000, pytest.approx(13.0 + 2 * 2.3)),
    ])
    def test_taxi_cost(self, meters, expected):
        assert estimate_taxi_cost(meters) == expected

    def test_handles_none(self):
        assert estimate_taxi_cost(None) == 13.0


class TestTransportVocabulary:
    @pytest.mark.parametrize("text,expected", [
        ("自驾", True),
        ("驾车出行", True),
        ("driving", True),
        ("公共交通", False),
        ("", False),
        (None, False),
    ])
    def test_is_self_drive(self, text, expected):
        assert is_self_drive(text) is expected

    @pytest.mark.parametrize("text,expected", [
        ("步行", "walking"),
        ("walk", "walking"),
        ("自驾", "driving"),
        ("打车", "driving"),
        ("公共交通", "transit"),
        ("地铁+公交", "transit"),
        ("", "transit"),
    ])
    def test_resolve_route_type(self, text, expected):
        assert resolve_route_type(text) == expected

    def test_has_direct_transit(self):
        assert has_direct_transit({"steps": [{"type": "bus"}]}) is True
        assert has_direct_transit({"steps": [{"type": "bus"}, {"type": "subway"}]}) is False
        assert has_direct_transit({"steps": [{"type": "walking"}]}) is False
        assert has_direct_transit({}) is False


class TestIsRainy:
    @pytest.mark.parametrize("weather,expected", [
        ("雨", True), ("雪", True), ("雷阵雨", True), ("霾", True), ("晴", False), ("多云", False),
    ])
    def test_day_or_night_keyword(self, weather, expected):
        data = [{"date": "2025-06-01", "day_weather": weather, "night_weather": "晴"}]
        assert is_rainy(data, "2025-06-01") is expected

    def test_night_weather_counts(self):
        data = [{"date": "2025-06-01", "day_weather": "晴", "night_weather": "小雨"}]
        assert is_rainy(data, "2025-06-01") is True

    def test_other_date_ignored(self):
        data = [{"date": "2025-06-02", "day_weather": "雨", "night_weather": "雨"}]
        assert is_rainy(data, "2025-06-01") is False

    def test_empty_weather(self):
        assert is_rainy([], "2025-06-01") is False


class TestStopSequence:
    def test_sequence_includes_hotel_start_and_end(self):
        hotel = Hotel(name="酒店", location=loc())
        day = make_day(
            attractions=[attr("A"), attr("B")],
            meals=[meal("午餐", location=loc())],
            routes=[
                segment("酒店", "A"),
                segment("A", "午餐"),
                segment("午餐", "B"),
                segment("B", "酒店"),
            ],
            hotel=hotel,
        )
        stops = extract_day_stop_sequence(day)
        assert [s["name"] for s in stops] == ["酒店", "A", "午餐", "B", "酒店"]
        assert [s["kind"] for s in stops] == ["hotel", "attraction", "meal", "attraction", "hotel"]

    def test_arrival_and_departure_segments_are_skipped(self):
        day = make_day(
            attractions=[attr("A"), attr("B")],
            routes=[
                segment("到达点", "A", route_type="arrival"),
                segment("A", "B"),
                segment("B", "离开点", route_type="departure"),
            ],
        )
        assert [s["name"] for s in extract_day_stop_sequence(day)] == ["A", "B"]

    def test_route_attraction_names_filters_hotel_and_meal(self):
        hotel = Hotel(name="酒店", location=loc())
        day = make_day(
            attractions=[attr("A"), attr("B")],
            meals=[meal("午餐", location=loc())],
            routes=[
                segment("酒店", "A"),
                segment("A", "午餐"),
                segment("午餐", "B"),
                segment("B", "酒店"),
            ],
            hotel=hotel,
        )
        assert extract_route_attraction_names(day) == ["A", "B"]

    def test_empty_routes(self):
        assert extract_day_stop_sequence(make_day()) == []


class TestRebuildStops:
    def test_keeps_hotel_start_and_end(self):
        hotel = Hotel(name="酒店", location=loc())
        day = make_day(
            attractions=[attr("A"), attr("B")],
            routes=[segment("酒店", "A"), segment("A", "B"), segment("B", "酒店")],
            hotel=hotel,
        )
        day.attractions = [attr("B"), attr("A")]  # 用户手动换序
        names = [s["name"] for s in rebuild_stops(day)]
        assert names == ["酒店", "B", "A", "酒店"]

    def test_meal_anchor_follows_attraction_count(self):
        hotel = Hotel(name="酒店", location=loc())
        day = make_day(
            attractions=[attr("A"), attr("B")],
            meals=[meal("午餐", location=loc())],
            routes=[segment("酒店", "A"), segment("A", "午餐"), segment("午餐", "B"), segment("B", "酒店")],
            hotel=hotel,
        )
        day.attractions = [attr("A")]
        assert [s["name"] for s in rebuild_stops(day)] == ["酒店", "A", "午餐", "酒店"]

    def test_without_hotel_returns_attractions_only(self):
        day = make_day(attractions=[attr("A"), attr("B")])
        assert [s["name"] for s in rebuild_stops(day)] == ["A", "B"]


class TestBufferSegments:
    def test_arrival_segment_reserves_two_hours(self):
        seg = make_arrival_segment({"name": "A", "address": "addr"})
        assert seg.route_type == "arrival"
        assert seg.duration == 7200
        assert seg.to_name == "A"

    def test_departure_segment_reserves_two_hours(self):
        seg = make_departure_segment({"name": "B", "address": "addr"})
        assert seg.route_type == "departure"
        assert seg.duration == 7200
        assert seg.from_name == "B"

    def test_missing_stop_falls_back_to_placeholder_name(self):
        assert make_arrival_segment(None).to_name == "首站"
        assert make_departure_segment(None).from_name == "末站"


class TestComputeBudget:
    def test_sums_all_categories(self):
        day = make_day(
            attractions=[attr("A", price=60), attr("B", price=40)],
            meals=[meal("午餐", cost=80), meal("晚餐", cost=120)],
            hotel=None,
            routes=[segment("A", "B", cost=10)],
        )
        day.hotel = Hotel(name="酒店", estimated_cost=400)
        budget = compute_budget([day])
        assert budget.total_attractions == 100
        assert budget.total_meals == 200
        assert budget.total_hotels == 400
        assert budget.total_transportation == 10
        assert budget.total == 710

    def test_driving_without_cost_uses_fuel_estimate(self):
        day = make_day(routes=[segment("A", "B", route_type="driving", distance=10000, cost=0)])
        budget = compute_budget([day])
        assert budget.total_transportation == 12  # 10km * 1.2

    def test_empty_plan_is_zero(self):
        assert compute_budget([]) == Budget()


class TestNormalizeStartDay:
    def test_clamps_and_defaults(self):
        plan = TripPlan(
            city="北京", start_date="2025-06-01", end_date="2025-06-03",
            days=[make_day(day_index=i) for i in range(3)],
            overall_suggestions="s",
        )
        assert normalize_start_day(ReplanRequest(trip_plan=plan, feedback="x"), plan) == 0
        assert normalize_start_day(
            ReplanRequest(trip_plan=plan, feedback="x", current_day_index=99), plan
        ) == 2
        assert normalize_start_day(
            ReplanRequest(trip_plan=plan, feedback="x", current_day_index=-5), plan
        ) == 0

    def test_single_day_plan_returns_zero(self):
        plan = TripPlan(
            city="北京", start_date="2025-06-01", end_date="2025-06-01",
            days=[make_day(day_index=0)], overall_suggestions="s",
        )
        assert normalize_start_day(
            ReplanRequest(trip_plan=plan, feedback="x", current_day_index=3), plan
        ) == 0
