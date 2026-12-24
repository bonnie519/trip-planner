"""多智能体旅行规划系统 - 四层架构

Layer 1  资源采集层(景点/天气/酒店/餐厅 Agent, 并行调用)
Layer 2  行程规划层(LLM 规划 Agent, 决定每日节点顺序)
Layer 3  路径计算层(纯代码, 逐段调用高德路径规划)
Layer 4  整合组装层(纯代码, 汇总Layer2节点顺序 + Layer3真实路线, 综合建议由Layer2给出)
"""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional, Callable
import time
from hello_agents import SimpleAgent
from hello_agents.context import ContextBuilder, ContextConfig, ContextPacket
from hello_agents.memory import MemoryManager
from ..services.llm_service import get_llm
from ..services.amap_service import get_amap_mcp_tool, get_amap_service
from ..services.weather import AmapWeatherProvider, resolve_weather
from ..models.schemas import (
    TripRequest,
    TripPlan,
    DayPlan,
    Attraction,
    Meal,
    WeatherInfo,
    Location,
    Hotel,
    RouteSegment,
    ReplanRequest,
    SegmentRouteRequest,
)


from .context import (
    DEGRADE_PLANNER_FAILED,
    DEGRADE_ROUTE_FAILED,
    DEGRADE_WEATHER_UNAVAILABLE,
    PlanContext,
)

from .prompts import (
    ATTRACTION_AGENT_PROMPT,
    HOTEL_AGENT_PROMPT,
    PLANNER_AGENT_PROMPT,
    REPLANNER_RULES,
    RESTAURANT_AGENT_PROMPT,
    SINGLE_DAY_REPLANNER_RULES,
    WEATHER_AGENT_PROMPT,
)

from .utils import (
    available_slots,
    compute_budget,
    day_window,
    distance_for_recommendation,
    ensure_required_meals,
    estimate_taxi_cost,
    extract_day_stop_sequence,
    extract_json_array,
    extract_json_object,
    extract_route_attraction_names,
    filter_and_order_nodes,
    has_direct_transit,
    haversine_meters,
    is_rainy,
    is_self_drive,
    make_arrival_segment,
    make_departure_segment,
    meal_allowed,
    needs_attraction_search,
    needs_restaurant_search,
    normalize_start_day,
    parse_hour,
    period_label,
    rebuild_stops,
    resolve_route_type,
    safe_float,
    safe_int,
    slot_zh,
    to_location,
)

