"""并发安全: 请求态显式化 / 共享 Agent 串行化 / 限流快速失败 / 事件循环不被阻塞

对应 IMPROVEMENTS.md P0-1 的四条验收:
1. 单例规划器**不再持有**任何请求态(静态检查 + 双线程不串台);
2. 共享 SimpleAgent 的 `clear_history()+run()` 原子执行;
3. `Semaphore` 满时立刻 429, 而不是无限排队;
4. 阻塞的规划调用不在事件循环里跑(三个请求应并行而不是串行)。
"""

import ast
import asyncio
import inspect
import json
import threading
import time
from pathlib import Path

import httpx
import pytest

from app.agents.context import PlanContext
from app.api.routes import trip as trip_routes
from app.config import settings

from conftest import FakeAmapService, make_planner

PLANNER_SRC = Path(__file__).resolve().parents[1] / "app" / "agents" / "trip_planner_agent.py"


def self_attributes_assigned(source: str):
    """静态找出所有 `self.X = ...` 的属性名(含注解赋值)"""
    tree = ast.parse(source)
    names = set()
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        for target in targets:
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
                if target.value.id == "self":
                    names.add(target.attr)
    return names


class TestNoRequestStateOnSingleton:
    def test_planner_never_assigns_city_or_weather_to_self(self):
        assigned = self_attributes_assigned(PLANNER_SRC.read_text(encoding="utf-8"))
        # 反证: 一旦有人再把请求态挂回单例, 这里就会红
        assert "_current_city" not in assigned
        assert "_last_weather" not in assigned

    def test_plan_context_is_the_carrier(self):
        ctx = PlanContext(city="北京")
        ctx.set_weather([{"date": "2025-06-01", "day_weather": "晴"}], "amap")
        assert ctx.city == "北京"
        assert ctx.weather_source == "amap"
        assert ctx.weather[0]["day_weather"] == "晴"
        assert ctx.degraded is False

    def test_threads_do_not_share_city(self):
        """两个线程各自地理编码, 城市不得互相污染(原实现会读到对方的 self._current_city)"""
        amap = FakeAmapService()
        planner = make_planner(amap)
        barrier = threading.Barrier(2)
        results = {}

        def work(city, address):
            barrier.wait()
            cand = planner._enrich_poi_location({"name": "X", "address": address}, city=city)
            results[city] = cand["location"]["longitude"]

        t1 = threading.Thread(target=work, args=("北京", "addr1"))
        t2 = threading.Thread(target=work, args=("上海", "addr2"))
        t1.start(), t2.start()
        t1.join(), t2.join()

        assert results["北京"] == pytest.approx(116.4)
        assert results["上海"] == pytest.approx(121.4)
        cities = sorted(call["city"] for call in amap.geocode_calls)
        assert cities == ["上海", "北京"]

    def test_city_is_passed_explicitly_not_read_from_self(self):
        params = inspect.signature(make_planner()._enrich_poi_location).parameters
        assert "city" in params
        assert inspect.signature(make_planner()._normalize_candidates).parameters["city"].default is None


class RecordingAgent:
    """记录 clear/run 交错顺序的假 Agent"""

    def __init__(self):
        self.events = []
        self.name = "recording"
        self._lock = threading.Lock()

    def _record(self, kind, query):
        with self._lock:
            self.events.append((kind, query))

    def clear_history(self):
        self._record("clear", None)

    def run(self, query, max_tool_iterations=3):
        self._record("run_start", query)
        time.sleep(0.01)
        self._record("run_end", query)
        return f"result:{query}"


