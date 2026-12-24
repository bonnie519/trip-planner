"""地图服务API路由"""

from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from ...models.schemas import (
    Location,
    POISearchRequest,
    POISearchResponse,
    RouteRequest,
    RouteResponse,
    WeatherResponse
)
from ...services.amap_service import get_amap_service

router = APIRouter(prefix="/map", tags=["地图服务"])


@router.get(
    "/poi",
    response_model=POISearchResponse,
    summary="搜索POI",
    description="根据关键词搜索POI(兴趣点)"
)
async def search_poi(
    keywords: str = Query(..., description="搜索关键词", example="故宫"),
    city: str = Query(..., description="城市", example="北京"),
    citylimit: bool = Query(True, description="是否限制在城市范围内")
):
    """
    搜索POI
    
    Args:
        keywords: 搜索关键词
        city: 城市
        citylimit: 是否限制在城市范围内
        
    Returns:
        POI搜索结果
    """
    try:
        # 获取服务实例 + 阻塞的 HTTP 调用一律丢进线程池, 不阻塞事件循环
        service = await run_in_threadpool(get_amap_service)
        pois = await run_in_threadpool(service.search_poi, keywords, city, citylimit)
        
        return POISearchResponse(
            success=True,
            message="POI搜索成功",
            data=pois
        )
        
    except Exception as e:
        print(f"❌ POI搜索失败: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"POI搜索失败: {str(e)}"
        )


@router.get(
    "/weather",
    response_model=WeatherResponse,
    summary="查询天气",
    description="查询指定城市的天气信息"
)
async def get_weather(
    city: str = Query(..., description="城市名称", example="北京")
):
    """
    查询天气
    
    Args:
        city: 城市名称
        
    Returns:
        天气信息
    """
    try:
        service = await run_in_threadpool(get_amap_service)
        weather_info = await run_in_threadpool(service.get_weather, city)
        
        return WeatherResponse(
            success=True,
            message="天气查询成功",
            data=weather_info
        )
        
    except Exception as e:
        print(f"❌ 天气查询失败: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"天气查询失败: {str(e)}"
        )


@router.post(
    "/route",
    response_model=RouteResponse,
    summary="规划路线",
    description="规划两点之间的路线"
)
async def plan_route(request: RouteRequest):
    """
    规划路线
    
    Args:
        request: 路线规划请求
        
    Returns:
        路线信息
    """
    try:
        service = await run_in_threadpool(get_amap_service)
        route_info = await run_in_threadpool(
            service.plan_route,
            origin_address=request.origin_address,
            destination_address=request.destination_address,
            origin_city=request.origin_city,
            destination_city=request.destination_city,
            route_type=request.route_type,
        )
        
        return RouteResponse(
            success=True,
            message="路线规划成功",
            data=route_info
        )
        
    except Exception as e:
        print(f"❌ 路线规划失败: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"路线规划失败: {str(e)}"
        )


@router.get(
    "/static-image",
    summary="生成静态地图图片",
    description="根据景点坐标生成带标记和名称的静态地图图片, 用于导出图片/PDF时替代动态地图"
)
async def get_static_map_image(
    markers: str = Query(..., description="经纬度列表, 格式: lng1,lat1;lng2,lat2"),
    names: Optional[str] = Query(None, description="景点名称列表, 分号分隔, 与markers顺序一致"),
    size: str = Query("750*500", description="图片尺寸 宽*高")
):
    """
    生成静态地图图片

    Args:
        markers: 经纬度列表, 分号分隔, 每个点用逗号分隔经纬度
        names: 景点名称列表(可选), 分号分隔
        size: 图片尺寸

    Returns:
        PNG图片
    """
    try:
        # 解析坐标
        locations: List[Location] = []
        for point in markers.split(";"):
            point = point.strip()
            if not point:
                continue
            parts = point.split(",")
            if len(parts) != 2:
                continue
            try:
                lng = float(parts[0].strip())
                lat = float(parts[1].strip())
            except ValueError:
                continue
            locations.append(Location(longitude=lng, latitude=lat))

        if not locations:
            raise HTTPException(
                status_code=400,
                detail="markers参数格式错误, 应为: lng1,lat1;lng2,lat2"
            )

        # 解析名称
        name_list: List[str] = []
        if names:
            name_list = [n.strip() for n in names.split(";")]
            if len(name_list) != len(locations):
                raise HTTPException(
                    status_code=400,
                    detail="names与markers数量不一致"
                )

        service = await run_in_threadpool(get_amap_service)
        image_bytes = await run_in_threadpool(
            service.get_static_map_image,
            locations,
            names=name_list or None,
            size=size,
        )

        return Response(content=image_bytes, media_type="image/png")

    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"❌ 静态地图生成失败: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"静态地图生成失败: {str(e)}"
        )


@router.get(
    "/health",
    summary="健康检查",
    description="检查地图服务是否正常"
)
async def health_check():
    """健康检查"""
    from ...config import get_settings

    # 轻量探活: 只检查配置, 不初始化 MCP 子进程(原实现会读私有属性 mcp_tool._available_tools)
    settings = get_settings()
    return {
        "status": "healthy" if settings.amap_api_key else "degraded",
        "service": "map-service",
        "checks": {"amap_api_key": bool(settings.amap_api_key)},
    }

