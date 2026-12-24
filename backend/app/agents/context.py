"""请求级上下文(替代挂在单例上的 self._current_city / self._last_weather)

背景(IMPROVEMENTS.md P0-1): 规划器是进程级单例, 但历史上把请求态写到了实例属性上,
两个用户并发请求时会互相覆盖城市/天气, 且**不报错**。这里把这些状态显式化成
`PlanContext`, 由调用方一路传参下去 —— 单例对象本身不再持有任何请求态。

`PlanContext` 是**可变**的(只在一个请求内部被单线程修改), 用途是收集降级通知。
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import uuid


DEGRADE_PLANNER_FAILED = "planner_failed"
DEGRADE_ROUTE_FAILED = "route_failed"
DEGRADE_WEATHER_UNAVAILABLE = "weather_unavailable"


@dataclass
class PlanContext:
    """一次规划/重排请求的全部请求态"""

    city: str
    weather: List[Dict[str, Any]] = field(default_factory=list)
    weather_source: str = "none"
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    notices: List[str] = field(default_factory=list)
    degradation_reasons: List[str] = field(default_factory=list)

    def add_notice(self, message: str, reason: Optional[str] = None) -> None:
        """记录一条面向用户的提示; 带 reason 时同时标记降级"""
        if message and message not in self.notices:
            self.notices.append(message)
        if reason and reason not in self.degradation_reasons:
            self.degradation_reasons.append(reason)

    @property
    def degraded(self) -> bool:
        return bool(self.degradation_reasons)

    @property
    def degradation_reason(self) -> Optional[str]:
        return self.degradation_reasons[0] if self.degradation_reasons else None

    def set_weather(self, weather: List[Dict[str, Any]], source: str) -> None:
        """就地把天气写入上下文(请求内单线程调用, 无需复制)"""
        self.weather = list(weather or [])
        self.weather_source = source
