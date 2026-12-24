"""旅行规划API路由

并发模型(IMPROVEMENTS.md P0-1):
- 规划/重排是 CPU + 长 IO 混合的**阻塞**调用, 一律通过 `run_in_threadpool` 丢到线程池,
  绝不阻塞事件循环;
- 全局限流 `Semaphore(max_concurrency)`: 拿不到槽位的请求**快速失败**(HTTP 429),
  而不是继续排队把内存/句柄耗光;
- SSE 使用**进程级共享**线程池(原来每个请求 new 一个 ThreadPoolExecutor(max_workers=1)),
  并每隔 15 秒发一个 SSE 注释帧做心跳, 防止中间代理 30s 空闲超时断流。
"""

import asyncio
import contextlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from ...config import get_settings
from ...models.schemas import (
    TripRequest,
    ReplanRequest,
    NarrativeRequest,
    TripPlanResponse,
    ErrorResponse,
)
from ...agents.trip_planner_agent import get_trip_planner_agent

router = APIRouter(prefix="/trip", tags=["旅行规划"])

BUSY_DETAIL = "服务繁忙: 当前并发规划请求已达上限, 请稍后重试"
KEEPALIVE_SECONDS = 15.0
SLOT_TIMEOUT_SECONDS = 0.05

_plan_semaphore: Optional[asyncio.Semaphore] = None
_semaphore_guard = threading.Lock()
_stream_executor: Optional[ThreadPoolExecutor] = None
_executor_guard = threading.Lock()


def _get_plan_semaphore() -> asyncio.Semaphore:
    """懒创建全局限流信号量(必须在事件循环内首次调用)"""
    global _plan_semaphore
    if _plan_semaphore is None:
        with _semaphore_guard:
            if _plan_semaphore is None:
                _plan_semaphore = asyncio.Semaphore(max(1, int(get_settings().max_concurrency)))
    return _plan_semaphore


def _get_stream_executor() -> ThreadPoolExecutor:
    """进程级共享 SSE 工作线程池"""
    global _stream_executor
    if _stream_executor is None:
        with _executor_guard:
            if _stream_executor is None:
                _stream_executor = ThreadPoolExecutor(
                    max_workers=max(2, int(get_settings().max_concurrency)),
                    thread_name_prefix="trip-sse",
                )
    return _stream_executor


@contextlib.asynccontextmanager
async def plan_slot():
    """申请一个规划并发槽位; 满了立刻 429, 不排队"""
    sem = _get_plan_semaphore()
    try:
        await asyncio.wait_for(sem.acquire(), timeout=SLOT_TIMEOUT_SECONDS)
    except (asyncio.TimeoutError, TimeoutError):
        raise HTTPException(status_code=429, detail=BUSY_DETAIL, headers={"Retry-After": "5"})
    try:
        yield
    finally:
        sem.release()


def _sse(event: str, data: str) -> str:
    return f"event: {event}\ndata: {data}\n\n"


def _sse_stream(work: Callable[[Callable[[str, str], None], Callable[[int, str], None]], None]):
    """把一个阻塞任务包装成 SSE 事件流

    work(push, progress_callback) 在共享线程池里执行, 通过 push 回推事件;
    事件类型: progress / complete / error, 以及 ": keep-alive" 心跳注释帧。
    """

    async def event_generator():
        sem = _get_plan_semaphore()
        try:
            await asyncio.wait_for(sem.acquire(), timeout=SLOT_TIMEOUT_SECONDS)
        except (asyncio.TimeoutError, TimeoutError):
            yield _sse("error", json.dumps({"message": BUSY_DETAIL, "code": "busy"}, ensure_ascii=False))
            return

        queue: "asyncio.Queue[Dict[str, str]]" = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def push(event: str, data: str) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, {"event": event, "data": data})

        def progress_callback(percent: int, status: str) -> None:
            push("progress", json.dumps({"percent": percent, "status": status}, ensure_ascii=False))

        try:
            yield _sse("progress", json.dumps({"percent": 0, "status": "正在初始化..."}, ensure_ascii=False))
            _get_stream_executor().submit(work, push, progress_callback)
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)
                except (asyncio.TimeoutError, TimeoutError):
                    yield ": keep-alive\n\n"
                    continue
                yield _sse(item["event"], item["data"])
                if item["event"] in ("complete", "error"):
                    break
        finally:
            sem.release()

    return event_generator()


SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@router.post(
    "/plan",
    response_model=TripPlanResponse,
    summary="生成旅行计划",
    description="根据用户输入的旅行需求,生成详细的旅行计划"
)
async def plan_trip(request: TripRequest):
    """
    生成旅行计划

    Args:
        request: 旅行请求参数

    Returns:
        旅行计划响应
    """
    try:
        print(f"\n{'='*60}")
        print(f"📥 收到旅行规划请求:")
        print(f"   城市: {request.city}")
        print(f"   日期: {request.start_date} - {request.end_date}")
        print(f"   天数: {request.travel_days}")
        print(f"{'='*60}\n")

        async with plan_slot():
            # 阻塞调用丢进线程池, 不阻塞事件循环(否则一个请求会让整个服务失去响应)
            agent = await run_in_threadpool(get_trip_planner_agent)
            trip_plan = await run_in_threadpool(agent.plan_trip, request)

        print("✅ 旅行计划生成成功,准备返回响应\n")

        return TripPlanResponse(
            success=True,
            message="旅行计划生成成功" if not trip_plan.degraded else "旅行计划生成完成(存在降级)",
            data=trip_plan
        )

    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ 生成旅行计划失败: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"生成旅行计划失败: {str(e)}"
        )


