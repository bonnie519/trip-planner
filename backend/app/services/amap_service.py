"""高德地图MCP服务封装"""

import json
import re
from typing import List, Dict, Any, Optional
from urllib.parse import urlencode

import requests

from hello_agents.tools import MCPTool
from ..config import get_settings
from ..models.schemas import Location, POIInfo, WeatherInfo

# 全局MCP工具实例
_amap_mcp_tool = None


def get_amap_mcp_tool() -> MCPTool:
    """
    获取高德地图MCP工具实例(单例模式)
    
    Returns:
        MCPTool实例
    """
    global _amap_mcp_tool
    
    if _amap_mcp_tool is None:
        settings = get_settings()
        
        if not settings.amap_api_key:
            raise ValueError("高德地图API Key未配置,请在.env文件中设置AMAP_API_KEY")
        
        # 创建MCP工具
        _amap_mcp_tool = MCPTool(
            name="amap",
            description="高德地图服务,支持POI搜索、路线规划、天气查询等功能",
            server_command=["uvx", "--with", "pydantic<2.14", "amap-mcp-server"],
            env={"AMAP_MAPS_API_KEY": settings.amap_api_key},
            auto_expand=True  # 自动展开为独立工具
        )
        # 标记为可展开, 便于Agent注册时展开为 amap_maps_* 独立工具
        _amap_mcp_tool.expandable = True
        
        print(f"✅ 高德地图MCP工具初始化成功")
        print(f"   工具数量: {len(_amap_mcp_tool._available_tools)}")
        
        # 打印可用工具列表
        if _amap_mcp_tool._available_tools:
            print("   可用工具:")
            for tool in _amap_mcp_tool._available_tools[:5]:  # 只打印前5个
                print(f"     - {tool.get('name', 'unknown')}")
            if len(_amap_mcp_tool._available_tools) > 5:
                print(f"     ... 还有 {len(_amap_mcp_tool._available_tools) - 5} 个工具")
    
    return _amap_mcp_tool


