"""数据模型定义"""

from typing import List, Optional, Union
from pydantic import BaseModel, Field, field_validator
from datetime import date


# ============ 请求模型 ============

class TripRequest(BaseModel):
    """旅行规划请求"""
    city: str = Field(..., description="目的地城市", example="北京")
    start_date: str = Field(..., description="开始日期 YYYY-MM-DD", example="2025-06-01")
    end_date: str = Field(..., description="结束日期 YYYY-MM-DD", example="2025-06-03")
    travel_days: int = Field(..., description="旅行天数", ge=1, le=30, example=3)
    transportation: str = Field(..., description="交通方式", example="公共交通")
    accommodation: str = Field(..., description="住宿偏好", example="经济型酒店")
    preferences: List[str] = Field(default=[], description="旅行偏好标签", example=["历史文化", "美食"])
    free_text_input: Optional[str] = Field(default="", description="额外要求", example="希望多安排一些博物馆")
    daily_transport_budget: Optional[int] = Field(default=None, ge=0, description="每日交通预算(元), 不填则按软约束自动权衡")
    arrival_time: Optional[str] = Field(default=None, description="到达时间 HH:MM, 不填则按全天处理", example="14:00")
    departure_time: Optional[str] = Field(default=None, description="离开时间 HH:MM, 不填则按全天处理", example="10:00")
    
    class Config:
        json_schema_extra = {
            "example": {
                "city": "北京",
                "start_date": "2025-06-01",
                "end_date": "2025-06-03",
                "travel_days": 3,
                "transportation": "公共交通",
                "accommodation": "经济型酒店",
                "preferences": ["历史文化", "美食"],
                "free_text_input": "希望多安排一些博物馆"
            }
        }


class SegmentChange(BaseModel):
    """编辑行程模式下的单段交通修改"""
    day_index: int = Field(..., description="第几天(从0开始)")
    from_name: str = Field(..., description="该段起点名称")
    to_name: str = Field(..., description="该段终点名称")
    route_type: str = Field(..., description="目标交通方式: walking/transit/driving/taxi/riding")


class ReplanRequest(BaseModel):
    """一键重排请求"""
    trip_plan: 'TripPlan' = Field(..., description="当前旅行计划(完整上下文)")
    feedback: str = Field(..., description="用户反馈, 例如'下午轻松一点'或'下雨了想室内'")
    current_day_index: Optional[int] = Field(default=None, description="当前所在天(从0开始), 未提供则整体重排")
    current_location: Optional[str] = Field(default=None, description="当前所在位置名称, 例如'故宫'")
    current_time: Optional[str] = Field(default=None, description="当前时间 HH:MM, 例如'14:30'")
    daily_transport_budget: Optional[int] = Field(default=None, ge=0, description="每日交通预算(元), 不填则按软约束自动权衡")
    mode: str = Field(default="smart", description="重排模式: smart(智能,默认) / edit(编辑行程) / single_day(只改某天)")
    segment_changes: List[SegmentChange] = Field(default=[], description="编辑行程模式下用户指定交通方式的路段列表")

    class Config:
        json_schema_extra = {
            "example": {
                "trip_plan": {},
                "feedback": "下午轻松一点",
                "current_day_index": 1,
                "current_location": "故宫",
                "current_time": "14:30"
            }
        }


class NarrativeRequest(BaseModel):
    """润色/重写行程描述请求"""
    trip_plan: 'TripPlan' = Field(..., description="当前旅行计划")


class POISearchRequest(BaseModel):
    """POI搜索请求"""
    keywords: str = Field(..., description="搜索关键词", example="故宫")
    city: str = Field(..., description="城市", example="北京")
    citylimit: bool = Field(default=True, description="是否限制在城市范围内")


class RouteRequest(BaseModel):
    """路线规划请求"""
    origin_address: str = Field(..., description="起点地址", example="北京市朝阳区阜通东大街6号")
    destination_address: str = Field(..., description="终点地址", example="北京市海淀区上地十街10号")
    origin_city: Optional[str] = Field(default=None, description="起点城市")
    destination_city: Optional[str] = Field(default=None, description="终点城市")
    route_type: str = Field(default="walking", description="路线类型: walking/driving/transit")


# ============ 响应模型 ============

class Location(BaseModel):
    """地理位置"""
    longitude: float = Field(..., description="经度")
    latitude: float = Field(..., description="纬度")


