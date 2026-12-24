"""时间窗与餐次规则(纯函数): available_slots / day_window / meal_allowed / required_meals"""

import pytest

from app.agents.utils import (
    available_slots,
    day_window,
    ensure_required_meals,
    filter_and_order_nodes,
    meal_allowed,
    period_label,
    required_meals,
    slot_zh,
)


class TestAvailableSlots:
    def test_middle_day_is_full(self):
        assert available_slots(1, 3, "14:00", "10:00") == ["morning", "afternoon", "evening"]

    @pytest.mark.parametrize("arrival,expected", [
        ("08:00", ["morning", "afternoon", "evening"]),
        ("12:00", ["afternoon", "evening"]),
        ("14:30", ["afternoon", "evening"]),
        ("18:00", ["evening"]),
        ("23:30", ["evening"]),
        (None, ["morning", "afternoon", "evening"]),
    ])
    def test_first_day_trimmed_by_arrival(self, arrival, expected):
        assert available_slots(0, 3, arrival, None) == expected

    @pytest.mark.parametrize("departure,expected", [
        ("08:00", ["morning"]),
        ("11:59", ["morning"]),
        ("12:00", ["morning", "afternoon"]),
        ("19:00", ["morning", "afternoon"]),
        ("21:00", ["morning", "afternoon", "evening"]),
        (None, ["morning", "afternoon", "evening"]),
    ])
    def test_last_day_trimmed_by_departure(self, departure, expected):
        assert available_slots(2, 3, None, departure) == expected

    def test_single_day_trip_stacks_both_constraints(self):
        # 一天行程: 14:00 到达 + 10:00 离开 -> 首末日约束叠加后无时段, 兜底保留 morning
        assert available_slots(0, 1, "14:00", "10:00") == ["morning"]

    def test_single_day_trip_keeps_middle(self):
        assert available_slots(0, 1, "14:00", "21:00") == ["afternoon", "evening"]


class TestDayWindow:
    def test_default_full_day(self):
        assert day_window(1, 3, "10:00", "18:00") == (8.0, 21.0)

    def test_first_day_starts_at_arrival(self):
        assert day_window(0, 3, "14:00", None) == (14.0, 21.0)

    def test_last_day_ends_at_departure(self):
        assert day_window(2, 3, None, "10:00") == (8.0, 10.0)

    def test_single_day_applies_both(self):
        assert day_window(0, 1, "14:00", "20:00") == (14.0, 20.0)


class TestMealAllowed:
    @pytest.mark.parametrize("meal,start,end,expected", [
        ("breakfast", 8.0, 21.0, True),
        ("breakfast", 10.0, 21.0, False),
        ("lunch", 12.0, 21.0, True),
        ("lunch", 15.0, 21.0, False),
        ("lunch", 9.0, 12.0, False),   # 未跨过 12 点
        ("dinner", 18.0, 21.0, True),
        ("dinner", 19.5, 21.0, True),
        ("dinner", 20.0, 22.0, False),
        ("dinner", 10.0, 17.0, False),  # 未跨 18 点
        ("snack", 10.0, 17.0, True),
    ])
    def test_rules(self, meal, start, end, expected):
        assert meal_allowed(meal, start, end) is expected


class TestRequiredMeals:
    def test_full_day_needs_three_meals(self):
        assert required_meals(1, 3, None, None) == {"breakfast", "lunch", "dinner"}

    def test_arrival_day_evening_only_needs_dinner(self):
        assert required_meals(0, 3, "19:00", None) == {"dinner"}

    def test_arrival_day_morning_needs_all(self):
        assert required_meals(0, 3, "08:00", None) == {"breakfast", "lunch", "dinner"}

    def test_departure_day_morning_needs_breakfast(self):
        assert required_meals(2, 3, None, "10:00") == {"breakfast"}

    def test_departure_day_afternoon_needs_breakfast_lunch(self):
        assert required_meals(2, 3, None, "15:00") == {"breakfast", "lunch"}


class TestEnsureRequiredMeals:
    def test_fills_missing_meals(self):
        days = [{"day_index": 1, "nodes": [{"type": "attraction", "name": "A"}]}]
        out = ensure_required_meals(days, None, None, total_days=3)
        meals = [n["meal_type"] for n in out[0]["nodes"] if n["type"] == "meal"]
        assert meals == ["breakfast", "lunch", "dinner"]

    def test_does_not_duplicate_existing(self):
        days = [{"day_index": 1, "nodes": [
            {"type": "meal", "meal_type": "breakfast", "name": "B"},
            {"type": "meal", "meal_type": "lunch", "name": "L"},
            {"type": "meal", "meal_type": "dinner", "name": "D"},
        ]}]
        out = ensure_required_meals(days, None, None, total_days=3)
        assert len([n for n in out[0]["nodes"] if n["type"] == "meal"]) == 3

    def test_arrival_day_respects_window(self):
        days = [{"day_index": 0, "nodes": []}]
        out = ensure_required_meals(days, "19:00", None, total_days=2)
        assert [n["meal_type"] for n in out[0]["nodes"]] == ["dinner"]


class TestFilterAndOrderNodes:
    def test_drops_meal_outside_window(self):
        nodes = [
            {"type": "meal", "meal_type": "breakfast", "name": "B"},
            {"type": "attraction", "name": "A"},
        ]
        out = filter_and_order_nodes(nodes, 10.0, 21.0, ["morning", "afternoon", "evening"])
        assert [n["name"] for n in out] == ["A"]

    def test_meal_comes_before_attractions_in_same_slot(self):
        nodes = [
            {"type": "attraction", "name": "A1"},
            {"type": "meal", "meal_type": "lunch", "name": "L"},
            {"type": "attraction", "name": "A2"},
            {"type": "meal", "meal_type": "dinner", "name": "D"},
        ]
        out = filter_and_order_nodes(nodes, 8.0, 21.0, ["morning", "afternoon", "evening"])
        assert [n["name"] for n in out] == ["A1", "L", "A2", "D"]

    def test_ignores_non_dict_entries(self):
        out = filter_and_order_nodes(["bad", {"type": "attraction", "name": "A"}], 8.0, 21.0, ["morning"])
        assert [n["name"] for n in out] == ["A"]


class TestLabels:
    def test_period_label(self):
        assert period_label(9, "arrival") == "上午到达"
        assert period_label(15, "departure") == "下午离开"
        assert period_label(20, "arrival") == "晚上到达"
        assert period_label(None, "arrival") is None

    def test_slot_zh(self):
        assert slot_zh("morning") == "上午"
        assert slot_zh("unknown") == "unknown"
