"""旅行规划工具函数(纯函数, 无副作用)"""

import json
import re
from typing import Any, Dict, List, Optional

from ..models.schemas import (
    Budget,
    DayPlan,
    Hotel,
    Location,
    Meal,
    ReplanRequest,
    RouteSegment,
    TripPlan,
)


def extract_json_object(text: str) -> Dict[str, Any]:
    """从文本中提取JSON对象"""
    if not text:
        return {}

    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            data = json.loads(cleaned[start:end + 1])
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}

def extract_json_array(text: str) -> List[Dict[str, Any]]:
    """从文本中提取JSON数组"""
    if not text:
        return []

    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end != -1 and end > start:
        try:
            data = json.loads(cleaned[start:end + 1])
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass

    # 可能是对象包裹的数组, 例如 {"attractions": [...]}
    obj = extract_json_object(text)
    for value in obj.values():
        if isinstance(value, list):
            return value
    return []

def safe_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        if isinstance(value, str):
            # 提取数字部分, 兼容 "人均100元" / "100.0" 等格式
            match = re.search(r'-?\d+(\.\d+)?', value)
            if not match:
                return default
            return int(float(match.group()))
        return int(float(value))
    except (TypeError, ValueError):
        return default

def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        if isinstance(value, str):
            match = re.search(r'-?\d+(\.\d+)?', value)
            if not match:
                return default
            return float(match.group())
        return float(value)
    except (TypeError, ValueError):
        return default

def to_location(value: Any) -> Optional[Location]:
    """把dict或'lon,lat'字符串转换为Location"""
    if value is None:
        return None
    if isinstance(value, dict):
        lng = value.get("longitude", value.get("lng"))
        lat = value.get("latitude", value.get("lat"))
        try:
            return Location(longitude=float(lng), latitude=float(lat))
        except (TypeError, ValueError):
            return None
    if isinstance(value, str) and "," in value:
        parts = value.split(",")
        try:
            return Location(longitude=float(parts[0]), latitude=float(parts[1]))
        except ValueError:
            return None
    return None


def parse_hour(time_str: Optional[str]) -> Optional[int]:
    """解析 HH:MM 中的小时数(0-23); 无法解析返回 None"""
    if not time_str:
        return None
    m = re.match(r"\s*(\d{1,2})", str(time_str))
    if not m:
        return None
    return max(0, min(int(m.group(1)), 23))

def period_label(hour: Optional[int], kind: str) -> Optional[str]:
    """生成'上午到达/下午到达/晚上到达'或'上午离开/...'标注"""
    if hour is None:
        return None
    if hour <= 12:
        period = "上午"
    elif hour < 18:
        period = "下午"
    else:
        period = "晚上"
    action = "到达" if kind == "arrival" else "离开"
    return f"{period}{action}"

def available_slots(
    day_index: int,
    total_days: int,
    arrival_time: Optional[str],
    departure_time: Optional[str]
) -> List[str]:
    """计算某天可用时段(上午/下午/晚上)。

    首日按到达时间裁减(下午到达则只剩下午/晚上), 末日按离开时间裁减
    (上午离开则只剩上午); 未填则视为全天。单日游会叠加两者。
    """
    slots = ["morning", "afternoon", "evening"]
    arrival_hour = parse_hour(arrival_time)
    departure_hour = parse_hour(departure_time)

    if day_index == 0 and arrival_hour is not None:
        if arrival_hour >= 18:
            allowed = {"evening"}
        elif arrival_hour >= 12:
            allowed = {"afternoon", "evening"}
        else:
            allowed = {"morning", "afternoon", "evening"}
        slots = [s for s in slots if s in allowed]

    if day_index == total_days - 1 and departure_hour is not None:
        if departure_hour < 12:
            allowed = {"morning"}
        elif departure_hour < 20:
            allowed = {"morning", "afternoon"}
        else:
            allowed = {"morning", "afternoon", "evening"}
        slots = [s for s in slots if s in allowed]

    # 兜底: 首末日约束叠加后无可用时段时, 至少保留一个时段, 避免规划器无内容可排
    if not slots:
        slots = ["morning"]

    return slots

def slot_zh(slot: str) -> str:
    return {"morning": "上午", "afternoon": "下午", "evening": "晚上"}.get(slot, slot)