class Attraction(BaseModel):
    """景点信息"""
    name: str = Field(..., description="景点名称")
    address: str = Field(..., description="地址")
    location: Location = Field(..., description="经纬度坐标")
    visit_duration: int = Field(..., description="建议游览时间(分钟)")
    description: str = Field(..., description="景点描述")
    category: Optional[str] = Field(default="景点", description="景点类别")
    rating: Optional[float] = Field(default=None, description="评分")
    photos: Optional[List[str]] = Field(default_factory=list, description="景点图片URL列表")
    poi_id: Optional[str] = Field(default="", description="POI ID")
    image_url: Optional[str] = Field(default=None, description="图片URL")
    ticket_price: int = Field(default=0, description="门票价格(元)")


class Meal(BaseModel):
    """餐饮信息"""
    type: str = Field(..., description="餐饮类型: breakfast/lunch/dinner/snack")
    name: str = Field(..., description="餐饮名称")
    address: Optional[str] = Field(default=None, description="地址")
    location: Optional[Location] = Field(default=None, description="经纬度坐标")
    description: Optional[str] = Field(default=None, description="描述")
    estimated_cost: int = Field(default=0, description="预估费用(元)")
    rating: Optional[float] = Field(default=None, description="评分")
    price_range: Optional[str] = Field(default=None, description="价格区间")
    poi_id: Optional[str] = Field(default=None, description="POI ID")


class Hotel(BaseModel):
    """酒店信息"""
    name: str = Field(..., description="酒店名称")
    address: str = Field(default="", description="酒店地址")
    location: Optional[Location] = Field(default=None, description="酒店位置")
    price_range: str = Field(default="", description="价格范围")
    rating: str = Field(default="", description="评分")
    distance: str = Field(default="", description="距离景点距离")
    type: str = Field(default="", description="酒店类型")
    estimated_cost: int = Field(default=0, description="预估费用(元/晚)")


class RouteStep(BaseModel):
    """路径中的一段(步行/公交/地铁)"""
    type: str = Field(default="", description="步骤类型: walking/bus/railway")
    name: str = Field(default="", description="线路名称或'步行'")
    departure_stop: str = Field(default="", description="上车站/起点")
    arrival_stop: str = Field(default="", description="下车站/终点")
    distance: float = Field(default=0, description="本段距离(米)")
    duration: int = Field(default=0, description="本段耗时(秒)")
    via_num: int = Field(default=0, description="途经站数")
    description: str = Field(default="", description="本段描述")


class RouteSegment(BaseModel):
    """真实路线段信息(高德路径规划结果)"""
    from_name: str = Field(default="", description="起点名称")
    to_name: str = Field(default="", description="终点名称")
    from_address: str = Field(default="", description="起点地址")
    to_address: str = Field(default="", description="终点地址")
    from_location: Optional[Location] = Field(default=None, description="起点经纬度")
    to_location: Optional[Location] = Field(default=None, description="终点经纬度")
    route_type: str = Field(default="walking", description="路线类型: walking/driving/transit/taxi/riding/arrival/departure")
    distance: float = Field(default=0, description="距离(米)")
    duration: int = Field(default=0, description="耗时(秒)")
    cost: float = Field(default=0, description="费用(元)")
    description: str = Field(default="", description="路线摘要")
    note: Optional[str] = Field(default=None, description="备注, 如'预留2小时缓冲'")
    transfer_details: Optional[str] = Field(default=None, description="换乘/步骤细节")
    steps: List[RouteStep] = Field(default=[], description="具体换乘步骤(公交/地铁每段坐什么车)")


class SegmentRouteRequest(BaseModel):
    """单段交通重算请求(内部使用, 用于编辑行程时指定某段交通方式)"""
    from_name: str = Field(..., description="起点名称")
    to_name: str = Field(..., description="终点名称")
    from_address: str = Field(default="", description="起点地址")
    to_address: str = Field(default="", description="终点地址")
    from_location: Location = Field(..., description="起点经纬度")
    to_location: Location = Field(..., description="终点经纬度")
    route_type: str = Field(..., description="目标交通方式: walking/transit/driving/taxi/riding")
    city: str = Field(..., description="城市")
    transportation: str = Field(default="公共交通", description="原交通偏好(用于驾车/打车成本判断)")


class DayPlan(BaseModel):
    """单日行程"""
    date: str = Field(..., description="日期 YYYY-MM-DD")
    day_index: int = Field(..., description="第几天(从0开始)")
    description: str = Field(..., description="当日行程描述")
    transportation: str = Field(..., description="交通方式")
    accommodation: str = Field(..., description="住宿")
    hotel: Optional[Hotel] = Field(default=None, description="推荐酒店")
    attractions: List[Attraction] = Field(default=[], description="景点列表")
    meals: List[Meal] = Field(default=[], description="餐饮列表")
    routes: List[RouteSegment] = Field(default=[], description="每日真实路线段")
    time_slots: List[str] = Field(default=["morning", "afternoon", "evening"], description="可用时间段: morning/afternoon/evening")
    arrival_note: Optional[str] = Field(default=None, description="到达标注, 如'下午到达'")
    departure_note: Optional[str] = Field(default=None, description="离开标注, 如'上午离开'")


