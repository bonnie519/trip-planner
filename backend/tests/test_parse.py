"""LLM 输出解析 / 类型兜底(safe_int / safe_float / to_location)"""

import pytest

from app.agents.utils import (
    extract_json_array,
    extract_json_object,
    parse_hour,
    safe_float,
    safe_int,
    to_location,
)


class TestExtractJsonObject:
    @pytest.mark.parametrize("text", [
        '{"a": 1}',
        '```json\n{"a": 1}\n```',
        '这是结果:\n{"a": 1}\n以上。',
        '```\n{"a": 1}\n```',
        '  {"a": 1}  ',
    ])
    def test_extracts_from_common_wrappers(self, text):
        assert extract_json_object(text) == {"a": 1}

    @pytest.mark.parametrize("text", ["", None, "no json here", "{broken", "[1,2,3]"])
    def test_returns_empty_dict_on_garbage(self, text):
        assert extract_json_object(text) == {}

    def test_nested_braces_are_kept(self):
        out = extract_json_object('前言 {"days": [{"day_index": 0}]} 后记')
        assert out["days"][0]["day_index"] == 0

    def test_later_valid_json_wins_over_first_brace(self):
        # 前面出现孤立 '{' 时, 仍应取整体可解析的对象
        assert extract_json_object('x {"a": 1} y') == {"a": 1}


class TestExtractJsonArray:
    def test_plain_array(self):
        assert extract_json_array('[{"name": "A"}]') == [{"name": "A"}]

    def test_fenced_array(self):
        assert extract_json_array('```json\n[{"name": "A"}]\n```') == [{"name": "A"}]

    def test_object_wrapping_array(self):
        assert extract_json_array('{"attractions": [{"name": "A"}]}') == [{"name": "A"}]

    @pytest.mark.parametrize("text", ["", None, "nope", "{ }"])
    def test_empty_on_garbage(self, text):
        assert extract_json_array(text) == []

    def test_nested_array_not_confused(self):
        data = extract_json_array('{"a": 1, "attractions": [{"name": "A", "tags": ["x"]}]}')
        assert data[0]["name"] == "A"


class TestSafeNumbers:
    @pytest.mark.parametrize("raw,expected", [
        (3, 3),
        (3.9, 3),
        ("3", 3),
        ("人均100元", 100),
        ("100.0", 100),
        ("约 88 元/人", 88),
        ("", 0),
        (None, 0),
        ("abc", 0),
        ("-5", -5),
    ])
    def test_safe_int(self, raw, expected):
        assert safe_int(raw) == expected

    def test_safe_int_default_override(self):
        assert safe_int(None, 7) == 7

    @pytest.mark.parametrize("raw,expected", [
        (4.5, 4.5),
        ("4.5", 4.5),
        ("评分4.7分", 4.7),
        (None, 0.0),
        ("", 0.0),
        ("n/a", 0.0),
    ])
    def test_safe_float(self, raw, expected):
        assert safe_float(raw) == expected


class TestToLocation:
    def test_dict_with_longitude_latitude(self):
        loc = to_location({"longitude": 116.4, "latitude": 39.9})
        assert (loc.longitude, loc.latitude) == (116.4, 39.9)

    def test_dict_with_lng_lat(self):
        loc = to_location({"lng": "121.4", "lat": "31.2"})
        assert (loc.longitude, loc.latitude) == (121.4, 31.2)

    def test_string_pair(self):
        loc = to_location("116.4,39.9")
        assert (loc.longitude, loc.latitude) == (116.4, 39.9)

    @pytest.mark.parametrize("raw", [None, {}, {"longitude": "x", "latitude": "y"}, "abc", 123])
    def test_invalid_returns_none(self, raw):
        assert to_location(raw) is None


class TestParseHour:
    @pytest.mark.parametrize("raw,expected", [
        ("09:00", 9),
        ("14:30", 14),
        ("9", 9),
        ("23:59", 23),
        ("25:00", 23),   # 越界钳制
        ("-1:00", None),
        ("", None),
        (None, None),
        ("中午", None),
    ])
    def test_parse(self, raw, expected):
        assert parse_hour(raw) == expected