def meal_allowed(meal_type: str, day_start: float, day_end: float) -> bool:
    """就餐时段规则: 早餐≤9点, 午餐≤14点(且当天越过12点), 晚餐须在20点前"""
    if meal_type == "breakfast":
        return day_start <= 9
    if meal_type == "lunch":
        return day_start <= 14 and day_end > 12
    if meal_type == "dinner":
        return day_start < 20 and day_end > 18
    return True

def day_window(
    day_index: int,
    total_days: int,
    arrival_time: Optional[str],
    departure_time: Optional[str]
) -> tuple:
    """当天有效时间窗(小时): 默认 8:00-21:00, 首日/末日按到达/离开时间收窄"""
    start, end = 8.0, 21.0
    if day_index == 0:
        h = parse_hour(arrival_time)
        if h is not None:
            start = float(h)
    if day_index == total_days - 1:
        h = parse_hour(departure_time)
        if h is not None:
            end = float(h)
    return start, end

def filter_and_order_nodes(
    nodes: List[Dict[str, Any]],
    day_start: float,
    day_end: float,
    available_slots: List[str]
) -> List[Dict[str, Any]]:
    """过滤不符合就餐时段的餐食, 并按'每个时段先就餐再景点'重排节点"""
    meal_slot = {"breakfast": "morning", "lunch": "afternoon", "dinner": "evening"}
    slot_rank = {"morning": 0, "afternoon": 1, "evening": 2}

    current_slot = None
    tagged: List[tuple] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        ntype = node.get("type")
        if ntype == "meal":
            meal_type = node.get("meal_type") or ""
            if not meal_allowed(meal_type, day_start, day_end):
                continue
            slot = meal_slot.get(meal_type)
            if slot not in available_slots:
                continue
            current_slot = slot
            tagged.append((slot_rank[slot], 0, node))
        elif ntype == "attraction":
            if current_slot is None:
                current_slot = available_slots[0] if available_slots else "morning"
            tagged.append((slot_rank[current_slot], 1, node))

    tagged.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in tagged]

def required_meals(
    day_index: int,
    total_days: int,
    arrival_time: Optional[str],
    departure_time: Optional[str]
) -> set:
    """计算某天确定性需要的餐次。

    全天(非到达/离开日)需要早/午/晚三餐; 到达/离开日按时间窗收窄:
    - 早餐: 当天开始不晚于 9:00
    - 午餐: 当天开始不晚于 14:00 且当天覆盖午间
    - 晚餐: 当天开始不晚于 20:00 且当天覆盖晚间
    """
    start, end = day_window(day_index, total_days, arrival_time, departure_time)
    is_arrival_day = day_index == 0 and arrival_time is not None
    is_departure_day = day_index == total_days - 1 and departure_time is not None

    if not is_arrival_day and not is_departure_day:
        return {"breakfast", "lunch", "dinner"}

    meals = set()
    if start <= 9:
        meals.add("breakfast")
    if start <= 14 and end > 12:
        meals.add("lunch")
    if start <= 20 and end > 18:
        meals.add("dinner")
    return meals

def ensure_required_meals(
    days_data: List[Dict[str, Any]],
    arrival_time: Optional[str],
    departure_time: Optional[str],
    total_days: Optional[int] = None
) -> List[Dict[str, Any]]:
    """补全缺失的餐次占位(仅用于初次规划的占位餐次场景), 保证到达/离开日与全天按规则包含相应餐次。"""
    if total_days is None:
        total_days = len(days_data)

    for i, day in enumerate(days_data):
        if not isinstance(day, dict):
            continue
        day_index = safe_int(day.get("day_index"), i)
        nodes = day.get("nodes") or []
        existing = {
            n.get("meal_type") or ""
            for n in nodes
            if isinstance(n, dict) and n.get("type") == "meal"
        }
        needed = required_meals(day_index, total_days, arrival_time, departure_time)
        for meal_type in ("breakfast", "lunch", "dinner"):
            if meal_type in needed and meal_type not in existing:
                nodes.append({"type": "meal", "meal_type": meal_type})
        day["nodes"] = nodes

    return days_data

def haversine_meters(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    """计算两经纬度间球面距离(米)"""
    import math
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))

def is_self_drive(transportation: str) -> bool:
    t = (transportation or "").lower()
    return "自驾" in t or "驾车" in t or "driving" in t

def resolve_route_type(transportation: str) -> str:
    t = (transportation or "").lower()
    if "步行" in t or "walk" in t:
        return "walking"
    if "自驾" in t or "驾车" in t or "打车" in t or "出租" in t or "driving" in t:
        return "driving"
    # 公共交通/地铁/公交/混合 默认使用公交路径规划
    return "transit"