class AmapService:
    """高德地图服务封装类"""
    
    def __init__(self):
        """初始化服务"""
        self.mcp_tool = get_amap_mcp_tool()

    @staticmethod
    def _extract_json(text: Any) -> Dict[str, Any]:
        """从MCP工具返回的文本中提取JSON对象"""
        if isinstance(text, dict):
            return text
        if not isinstance(text, str) or not text.strip():
            return {}

        match = re.search(r'\{.*\}', text, re.DOTALL)
        if not match:
            return {}

        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            return {}

    @staticmethod
    def _parse_location(location: Any) -> Optional[Location]:
        """解析高德返回的location字符串 'lng,lat' 或坐标对象"""
        if location is None:
            return None
        if isinstance(location, dict):
            try:
                return Location(
                    longitude=float(location.get('longitude') or location.get('lng') or 0),
                    latitude=float(location.get('latitude') or location.get('lat') or 0),
                )
            except (TypeError, ValueError):
                return None
        if isinstance(location, str):
            parts = location.split(',')
            if len(parts) >= 2:
                try:
                    return Location(longitude=float(parts[0]), latitude=float(parts[1]))
                except ValueError:
                    return None
        return None

    def search_poi_raw(self, keywords: str, city: str, citylimit: bool = True) -> List[Dict[str, Any]]:
        """
        搜索POI并返回原始字典列表(高德返回的pois数组, 含location经纬度)

        直接调用高德 Web 服务 REST API, 避免 amap-mcp-server 返回非法JSON的问题。

        Args:
            keywords: 搜索关键词
            city: 城市
            citylimit: 是否限制在城市范围内

        Returns:
            原始POI字典列表
        """
        try:
            settings = get_settings()
            key = settings.amap_api_key
            if not key:
                raise ValueError("AMAP_API_KEY未配置")

            params = {
                "key": key,
                "keywords": keywords,
                "city": city,
                "citylimit": "true" if citylimit else "false",
                "offset": 20,
                "page": 1,
                "extensions": "base",
            }
            resp = requests.get("https://restapi.amap.com/v3/place/text", params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()

            if data.get("status") != "1":
                print(f"⚠️ 高德POI搜索失败: {data.get('info') or data}")
                return []

            pois = data.get("pois") or []
            return pois if isinstance(pois, list) else []

        except Exception as e:
            print(f"❌ POI搜索失败: {str(e)}")
            return []

    def search_poi(self, keywords: str, city: str, citylimit: bool = True) -> List[POIInfo]:
        """
        搜索POI

        Args:
            keywords: 搜索关键词
            city: 城市
            citylimit: 是否限制在城市范围内

        Returns:
            POI信息列表
        """
        pois = []
        for raw in self.search_poi_raw(keywords, city, citylimit):
            try:
                pois.append(POIInfo(
                    id=str(raw.get("id", "")),
                    name=raw.get("name", ""),
                    type=raw.get("type", ""),
                    address=raw.get("address", ""),
                    location=self._parse_location(raw.get("location")) or Location(longitude=0, latitude=0),
                    tel=raw.get("tel"),
                ))
            except Exception as e:
                print(f"⚠️ 解析POI失败: {str(e)}")
        return pois

    def search_around_raw(
        self,
        location: Location,
        keywords: str = "美食",
        radius: int = 3000
    ) -> List[Dict[str, Any]]:
        """
        周边搜索POI(用于餐饮兜底), 返回原始字典列表

        Args:
            location: 中心点坐标
            keywords: 关键词
            radius: 搜索半径(米)

        Returns:
            原始POI字典列表(含location/name/address)
        """
        try:
            settings = get_settings()
            key = settings.amap_api_key
            if not key:
                raise ValueError("AMAP_API_KEY未配置")

            params = {
                "key": key,
                "location": f"{location.longitude},{location.latitude}",
                "keywords": keywords,
                "radius": radius,
                "offset": 20,
                "page": 1,
                "extensions": "base",
            }
            resp = requests.get("https://restapi.amap.com/v3/place/around", params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()

            if data.get("status") != "1":
                print(f"⚠️ 高德周边搜索失败: {data.get('info') or data}")
                return []

            pois = data.get("pois") or []
            return pois if isinstance(pois, list) else []

        except Exception as e:
            print(f"❌ 周边搜索失败: {str(e)}")
            return []

    def get_weather(self, city: str) -> List[WeatherInfo]:
        """查询天气预报(直接调用高德 Web 服务 REST API, 确定性解析)

        MCP 工具返回的是自由文本, 无法可靠解析(历史实现在这里 `return []`,
        导致"确定性天气"从未生效, 见 IMPROVEMENTS.md P0-3), 因此这里固定走 REST。

        Returns:
            按日期升序的天气列表; 获取失败返回空列表(由 weather.resolve_weather 决定降级)
        """
        settings = get_settings()
        key = settings.amap_api_key
        if not key:
            raise ValueError("AMAP_API_KEY未配置")

        params = {"key": key, "city": city, "extensions": "all"}
        resp = requests.get(
            "https://restapi.amap.com/v3/weather/weatherInfo",
            params=params,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

        if data.get("status") != "1":
            print(f"⚠️ 高德天气查询失败: {data.get('info') or data}")
            return []

        weather_list: List[WeatherInfo] = []
        forecasts = data.get("forecasts") or []
        if forecasts and isinstance(forecasts, list):
            casts = (forecasts[0] or {}).get("casts") or []
            for cast in casts:
                if not isinstance(cast, dict):
                    continue
                weather_list.append(WeatherInfo(
                    date=cast.get("date", ""),
                    day_weather=cast.get("dayweather", ""),
                    night_weather=cast.get("nightweather", ""),
                    day_temp=cast.get("daytemp", 0),
                    night_temp=cast.get("nighttemp", 0),
                    wind_direction=cast.get("daywind", ""),
                    wind_power=cast.get("daypower", ""),
                ))

        # 预报缺失时退回实时天气(仅当日)
        if not weather_list:
            lives = data.get("lives") or []
            if lives and isinstance(lives, list):
                live = lives[0] or {}
                weather_list.append(WeatherInfo(
                    date=(live.get("reporttime") or "")[:10],
                    day_weather=live.get("weather", ""),
                    night_weather=live.get("weather", ""),
                    day_temp=live.get("temperature", 0),
                    night_temp=live.get("temperature", 0),
                    wind_direction=live.get("winddirection", ""),
                    wind_power=live.get("windpower", ""),
                ))

        return weather_list


    def plan_route_by_coordinates(
        self,
        origin: Location,
        destination: Location,
        route_type: str = "walking",
        city: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        根据经纬度坐标规划两点之间的路线(纯代码, 确定性)

        直接调用高德 Web 服务 REST API, 不经过 MCP 服务器,
        避免 amap-mcp-server 对部分方向接口返回非法JSON(single-quote)的问题。

        Args:
            origin: 起点坐标
            destination: 终点坐标
            route_type: 路线类型 (walking/driving/transit)
            city: 城市名称(transit跨城时需要)

        Returns:
            标准化路线信息 dict: {distance, duration, cost, description, transfer_details, raw}
        """
        settings = get_settings()
        key = settings.amap_api_key
        if not key:
            raise ValueError("AMAP_API_KEY未配置")

        url_map = {
            "walking": "https://restapi.amap.com/v3/direction/walking",
            "driving": "https://restapi.amap.com/v3/direction/driving",
            "transit": "https://restapi.amap.com/v3/direction/transit/integrated",
            "riding": "https://restapi.amap.com/v3/direction/riding",
        }
        url = url_map.get(route_type, url_map["walking"])

        params = {
            "origin": f"{origin.longitude},{origin.latitude}",
            "destination": f"{destination.longitude},{destination.latitude}",
            "key": key,
        }
        if route_type == "transit":
            params["city"] = city or ""
            params["cityd"] = city or ""

        resp = requests.get(url, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        if data.get("status") != "1":
            raise ValueError(f"高德路径规划失败: {data.get('info') or data}")

        route = data.get("route") or {}
        if route_type == "transit":
            return self._parse_transit_route(route, data)
        return self._parse_simple_route(route, route_type, data)

    @staticmethod
    def _parse_simple_route(route: Dict[str, Any], route_type: str, raw: Dict[str, Any]) -> Dict[str, Any]:
        """解析步行/驾车路线结果"""
        paths = route.get("paths") or []
        if not paths:
            return {
                "distance": 0,
                "duration": 0,
                "cost": 0,
                "description": "",
                "transfer_details": None,
                "steps": [],
                "raw": raw,
            }

        first = paths[0] or {}
        try:
            distance = float(first.get("distance") or 0)
        except (TypeError, ValueError):
            distance = 0
        try:
            duration = int(float(first.get("duration") or 0))
        except (TypeError, ValueError):
            duration = 0

        nav_steps = first.get("steps") or []
        route_type_label = {"walking": "步行", "driving": "驾车", "riding": "骑行"}.get(route_type, route_type)
        description = f"{route_type_label}{distance / 1000:.1f}公里, 约{max(duration // 60, 1)}分钟"

        # 汇总关键导航步骤作为行驶细节(打车/自驾不返回逐段导航细节, 仅步行保留)
        transfer_details = None
        if route_type == "walking" and nav_steps:
            key_steps = [s.get("instruction") or "" for s in nav_steps if s.get("instruction")]
            transfer_details = "；".join(key_steps[:8]) if key_steps else None

        return {
            "distance": distance,
            "duration": duration,
            "cost": 0,
            "description": description,
            "transfer_details": transfer_details,
            "steps": [],
            "raw": raw,
        }

    @staticmethod
    def _parse_transit_route(route: Dict[str, Any], raw: Dict[str, Any]) -> Dict[str, Any]:
        """解析公共交通路线结果"""
        transits = route.get("transits") or []
        if not transits:
            # 部分情况下高德返回distance/duration但无transits
            try:
                distance = float(route.get("distance") or 0)
            except (TypeError, ValueError):
                distance = 0
            try:
                duration = int(float(route.get("duration") or 0))
            except (TypeError, ValueError):
                duration = 0
            return {"distance": distance, "duration": duration, "cost": 0, "description": "公共交通", "transfer_details": None, "raw": raw}

        first = transits[0] or {}
        try:
            distance = float(first.get("distance") or 0)
        except (TypeError, ValueError):
            distance = 0
        try:
            duration = int(float(first.get("duration") or 0))
        except (TypeError, ValueError):
            duration = 0
        try:
            cost = float(first.get("cost") or 0)
        except (TypeError, ValueError):
            cost = 0

        segments = first.get("segments") or []
        steps: List[Dict[str, Any]] = []

        def num(value: Any, default: float = 0.0) -> float:
            try:
                return float(value or default)
            except (TypeError, ValueError):
                return default

        def walk_text(dist: float) -> str:
            if dist >= 1000:
                return f"步行{dist / 1000:.1f}公里"
            return f"步行{int(dist)}米"

        def stop_name(stop: Any) -> str:
            if isinstance(stop, dict):
                return str(stop.get("name") or "")
            return str(stop or "")

        for seg in segments:
            if not isinstance(seg, dict):
                continue

            # 步行段
            walk = seg.get("walking")
            if isinstance(walk, dict):
                w_dist = num(walk.get("distance"))
                w_dur = int(num(walk.get("duration")))
                if w_dist > 0:
                    steps.append({
                        "type": "walking",
                        "name": "步行",
                        "departure_stop": "",
                        "arrival_stop": "",
                        "distance": w_dist,
                        "duration": w_dur,
                        "via_num": 0,
                        "description": walk_text(w_dist),
                    })

            # 公交/地铁段(高德把地铁线路也放在 bus.buslines 中)
            bus = seg.get("bus")
            if isinstance(bus, dict):
                buslines = bus.get("buslines") or []
                for line in buslines:
                    if not isinstance(line, dict):
                        continue
                    line_name = str(line.get("name") or "公交")
                    line_type = str(line.get("type") or "")
                    dep = stop_name(line.get("departure_stop"))
                    arr = stop_name(line.get("arrival_stop"))
                    b_dist = num(line.get("distance"))
                    b_dur = int(num(line.get("duration")))
                    b_via = int(num(line.get("via_num")))

                    if "地铁" in line_type or "地铁" in line_name:
                        step_type = "railway"
                    else:
                        step_type = "bus"

                    if dep and arr:
                        desc = f"{line_name} {dep} → {arr}"
                    elif dep:
                        desc = f"{line_name} 从{dep}上车"
                    else:
                        desc = f"乘坐{line_name}"

                    steps.append({
                        "type": step_type,
                        "name": line_name,
                        "departure_stop": dep,
                        "arrival_stop": arr,
                        "distance": b_dist,
                        "duration": b_dur,
                        "via_num": b_via,
                        "description": desc,
                    })

            # 铁路段(火车等)
            rail = seg.get("railway")
            if isinstance(rail, dict) and rail.get("name"):
                rail_name = str(rail.get("name") or "轨道交通")
                dep = stop_name(rail.get("departure_stop"))
                arr = stop_name(rail.get("arrival_stop"))
                r_dist = num(rail.get("distance"))
                r_dur = int(num(rail.get("duration")))
                r_via = int(num(rail.get("via_num")))
                steps.append({
                    "type": "railway",
                    "name": rail_name,
                    "departure_stop": dep,
                    "arrival_stop": arr,
                    "distance": r_dist,
                    "duration": r_dur,
                    "via_num": r_via,
                    "description": f"{rail_name} {dep} → {arr}" if dep and arr else f"乘坐{rail_name}",
                })

        transfer_details = " → ".join([s["description"] for s in steps]) if steps else None
        description = f"公共交通{distance / 1000:.1f}公里, 约{max(duration // 60, 1)}分钟, 费用约{cost:.0f}元"

        return {
            "distance": distance,
            "duration": duration,
            "cost": cost,
            "description": description,
            "transfer_details": transfer_details,
            "steps": steps,
            "raw": raw,
        }

    def plan_route(
        self,
        origin_address: str,
        destination_address: str,
        origin_city: Optional[str] = None,
        destination_city: Optional[str] = None,
        route_type: str = "walking"
    ) -> Dict[str, Any]:
        """
        规划路线(地址 -> 地理编码 -> 坐标路径规划, 走REST API)

        Args:
            origin_address: 起点地址
            destination_address: 终点地址
            origin_city: 起点城市
            destination_city: 终点城市
            route_type: 路线类型 (walking/driving/transit)

        Returns:
            路线信息
        """
        try:
            origin = self.geocode(origin_address, origin_city)
            destination = self.geocode(destination_address, destination_city)
            if origin is None or destination is None:
                print("⚠️ 地址地理编码失败, 无法规划路线")
                return {}

            result = self.plan_route_by_coordinates(
                origin,
                destination,
                route_type=route_type,
                city=origin_city or destination_city,
            )
            result["route_type"] = route_type
            return result

        except Exception as e:
            print(f"❌ 路线规划失败: {str(e)}")
            return {}
    
    def geocode(self, address: str, city: Optional[str] = None) -> Optional[Location]:
        """
        地理编码(地址转坐标, 直接调用高德 REST API)

        Args:
            address: 地址
            city: 城市

        Returns:
            经纬度坐标
        """
        try:
            settings = get_settings()
            key = settings.amap_api_key
            if not key:
                raise ValueError("AMAP_API_KEY未配置")

            params = {"key": key, "address": address}
            if city:
                params["city"] = city

            resp = requests.get("https://restapi.amap.com/v3/geocode/geo", params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()

            if data.get("status") != "1":
                print(f"⚠️ 高德地理编码失败: {data.get('info') or data}")
                return None

            geocodes = data.get("geocodes") or []
            if geocodes and isinstance(geocodes, list):
                return self._parse_location(geocodes[0].get("location"))
            return self._parse_location(data.get("location"))

        except Exception as e:
            print(f"❌ 地理编码失败: {str(e)}")
            return None

    def get_static_map_image(
        self,
        locations: List[Location],
        names: Optional[List[str]] = None,
        size: str = "750*500"
    ) -> bytes:
        """
        生成高德静态地图图片(带景点标记和名称标签)

        用于前端导出图片/PDF时替代浏览器中的动态地图,
        避免动态地图canvas因跨域污染导致截图空白。

        不显式传 location/zoom: 高德在含 markers/labels 时会自动以所有
        覆盖物的几何中心为中心点并自动计算 zoom, 从而保证所有点都在图内
        且标注位置精确(显式传 zoom 会导致标注点偏移)。

        Args:
            locations: 景点经纬度坐标列表
            names: 景点名称列表(与locations顺序一致, 用于在地图上显示名称)
            size: 图片尺寸, 格式为 宽*高, 如 750*500

        Returns:
            PNG图片字节
        """
        if not locations:
            raise ValueError("locations不能为空")

        # 高德静态地图API限制: 单张图最多10个标注点/标签
        if len(locations) > 10:
            raise ValueError("高德静态地图单张最多支持10个标注点, 请分组调用")

        settings = get_settings()
        key = settings.amap_api_key
        if not key:
            raise ValueError("AMAP_API_KEY未配置")

        # 构建markers参数: 大小,颜色,标签:lng,lat;lng,lat (标签留空表示用纯色圆点)
        marker_points = ";".join(f"{loc.longitude},{loc.latitude}" for loc in locations)
        markers = f"mid,0xFF0000,:{marker_points}"

        # 构建labels参数: content,font,bold,fontSize,fontColor,background:lng,lat
        # font: 0=微软雅黑, bold: 1=粗体, 名称最多15字符
        labels_param = None
        if names:
            label_parts = []
            for name, loc in zip(names, locations):
                clean_name = (name or "").strip()[:15] or "景点"
                label_parts.append(
                    f"{clean_name},0,1,14,0xFFFFFF,0x4CAF50:{loc.longitude},{loc.latitude}"
                )
            labels_param = "|".join(label_parts)

        # 不显式传 location/zoom: 高德会自动以所有覆盖物的几何中心为中心点并
        # 计算 zoom 以包含全部标记, 这样既保证所有点都在图内, 又避免显式 zoom 造成的标注偏移。
        params = {
            "size": size,
            "markers": markers,
            "key": key,
        }
        if labels_param:
            params["labels"] = labels_param

        url = "https://restapi.amap.com/v3/staticmap?" + urlencode(params)
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()

        # 高德API出错时可能返回JSON而非图片
        content_type = resp.headers.get("Content-Type", "")
        if "image" not in content_type:
            print(f"⚠️ 静态地图API返回非图片: {content_type}, 内容: {resp.text[:300]}")
            raise ValueError(f"静态地图API调用失败: {resp.text[:200]}")

        return resp.content

    def get_poi_detail(self, poi_id: str) -> Dict[str, Any]:
        """
        获取POI详情(直接调用高德 Web 服务 REST API)

        Args:
            poi_id: POI ID

        Returns:
            POI详情信息(已解析的dict, 包含location/rating/cost等)
        """
        try:
            settings = get_settings()
            key = settings.amap_api_key
            if not key:
                raise ValueError("AMAP_API_KEY未配置")

            params = {"key": key, "id": poi_id}
            resp = requests.get("https://restapi.amap.com/v3/place/detail", params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()

            if data.get("status") != "1":
                print(f"⚠️ 高德POI详情失败: {data.get('info') or data}")
                return {}

            pois = data.get("pois") or []
            if pois and isinstance(pois, list):
                return pois[0] or {}
            return data

        except Exception as e:
            print(f"❌ 获取POI详情失败: {str(e)}")
            return {}


# 创建全局服务实例
_amap_service = None


def get_amap_service() -> AmapService:
    """获取高德地图服务实例(单例模式)"""
    global _amap_service
    
    if _amap_service is None:
        _amap_service = AmapService()
    
    return _amap_service