class TestSharedAgentSerialization:
    def test_clear_and_run_are_atomic_per_agent(self):
        agent = RecordingAgent()
        planner = make_planner()

        def work(i):
            planner._run_agent(agent, f"q{i}")

        threads = [threading.Thread(target=work, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(agent.events) == 18  # 6 次调用 x (clear, run_start, run_end)
        # 严格成对且不交错: clear -> run_start -> run_end
        for i in range(0, len(agent.events), 3):
            assert agent.events[i][0] == "clear"
            assert agent.events[i + 1][0] == "run_start"
            assert agent.events[i + 2][0] == "run_end"
            assert agent.events[i + 1][1] == agent.events[i + 2][1]

    def test_each_query_gets_its_own_turn(self):
        agent = RecordingAgent()
        planner = make_planner()

        def work(i):
            planner._run_agent(agent, f"q{i}")

        threads = [threading.Thread(target=work, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        ran = {q for kind, q in agent.events if kind == "run_start"}
        assert ran == {"q0", "q1", "q2", "q3"}

    def test_lock_created_lazily_for_test_instances(self):
        planner = make_planner()
        agent = RecordingAgent()
        assert planner._agent_lock(agent) is planner._agent_lock(agent)

    def test_agent_exception_returns_empty_string(self):
        class Boom:
            name = "boom"

            def clear_history(self):
                pass

            def run(self, query, max_tool_iterations=3):
                raise RuntimeError("llm down")

        assert make_planner()._run_agent(Boom(), "q") == ""


class TestAdmissionControl:
    def setup_method(self):
        trip_routes._plan_semaphore = None
        self._orig = settings.max_concurrency

    def teardown_method(self):
        trip_routes._plan_semaphore = None
        settings.max_concurrency = self._orig

    def test_busy_request_gets_429_immediately(self):
        settings.max_concurrency = 1

        async def scenario():
            async with trip_routes.plan_slot():
                started = time.monotonic()
                with pytest.raises(trip_routes.HTTPException) as exc:
                    async with trip_routes.plan_slot():
                        pytest.fail("不应拿到第二个槽位")
                elapsed = time.monotonic() - started
            return exc.value, elapsed

        exc, elapsed = asyncio.run(scenario())
        assert exc.status_code == 429
        assert elapsed < 0.5          # 快速失败, 不排队
        assert exc.headers.get("Retry-After") == "5"

    def test_slot_is_released_after_use(self):
        settings.max_concurrency = 1

        async def scenario():
            async with trip_routes.plan_slot():
                pass
            async with trip_routes.plan_slot():   # 释放后应能再次获取
                return True

        assert asyncio.run(scenario()) is True

    def test_stream_reports_busy_as_error_event(self):
        settings.max_concurrency = 1

        def work(push, progress_callback):
            push("complete", "{}")

        async def scenario():
            async with trip_routes.plan_slot():
                frames = [f async for f in trip_routes._sse_stream(work)]
            return frames

        frames = asyncio.run(scenario())
        assert len(frames) == 1
        assert "event: error" in frames[0]
        assert "busy" in frames[0]


class TestSseStream:
    def setup_method(self):
        trip_routes._plan_semaphore = None

    def test_complete_event_terminates_stream(self):
        def work(push, progress_callback):
            progress_callback(50, "半程")
            push("complete", json.dumps({"city": "北京"}))

        async def scenario():
            return [f async for f in trip_routes._sse_stream(work)]

        frames = asyncio.run(scenario())
        joined = "".join(frames)
        assert "event: progress" in joined
        assert "event: complete" in joined

    def test_keepalive_frame_when_worker_is_slow(self, monkeypatch):
        monkeypatch.setattr(trip_routes, "KEEPALIVE_SECONDS", 0.01)

        def work(push, progress_callback):
            time.sleep(0.05)
            push("complete", "{}")

        async def scenario():
            return [f async for f in trip_routes._sse_stream(work)]

        frames = asyncio.run(scenario())
        assert ": keep-alive" in "".join(frames)


class TestEventLoopNotBlocked:
    def test_three_concurrent_plans_run_in_parallel(self, monkeypatch):
        """阻塞调用必须在工作线程: 3 个 0.2s 的请求总耗时应 ≈ 0.2s 而不是 0.6s"""
        from app.api.main import app

        class SlowPlanner:
            def plan_trip(self, request, progress_callback=None):
                time.sleep(0.2)
                from app.models.schemas import TripPlan

                return TripPlan(
                    city=request.city,
                    start_date=request.start_date,
                    end_date=request.end_date,
                    days=[],
                    overall_suggestions="ok",
                )

        monkeypatch.setattr(trip_routes, "get_trip_planner_agent", lambda: SlowPlanner())
        settings.max_concurrency = 4
        trip_routes._plan_semaphore = None

        payload = {
            "city": "北京",
            "start_date": "2025-06-01",
            "end_date": "2025-06-01",
            "travel_days": 1,
            "transportation": "公共交通",
            "accommodation": "经济型酒店",
            "preferences": [],
        }

        async def scenario():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                started = time.monotonic()
                responses = await asyncio.gather(*[
                    client.post("/api/trip/plan", json=payload) for _ in range(3)
                ])
                return responses, time.monotonic() - started

        responses, elapsed = asyncio.run(scenario())
        assert all(r.status_code == 200 for r in responses)
        assert elapsed < 0.5, f"事件循环被阻塞: {elapsed:.2f}s"

    def test_health_check_does_not_boot_agent(self, monkeypatch):
        from app.api.main import app

        def boom():
            raise AssertionError("health 不应初始化 Agent/MCP")

        monkeypatch.setattr(trip_routes, "get_trip_planner_agent", boom)

        async def scenario():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.get("/api/trip/health")

        response = asyncio.run(scenario())
        assert response.status_code == 200
        assert "checks" in response.json()