def is_rainy(weather_list: List[Dict[str, Any]], date_str: str) -> bool:
    for w in weather_list:
        if w.get("date") == date_str:
            text = f"{w.get('day_weather', '')}{w.get('night_weather', '')}"
            return any(k in text for k in ("雨", "雪", "雷", "霾"))
    return False

def estimate_taxi_cost(distance_meters: float) -> float:
    """估算打车费用(起步价 + 超出部分每公里价, 近似值)"""
    km = max(float(distance_meters or 0) / 1000.0, 0.0)
    if km <= 3:
        return 13.0
    return 13.0 + (km - 3.0) * 2.3

def has_direct_transit(info: Dict[str, Any]) -> bool:
    """判断公共交通是否为直达(无需换乘): 乘车段(非步行)只有一条"""
    steps = info.get("steps") or []
    ride_steps = [s for s in steps if isinstance(s, dict) and s.get("type") != "walking"]
    return len(ride_steps) == 1

def distance_for_recommendation(modes: Dict[str, Dict[str, Any]]) -> float:
    """取驾车距离(最接近真实路程)作为推荐依据, 其次步行/公交"""
    for key in ("driving", "walking", "transit"):
        info = modes.get(key)
        if info:
            try:
                return float(info.get("distance") or 0)
            except (TypeError, ValueError):
                continue
    return 0.0

def extract_day_stop_sequence(day: DayPlan, start_hotel: Optional[Hotel] = None) -> List[Dict[str, Any]]:
    """从 DayPlan.routes 重建有序停靠点(含坐标与类型), 跳过到达/离开缓冲段。

    换酒店时, 当天起点是上一家酒店(start_hotel), 终点是当天酒店(day.hotel)。
    """
    routes = [r for r in (day.routes or []) if r.route_type not in ("arrival", "departure")]
    if not routes:
        return []

    hotel_name = day.hotel.name if day.hotel else None
    start_hotel_name = start_hotel.name if start_hotel else None
    meal_names = {m.name for m in day.meals}

    def kind_of(name: str) -> str:
        if hotel_name and name == hotel_name:
            return "hotel"
        if start_hotel_name and name == start_hotel_name:
            return "hotel"
        if name in meal_names:
            return "meal"
        return "attraction"

    stops: List[Dict[str, Any]] = []
    first = routes[0]
    if first.from_location:
        stops.append({"name": first.from_name, "kind": kind_of(first.from_name)})
    for r in routes:
        if r.to_location:
            stops.append({"name": r.to_name, "kind": kind_of(r.to_name)})
    return stops

def extract_route_attraction_names(day: DayPlan, start_hotel: Optional[Hotel] = None) -> List[str]:
    """从当前路线中提取景点停靠顺序(用于判断行程是否被手动调整)"""
    hotel_name = day.hotel.name if day.hotel else None
    start_hotel_name = start_hotel.name if start_hotel else None
    meal_names = {m.name for m in day.meals}
    names: List[str] = []
    for stop in extract_day_stop_sequence(day, start_hotel):
        name = stop["name"]
        if stop["kind"] != "attraction" or not name or name == hotel_name or name == start_hotel_name or name in meal_names:
            continue
        if name not in names:
            names.append(name)
    return names

def make_arrival_segment(first_stop: Optional[Dict[str, Any]]) -> RouteSegment:
    """首日到达缓冲段: 到达点 -> 首站, 预留2小时"""
    return RouteSegment(
        from_name="到达点",
        to_name=(first_stop or {}).get("name") or "首站",
        from_address="",
        to_address=(first_stop or {}).get("address", ""),
        from_location=None,
        to_location=None,
        route_type="arrival",
        distance=0,
        duration=7200,
        cost=0,
        description="到达后预留2小时(前往酒店/首站)",
        note="预留2小时到达缓冲",
    )

def make_departure_segment(last_stop: Optional[Dict[str, Any]]) -> RouteSegment:
    """末日离开缓冲段: 末站 -> 离开点, 预留2小时"""
    return RouteSegment(
        from_name=(last_stop or {}).get("name") or "末站",
        to_name="离开点",
        from_address=(last_stop or {}).get("address", ""),
        to_address="",
        from_location=None,
        to_location=None,
        route_type="departure",
        distance=0,
        duration=7200,
        cost=0,
        description="离开前预留2小时(前往机场/车站)",
        note="预留2小时离开缓冲",
    )