class MultiAgentTripPlanner:
    """四层多智能体旅行规划系统"""

    def __init__(self):
        """初始化四层多智能体系统"""
        print("🔄 开始初始化四层多智能体旅行规划系统...")

        try:
            self.llm = get_llm()
            self.amap_tool = get_amap_mcp_tool()
            self.amap_service = get_amap_service()

            # Layer 1: 资源采集 Agent(共享高德MCP工具)
            print("  - 创建 Layer 1 资源采集 Agent(景点/天气/酒店/餐厅)...")
            self.attraction_agent = SimpleAgent(
                name="景点搜索专家",
                llm=self.llm,
                system_prompt=ATTRACTION_AGENT_PROMPT
            )
            self.attraction_agent.add_tool(self.amap_tool)

            self.weather_agent = SimpleAgent(
                name="天气查询专家",
                llm=self.llm,
                system_prompt=WEATHER_AGENT_PROMPT
            )
            self.weather_agent.add_tool(self.amap_tool)

            self.hotel_agent = SimpleAgent(
                name="酒店推荐专家",
                llm=self.llm,
                system_prompt=HOTEL_AGENT_PROMPT
            )
            self.hotel_agent.add_tool(self.amap_tool)

            self.restaurant_agent = SimpleAgent(
                name="美食推荐专家",
                llm=self.llm,
                system_prompt=RESTAURANT_AGENT_PROMPT
            )
            self.restaurant_agent.add_tool(self.amap_tool)

            # Layer 2: 行程规划 Agent(规划/重排共用, 纯决策、不接工具)
            print("  - 创建 Layer 2 行程规划 Agent(规划/重排共用, 无工具)...")
            self.planner_agent = SimpleAgent(
                name="行程规划专家",
                llm=self.llm,
                system_prompt=PLANNER_AGENT_PROMPT
            )

            # 上下文工程(GSSC)与记忆管理(轻量工作记忆)
            print("  - 初始化 GSSC 上下文构建器与记忆管理器...")
            self.context_builder = ContextBuilder(
                config=ContextConfig(
                    min_relevance=0.0,
                    max_tokens=12000,
                    enable_compression=True
                )
            )
            self.memory = MemoryManager(
                user_id="trip-planner",
                enable_working=True,
                enable_episodic=False,
                enable_semantic=False
            )

            print("✅ 四层多智能体系统初始化成功")
            print(f"   Layer 1: 景点/天气/酒店/餐厅 4个Agent(接工具, Map阶段)")
            print(f"   Layer 2: 行程规划Agent(规划/重排共用, 无工具, Reduce阶段)")
            print(f"   上下文工程: GSSC流水线(Gather-Select-Structure-Compress)")
            print(f"   记忆管理: 工作记忆(轻量, 会话内有效)")
            print(f"   Layer 3: 路径计算(纯代码)")
            print(f"   Layer 4: 整合组装(纯代码)")

            # Agent 是共享实例(内部持有对话历史), 并发使用必须串行化;
            # 每个 Agent 一把锁, 不同 Agent 之间仍可并行(景点∥天气)。
            self._agent_locks: Dict[int, threading.Lock] = {
                id(agent): threading.Lock()
                for agent in (
                    self.attraction_agent,
                    self.weather_agent,
                    self.hotel_agent,
                    self.restaurant_agent,
                    self.planner_agent,
                )
            }
            self._agent_locks_guard = threading.Lock()

        except Exception as e:
            print(f"❌ 四层多智能体系统初始化失败: {str(e)}")
            import traceback
            traceback.print_exc()
            raise

    # ============ 通用工具方法 ============

    def _build_slot_instructions(self, request: TripRequest) -> str:
        """生成给规划Agent的每日可用时段说明"""
        total = request.travel_days
        lines = []
        for i in range(total):
            slots = available_slots(i, total, request.arrival_time, request.departure_time)
            zh = "、".join(slot_zh(s) for s in slots)
            note = ""
            if i == 0 and request.arrival_time:
                note = f"({period_label(parse_hour(request.arrival_time), 'arrival')})"
            if i == total - 1 and request.departure_time:
                note = f"({period_label(parse_hour(request.departure_time), 'departure')})"
            lines.append(f"- 第{i + 1}天: {zh}{note}")
        return "\n".join(lines)

    def _agent_lock(self, agent) -> threading.Lock:
        """取某个 Agent 的串行锁(懒创建, 兼容通过 __new__ 构造的测试实例)"""
        guard = getattr(self, "_agent_locks_guard", None)
        if guard is None:
            guard = threading.Lock()
            self._agent_locks_guard = guard
        with guard:
            locks = getattr(self, "_agent_locks", None)
            if locks is None:
                locks = {}
                self._agent_locks = locks
            return locks.setdefault(id(agent), threading.Lock())

    def _run_agent(self, agent, query: str, max_tool_iterations: int = 8) -> str:
        """运行单个Agent(清空历史后执行)。

        SimpleAgent 默认只允许 3 轮工具调用, 对于需要多次搜索/详情的
        餐饮等 Agent 会不够用, 导致最终返回未执行的 [TOOL_CALL] 文本, 这里放宽限制。

        并发安全: Agent 内部持有对话历史, `clear_history()` + `run()` 必须是原子的,
        否则两个并发请求会互相清空对方的上下文。每个 Agent 一把锁串行化,
        不同 Agent 之间不受影响(Layer1 的景点∥天气仍然并行)。
        """
        try:
            with self._agent_lock(agent):
                agent.clear_history()
                try:
                    return agent.run(query, max_tool_iterations=max_tool_iterations)
                except TypeError:
                    # 兼容不支持 max_tool_iterations 参数的 Agent
                    return agent.run(query)
        except Exception as e:
            print(f"⚠️ Agent运行失败({getattr(agent, 'name', 'unknown')}): {str(e)}")
            return ""

    # ============ Layer 1: 资源采集 ============

    def _build_attraction_query(self, request: TripRequest) -> str:
        keyword = (request.preferences[0] if request.preferences else "景点")
        return (
            f"请搜索{request.city}的{keyword}相关景点, 并返回结构化JSON数组。\n"
            f"用户偏好: {', '.join(request.preferences) if request.preferences else '无'}"
        )

    def _build_hotel_query(
        self,
        request: TripRequest,
        attractions: Optional[List[Dict[str, Any]]] = None
    ) -> str:
        attrs_block = json.dumps(attractions or [], ensure_ascii=False)
        return (
            f"请为{request.city}选择酒店, 并返回结构化JSON数组(必须含真实经纬度)。\n"
            f"住宿偏好: {request.accommodation}\n"
            f"候选景点分布(请优先在景点集中的区域搜索酒店): {attrs_block}\n"
            f"要求: 搜索 3-5 家真实酒店, 优先选择离大部分景点都较近(平均距离短)、且交通生活便利(靠近地铁站/公交站/商圈/餐饮)的酒店。"
        )

    def _build_restaurant_query(
        self,
        skeleton: Dict[str, Any],
        request: TripRequest,
        weather: Optional[List[Dict[str, Any]]] = None
    ) -> str:
        days = skeleton.get("days") or []
        lines = []
        for day in days:
            if not isinstance(day, dict):
                continue
            d = int(safe_int(day.get("day_index"), 0))
            hotel = day.get("hotel") or {}
            waypoints = []
            meal_types = []
            for node in day.get("nodes") or []:
                if not isinstance(node, dict):
                    continue
                if node.get("type") == "attraction":
                    waypoints.append(node.get("name", ""))
                elif node.get("type") == "meal":
                    meal_types.append(node.get("meal_type", ""))
            lines.append(f"- 第{d + 1}天: 酒店={hotel.get('name', '无')}, 景点顺序={waypoints}, 需要餐次={meal_types}")

        food_prefs = [p for p in request.preferences if p in ("美食", "小吃", "火锅", "烧烤")] or ["美食"]
        weather_block = json.dumps(weather or [], ensure_ascii=False)
        return (
            f"请为{request.city}的每日动线推荐顺路/就近餐厅(必须含真实经纬度)。\n"
            f"用户口味偏好: {', '.join(food_prefs)}\n"
            f"天气(结合天气调整推荐, 如雨天优先室内/就近、炎热优先清爽): {weather_block}\n"
            f"每日动线:\n" + "\n".join(lines) + "\n\n"
            f"要求:\n"
            f"1. 每个餐次推荐1家真实餐厅, 优先选择距离当天景点/酒店最近、顺路的餐厅(通过工具搜索)。\n"
            f"2. 结合当天天气调整餐厅选择(如雨天少步行、优先室内/就近)。\n"
            f"3. 外出特色早餐整个行程最多1次, 其余早餐输出 name='早餐自理'(无需location)。\n"
            f"4. 输出JSON数组, 每个元素含 day_index 和 meal_type, 例如:\n"
            f'[{{"day_index":0,"meal_type":"lunch","name":"餐厅名","address":"地址","location":{{"longitude":116.4,"latitude":39.9}},"cuisine":"菜系","rating":4.5,"price_range":"人均100元","estimated_cost":100,"poi_id":"...","description":"推荐理由"}}]'
        )

    def _build_weather_query(self, request: TripRequest) -> str:
        return f"请查询{request.city}从{request.start_date}到{request.end_date}的天气信息, 并返回结构化JSON数组。"

    def _run_agents_parallel(self, queries: Dict[str, tuple]) -> Dict[str, str]:
        """并行运行多个Agent(agent, query)"""
        responses: Dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=len(queries) or 1) as executor:
            future_map = {
                key: executor.submit(self._run_agent, agent, query)
                for key, (agent, query) in queries.items()
            }
            for key, future in future_map.items():
                try:
                    responses[key] = future.result()
                except Exception as e:
                    print(f"❌ {key} 执行失败: {str(e)}")
                    responses[key] = ""
        return responses

    def _collect_attractions_and_weather(self, request: TripRequest) -> Dict[str, str]:
        """阶段0(并行): 景点 + 天气"""
        return self._run_agents_parallel({
            "attractions": (self.attraction_agent, self._build_attraction_query(request)),
            "weather": (self.weather_agent, self._build_weather_query(request)),
        })

    def _collect_hotels(
        self,
        request: TripRequest,
        attractions: List[Dict[str, Any]]
    ) -> str:
        """阶段1: 酒店(依赖景点+住宿偏好)"""
        return self._run_agent(self.hotel_agent, self._build_hotel_query(request, attractions))

    def _collect_restaurants_for_skeleton(
        self,
        skeleton: Dict[str, Any],
        request: TripRequest,
        weather: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        """阶段3: 餐饮(依赖planner动线+天气)"""
        meal_count = sum(
            1
            for day in (skeleton.get("days") or [])
            if isinstance(day, dict)
            for node in (day.get("nodes") or [])
            if isinstance(node, dict) and node.get("type") == "meal"
        )
        # 餐次越多, 需要的搜索/详情轮次越多, 动态放宽工具调用迭代上限
        max_iters = max(8, meal_count + 4)
        raw = self._run_agent(
            self.restaurant_agent,
            self._build_restaurant_query(skeleton, request, weather),
            max_tool_iterations=max_iters,
        )
        restaurants = self._normalize_candidates(extract_json_array(raw), "restaurant")
        if not restaurants:
            # 餐饮Agent未产出有效JSON时的确定性兜底: 按每日动线锚点做周边美食搜索
            print("⚠️ 餐饮Agent未返回有效结果, 使用周边搜索兜底")
            restaurants = self._normalize_candidates(self._fallback_restaurants(skeleton), "restaurant")
        return restaurants

    def _fallback_restaurants(self, skeleton: Dict[str, Any]) -> List[Dict[str, Any]]:
        """餐饮Agent失败时的确定性兜底: 以每日酒店/首个景点为锚点做周边美食搜索"""
        results: List[Dict[str, Any]] = []
        used_names: set = set()

        for day in skeleton.get("days") or []:
            if not isinstance(day, dict):
                continue
            day_index = int(safe_int(day.get("day_index"), 0))

            # 锚点: 优先酒店坐标, 否则当天第一个景点坐标
            anchor = None
            hotel = day.get("hotel") or {}
            if hotel.get("location"):
                anchor = to_location(hotel["location"])
            if anchor is None:
                for node in day.get("nodes") or []:
                    if isinstance(node, dict) and node.get("type") == "attraction" and node.get("location"):
                        anchor = to_location(node["location"])
                        break
            if anchor is None:
                continue

            pois = self.amap_service.search_around_raw(anchor, keywords="美食", radius=3000)
            candidates: List[Dict[str, Any]] = []
            for poi in pois:
                name = poi.get("name") or ""
                loc = to_location(poi.get("location"))
                if not name or loc is None or name in used_names:
                    continue
                candidates.append({
                    "name": name,
                    "address": poi.get("address") or "",
                    "location": {"longitude": loc.longitude, "latitude": loc.latitude},
                    "poi_id": poi.get("id") or "",
                })

            idx = 0
            for node in day.get("nodes") or []:
                if not isinstance(node, dict) or node.get("type") != "meal":
                    continue
                if idx >= len(candidates):
                    break
                candidate = candidates[idx]
                idx += 1
                used_names.add(candidate["name"])
                results.append({
                    "day_index": day_index,
                    "meal_type": node.get("meal_type") or "lunch",
                    "name": candidate["name"],
                    "address": candidate["address"],
                    "location": candidate["location"],
                    "poi_id": candidate["poi_id"],
                    "description": "就近推荐餐厅",
                })

        return results

    def _merge_restaurants(
        self,
        skeleton: Dict[str, Any],
        restaurants: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """把餐饮Agent返回的餐厅按 (day_index, meal_type) 填入skeleton的meal占位节点"""
        by_key: Dict[tuple, List[Dict[str, Any]]] = {}
        for r in restaurants or []:
            if not isinstance(r, dict):
                continue
            key = (int(safe_int(r.get("day_index"), -1)), r.get("meal_type") or "")
            by_key.setdefault(key, []).append(r)

        for day in skeleton.get("days") or []:
            if not isinstance(day, dict):
                continue
            d = int(safe_int(day.get("day_index"), -1))
            for node in day.get("nodes") or []:
                if not isinstance(node, dict) or node.get("type") != "meal":
                    continue
                key = (d, node.get("meal_type") or "")
                if key not in by_key or not by_key[key]:
                    continue
                rest = by_key[key].pop(0)
                for field in ("name", "address", "cuisine", "rating", "price_range", "estimated_cost", "poi_id", "description"):
                    if field in rest and rest[field] not in (None, ""):
                        node[field] = rest[field]
                if rest.get("location"):
                    node["location"] = rest["location"]
        return skeleton

    def _enrich_poi_location(self, candidate: Dict[str, Any], city: Optional[str] = None) -> Dict[str, Any]:
        """确保候选POI有真实经纬度(确定性兜底)。

        `city` 必须由调用方显式传入(请求态, 见 PlanContext), 不得读取单例上的属性。
        """
        if candidate.get("location"):
            loc = to_location(candidate["location"])
            if loc is not None:
                candidate["location"] = {"longitude": loc.longitude, "latitude": loc.latitude}
                return candidate

        poi_id = candidate.get("poi_id") or candidate.get("id")
        if poi_id:
            detail = self.amap_service.get_poi_detail(str(poi_id))
            if detail:
                loc = to_location(detail.get("location"))
                if loc is not None:
                    candidate["location"] = {"longitude": loc.longitude, "latitude": loc.latitude}
                if detail.get("name"):
                    candidate.setdefault("name", detail.get("name"))
                if detail.get("address"):
                    candidate.setdefault("address", detail.get("address"))
                # REST详情中 rating/cost 位于 biz_ext 子对象内
                biz_ext = detail.get("biz_ext") or {}
                rating = detail.get("rating") or biz_ext.get("rating")
                cost = detail.get("cost") or biz_ext.get("cost")
                if rating:
                    candidate.setdefault("rating", rating)
                if cost:
                    candidate.setdefault("estimated_cost", cost)
                return candidate

        # 最后尝试地址地理编码
        address = candidate.get("address")
        if address:
            loc = self.amap_service.geocode(str(address), city=city)
            if loc is not None:
                candidate["location"] = {"longitude": loc.longitude, "latitude": loc.latitude}
        return candidate

    def _normalize_candidates(self, items: List[Any], kind: str, city: Optional[str] = None) -> List[Dict[str, Any]]:
        """规范化Layer 1候选数据并确保有经纬度"""
        result = []
        for item in items:
            if not isinstance(item, dict):
                continue
            candidate = dict(item)
            candidate["_kind"] = kind
            candidate = self._enrich_poi_location(candidate, city=city)
            if candidate.get("location"):
                result.append(candidate)
            else:
                # 仍保留, 供LLM参考(名称/地址), 但Layer 3会跳过无坐标的
                result.append(candidate)
        return result

    def _parse_layer1(self, responses: Dict[str, str], city: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
        """解析Layer 1结果"""
        parsed = {
            "attractions": self._normalize_candidates(extract_json_array(responses.get("attractions", "")), "attraction", city=city),
            "hotels": self._normalize_candidates(extract_json_array(responses.get("hotels", "")), "hotel", city=city),
            "restaurants": self._normalize_candidates(extract_json_array(responses.get("restaurants", "")), "restaurant", city=city),
        }

        weather = extract_json_array(responses.get("weather", ""))
        parsed["weather"] = weather
        return parsed

    # ============ Layer 2: 行程规划 ============

    def _nearest_metro_distance(self, lng: float, lat: float) -> Optional[float]:
        """返回酒店到最近地铁站的直线距离(米); 查不到返回 None"""
        try:
            pois = self.amap_service.search_around_raw(
                Location(longitude=lng, latitude=lat), keywords="地铁站", radius=2000
            )
        except Exception as e:
            print(f"⚠️ 地铁站周边搜索失败: {e}")
            return None

        best: Optional[float] = None
        for poi in pois:
            loc = self.amap_service._parse_location(poi.get("location"))
            if loc is None:
                continue
            d = haversine_meters(lng, lat, loc.longitude, loc.latitude)
            if best is None or d < best:
                best = d
        return best

    def _rank_hotels(
        self,
        hotels: List[Dict[str, Any]],
        attractions: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """按'离大部分景点近 + 交通/生活便利'综合评分排序酒店。

        离景点近: 用酒店到所有候选景点的平均距离 + 最远距离惩罚衡量(离大部分景点近,
                  而非只离某一个景点近)。
        交通便利: 用酒店到最近地铁站的距离衡量, 500m内大幅加分、1km内加分。
        """
        if not hotels:
            return hotels

        attr_locs: List[tuple] = []
        for a in attractions:
            loc = a.get("location")
            if not loc:
                continue
            try:
                attr_locs.append((float(loc.get("longitude", 0)), float(loc.get("latitude", 0))))
            except (TypeError, ValueError):
                continue

        def hotel_loc(hotel: Dict[str, Any]) -> Optional[tuple]:
            loc = hotel.get("location")
            if not loc:
                return None
            try:
                return (float(loc.get("longitude", 0)), float(loc.get("latitude", 0)))
            except (TypeError, ValueError):
                return None

        scored: List[tuple] = []
        for hotel in hotels:
            hl = hotel_loc(hotel)
            if hl is None:
                scored.append((float("inf"), hotel))
                continue

            if attr_locs:
                dists = [haversine_meters(hl[0], hl[1], alng, alat) for alng, alat in attr_locs]
                avg = sum(dists) / len(dists)
                maxd = max(dists)
                attraction_score = avg + 0.5 * maxd
            else:
                attraction_score = 0.0

            # 交通便利: 距最近地铁站(1km内显著加分)
            metro_dist = self._nearest_metro_distance(hl[0], hl[1])
            if metro_dist is None:
                transport_penalty = 300.0
            elif metro_dist < 500:
                transport_penalty = -800.0
            elif metro_dist < 1000:
                transport_penalty = -400.0
            else:
                transport_penalty = metro_dist / 10.0

            score = attraction_score + transport_penalty
            scored.append((score, hotel))

        scored.sort(key=lambda x: x[0])
        return [h for _, h in scored]

    def _build_planner_query(self, request: TripRequest, candidates: Dict[str, List[Dict[str, Any]]]) -> str:
        slot_instructions = self._build_slot_instructions(request)
        hotels_sorted = self._rank_hotels(
            candidates.get("hotels", []), candidates.get("attractions", [])
        )
        return f"""请按"景点 -> 酒店 -> 路线"的顺序, 为{request.city}规划{request.travel_days}天行程: 先选每天景点、再就近选酒店、再安排每日动线与餐次占位(餐厅由后续餐饮Agent按动线顺路填充, 这里不要填写餐厅具体信息), 并输出每日节点顺序JSON。

**基本信息:**
- 城市: {request.city}
- 日期: {request.start_date} 至 {request.end_date}
- 天数: {request.travel_days}天
- 到达时间: {request.arrival_time or '未填(按全天处理)'}
- 离开时间: {request.departure_time or '未填(按全天处理)'}
- 交通方式: {request.transportation}
- 住宿偏好: {request.accommodation}
- 旅行偏好: {', '.join(request.preferences) if request.preferences else '无'}
- 额外要求: {request.free_text_input or '无'}

**每日可用时间段(必须严格只在这些时段内安排景点和餐次):**
{slot_instructions}

**就餐时段规则:**
- 早餐: 上午9点及以前
- 午餐: 下午2点及以前
- 晚餐: 晚上8点以前(晚上8点及以后不安排晚餐)
- 每个时段内先安排餐次占位、再安排景点; 餐次节点只写 type/meal_type

**候选景点(第一步: 先选景点):**
{json.dumps(candidates.get('attractions', []), ensure_ascii=False)}

**候选酒店(第二步: 已按"离大部分景点近 + 交通(地铁)生活便利"综合排序, 优先选排名靠前的):**
{json.dumps(hotels_sorted, ensure_ascii=False)}

**天气信息:**
{json.dumps(candidates.get('weather', []), ensure_ascii=False)}

请严格按照要求输出JSON(meal节点只输出 type 与 meal_type 占位)。
"""

    def _run_layer2(self, request: TripRequest, candidates: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
        query = self._build_planner_query(request, candidates)
        response = self._run_agent(self.planner_agent, query)
        return extract_json_object(response)

    # ============ Layer 3: 路径计算(纯代码) ============

    def _get_weather_list(self, ctx: Optional[PlanContext] = None) -> List[Dict[str, Any]]:
        """取本次请求的天气(仅从 PlanContext 读, 不再读实例属性)"""
        if ctx is not None:
            return ctx.weather or []
        return []

    def _throttle(self) -> None:
        """段间限速。

        历史上是硬编码 time.sleep(1)(IMPROVEMENTS.md P1-3), 18 段 = 18s 空转;
        现在改为可配置, 默认保持 1s 不改变线上行为, 单测里置 0 即可。
        """
        seconds = float(getattr(get_settings(), "route_throttle_seconds", 1.0) or 0.0)
        if seconds > 0:
            time.sleep(seconds)

    def _mode_cost(self, mode: str, info: Dict[str, Any], transportation: str) -> float:
        """计算某方式的费用(元)"""
        if mode == "walking":
            return 0.0
        if mode == "transit":
            return float(info.get("cost") or 0)
        if mode == "driving":
            distance = float(info.get("distance") or 0)
            if "自驾" in (transportation or "") or "驾车" in (transportation or ""):
                return distance / 1000.0 * 1.2  # 油费/磨损粗略估算
            return estimate_taxi_cost(distance)
        return 0.0

    def _fetch_candidate_modes(
        self,
        origin: Location,
        destination: Location,
        city: str,
        transportation: str
    ) -> Dict[str, Dict[str, Any]]:
        """逐段并行拉取候选交通方式(步行/公交/驾车)"""
        pref = (transportation or "").lower()
        if "步行" in pref or "walk" in pref:
            modes_to_fetch = ["walking"]
        elif "自驾" in pref or "驾车" in pref or "driving" in pref:
            # 自驾也拉取步行, 供 <1km 强制步行规则使用
            modes_to_fetch = ["walking", "driving"]
        else:
            modes_to_fetch = ["walking", "transit", "driving"]

        results: Dict[str, Dict[str, Any]] = {}

        def fetch(mode: str):
            try:
                info = self.amap_service.plan_route_by_coordinates(
                    origin=origin,
                    destination=destination,
                    route_type=mode,
                    city=city,
                )
                return mode, info
            except Exception as e:
                print(f"⚠️ {mode} 路线获取失败: {e}")
                return mode, None

        with ThreadPoolExecutor(max_workers=len(modes_to_fetch)) as executor:
            for mode, info in executor.map(fetch, modes_to_fetch):
                if info:
                    results[mode] = info
        return results

    @staticmethod
    def _transit_much_slower(transit_info: Optional[Dict[str, Any]], driving_info: Optional[Dict[str, Any]]) -> bool:
        """判断公交是否明显慢于驾车/打车(≥1.5倍且多≥15分钟)"""
        if not transit_info or not driving_info:
            return False
        td = float(transit_info.get("duration") or 0)
        dd = float(driving_info.get("duration") or 0)
        return dd > 0 and td >= 1.5 * dd and (td - dd) >= 900

    def _recommend_default_mode(self, modes: Dict[str, Dict[str, Any]], transportation: str) -> str:
        """按距离+时间推荐默认交通方式:
        <1km 步行; >=1km 时若有直达公交, 比较公交耗时 vs 驾车/打车:
        耗时不明显更慢则选公交, 否则选自驾/打车(自驾偏好则自驾, 否则打车);
        无直达公交时沿用原有规则(公交不明显更慢则公交, 否则自驾/打车)。
        """
        distance = distance_for_recommendation(modes)
        transit_info = modes.get("transit")
        driving_info = modes.get("driving")
        direct_transit = bool(transit_info and has_direct_transit(transit_info))
        transit_much_slower = self._transit_much_slower(transit_info, driving_info)

        if distance < 1000:
            mode = "walking"
        elif direct_transit:
            # 有直达公交: 比较耗时, 不明显更慢选公交, 否则自驾/打车
            if transit_much_slower and driving_info:
                mode = "driving"
            elif transit_info:
                mode = "transit"
            elif driving_info:
                mode = "driving"
            else:
                mode = "walking"
        elif transit_info and not transit_much_slower:
            mode = "transit"
        elif driving_info:
            mode = "driving"
        elif transit_info:
            mode = "transit"
        else:
            mode = "walking"

        # 推荐方式不可用时退而求其次
        if mode not in modes:
            order = ("transit", "driving", "walking") if distance >= 1000 else ("walking", "transit", "driving")
            for fallback in order:
                if fallback in modes:
                    return fallback
        return mode

    def _select_transport_mode(
        self,
        modes: Dict[str, Dict[str, Any]],
        transportation: str,
        rainy: bool,
        relaxed: bool,
        budget_remaining: Optional[float]
    ) -> str:
        """按距离/直达公交/跨区规则推荐默认方式, 并叠加用户偏好与预算约束"""
        pref_mode = resolve_route_type(transportation)
        distance = distance_for_recommendation(modes)

        # <1km 太近, 一律步行(不遵从自驾/步行偏好)
        if distance < 1000 and "walking" in modes:
            return "walking"

        # 明确用户偏好: 自驾/步行直接采用
        if is_self_drive(transportation) and "driving" in modes:
            chosen = "driving"
        elif pref_mode == "walking" and "walking" in modes:
            chosen = "walking"
        else:
            chosen = self._recommend_default_mode(modes, transportation)

        # 雨天/休闲偏好: 优先打车(预算允许时)
        if rainy and "driving" in modes and chosen != "driving":
            driving_cost = self._mode_cost("driving", modes["driving"], transportation)
            if budget_remaining is None or driving_cost <= budget_remaining:
                chosen = "driving"
        elif relaxed and "driving" in modes and chosen == "walking":
            driving_cost = self._mode_cost("driving", modes["driving"], transportation)
            if budget_remaining is None or driving_cost <= budget_remaining:
                chosen = "driving"

        # 预算硬约束: 首选费用超预算时, 退回更便宜的方式
        if budget_remaining is not None:
            cost = self._mode_cost(chosen, modes.get(chosen, {}), transportation)
            if cost > budget_remaining:
                for fallback in ("transit", "walking"):
                    if fallback in modes and self._mode_cost(fallback, modes[fallback], transportation) <= budget_remaining:
                        chosen = fallback
                        break

        return chosen

    def _format_route_description(self, mode: str, info: Dict[str, Any], transportation: str) -> str:
        if mode == "driving":
            label = "自驾" if is_self_drive(transportation) else "打车"
        else:
            label = {"walking": "步行", "transit": "公共交通"}.get(mode, mode)
        distance = float(info.get("distance") or 0)
        duration = int(info.get("duration") or 0)
        cost = self._mode_cost(mode, info, transportation)
        desc = f"{label}{distance / 1000.0:.1f}公里, 约{max(duration // 60, 1)}分钟"
        if cost > 0:
            desc += f", 费用约{cost:.0f}元"
        return desc

    def _compute_segment_route(
        self,
        origin: Dict[str, Any],
        destination: Dict[str, Any],
        city: str,
        transportation: str,
        rainy: bool,
        relaxed: bool,
        budget_remaining: Optional[float]
    ):
        """计算单段最优路线, 返回 (RouteSegment, new_budget_remaining)"""
        modes = self._fetch_candidate_modes(
            origin["location"], destination["location"], city, transportation
        )
        if not modes:
            raise ValueError("所有候选交通方式路线获取失败")
        chosen = self._select_transport_mode(modes, transportation, rainy, relaxed, budget_remaining)
        route_info = modes[chosen]
        cost = self._mode_cost(chosen, route_info, transportation)
        new_budget = budget_remaining
        if budget_remaining is not None:
            new_budget = max(0.0, budget_remaining - cost)
        route_type = "taxi" if (chosen == "driving" and not is_self_drive(transportation)) else chosen
        segment = RouteSegment(
            from_name=origin["name"],
            to_name=destination["name"],
            from_address=origin.get("address", ""),
            to_address=destination.get("address", ""),
            from_location=origin["location"],
            to_location=destination["location"],
            route_type=route_type,
            distance=float(route_info.get("distance") or 0),
            duration=int(route_info.get("duration") or 0),
            cost=cost,
            description=self._format_route_description(chosen, route_info, transportation),
            transfer_details=route_info.get("transfer_details"),
            steps=route_info.get("steps", []),
        )
        return segment, new_budget

    # 高德不可用时的直线距离估算速度(m/s), 已含城市平均拥堵/等候
    _ESTIMATE_SPEED = {"walking": 1.2, "transit": 5.5, "driving": 8.3}

    @staticmethod
    def _coords(value: Any) -> Optional[tuple]:
        """把 Location / dict / 'lng,lat' 统一成 (lng, lat) 浮点对"""
        if value is None:
            return None
        if isinstance(value, dict):
            lng, lat = value.get("longitude"), value.get("latitude")
        else:
            lng, lat = getattr(value, "longitude", None), getattr(value, "latitude", None)
        try:
            return float(lng), float(lat)
        except (TypeError, ValueError):
            return None

    def _estimate_segment(
        self,
        origin: Dict[str, Any],
        destination: Dict[str, Any],
        transportation: str,
        ctx: Optional[PlanContext] = None,
        cause: str = "",
    ) -> RouteSegment:
        """高德路径获取失败时的**诚实估算**(不再输出 distance=0/duration=0/cost=0)

        历史上路由 except 分支直接构造空 RouteSegment, 结果"看起来一切都正常",
        但预算缺了一大块, 且用户完全无感(IMPROVEMENTS.md P0-4)。
        现在: 直线距离 x 方式速度 = 估算耗时, 并在 note/notices 里明确写出是估算值。
        """
        mode = resolve_route_type(transportation)
        if mode not in self._ESTIMATE_SPEED:
            mode = "transit"
        origin_loc = origin.get("location")
        dest_loc = destination.get("location")
        distance = 0.0
        origin_xy = self._coords(origin_loc)
        dest_xy = self._coords(dest_loc)
        if origin_xy and dest_xy:
            distance = haversine_meters(origin_xy[0], origin_xy[1], dest_xy[0], dest_xy[1])

        speed = self._ESTIMATE_SPEED[mode]
        duration = int(distance / speed) if distance > 0 else 0
        if mode == "walking":
            cost = 0.0
        elif mode == "transit":
            cost = distance / 1000.0 * 0.4
        elif is_self_drive(transportation):
            cost = distance / 1000.0 * 1.2
        else:
            cost = estimate_taxi_cost(distance)

        route_type = "taxi" if (mode == "driving" and not is_self_drive(transportation)) else mode
        label = {"walking": "步行", "transit": "公共交通", "driving": "自驾"}.get(mode, mode)
        if route_type == "taxi":
            label = "打车"
        note = f"估算值(路线规划不可用: {cause or '未知原因'})"
        if distance > 0:
            description = f"{label}{distance / 1000.0:.1f}公里, 约{max(duration // 60, 1)}分钟(按直线距离估算)"
        else:
            description = f"{label}: 缺少坐标, 无法估算距离与耗时"
        if cost > 0:
            description += f", 费用约{cost:.0f}元"

        if ctx is not None:
            ctx.add_notice(
                f"{origin.get('name', '起点')} → {destination.get('name', '终点')} 的路况信息获取失败"
                f"({cause or '未知原因'}), 已按直线距离估算({distance / 1000.0:.1f}公里)",
                DEGRADE_ROUTE_FAILED,
            )

        return RouteSegment(
            from_name=origin.get("name", ""),
            to_name=destination.get("name", ""),
            from_address=origin.get("address", ""),
            to_address=destination.get("address", ""),
            from_location=origin_loc,
            to_location=dest_loc,
            route_type=route_type,
            distance=round(distance, 1),
            duration=duration,
            cost=cost,
            description=description,
            note=note,
        )
    def recalc_segment(self, request: SegmentRouteRequest) -> RouteSegment:
        """重算单段交通(前端点选某段交通后, 只改这一段)"""
        origin = {
            "name": request.from_name,
            "address": request.from_address or "",
            "location": request.from_location,
        }
        destination = {
            "name": request.to_name,
            "address": request.to_address or "",
            "location": request.to_location,
        }
        mode = request.route_type
        transportation = request.transportation or "公共交通"
        # 打车/自驾复用驾车路径(高德无独立打车接口), 骑行用高德骑行接口
        amap_mode = "driving" if mode in ("taxi", "driving") else mode

        info = self.amap_service.plan_route_by_coordinates(
            origin["location"],
            destination["location"],
            route_type=amap_mode,
            city=request.city,
        )

        distance = float(info.get("distance") or 0)
        duration = int(info.get("duration") or 0)

        if mode in ("walking", "riding"):
            cost = 0.0
        elif mode == "transit":
            cost = float(info.get("cost") or 0)
        elif mode == "driving":
            cost = distance / 1000.0 * 1.2  # 自驾油耗/磨损粗略估算
        else:  # taxi
            cost = estimate_taxi_cost(distance)

        label = {
            "walking": "步行",
            "transit": "公共交通",
            "driving": "自驾",
            "taxi": "打车",
            "riding": "骑行",
        }.get(mode, mode)

        description = f"{label}{distance / 1000.0:.1f}公里, 约{max(duration // 60, 1)}分钟"
        if cost > 0:
            description += f", 费用约{cost:.0f}元"

        return RouteSegment(
            from_name=origin["name"],
            to_name=destination["name"],
            from_address=origin.get("address", ""),
            to_address=destination.get("address", ""),
            from_location=origin["location"],
            to_location=destination["location"],
            route_type=mode,
            distance=distance,
            duration=duration,
            cost=cost,
            description=description,
            transfer_details=info.get("transfer_details"),
            steps=info.get("steps", []),
        )

    def _rebuild_day_routes(
        self,
        day: DayPlan,
        city: str,
        day_overrides: Dict[tuple, str],
        start_hotel: Optional[Hotel] = None,
        ctx: Optional[PlanContext] = None,
    ) -> List[RouteSegment]:
        """景点顺序变化后, 按新顺序重建当日路线; 已选定的交通方式优先应用"""
        stops = rebuild_stops(day, start_hotel)
        if len(stops) < 2:
            return day.routes or []

        rainy = is_rainy(self._get_weather_list(ctx), day.date)
        routes: List[RouteSegment] = []
        for i in range(len(stops) - 1):
            origin = stops[i]
            destination = stops[i + 1]
            override_mode = day_overrides.get((day.day_index, origin["name"], destination["name"]))
            try:
                if override_mode:
                    segment = self.recalc_segment(SegmentRouteRequest(
                        from_name=origin["name"],
                        to_name=destination["name"],
                        from_address=origin.get("address", ""),
                        to_address=destination.get("address", ""),
                        from_location=origin["location"],
                        to_location=destination["location"],
                        route_type=override_mode,
                        city=city,
                        transportation=day.transportation,
                    ))
                else:
                    segment, _ = self._compute_segment_route(
                        origin, destination, city, day.transportation, rainy, False, None
                    )
                routes.append(segment)
            except Exception as e:
                print(f"⚠️ 重建路线失败({origin['name']} -> {destination['name']}): {e}")
                routes.append(self._estimate_segment(
                    origin, destination, day.transportation, ctx=ctx, cause=str(e)
                ))
            self._throttle()

        # 保留首日/末日的到达/离开缓冲段
        if day.arrival_note:
            routes.insert(0, make_arrival_segment(stops[0] if stops else None))
        if day.departure_note:
            routes.append(make_departure_segment(stops[-1] if stops else None))

        return routes

    def _apply_overrides_to_routes(
        self,
        day: DayPlan,
        city: str,
        day_overrides: Dict[tuple, str]
    ) -> Optional[List[RouteSegment]]:
        """行程顺序未变时, 只重算用户指定了交通方式的路段"""
        routes = list(day.routes or [])
        changed = False
        for i, route in enumerate(routes):
            if route.route_type in ("arrival", "departure"):
                continue
            override_mode = day_overrides.get((day.day_index, route.from_name, route.to_name))
            if not override_mode or not route.from_location or not route.to_location:
                continue
            try:
                routes[i] = self.recalc_segment(SegmentRouteRequest(
                    from_name=route.from_name,
                    to_name=route.to_name,
                    from_address=route.from_address or "",
                    to_address=route.to_address or "",
                    from_location=route.from_location,
                    to_location=route.to_location,
                    route_type=override_mode,
                    city=city,
                    transportation=day.transportation,
                ))
                changed = True
            except Exception as e:
                print(f"⚠️ 单段重算失败({route.from_name} -> {route.to_name}): {e}")
        return routes if changed else None

    def _apply_manual_edits(
        self,
        request: ReplanRequest,
        edited: TripPlan,
        ctx: Optional[PlanContext] = None,
    ) -> TripPlan:
        """编辑行程: 用户手动调整景点顺序(可跨天)/删除景点/改交通后, 只重算受影响的路线"""
        overrides: Dict[tuple, str] = {}
        for ch in request.segment_changes or []:
            di = int(safe_int(ch.day_index, -1))
            if di < 0 or not ch.route_type:
                continue
            overrides[(di, ch.from_name or "", ch.to_name or "")] = ch.route_type

        final_days: List[DayPlan] = []
        changed = False
        prev_hotel: Optional[Hotel] = None
        for day in edited.days:
            route_attr_names = extract_route_attraction_names(day, prev_hotel)
            edited_attr_names = [a.name for a in day.attractions]
            day_overrides = {key: value for key, value in overrides.items() if key[0] == day.day_index}

            # 前端本地移动景点后会生成占位路线(description == LOCAL_PLACEHOLDER),
            # 该天需要后台重算真实路线
            has_placeholder = any(
                (r.description or "") == "LOCAL_PLACEHOLDER"
                for r in (day.routes or [])
            )

            if route_attr_names != edited_attr_names or has_placeholder:
                # 景点顺序/数量发生变化, 或存在本地占位路线 -> 按新顺序重建整日路线
                new_routes = self._rebuild_day_routes(day, edited.city, day_overrides, prev_hotel, ctx=ctx)
                final_days.append(day.model_copy(update={"routes": new_routes}))
                changed = True
            elif day_overrides:
                new_routes = self._apply_overrides_to_routes(day, edited.city, day_overrides)
                if new_routes is not None:
                    final_days.append(day.model_copy(update={"routes": new_routes}))
                    changed = True
                else:
                    final_days.append(day)
            else:
                final_days.append(day)

            prev_hotel = day.hotel

        if not changed:
            return edited

        trip_request = self._request_from_plan(edited, request.feedback or "编辑行程")
        skeleton = {"overall_suggestions": edited.overall_suggestions}
        return self._assemble_plan(final_days, skeleton, trip_request, ctx=ctx)

    def regenerate_narrative(self, plan: TripPlan) -> TripPlan:
        """润色/重写每日描述与总体建议(不改动行程结构), 供用户手动触发"""
        trip_request = self._request_from_plan(plan, "润色行程描述")
        narrative = self._regenerate_narrative(plan.days, trip_request)
        overall = narrative.get("overall_suggestions") or plan.overall_suggestions
        desc_map = {
            int(d.get("day_index", -1)): d.get("description", "")
            for d in narrative.get("days") or []
            if isinstance(d, dict) and d.get("description")
        }
        new_days = [
            day.model_copy(update={"description": desc_map[day.day_index]})
            if day.day_index in desc_map else day
            for day in plan.days
        ]
        return plan.model_copy(update={"overall_suggestions": overall, "days": new_days})

    def _regenerate_narrative(self, days: List[DayPlan], request: TripRequest) -> Dict[str, Any]:
        """重写每日描述与总体建议(不改变景点/餐饮/酒店/顺序)"""
        meal_zh = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐", "snack": "小吃"}
        summary = []
        for d in days:
            attrs = "、".join(a.name for a in d.attractions) or "无"
            meals = "、".join(f"{meal_zh.get(m.type, m.type)}{m.name}" for m in d.meals) or "无"
            summary.append({
                "day_index": d.day_index,
                "attractions": attrs,
                "meals": meals,
                "hotel": d.hotel.name if d.hotel else "无",
                "transportation": d.transportation,
            })

        query = (
            f"请基于以下已确定的行程, 重写「每日行程描述」和「总体建议」。\n"
            f"城市: {request.city}\n"
            f"要求:\n"
            f"1. 不得增删/调整任何景点、餐饮、酒店或顺序, 只重写文字描述;\n"
            f"2. 每日描述1-2句, 突出当天亮点; 总体建议2-3句;\n"
            f"3. 只输出JSON, 不要输出解释。\n\n"
            f"当前行程:\n{json.dumps(summary, ensure_ascii=False)}\n\n"
            f"输出格式:\n"
            f'{{"overall_suggestions":"...","days":[{{"day_index":0,"description":"..."}}]}}\n'
        )
        try:
            response = self._run_agent(self.planner_agent, query)
            return extract_json_object(response) or {}
        except Exception as e:
            print(f"⚠️ 编辑行程重写描述失败: {e}")
            return {}

    def _calculate_routes(self, skeleton: Dict[str, Any], request: TripRequest, ctx: Optional[PlanContext] = None) -> List[DayPlan]:
        """Layer 3(包装): 对skeleton中的全部天计算真实路线"""
        relaxed = "休闲" in request.preferences or "轻松" in (request.free_text_input or "")
        return self._calculate_routes_for_days(
            skeleton.get("days") or [],
            city=request.city,
            transportation=request.transportation,
            accommodation=request.accommodation,
            relaxed=relaxed,
            daily_transport_budget=request.daily_transport_budget,
            arrival_time=request.arrival_time,
            departure_time=request.departure_time,
            total_days=request.travel_days,
            ctx=ctx,
        )

    def _calculate_routes_for_days(
        self,
        days_data: List[Dict[str, Any]],
        city: str,
        transportation: str,
        accommodation: str = "",
        relaxed: bool = False,
        daily_transport_budget: Optional[float] = None,
        arrival_time: Optional[str] = None,
        departure_time: Optional[str] = None,
        total_days: Optional[int] = None,
        prev_hotel: Optional[Hotel] = None,
        ctx: Optional[PlanContext] = None,
    ) -> List[DayPlan]:
        """Layer 3: 逐段拉取多方式候选, 评分选方式, 汇总真实路线"""
        if total_days is None:
            total_days = len(days_data)
        # 天气从请求上下文读(不再读 self._last_weather)
        if ctx is None:
            ctx = PlanContext(city=city)
        weather_list = self._get_weather_list(ctx)
        day_plans: List[DayPlan] = []
        featured_breakfast_count = 0  # 整个行程只保留最多2次外出特色早餐

        for day_data in days_data:
            if not isinstance(day_data, dict):
                continue

            day_index = int(day_data.get("day_index", len(day_plans)))
            day_start, day_end = day_window(day_index, total_days, arrival_time, departure_time)
            day_slots = available_slots(day_index, total_days, arrival_time, departure_time)

            # 解析酒店(最后一天仍以酒店为起点, 只是不再"回酒店")
            hotel = None
            hotel_data = day_data.get("hotel") or {}
            if hotel_data:
                try:
                    hotel = Hotel(
                        name=hotel_data.get("name", ""),
                        address=hotel_data.get("address", ""),
                        location=to_location(hotel_data.get("location")),
                        price_range=str(hotel_data.get("price_range", "")),
                        rating=str(hotel_data.get("rating", "")),
                        distance=str(hotel_data.get("distance", "")),
                        type=str(hotel_data.get("type", "")),
                        estimated_cost=safe_int(hotel_data.get("estimated_cost")),
                    )
                except Exception as e:
                    print(f"⚠️ 解析酒店失败: {str(e)}")

            # 解析节点(先按就餐时段过滤、再按'每时段先就餐再景点'排序)
            nodes = filter_and_order_nodes(
                day_data.get("nodes") or [],
                day_start,
                day_end,
                day_slots,
            )

            # 外出特色早餐只保留前2次, 其余改为"早餐自理"
            for node in nodes:
                if node.get("type") == "meal" and node.get("meal_type") == "breakfast" and node.get("location"):
                    if featured_breakfast_count < 2:
                        featured_breakfast_count += 1
                    else:
                        node["name"] = "早餐自理"
                        node["address"] = ""
                        node["location"] = None
                        node["description"] = "自行解决早餐"
                        node.pop("poi_id", None)

            attractions: List[Attraction] = []
            meals: List[Meal] = []
            stops: List[Dict[str, Any]] = []

            # 换酒店时: 一天的起点是上一家酒店(酒店A), 终点是当天酒店(酒店B);
            # 不额外生成"酒店A -> 酒店B"的独立路段。
            is_hotel_change = (
                day_index > 0
                and prev_hotel is not None
                and prev_hotel.location is not None
                and hotel is not None
                and hotel.location is not None
                and hotel.name != prev_hotel.name
            )
            start_hotel = prev_hotel if is_hotel_change else hotel

            # 起点为酒店(换酒店时从上一家酒店出发, 中午退房)
            if start_hotel and start_hotel.location:
                stops.append({
                    "name": start_hotel.name,
                    "address": start_hotel.address,
                    "location": start_hotel.location,
                    "kind": "hotel",
                })

            for node in nodes:
                if not isinstance(node, dict):
                    continue
                node_type = node.get("type")
                location = to_location(node.get("location"))
                if node_type == "attraction":
                    attr = Attraction(
                        name=node.get("name", ""),
                        address=node.get("address", ""),
                        location=location,
                        visit_duration=safe_int(node.get("visit_duration"), 120),
                        description=node.get("description", ""),
                        category=node.get("category", "景点"),
                        rating=safe_float(node.get("rating")) or None,
                        poi_id=node.get("poi_id", ""),
                        ticket_price=safe_int(node.get("ticket_price")),
                    )
                    attractions.append(attr)
                    if location:
                        stops.append({"name": attr.name, "address": attr.address, "location": location, "kind": "attraction"})
                elif node_type == "meal":
                    meal_type = node.get("meal_type") or "lunch"
                    meal = Meal(
                        type=meal_type,
                        name=node.get("name", ""),
                        address=node.get("address"),
                        location=location,
                        description=node.get("description"),
                        estimated_cost=safe_int(node.get("estimated_cost")),
                        rating=safe_float(node.get("rating")) or None,
                        price_range=node.get("price_range"),
                        poi_id=node.get("poi_id"),
                    )
                    meals.append(meal)
                    if location:
                        stops.append({"name": meal.name, "address": meal.address or "", "location": location, "kind": "meal"})

            # 终点回到酒店(最后一天不回酒店)
            if hotel and hotel.location and len(stops) > 1 and day_index != total_days - 1:
                stops.append({
                    "name": hotel.name,
                    "address": hotel.address,
                    "location": hotel.location,
                    "kind": "hotel",
                })

            date = day_data.get("date") or ""
            rainy = is_rainy(weather_list, date)
            budget_remaining = daily_transport_budget

            # 逐段计算真实路线: 拉多方式候选 -> 评分选方式 -> 生成RouteSegment
            routes: List[RouteSegment] = []
            for i in range(len(stops) - 1):
                origin = stops[i]
                destination = stops[i + 1]
                try:
                    segment, budget_remaining = self._compute_segment_route(
                        origin, destination, city, transportation, rainy, relaxed, budget_remaining
                    )
                    routes.append(segment)
                except Exception as e:
                    print(f"⚠️ 路线计算失败({origin['name']} -> {destination['name']}): {str(e)}")
                    routes.append(self._estimate_segment(
                        origin, destination, transportation, ctx=ctx, cause=str(e)
                    ))
                self._throttle()

            # 首日加入到达点、末日加入离开点, 各预留约2小时交通缓冲
            if day_index == 0 and arrival_time:
                routes.insert(0, make_arrival_segment(stops[0] if stops else None))
            if day_index == total_days - 1 and departure_time:
                routes.append(make_departure_segment(stops[-1] if stops else None))

            day_plans.append(DayPlan(
                date=date,
                day_index=day_index,
                description=day_data.get("description", ""),
                transportation=day_data.get("transportation", transportation),
                accommodation=day_data.get("accommodation", accommodation),
                hotel=hotel,
                attractions=attractions,
                meals=meals,
                routes=routes,
            ))

            prev_hotel = hotel

        return day_plans

    # ============ Layer 4: 整合组装(纯代码) ============

    def _assemble_plan(
        self,
        day_plans: List[DayPlan],
        skeleton: Dict[str, Any],
        request: TripRequest,
        ctx: Optional[PlanContext] = None,
    ) -> TripPlan:
        """Layer 4(纯代码): 汇总Layer2节点顺序 + Layer3真实路线, 组装最终TripPlan。

        每日描述与综合建议均来自 Layer 2, 这里做数据整合、预算计算,
        以及首日/末日的时间段与到达/离开标注。
        """
        overall = skeleton.get("overall_suggestions") or "祝您旅途愉快!"

        total_days = len(day_plans)
        arrival_hour = parse_hour(request.arrival_time)
        departure_hour = parse_hour(request.departure_time)

        annotated_days: List[DayPlan] = []
        for day in day_plans:
            slots = available_slots(day.day_index, total_days, request.arrival_time, request.departure_time)
            annotated_days.append(day.model_copy(update={
                "time_slots": slots,
                "arrival_note": period_label(arrival_hour, "arrival") if day.day_index == 0 else None,
                "departure_note": period_label(departure_hour, "departure") if day.day_index == total_days - 1 else None,
            }))

        # 相邻两天酒店不同时, 换酒店当天起点为上一家酒店、终点为当天酒店(已在Layer3处理)
        budget = compute_budget(annotated_days)

        return TripPlan(
            city=request.city,
            start_date=request.start_date,
            end_date=request.end_date,
            arrival_time=request.arrival_time,
            departure_time=request.departure_time,
            days=annotated_days,
            weather_info=self._build_weather_info(self._get_weather_list(ctx)),
            weather_source=ctx.weather_source if ctx is not None else "none",
            overall_suggestions=overall,
            budget=budget,
            degraded=bool(ctx.degraded) if ctx is not None else False,
            degradation_reason=ctx.degradation_reason if ctx is not None else None,
            notices=list(ctx.notices) if ctx is not None else [],
        )

    def _build_weather_info(self, weather: List[Dict[str, Any]]) -> List[WeatherInfo]:
        info = []
        for item in weather:
            try:
                info.append(WeatherInfo(**item))
            except Exception:
                continue
        return info

    def plan_trip(
        self,
        request: TripRequest,
        progress_callback: Optional[Callable[[int, str], None]] = None
    ) -> TripPlan:
        """四层流水线生成旅行计划"""
        def report(percent: int, status: str):
            if progress_callback:
                try:
                    progress_callback(percent, status)
                except Exception:
                    pass

        try:
            print(f"\n{'='*60}")
            print(f"🚀 开始四层多智能体协作规划旅行...")
            print(f"目的地: {request.city}")
            print(f"日期: {request.start_date} 至 {request.end_date}")
            print(f"天数: {request.travel_days}天")
            print(f"{'='*60}\n")

            # 请求态显式化: 本次请求的城市/天气/降级通知全部放在 ctx 里,
            # 单例对象不再写 self._current_city / self._last_weather(P0-1)
            ctx = PlanContext(city=request.city)

            # ============ 阶段0: 景点 + 天气(并行) ============
            print("📦 阶段0: 并行采集景点与天气...")
            report(5, "📦 阶段0: 并行采集景点与天气...")
            stage0 = self._collect_attractions_and_weather(request)
            attractions = self._normalize_candidates(
                extract_json_array(stage0.get("attractions", "")), "attraction", city=request.city
            )
            agent_weather = extract_json_array(stage0.get("weather", ""))
            print(f"   景点: {len(attractions)} 个, 天气(Agent): {len(agent_weather)} 条")
            report(25, "✅ 阶段0 景点与天气采集完成")

            # 天气: 高德 REST 预报优先(确定性), Agent 结果仅作备份, 来源必须可见(P0-3)
            resolution = resolve_weather(
                AmapWeatherProvider(self.amap_service),
                request.city,
                agent_weather=agent_weather,
            )
            weather = resolution.as_dicts()
            ctx.set_weather(weather, resolution.source)
            for notice in resolution.notices:
                ctx.add_notice(notice, DEGRADE_WEATHER_UNAVAILABLE)
            print(f"   天气来源: {resolution.source}({len(weather)} 条)")

            # ============ 阶段1: 酒店(依赖景点) ============
            print("🏨 阶段1: 酒店Agent根据景点就近选择酒店...")
            report(30, "🏨 阶段1: 酒店Agent根据景点就近选择酒店...")
            hotels_raw = self._collect_hotels(request, attractions)
            hotels = self._normalize_candidates(extract_json_array(hotels_raw), "hotel", city=request.city)
            print(f"   酒店: {len(hotels)} 个")
            report(40, "✅ 阶段1 酒店采集完成")

            candidates = {
                "attractions": attractions,
                "hotels": hotels,
                "restaurants": [],
                "weather": weather,
            }

            # ============ 阶段2: 行程规划(景点顺序 + 酒店 + 餐次占位) ============
            print("🧭 阶段2: 行程规划Agent安排每日动线...")
            report(45, "🧭 阶段2: 行程规划Agent安排每日动线...")
            skeleton = self._run_layer2(request, candidates)
            days_data = skeleton.get("days") or []
            if not days_data:
                raise ValueError("行程规划Agent未返回有效的days数据")
            # 确定性补全缺失的餐次占位(到达/离开日按时间窗判断, 全天必含三餐)
            ensure_required_meals(days_data, request.arrival_time, request.departure_time, request.travel_days)
            print(f"   规划出 {len(days_data)} 天行程")
            report(55, "✅ 阶段2 每日动线完成")

            # ============ 阶段3: 餐饮(依赖动线, 顺路推荐) ============
            print("🍜 阶段3: 餐饮Agent按动线顺路推荐餐厅...")
            report(58, "🍜 阶段3: 餐饮Agent按动线顺路推荐餐厅...")
            restaurants = self._collect_restaurants_for_skeleton(skeleton, request, weather)
            skeleton = self._merge_restaurants(skeleton, restaurants)
            print(f"   推荐 {len(restaurants)} 个餐次")
            report(62, "✅ 阶段3 餐饮推荐完成")

            # ============ Layer 3: 路径计算(纯代码) ============
            print("🛣️  Layer 3: 路径计算层(纯代码, 逐段调用高德)...")
            report(62, "🛣️ Layer 3: 正在逐段计算真实路线...")
            day_plans = self._calculate_routes(skeleton, request, ctx=ctx)
            total_routes = sum(len(d.routes) for d in day_plans)
            # 只统计真实移动段: 到达/离开缓冲各 7200s 会虚增总耗时约 4 小时(IMPROVEMENTS.md P1-2)
            moving_routes = [
                r for d in day_plans for r in d.routes
                if r.route_type not in ("arrival", "departure")
            ]
            total_duration = sum(r.duration for r in moving_routes)
            total_cost = sum(r.cost for r in moving_routes)
            print(f"   计算 {total_routes} 段路线(其中 {len(moving_routes)} 段为实际移动), 总耗时约{total_duration//60}分钟, 交通费用约{total_cost:.0f}元")
            report(80, "✅ Layer 3 真实路线计算完成")

            # ============ Layer 4: 整合组装(纯代码) ============
            print("📝 Layer 4: 整合组装层(纯代码, 汇总Layer2+Layer3)...")
            report(82, "📝 Layer 4: 正在整合Layer2节点与Layer3路线...")
            trip_plan = self._assemble_plan(day_plans, skeleton, request, ctx=ctx)

            # 记忆: 记录初始计划摘要(供后续一键重排回溯上下文)
            self._remember(
                self._summarize_plan(trip_plan, "[初始计划] "),
                importance=0.9,
                metadata={"type": "initial_plan"}
            )

            report(100, "✅ 完成!")

            print(f"{'='*60}")
            print(f"✅ 旅行计划生成完成!")
            print(f"{'='*60}\n")
            return trip_plan

        except Exception as e:
            print(f"❌ 生成旅行计划失败: {str(e)}")
            import traceback
            traceback.print_exc()
            report(100, "⚠️ 规划失败, 已返回降级说明")
            return self._degraded_plan(request, reason=DEGRADE_PLANNER_FAILED, error=e)

    # ============ 一键重排 ============

    def _request_from_plan(self, plan: TripPlan, feedback: str = "") -> TripRequest:
        """从已有TripPlan还原出TripRequest(供组装层使用)"""
        first_day = plan.days[0] if plan.days else None
        return TripRequest(
            city=plan.city,
            start_date=plan.start_date,
            end_date=plan.end_date,
            travel_days=len(plan.days),
            transportation=(first_day.transportation if first_day else "公共交通"),
            accommodation=(first_day.accommodation if first_day else ""),
            preferences=[],
            free_text_input=feedback,
            arrival_time=plan.arrival_time,
            departure_time=plan.departure_time,
        )

    def _remember(self, content: str, importance: float = 0.7, metadata: Optional[Dict[str, Any]] = None):
        """写入工作记忆(轻量, 会话内有效)"""
        try:
            self.memory.add_memory(
                content,
                memory_type="working",
                importance=importance,
                metadata=metadata,
                auto_classify=False
            )
        except Exception as e:
            print(f"⚠️ 记忆写入失败: {e}")

    def _get_recent_memories(self, limit: int = 6) -> List[str]:
        """读取最近的工作记忆内容(用于重排上下文)"""
        try:
            wm = self.memory.memory_types.get("working")
            if wm and hasattr(wm, "get_recent"):
                return [m.content for m in wm.get_recent(limit)]
        except Exception as e:
            print(f"⚠️ 记忆读取失败: {e}")
        return []

    def _summarize_plan(self, plan: TripPlan, prefix: str = "") -> str:
        """生成计划摘要(供工作记忆存储, 控制长度)"""
        parts = [f"{prefix}{plan.city} {plan.start_date}~{plan.end_date} 共{len(plan.days)}天"]
        for d in plan.days:
            attrs = "、".join(a.name for a in d.attractions[:3])
            parts.append(f"第{d.day_index + 1}天: {attrs}")
        return "；".join(parts)

    # ============ 重排 Map 阶段: 补充候选采集(复用资源 Agent) ============

    def _build_replan_attraction_query(self, request: ReplanRequest, original: TripPlan) -> str:
        return (
            f"请为{original.city}搜索与用户反馈相关的替代/补充景点, 并返回结构化JSON数组(必须含真实经纬度)。\n"
            f"用户反馈: {request.feedback}\n"
            f"优先考虑室内、博物馆、商场、美术馆等适合当前场景的场所。"
        )

    def _build_replan_restaurant_query(self, request: ReplanRequest, original: TripPlan) -> str:
        return (
            f"请为{original.city}搜索与用户反馈相关的餐厅, 并返回结构化JSON数组(必须含真实经纬度)。\n"
            f"用户反馈: {request.feedback}\n"
            f"输出格式(普通餐厅数组):\n"
            f'[{{"name":"餐厅名","address":"地址","location":{{"longitude":116.4,"latitude":39.9}},"cuisine":"菜系","rating":4.5,"price_range":"人均100元","estimated_cost":100,"poi_id":"...","description":"推荐理由"}}]'
        )

    def _collect_replan_candidates(
        self,
        request: ReplanRequest,
        original: TripPlan
    ) -> Dict[str, List[Dict[str, Any]]]:
        """重排 Map 阶段: 按反馈决定是否需要补充采集新POI(复用资源 Agent, 并行)"""
        candidates: Dict[str, List[Dict[str, Any]]] = {"attractions": [], "restaurants": []}
        queries: Dict[str, Any] = {}

        if needs_attraction_search(request.feedback):
            queries["attractions"] = (self.attraction_agent, self._build_replan_attraction_query(request, original))
        if needs_restaurant_search(request.feedback):
            queries["restaurants"] = (self.restaurant_agent, self._build_replan_restaurant_query(request, original))

        if not queries:
            return candidates

        responses: Dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=2) as executor:
            future_map = {
                key: executor.submit(self._run_agent, agent, query)
                for key, (agent, query) in queries.items()
            }
            for key, future in future_map.items():
                try:
                    responses[key] = future.result()
                except Exception as e:
                    print(f"❌ 重排补充采集 {key} 失败: {e}")
                    responses[key] = ""

        candidates["attractions"] = self._normalize_candidates(
            extract_json_array(responses.get("attractions", "")), "attraction"
        )
        candidates["restaurants"] = self._normalize_candidates(
            extract_json_array(responses.get("restaurants", "")), "restaurant"
        )
        return candidates

    def _build_replanner_query(
        self,
        request: ReplanRequest,
        original: TripPlan,
        candidates: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        recent_memories: Optional[List[str]] = None,
        mode: str = "smart"
    ) -> str:
        start_day = normalize_start_day(request, original)
        state_lines = [f"- 当前所在天: 第{start_day + 1}天(day_index={start_day})"]
        if request.current_location:
            state_lines.append(f"- 当前位置: {request.current_location}")
        if request.current_time:
            state_lines.append(f"- 当前时间: {request.current_time}")
        current_state = "\n".join(state_lines)

        rules = SINGLE_DAY_REPLANNER_RULES if mode == "single_day" else REPLANNER_RULES

        # GSSC上下文工程: Gather(历史反馈记忆/当前状态) -> Select -> Structure -> Compress
        packets = [
            ContextPacket(content=current_state, metadata={"type": "task_state"}),
        ]
        if recent_memories:
            packets.append(ContextPacket(
                content="\n".join(f"- {m}" for m in recent_memories),
                metadata={"type": "related_memory"}
            ))

        built_context = self.context_builder.build(
            user_query=request.feedback,
            conversation_history=[],
            system_instructions=rules,
            additional_packets=packets
        )

        # 当前计划是重排的核心上下文, 直接完整注入, 避免被压缩/裁剪
        plan_json = json.dumps(original.model_dump(), ensure_ascii=False)

        # 补充候选(重排 Map 阶段由资源 Agent 采集的新POI)
        candidates_block = ""
        new_attractions = (candidates or {}).get("attractions") or []
        new_restaurants = (candidates or {}).get("restaurants") or []
        if new_attractions or new_restaurants:
            candidates_block = "\n**补充候选POI(资源Agent按反馈新搜索, 可供替换/新增):**\n"
            if new_attractions:
                candidates_block += f"景点: {json.dumps(new_attractions, ensure_ascii=False)}\n"
            if new_restaurants:
                candidates_block += f"餐厅: {json.dumps(new_restaurants, ensure_ascii=False)}\n"

        mode_note = ""
        if mode == "single_day":
            mode_note = f"\n本次只重排第{start_day + 1}天(day_index={start_day}), 请只输出这一天, 不要输出其他天。\n"

        return f"""{built_context}

**当前旅行计划(完整上下文):**
{plan_json}
{candidates_block}
{mode_note}
请严格按照系统提示词中的JSON格式, 只输出JSON, 不要输出任何解释文字。
"""

    def _run_replanner(
        self,
        request: ReplanRequest,
        original: TripPlan,
        candidates: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        mode: str = "smart"
    ) -> Dict[str, Any]:
        recent_memories = self._get_recent_memories(limit=6)
        query = self._build_replanner_query(request, original, candidates, recent_memories, mode)
        # Reduce: 复用 Layer 2 规划 Agent(无工具, 只做决策)
        response = self._run_agent(self.planner_agent, query)
        return extract_json_object(response)

    def replan_trip(
        self,
        request: ReplanRequest,
        progress_callback: Optional[Callable[[int, str], None]] = None
    ) -> TripPlan:
        """一键重排: 保留已完成天, 重排剩余天, 重算剩余路线"""
        def report(percent: int, status: str):
            if progress_callback:
                try:
                    progress_callback(percent, status)
                except Exception:
                    pass

        original = request.trip_plan
        if not original.days:
            return original

        start_day = normalize_start_day(request, original)
        # 请求态显式化(P0-1): 城市/天气从原计划进入 ctx, 不写实例属性
        ctx = PlanContext(
            city=original.city,
            weather=[w.model_dump() for w in original.weather_info],
            weather_source=original.weather_source or "none",
        )

        # 记忆: 记录本次重排反馈
        self._remember(
            f"[重排反馈] {request.feedback}",
            importance=0.9,
            metadata={"type": "feedback", "day_index": start_day}
        )

        mode = getattr(request, "mode", "smart") or "smart"

        try:
            print(f"\n{'='*60}")
            print(f"🔄 开始一键重排: 模式={mode}, 从第{start_day + 1}天起")
            print(f"反馈: {request.feedback}")
            print(f"{'='*60}\n")
            report(5, "🔄 正在理解当前行程与反馈...")

            # 模式1: 编辑行程(按用户手动调整的景点顺序/删除/交通方式, 只重算受影响路线)
            if mode == "edit":
                report(30, "✏️ 编辑行程: 正在按你的调整重算路线...")
                trip_plan = self._apply_manual_edits(request, original, ctx=ctx)
                self._remember(
                    self._summarize_plan(trip_plan, "[编辑行程] "),
                    importance=0.8,
                    metadata={"type": "manual_edit"}
                )
                report(100, "✅ 行程调整完成!")
                print(f"{'='*60}")
                print(f"✅ 编辑行程完成!")
                print(f"{'='*60}\n")
                return trip_plan

            # 模式2/3: smart / single_day 走 planner 重排
            # Map: 按反馈补充采集新POI(复用资源 Agent, 并行)
            candidates = self._collect_replan_candidates(request, original)
            if candidates["attractions"] or candidates["restaurants"]:
                report(
                    30,
                    f"✅ 补充采集候选POI(景点{len(candidates['attractions'])} 餐厅{len(candidates['restaurants'])})"
                )

            # Reduce: planner(无工具)基于当前计划+补充候选重排
            skeleton = self._run_replanner(request, original, candidates, mode)
            new_days_data = skeleton.get("days") or []
            if not new_days_data:
                report(100, "⚠️ 未生成有效的重排方案, 保留原计划")
                return original

            report(45, "✅ 重排方案生成, 正在计算新路线...")

            new_days_map: Dict[int, Dict[str, Any]] = {}
            for i, d in enumerate(new_days_data):
                if isinstance(d, dict):
                    idx = int(safe_int(d.get("day_index"), i))
                    new_days_map[idx] = d

            # 决定需要变更的天集合
            if mode == "single_day":
                change_set = {start_day}
            else:
                change_set = {d.day_index for d in original.days if d.day_index >= start_day}

            final_days: List[DayPlan] = []
            changed_days_data: List[Dict[str, Any]] = []
            first_changed_prev_hotel: Optional[Hotel] = None
            first_changed_seen = False

            for day in original.days:
                if day.day_index not in change_set:
                    final_days.append(day)
                    continue
                if day.day_index in new_days_map:
                    if not first_changed_seen:
                        first_changed_seen = True
                        # 第一个被重算的天, 起点是前一天(原计划)的酒店
                        if day.day_index > 0 and day.day_index - 1 < len(original.days):
                            first_changed_prev_hotel = original.days[day.day_index - 1].hotel
                    changed = new_days_map[day.day_index]
                    # 兜底: 如果LLM漏掉日期, 用原始日期补齐
                    if not changed.get("date"):
                        changed["date"] = day.date
                    changed_days_data.append(changed)
                else:
                    # LLM未返回该天, 保持原样
                    final_days.append(day)

            if changed_days_data:
                transportation = original.days[start_day].transportation if original.days else "公共交通"
                accommodation = original.days[start_day].accommodation if original.days else ""
                relaxed = any(k in request.feedback for k in ("轻松", "少走", "累", "慢一点"))
                recalculated = self._calculate_routes_for_days(
                    changed_days_data,
                    city=original.city,
                    transportation=transportation,
                    accommodation=accommodation,
                    relaxed=relaxed,
                    daily_transport_budget=request.daily_transport_budget,
                    arrival_time=original.arrival_time,
                    departure_time=original.departure_time,
                    total_days=len(original.days),
                    prev_hotel=first_changed_prev_hotel,
                    ctx=ctx,
                )
                final_days.extend(recalculated)

            final_days.sort(key=lambda d: d.day_index)

            report(85, "📝 正在整合新计划与预算...")
            if not skeleton.get("overall_suggestions"):
                skeleton["overall_suggestions"] = original.overall_suggestions
            trip_request = self._request_from_plan(original, request.feedback)
            trip_plan = self._assemble_plan(final_days, skeleton, trip_request, ctx=ctx)

            # 记忆: 记录重排后的计划摘要
            self._remember(
                self._summarize_plan(trip_plan, "[重排结果] "),
                importance=0.8,
                metadata={"type": "replan_result"}
            )

            report(100, "✅ 重排完成!")

            print(f"{'='*60}")
            print(f"✅ 一键重排完成!")
            print(f"{'='*60}\n")
            return trip_plan

        except Exception as e:
            print(f"❌ 一键重排失败: {str(e)}")
            import traceback
            traceback.print_exc()
            report(100, "⚠️ 重排失败, 保留原计划")
            return original

    def _degraded_plan(
        self,
        request: TripRequest,
        reason: str,
        error: Optional[BaseException] = None,
    ) -> TripPlan:
        """规划失败时的**诚实降级**计划。

        历史实现(_create_fallback_plan)会编造景点("北京景点1")、写死北京坐标、
        三餐无地址, 却返回 `success=True` —— 用户无法分辨"真计划"和"假数据"
        (IMPROVEMENTS.md P0-4)。现在改为: 不编造任何 POI, 明确告知失败。
        """
        detail = f"({type(error).__name__}: {error})" if error else ""
        notice = f"行程生成失败, 本次未能产出可用的每日行程{detail}。请稍后重试或减短天数。"
        return TripPlan(
            city=request.city,
            start_date=request.start_date,
            end_date=request.end_date,
            arrival_time=request.arrival_time,
            departure_time=request.departure_time,
            days=[],
            weather_info=[],
            weather_source="none",
            overall_suggestions=(
                f"抱歉, 为{request.city}{request.travel_days}日游生成行程时发生错误, "
                f"未返回任何景点/餐饮/酒店数据(不做占位编造)。请点击重试。"
            ),
            budget=None,
            degraded=True,
            degradation_reason=reason,
            notices=[notice],
        )


# 全局多智能体系统实例
_multi_agent_planner = None


def get_trip_planner_agent() -> MultiAgentTripPlanner:
    """获取四层多智能体旅行规划系统实例(单例模式)"""
    global _multi_agent_planner

    if _multi_agent_planner is None:
        _multi_agent_planner = MultiAgentTripPlanner()

    return _multi_agent_planner
