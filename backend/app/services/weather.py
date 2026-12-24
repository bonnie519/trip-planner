"""天气来源解析(确定性优先, 降级必须可见)

设计约束:
1. 高德 REST 预报是真值来源(确定性、可断言), LLM Agent 只是**降级备份**;
2. 无论用哪个来源, 都必须把 `source` 显式带出("amap" / "agent" / "none"),
   禁止"静默回落到模型编的天气"(参见 IMPROVEMENTS.md P0-3);
3. 本模块纯逻辑, 不做网络请求, 便于单测。
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

from ..models.schemas import WeatherInfo


SOURCE_AMAP = "amap"
SOURCE_AGENT = "agent"
SOURCE_NONE = "none"


class WeatherProvider(Protocol):
    """天气预报提供方协议"""

    def fetch(self, city: str) -> List[WeatherInfo]:
        ...


@dataclass
class WeatherResolution:
    """一次天气解析的结果: 数据 + 来源 + 是否发生降级"""

    items: List[WeatherInfo] = field(default_factory=list)
    source: str = SOURCE_NONE
    notices: List[str] = field(default_factory=list)

    @property
    def degraded(self) -> bool:
        return self.source != SOURCE_AMAP

    def as_dicts(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for item in self.items:
            if isinstance(item, dict):
                out.append(dict(item))
            else:
                out.append(item.model_dump())
        return out


class AmapWeatherProvider:
    """高德 REST 天气预报(mcp 服务封装在 AmapService.get_weather 内部)"""

    def __init__(self, amap_service: Any):
        self._amap_service = amap_service

    def fetch(self, city: str) -> List[WeatherInfo]:
        try:
            return list(self._amap_service.get_weather(city) or [])
        except Exception:  # 网络/解析异常一律降级, 不向上冒泡
            return []


def _coerce_weather(raw: List[Any]) -> List[WeatherInfo]:
    """把天气条目(dict / WeatherInfo / 脏数据)规范化成 WeatherInfo(不可用的丢弃)"""
    items: List[WeatherInfo] = []
    for entry in raw or []:
        if isinstance(entry, WeatherInfo):
            items.append(entry)
            continue
        if not isinstance(entry, dict):
            continue
        try:
            items.append(WeatherInfo(**entry))
        except Exception:
            continue
    return items


def resolve_weather(
    provider: Optional[WeatherProvider],
    city: str,
    agent_weather: Optional[List[Any]] = None,
) -> WeatherResolution:
    """按"高德优先 -> Agent 备份 -> 无"的顺序解析天气, 并记录来源与降级原因。"""
    notices: List[str] = []

    if provider is not None:
        try:
            deterministic = provider.fetch(city)
        except Exception as e:  # 任何提供方异常都不应阻断规划
            deterministic = []
            notices.append(f"高德天气预报请求失败({type(e).__name__}), 已回退")
        if deterministic:
            return WeatherResolution(items=_coerce_weather(deterministic), source=SOURCE_AMAP)

    agent_items = _coerce_weather(agent_weather or [])
    if agent_items:
        notices.append("高德天气预报不可用, 已回退到模型生成的天气(仅供参考, 不用于交通方式决策)")
        return WeatherResolution(items=agent_items, source=SOURCE_AGENT, notices=notices)

    notices.append("天气数据不可用: 高德预报与模型天气均为空, 行程未考虑天气因素")
    return WeatherResolution(items=[], source=SOURCE_NONE, notices=notices)