def rebuild_stops(day: DayPlan, start_hotel: Optional[Hotel] = None) -> List[Dict[str, Any]]:
    """按编辑后的景点顺序重建停靠点, 用餐次锚点保持餐食相对景点的位置不变"""
    hotel = day.hotel
    meal_by_name = {m.name: m for m in day.meals if m.location}
    original_stops = extract_day_stop_sequence(day, start_hotel)
    hotel_start = bool(original_stops and original_stops[0]["kind"] == "hotel")
    hotel_end = bool(original_stops and original_stops[-1]["kind"] == "hotel")

    # 统计每个餐次前面有几个“仍然保留”的景点(锚点), 重建时据此保持餐食位置;
    # 被删除的景点不计入锚点, 保证删除后两餐之间允许无景点(空白)。
    new_attr_names = {a.name for a in day.attractions}
    meal_anchor: Dict[str, int] = {}
    attraction_count = 0
    for stop in original_stops:
        if stop["kind"] == "attraction":
            if stop["name"] in new_attr_names:
                attraction_count += 1
        elif stop["kind"] == "meal" and stop["name"] in meal_by_name:
            meal_anchor.setdefault(stop["name"], attraction_count)

    meals_by_anchor: Dict[int, List[Meal]] = {}
    for name, anchor in meal_anchor.items():
        meals_by_anchor.setdefault(anchor, []).append(meal_by_name[name])

    stops: List[Dict[str, Any]] = []

    def add_meal(meal: Meal):
        if meal.location:
            stops.append({
                "name": meal.name,
                "address": meal.address or "",
                "location": meal.location,
                "kind": "meal",
            })

    # 起点酒店: 换酒店时从上一家酒店(start_hotel)出发, 否则从当天酒店出发
    start = start_hotel if (hotel_start and start_hotel and start_hotel.location) else hotel
    if hotel_start and start and start.location:
        stops.append({"name": start.name, "address": start.address, "location": start.location, "kind": "hotel"})

    n = len(day.attractions)
    for i, attr in enumerate(day.attractions):
        for meal in meals_by_anchor.get(i, []):
            add_meal(meal)
        if attr.location:
            stops.append({"name": attr.name, "address": attr.address, "location": attr.location, "kind": "attraction"})

    for anchor in sorted(a for a in meals_by_anchor if a >= n):
        for meal in meals_by_anchor[anchor]:
            add_meal(meal)

    if hotel_end and hotel and hotel.location:
        stops.append({"name": hotel.name, "address": hotel.address, "location": hotel.location, "kind": "hotel"})

    return stops

def compute_budget(day_plans: List[DayPlan]) -> Budget:
    total_attractions = 0
    total_hotels = 0
    total_meals = 0
    total_transportation = 0.0

    for day in day_plans:
        for attr in day.attractions:
            total_attractions += attr.ticket_price or 0
        if day.hotel:
            total_hotels += day.hotel.estimated_cost or 0
        for meal in day.meals:
            total_meals += meal.estimated_cost or 0
        for route in day.routes:
            if route.cost:
                total_transportation += route.cost
            elif route.route_type == "driving":
                # 驾车粗略估算油耗/过路
                total_transportation += route.distance / 1000 * 1.2

    total = int(total_attractions + total_hotels + total_meals + total_transportation)
    return Budget(
        total_attractions=int(total_attractions),
        total_hotels=int(total_hotels),
        total_meals=int(total_meals),
        total_transportation=int(total_transportation),
        total=total,
    )


def normalize_start_day(request: ReplanRequest, original: TripPlan) -> int:
    """规范化重排起始天(0-based)"""
    total = len(original.days)
    if total <= 1:
        return 0
    start = request.current_day_index if request.current_day_index is not None else 0
    try:
        start = int(start)
    except (TypeError, ValueError):
        start = 0
    return max(0, min(start, total - 1))

def needs_attraction_search(feedback: str) -> bool:
    keywords = ["室内", "下雨", "天气", "换", "替代", "博物馆", "商场", "美术馆", "展览", "少走", "轻松", "累", "改", "换个"]
    return any(k in feedback for k in keywords)

def needs_restaurant_search(feedback: str) -> bool:
    keywords = ["吃", "美食", "餐", "餐厅", "火锅", "烧烤", "小吃", "午饭", "晚饭", "午餐", "晚餐", "咖啡", "下午茶"]
    return any(k in feedback for k in keywords)