class WeatherInfo(BaseModel):
    """天气信息"""
    date: str = Field(..., description="日期 YYYY-MM-DD")
    day_weather: str = Field(default="", description="白天天气")
    night_weather: str = Field(default="", description="夜间天气")
    day_temp: Union[int, str] = Field(default=0, description="白天温度")
    night_temp: Union[int, str] = Field(default=0, description="夜间温度")
    wind_direction: str = Field(default="", description="风向")
    wind_power: str = Field(default="", description="风力")

    @field_validator('day_temp', 'night_temp', mode='before')
    @classmethod
    def parse_temperature(cls, v):
        """解析温度,移除°C等单位"""
        if isinstance(v, str):
            # 移除°C, ℃等单位符号
            v = v.replace('°C', '').replace('℃', '').replace('°', '').strip()
            try:
                return int(v)
            except ValueError:
                return 0
        return v


class Budget(BaseModel):
    """预算信息"""
    total_attractions: int = Field(default=0, description="景点门票总费用")
    total_hotels: int = Field(default=0, description="酒店总费用")
    total_meals: int = Field(default=0, description="餐饮总费用")
    total_transportation: int = Field(default=0, description="交通总费用")
    total: int = Field(default=0, description="总费用")


class TripPlan(BaseModel):
    """旅行计划"""
    city: str = Field(..., description="目的地城市")
    start_date: str = Field(..., description="开始日期")
    end_date: str = Field(..., description="结束日期")
    arrival_time: Optional[str] = Field(default=None, description="到达时间 HH:MM")
    departure_time: Optional[str] = Field(default=None, description="离开时间 HH:MM")
    days: List[DayPlan] = Field(..., description="每日行程")
    weather_info: List[WeatherInfo] = Field(default=[], description="天气信息")
    weather_source: str = Field(default="none", description="天气来源: amap(确定性预报) / agent(模型生成) / none")
    overall_suggestions: str = Field(..., description="总体建议")
    budget: Optional[Budget] = Field(default=None, description="预算信息")
    # 降级必须可见: 不允许"看起来正常但其实缺数据"的结果被静默返回
    degraded: bool = Field(default=False, description="是否发生了降级(数据不完整/部分为估算值)")
    degradation_reason: Optional[str] = Field(default=None, description="降级原因: planner_failed / route_failed / weather_unavailable")
    notices: List[str] = Field(default_factory=list, description="面向用户的降级提示列表")


class TripPlanResponse(BaseModel):
    """旅行计划响应"""
    success: bool = Field(..., description="是否成功")
    message: str = Field(default="", description="消息")
    data: Optional[TripPlan] = Field(default=None, description="旅行计划数据")


class POIInfo(BaseModel):
    """POI信息"""
    id: str = Field(..., description="POI ID")
    name: str = Field(..., description="名称")
    type: str = Field(..., description="类型")
    address: str = Field(..., description="地址")
    location: Location = Field(..., description="经纬度坐标")
    tel: Optional[str] = Field(default=None, description="电话")


class POISearchResponse(BaseModel):
    """POI搜索响应"""
    success: bool = Field(..., description="是否成功")
    message: str = Field(default="", description="消息")
    data: List[POIInfo] = Field(default=[], description="POI列表")


class RouteInfo(BaseModel):
    """路线信息"""
    distance: float = Field(..., description="距离(米)")
    duration: int = Field(..., description="时间(秒)")
    route_type: str = Field(..., description="路线类型")
    description: str = Field(..., description="路线描述")


class RouteResponse(BaseModel):
    """路线规划响应"""
    success: bool = Field(..., description="是否成功")
    message: str = Field(default="", description="消息")
    data: Optional[RouteInfo] = Field(default=None, description="路线信息")


class WeatherResponse(BaseModel):
    """天气查询响应"""
    success: bool = Field(..., description="是否成功")
    message: str = Field(default="", description="消息")
    data: List[WeatherInfo] = Field(default=[], description="天气信息")


# ============ 错误响应 ============

class ErrorResponse(BaseModel):
    """错误响应"""
    success: bool = Field(default=False, description="是否成功")
    message: str = Field(..., description="错误消息")
    error_code: Optional[str] = Field(default=None, description="错误代码")