@router.post(
    "/plan/stream",
    summary="生成旅行计划(流式进度)",
    description="通过Server-Sent Events实时推送生成进度, 前端进度条与真实进度保持一致"
)
async def plan_trip_stream(request: TripRequest):
    """
    流式生成旅行计划, 通过SSE推送真实进度

    SSE事件类型:
    - progress: 进度更新 {percent, status}
    - complete: 生成完成 {TripPlan JSON}
    - error: 生成失败 {message}
    """
    def run_plan(push, progress_callback):
        try:
            push("progress", json.dumps({"percent": 2, "status": "正在初始化多智能体系统..."}, ensure_ascii=False))
            agent = get_trip_planner_agent()
            trip_plan = agent.plan_trip(request, progress_callback=progress_callback)
            push("complete", trip_plan.model_dump_json())
        except Exception as e:
            import traceback
            traceback.print_exc()
            push("error", json.dumps({"message": f"生成旅行计划失败: {str(e)}"}, ensure_ascii=False))

    return StreamingResponse(
        _sse_stream(run_plan),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post(
    "/replan",
    response_model=TripPlanResponse,
    summary="一键重排",
    description="基于当前旅行计划和用户新反馈, 重新规划剩余行程的顺序与交通方式"
)
async def replan_trip(request: ReplanRequest):
    """
    一键重排: 根据当前上下文和新反馈重新规划剩余行程

    Args:
        request: 重排请求(含当前计划、反馈、当前位置/时间)

    Returns:
        重排后的旅行计划
    """
    try:
        print(f"\n{'='*60}")
        print(f"📥 收到一键重排请求:")
        print(f"   城市: {request.trip_plan.city}")
        print(f"   反馈: {request.feedback}")
        print(f"   当前天: {request.current_day_index if request.current_day_index is not None else '整体重排'}")
        print(f"{'='*60}\n")

        async with plan_slot():
            agent = await run_in_threadpool(get_trip_planner_agent)
            trip_plan = await run_in_threadpool(agent.replan_trip, request)

        print("✅ 一键重排成功, 准备返回响应\n")

        return TripPlanResponse(
            success=True,
            message="行程重排成功",
            data=trip_plan
        )

    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ 一键重排失败: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"一键重排失败: {str(e)}"
        )


@router.post(
    "/replan/stream",
    summary="一键重排(流式进度)",
    description="通过Server-Sent Events实时推送重排进度"
)
async def replan_trip_stream(request: ReplanRequest):
    """
    流式一键重排, 通过SSE推送真实进度

    SSE事件类型:
    - progress: 进度更新 {percent, status}
    - complete: 重排完成 {TripPlan JSON}
    - error: 重排失败 {message}
    """
    def run_replan(push, progress_callback):
        try:
            push("progress", json.dumps({"percent": 2, "status": "正在初始化重排系统..."}, ensure_ascii=False))
            agent = get_trip_planner_agent()
            trip_plan = agent.replan_trip(request, progress_callback=progress_callback)
            push("complete", trip_plan.model_dump_json())
        except Exception as e:
            import traceback
            traceback.print_exc()
            push("error", json.dumps({"message": f"一键重排失败: {str(e)}"}, ensure_ascii=False))

    return StreamingResponse(
        _sse_stream(run_replan),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post(
    "/regenerate-narrative",
    response_model=TripPlanResponse,
    summary="润色行程描述",
    description="基于当前行程重写每日描述与总体建议(不改动景点/餐饮/酒店/顺序), 由用户在界面上手动触发"
)
async def regenerate_narrative(request: NarrativeRequest):
    """润色/重写每日描述与总体建议"""
    try:
        async with plan_slot():
            agent = await run_in_threadpool(get_trip_planner_agent)
            updated = await run_in_threadpool(agent.regenerate_narrative, request.trip_plan)
        return TripPlanResponse(
            success=True,
            message="描述已更新",
            data=updated
        )
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ 润色描述失败: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"润色描述失败: {str(e)}"
        )


@router.get(
    "/health",
    summary="健康检查",
    description="检查旅行规划服务是否正常(轻量: 不初始化 Agent, 不触发外部调用)"
)
async def health_check():
    """健康检查

    历史实现会在这里 `get_trip_planner_agent()`, 于是探活就会启动整套 Agent +
    MCP 子进程, 且读私有属性 `amap_tool._available_tools`。现在只检查配置与依赖。
    """
    settings = get_settings()
    return {
        "status": "healthy" if settings.amap_api_key else "degraded",
        "service": "trip-planner",
        "architecture": "Layer1资源采集 -> Layer2行程规划 -> Layer3路径计算 -> Layer4叙述整合",
        "resource_agents": ["景点Agent", "天气Agent", "酒店Agent", "餐厅Agent"],
        "checks": {
            "amap_api_key": bool(settings.amap_api_key),
            "max_concurrency": settings.max_concurrency,
            "route_throttle_seconds": settings.route_throttle_seconds,
        },
    }
