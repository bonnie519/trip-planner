# TripPlanner · 项目体检与改进路线图

> 目的：把这个项目从「能跑的多 Agent demo」打磨成「能在 AI Application Engineer 面试里被追问 30 分钟的项目」。
> 本文档只做两件事：**用证据说明现在缺什么**，**给出可被测、可被讲、有验收口径的改法**。
> 面试讲法见同目录 [`INTERVIEW.md`](./INTERVIEW.md)。

**状态图例**：`✅ 已有` → 可以直接写简历；`⚠️ 缺陷` → 已定位、必须修；`🚧 待补` → 还没做、但有明确验收口径；`💡 建议` → 加分项。

**数字纪律**：本文只写两类数字——(a) 从代码/仓库里数出来的（可复现），(b) 标了 `[待实测]` 的占位符。
任何百分比都必须带分母，且写清分母是什么。

---

## 0. 结论先行

**一句话诊断**：这个项目的**编排骨架已经对了**（事实与决策分离、纯代码算路线、重排做增量重算），但它现在**不可验证、不可观测、不可并发**——三件事恰好是面试官会追问的三件事。

现状（可复现）：

| 事实 | 数值 | 数法 |
| --- | --- | --- |
| 后端代码 | **4,654 行 / 19 个文件** | `find backend -name '*.py' \| xargs wc -l` |
| 前端代码 | **4,992 行**，其中 `Result.vue` 单文件 **3,482 行** | `wc -l frontend/src/**/*.{ts,vue}` |
| 单体规划器 | `trip_planner_agent.py` **1,819 行** | `wc -l` |
| API 端点 | **14 个** | `grep -c "@router\."` |
| Agent | 4 个资源 Agent + 1 个规划 Agent（无工具） | `trip_planner_agent.py` |
| **测试** | **0 个**（无 `tests/`、无 pytest、无 CI） | `find . -name 'test*'` 为空 |
| **指标** | **0 个**（无 `/metrics`、无结构化日志） | 全文 `print(` 共 **132** 处 |
| **评测** | **0 条断言**（无金标集、无约束校验、无回归） | 仓库内无 `evals/` |
| 错误处理 | `except Exception` **41** 处，全部只 `print` | `grep -rc "except Exception"` |
| 限流手段 | `time.sleep(1)` 硬等 **2 处** | `grep -rn "time.sleep"` |
| 密钥入库 | `.env.example` 里是**真实 Key**（LLM/Unsplash/高德），已提交 | `git show HEAD:backend/.env.example` |

**四个 P0（正确性/安全）**：请求级状态污染、密钥入库、天气链路静默失效、降级时编造数据。

**一个旗舰改进**：`Layer 3.5 可行性校正器`——把"这趟行程到底走不走得完"从 prompt 里的祈祷，变成代码里的断言 + 可解释的自动修复。
这是这个项目**唯一无可替代的亮点**（别的项目里没有"时间窗 + 地理 + 预算"三重硬约束），也是简历上最能拉开差距的一句。

---

## 1. 代码地图与现状

### 1.1 结构

```
frontend/  Vue3 + TS + AntDV + 高德 JSAPI                    4,992 行
  ├── Home.vue       表单 + SSE 进度                            723
  ├── Result.vue     时间线/地图/重排/编辑/导出/差异高亮        3,482
  ├── utils/diff.ts  重排差异引擎(added/removed/changed/moved)   330
  └── services/api.ts fetch + ReadableStream 手解 SSE            235
        │  POST /api/trip/{plan,plan/stream,replan,replan/stream,regenerate-narrative}
        ▼
backend/   FastAPI                                            4,654 行
  ├── agents/trip_planner_agent.py  四层流水线 + 重排           1,819
  ├── agents/utils.py               纯函数(时段/餐次/停靠点/预算)  527
  ├── agents/prompts.py             5 个 Agent 提示词 + 重排规则   226
  ├── services/amap_service.py      高德 REST + MCP 封装           758
  ├── models/schemas.py             pydantic 请求/响应模型         297
  └── api/routes/{trip,map,poi}.py  14 个端点
```

### 1.2 已经做对的事（这些是要写进简历的资产，别改坏）

| ✅ | 设计 | 为什么值钱 | 代码位置 |
| --- | --- | --- | --- |
| ✅ | **事实与决策分离**：4 个资源 Agent 只负责"拿真实 POI"（接 MCP 工具），规划 Agent **不接工具、只做决策** | 决策 prompt 不会被工具返回淹没；工具失败半径小；资源层可离线回放成 fixture | `_run_agent` / `planner_agent` 无 `add_tool` |
| ✅ | **依赖图编排**：景点+天气并行 → 酒店依赖景点 → 规划 → 餐饮依赖动线 → 路线 | 不是"4 个 Agent 一起跑"，串并行边界按数据依赖画，可以讲清为什么 | `_collect_attractions_and_weather` / `_collect_hotels` / `_collect_restaurants_for_skeleton` |
| ✅ | **Layer 3 是纯代码**：逐段拉候选方式（步行/公交/驾车并行），按距离-直达-天气-预算决策 | "LLM 决定去哪，代码决定怎么走"——预算硬约束、雨天改打车、<1km 强制步行都在代码里 | `_select_transport_mode` / `_recommend_default_mode` |
| ✅ | **确定性护栏**：到达/离开时间窗 → 可用时段 → 必需要餐次 → 餐次时段过滤 → 同时段"先吃后玩" | prompt 里写规则会漂，代码里算一次就不会 | `available_slots` / `required_meals` / `ensure_required_meals` / `filter_and_order_nodes` |
| ✅ | **坐标反查兜底**：候选没坐标时，`poi_id → detail → geocode` 三级回填 | 这是当前唯一的"反幻觉"闸门（还不完整，见 P2-1） | `_enrich_poi_location` |
| ✅ | **酒店先排序再交给 LLM**：`平均距离 + 0.5×最远距离` 罚分，叠加地铁站 500m/1km 分档加分 | 把"地理"这种模型不擅长的东西算好再给模型 | `_rank_hotels` / `_nearest_metro_distance` |
| ✅ | **重排是增量重算，不是重生成**：`change_set` 只含 `day_index >= start_day`，只对变更天跑 Layer 3 | 全项目最像"生产系统"的一段，面试必讲 | `replan_trip` |
| ✅ | **前端 `LOCAL_PLACEHOLDER` 契约**：本地拖动景点后写占位路线，后端只重算带占位的那天 | 前后端职责边界清楚，不是"改一个按钮全量重算" | `Result.vue:1063` ↔ `_apply_manual_edits` |
| ✅ | **差异只在内容层比较**：`contentOnly` 忽略 LLM 重写的描述/建议，只比景点/餐饮/酒店/路线 | 否则每次重排都是"全变了"，diff 变噪声 | `utils/diff.ts` |
| ✅ | **导出绕开 canvas 污染**：导出图片/PDF 用高德**静态地图 API** 贴图，而不是截动态地图 | 踩过 CORS taint 才知道的细节 | `Result.vue:1786` ↔ `/api/map/static-image` |

### 1.3 现状评分（用来定位"哪一项最影响面试"）

| 维度 | 改造前 | Round 1 后 | 依据（改造前 → 现在） | 目标 |
| --- | --- | --- | --- | --- |
| Agent 编排 / 工具使用 | **B+** | **B+** | 依赖图正确、决策与事实分离；仍无取消/超时预算 | A |
| 输出可靠性（防幻觉/约束） | **C** | **B-** | 坐标回填 → +天气确定性来源、+降级诚实化;仍无地理/时间可行性校验 | A |
| 评测（Evaluation） | **F** | **B** | 0 测试 → **207 例纯离线用例（0.7s）**;L1–L4 门禁仍未建 | A（三层门禁） |
| 韧性（Resilience） | **D** | **C+** | `sleep(1)` → 可配置节流 + 429 快速失败 + haversine 兜底;仍无重试分类/熔断/超时预算 | A- |
| 可观测性 | **F** | **D+** | 132 个 print 仍在;但已有 `PlanContext.request_id` 与 `notices` 可挂载 | A- |
| 成本/延迟控制 | **D** | **D** | 无缓存、无幂等、无 token 预算（未动） | B+ |
| 并发正确性 | **D** | **A-** | 单例请求态 → `PlanContext` 显式传参 + 每 Agent 一把锁 + `run_in_threadpool` + `Semaphore`;AST 断言防回退 | A- |
| 安全 | **D** | **D** | 真实 Key 仍入库（Round 1-1 跳过）；用户文本直插 prompt | B+ |
| 工程化（CI/lint/容器） | **F** | **C+** | 无 CI → `pytest.ini` + `requirements-dev.txt` + `.github/workflows/ci.yml`（后端 L0 + 前端 build）;仍无 lint/type check/Dockerfile | B+ |
| 前端 | **C+** | **C+** | 交互丰富，3,482 行单体;新增降级提示条 + 天气来源标签 | B |

> 结论：**不用重写，只要补"可验证 + 可运维"两层皮**，面试价值就能从"做过 Agent"变成"能把 Agent 跑在生产约束里"。

---

## 2. 缺陷清单（证据 / 影响 / 修法 / 验收）

### P0-1 ⚠️ 请求级状态污染 + 事件循环阻塞

**证据**：

- `MultiAgentTripPlanner` 是**进程级单例**（`get_trip_planner_agent()`），但 `plan_trip` 里写实例态：
  ```python
  self._current_city = request.city          # 实例属性
  self._last_weather = weather               # 实例属性
  ```
  下游 `_enrich_poi_location` 用 `self._current_city` 做 geocode，`_calculate_routes_for_days` 用 `self._last_weather` 判 `is_rainy()`。
- 4 个 `SimpleAgent` 也是共享的，`_run_agent` 每次先 `agent.clear_history()`。
- 端点全是 `async def`，里面直接调同步阻塞的 `agent.plan_trip(...)`。

**影响**（两个用户同时请求就会踩）：

1. A 用户北京、B 用户上海 → B 覆盖 `_current_city` → A 的 geocode 用错城市 → 坐标错 → 路线全错。**静默错，不报错**。
2. 天气串台 → A 的行程因为 B 城市的雨被改成打车。
3. `clear_history()` 交叉清空 → 某次请求的 Agent 上下文被另一次截断。
4. `async def` 里跑 2-3 分钟同步代码 → **整个事件循环被一个请求占死**，`/health` 都进不来。

**修法**（不改架构，只改传参方式）：

```python
@dataclass(frozen=True)
class PlanContext:                 # 请求态显式化，不再挂 self
    city: str
    weather: list[dict]
    request_id: str

limiter = asyncio.Semaphore(settings.max_concurrency)   # 4，满了 429

@router.post("/plan")
async def plan_trip(request: TripRequest):
    async with limiter_or_429(limiter):
        planner = get_trip_planner_agent()               # 单例只承载无状态资源
        return await run_in_threadpool(planner.plan_trip, request)
```

**验收**：`tests/test_concurrency.py` —— 两线程同时用不同城市调 `_enrich_poi_location`，断言各自只看到自己的城市（改前必红）；并发 4 请求时 `/health` P99 < 50ms。

### P0-2 ⚠️ 真实密钥已进 Git（`.env.example`）

**证据**：`git show HEAD:backend/.env.example` 里有 `LLM_API_KEY="sk-ws-..."`、`UNSPLASH_ACCESS_KEY`、`UNSPLASH_SECRET_KEY`、`AMAP_API_KEY`；`frontend/.env.example` 里有 `VITE_AMAP_WEB_KEY`、`VITE_AMAP_WEB_JS_KEY`。

**影响**：面试官 clone 就能看到 Key；额度可被盗刷；`sk-ws-*` 是真实 LLM 计费凭证。

**修法**：① 立即**轮换全部 Key**；② `.env.example` 只留占位；③ 若要公开仓库，用 `git filter-repo` 清理历史；④ CI 加 `gitleaks`；⑤ 确认 `.env` 未被跟踪（当前确实没有 ✅）。

**验收**：`gitleaks detect --no-git -v` 无 high 命中；`git grep -nE "sk-|AMAP_API_KEY=[0-9a-f]{32}" $(git rev-list --all)` 为空。

### P0-3 ⚠️ 天气链路静默失效（"确定性天气"从未生效）

**证据**：

```python
# trip_planner_agent.py plan_trip()
det_weather = [w.model_dump() for w in self.amap_service.get_weather(request.city)]
```

而 `get_weather()` 的实现是：

```python
result = self.mcp_tool.run({...})
print(f"天气查询结果: {result[:200]}...")
# TODO: 解析实际的天气数据
return []            # ← 永远返回空
```

真正能解析的是隔壁的 `get_weather1()`（命名错误，无人调用）。`/api/map/weather` 也调的坏的那个。

**影响链**：

1. `det_weather` 恒空 → 回落到 LLM Agent 编的天气 → "确定性天气优先，保证准确"的注释是假的。
2. `_last_weather` 是模型生成的天气 → `is_rainy()` → **雨天改打车的决策建立在一个可能是幻觉的天气上**。
3. `/api/map/weather` 永远返回 `[]` → 前端天气卡片其实吃的是 `tripPlan.weather_info`。

**修法**：`WeatherProvider` 协议 + 两实现（`AmapRestWeather` / `AgentWeather`），响应带 `weather_source: amap|agent|none`；REST 失败才降级并打点 `weather_source_total{source}`。删掉 `get_weather1` 这个坏名字。

**验收**：`tests/test_weather.py` 用 `respx` 桩住 `restapi.amap.com` → 断言 `source=="amap"` 且天数与预报条数一致；断网时断言 `source=="agent"` 而不是 `[]`。**10 行就能写的测试，今天就该存在。**

### P0-4 ⚠️ 降级时编造数据（比报错危险）

| 位置 | 现在行为 | 问题 |
| --- | --- | --- |
| `_create_fallback_plan` | LLM 全挂也返回 `success=True`；景点名 `f"{city}景点{j+1}"`，坐标 `116.4 + i*0.01`（**北京坐标硬编码，换城市不变**） | 用户拿到一份看起来正常的假行程 |
| `_calculate_routes_for_days` 的 `except` | 生成 `RouteSegment(distance=0, duration=0, cost=0)` | 显示"0 公里 0 分钟"，`compute_budget` 交通费变 0，**预算也是错的** |
| `_run_agent` 失败 | 返回 `""` → `extract_json_array("") == []` → 上层继续 | 无 `degraded` 标记，前端无法提示 |

**修法**：

```python
class TripPlan(BaseModel):
    ...
    degraded: bool = False
    degradation_reason: Optional[str] = None    # planner_failed / route_failed / weather_unavailable
    notices: List[str] = []
```

- 路线失败 → haversine 估算（步行 1.2 m/s、驾车 25 km/h 城市均值）+ `note="估算值(高德不可用)"`，**绝不写 0**。
- 规划失败 → **HTTP 503**（或 200 + `degraded=true` + 空 days），**绝不返回虚构 POI**。
- 每个降级点打 `plan_degraded_total{reason}`。

**验收**：`tests/test_degradation.py`：把 `plan_route_by_coordinates` 打成必抛 → 断言①每段 `distance > 0` ②`degraded == True` ③`notices` 非空；把 Layer 2 打成返回 `{}` → 断言响应里**不存在**任何 `name` 匹配 `.*景点\d` 的对象。

### P1-1 ⚠️ 零测试、零评测（最影响面试的一项）

**现状**：仓库里没有 `tests/`、没有金标集、没有一条断言。而 `agents/utils.py` **527 行全是纯函数**（时段/餐次/停靠点重建/预算），天生可测——现在一行测试都没有。

**为什么是 P1 而不是 P2**：面试里"你怎么知道它是对的"是必问题。没有评测，"四层架构"就只是流程图；有评测，它才是工程。完整方案见 **§4**。

### P1-2 ⚠️ 零可观测性（132 个 print）

**证据**：`print` 共 **132** 处（planner 57 / amap 21 / trip 路由 19 / main 13 / config 10 / map 4 / llm 4 / poi 3 / unsplash 1）。无 request-id、无阶段耗时、无 token 计量、无 `/metrics`。

**顺手一个 bug**：日志里的"总耗时"是

```python
total_duration = sum(r.duration for d in day_plans for r in d.routes)
```

而 `arrival` / `departure` 两段各带 **7200 秒（2 小时）** 缓冲 → 3 天行程多算 4 小时。日志自己就在骗自己。

**修法**：见 §5.1。

### P1-3 ⚠️ 没有韧性：`sleep(1)` 当限流器

**证据**：`trip_planner_agent.py:913` 与 `:1230` 各有一处 `time.sleep(1)`，在**每段路线**之间硬等。

**成本量化**：3 天行程 = 每天 `酒店→早餐→景点→午餐→景点→晚餐→酒店` 7 个停靠点 = 6 段/天 = **18 段**：

- 纯 sleep：**18 秒**（什么都没干）
- 每段再拉 2-3 种方式（段内并行、段间串行）→ AMap HTTP **36-54 次**

**问题**：`sleep` 既不是限流（多进程/多请求下叠加），也不保护下游（4 并发时仍是 12 QPS 打高德）。且无重试、无超时分类、无熔断。

**修法**：令牌桶（全局 3 QPS）+ `tenacity` 重试（只重试 `429/5xx/超时/连接重置`，不重试 4xx 业务错）+ 熔断（连续 5 次失败开 30s）+ 段级并行（workers=4，带令牌）。

**验收**：`tests/test_ratelimit.py` 断言 100 次调用耗时落在 `[100/3, 100/3×1.3]` 秒；`tests/test_retry.py` 断言 500 重试 2 次、400 不重试。

### P1-4 ⚠️ 无缓存、无幂等、无轨迹留存

- 同一个 `城市+日期+偏好` 再请求，**LLM 与 POI 调用全量重跑**。
- 无 `Idempotency-Key`，前端重试就是重复计费。
- **无服务端计划存储**：重排要前端把整个 `TripPlan`（10-30KB）回传。副作用是**没有可回放轨迹，就做不了回归评测**——直接卡死 P1-1。

**修法**：三级缓存 + 一张表。

| 层 | Key | TTL | 理由 |
| --- | --- | --- | --- |
| POI 详情 | `poi_id` | 24h | 坐标/评分基本不变，最省调用 |
| 路线段 | `hash(origin,dest,route_type,amap_version)` | 7d | 纯函数性最强，命中率最高 |
| 计划 | `sha256(normalize(request) + PROMPT_VERSION)` | 1h（`?refresh=1` 跳过） | 同请求秒回；版本号防命中旧 prompt 结果 |
| 轨迹表 | SQLite `plans(id, request_json, plan_json, metrics_json, created_at)` | 永久 | **评测数据集的生产来源** |

**验收**：`tests/test_cache.py`：同请求第二次 `llm_calls == 0`、`amap_calls == 0`；`PROMPT_VERSION` 变更后不命中。

### P1-5 ⚠️ SSE 生命周期没管

**证据**：`plan_trip_stream` 里 `ThreadPoolExecutor(max_workers=1)` **每请求新建**；客户端断开后 `executor.shutdown(wait=False)` —— 线程继续跑完（还在花 LLM 的钱），且无全局并发上限；2-3 分钟才有第一个事件，中间无心跳。

**修法**：① 共享有界线程池 + 满则 429；② 生成器 `finally` 置协作式取消标志，Layer 3 段循环里检查；③ 每 15s 发 `: keep-alive\n\n`；④ 度量 `inflight_plans` / `cancelled_plans_total`。

**验收**：前端点"取消"后后端日志出现 `plan_cancelled` 且 `inflight` 归零。

### P2-1 ⚠️ 地理与时间可行性完全没有约束（旗舰改进的入口）

**证据（真实、可复现，来自仓库里的 `backend/days_data`）**：一份 3 天北京行程，逐段 haversine：

| 天 | 逐段距离（km） | 当日总里程 |
| --- | --- | --- |
| Day 0 | 酒店→崇文门早餐 10.0 → 黑龙潭 80.2 → 簋街午餐 75.7 → 清凉谷 81.3 → 清华西路晚餐 79.4 | **327 km** |
| Day 1 | 9.0 → 神堂峪 61.3 → 眉州东坡 62.2 → 金海湖 81.8 → 王府井 81.5 | **296 km** |
| Day 2 | 10.0 → 十渡 74.4 → 牛街 69.9 → 白草畔 65.4 → 前门 68.7 | **288 km** |

**根因（三条，都不是模型的锅）**：

1. **候选景点没有空间约束**：`_build_attraction_query` 只给城市名和偏好，高德按关键词返回；近郊/远郊景区和市中心景点混在一个池子里，**没有聚类、没有半径过滤**。
2. **LLM 看不到距离**：`_build_planner_query` 把候选 JSON 直接塞给模型，里面只有 `location`，**没有距离矩阵、没有"距市中心 X km"、没有分区标签**。"地理就近"只是 prompt 里的一句形容词。
3. **没有事后校验**：Layer 3 老老实实把 327 km 算出来（还全选了公交），Layer 4 老老实实汇总。**没有任何一层问过"这一天能不能走完"**。

**这就是最容易讲、也最有价值的一段**：模型不是不听话，是**它根本没被喂"远近"，也没人检查结果**。修法见 §3。

### P2-2 ⚠️ LLM 输出无 schema 校验、无修复回路

**证据**：`_run_layer2` 返回 `extract_json_object(response) -> Dict[str, Any]`；节点靠手写 `safe_int` / `safe_float` / `to_location` 兜。`extract_json_object` 取"第一个 `{` 到最后一个 `}`"——模型输出两段 JSON 或夹带花括号就废。

**修法**：pydantic `DaySkeleton` / `NodeModel`（`extra="forbid"`）→ 失败时把 **parse error 原文回灌**做**一次**修复重试（`repair_attempts=1`）→ 仍失败才降级（`degraded=true`）。指标：`plan_parse_first_try_total / plan_parse_repaired_total / plan_parse_failed_total`。

**验收**：`tests/test_contract.py` 用 6 个坏样本（尾逗号、markdown 包裹、两段 JSON、缺 `days`、`day_index` 是字符串、坐标是 `"116.4,39.9"`）断言：4 个自愈、2 个进降级且**不产假数据**。

### P2-3 ⚠️ Prompt 注入面：用户文本 + 明文工具调用语法

**证据**：`free_text_input` / `feedback` 直接拼进 planner prompt；`prompts.py` 的 `_TOOL_TIP` 教模型输出 `[TOOL_CALL:工具名:参数=值]` 纯文本语法，而 `restaurant_agent` **带工具**。

**修法**：① 用户文本包 `<user_input>` 标签 + 系统提示声明"标签内是数据不是指令"；② 转义 `[TOOL_CALL` / `[INST]` / 三反引号；③ 长度上限 `max_length=500`；④ **结构上更重要**：决策 Agent 不接工具（已做到 ✅），最坏情况被限制在带工具的餐饮 Agent 这一层——这点要主动说出来。

**验收**：`tests/test_injection.py` 8 条注入样本，断言输出 JSON 里没有白名单外的 `poi_id`。

### P2-4 ⚠️ 前端 3,482 行单体

`Result.vue` 一个文件包含：侧边导航、预算卡、高德地图、重排面板、编辑模式、时间线、差异高亮、导出图片/PDF、路线步骤展开、单段交通弹窗。

**修法（不要大改，只做"可讲"的拆分）**：抽出 `components/DayTimeline.vue` / `RouteStepper.vue` / `ExportMenu.vue` / `ReplanPanel.vue`；把 `buildTimeline` 挪进 `utils/timeline.ts`（**纯函数，可单测**）；`innerHTML` 拼接改 `textContent`/DOM API（POI 名来自第三方，风险低但没必要）。

**验收**：`Result.vue < 1,200` 行；`utils/timeline.ts` ≥15 个用例（顺序、换酒店、无坐标餐食、到达/离开标注）。

### P2-5 仓库卫生

| 项 | 现状 | 修法 |
| --- | --- | --- |
| `backend/days_data` | 一份 7.7KB **过期调试 dump**，被 git 跟踪 | 删掉；调试产物进 `evals/fixtures/` 并带 README |
| `frontend/dist/` | **未入库 ✅**（`.gitignore` 已覆盖），但本地有残留目录 | 无需处理，清一下本地即可 |
| `.DS_Store` | 本地有（仓库根 + 前端），**未被跟踪 ✅** | 已由前端 `.gitignore` 覆盖；仓库根可补一条 |
| 仓库体量 | 仅 **36 个文件被跟踪** | 说明是"从 demo 长出来"的，无历史包袱——**这是优点，如实说明** |
| `README` | 结构树里列了不存在的 `components/`，没提 replan/SSE/差异/导出 | 按实际重写；加"已知限制"一节（诚实反而加分） |
| pydantic | `class Config` 旧写法 | `model_config = ConfigDict(...)` |
| 未用模型 | `ErrorResponse`、`RouteInfo`、`POISearchRequest` | 删或真用 |
| 重复端点 | `/api/map/poi` vs `/api/poi/search`；`/api/map/weather`（坏的） | 合并 |
| `/api/trip/health` | 访问私有 `amap_tool._available_tools`，且会**触发整个单例初始化（含启动 MCP 子进程）** | 拆 `/healthz`（进程）与 `/readyz`（依赖，带 TTL 缓存） |
| `main.py` | `@app.on_event("startup")` 已废弃；`validate_config()` 缺失直接抛 → 测试环境也起不来 | 换 `lifespan`；校验分级（fail-fast 只对生产） |
| 无 lint/type | 后端无 ruff/mypy | `ruff + mypy`（先只对 `utils.py`/`models/` 开 strict） |

---

## 3. 旗舰改进一：`Layer 3.5 可行性校正器`（Feasibility Repair）

> 一句话：**在 Layer 2（LLM 排序）之后、Layer 3（真实路线）之前，用纯代码回答"这一天走不走得完"；走不完就按"插入代价最小"的规则删点，并把删了什么、为什么，原样返回给用户。**

这个位置很关键，和 policy-lens 的"精排后校正"是同一思想：**结构性偏好必须放在打分之后**，否则会被上游覆盖或淹掉。

### 3.1 为什么不能只改 prompt

- prompt 说"宁少勿多"，但模型没有"分钟"这个量纲，也没有交通耗时估计能力（它不知道北京到黑龙潭要 90 分钟）。
- 就算模型排对了，用户中途编辑（拖动景点）也会破坏可行性 → **必须有一层代码兜底**。
- 有了这层，"日程可行性率"才能变成**可测的数字**（§4 的 C8）。

### 3.2 算法（纯函数，零 I/O）

```python
# app/agents/feasibility.py   ← 新增, 纯函数, 可 100% 单测

BUFFER_MIN = 60            # 每天收尾缓冲
MIN_ATTRS_PER_DAY = 1

def day_elapsed_minutes(stops, travel_minutes) -> int:
    t = 0
    for i, stop in enumerate(stops):
        t += stop.visit_duration
        if i < len(stops) - 1:
            t += travel_minutes[i]
    return t

def insertion_cost_km(prev, cur, nxt) -> float:
    """VRP 的插入代价: 去掉 cur 能省多少公里"""
    return d(prev, cur) + d(cur, nxt) - d(prev, nxt)

def repair_day(day, travel_minutes, window_minutes, priority):
    stops, dropped = day.stops(), []
    while (day_elapsed_minutes(stops, travel_minutes) > window_minutes
           and count_attractions(stops) > MIN_ATTRS_PER_DAY):
        # 只删景点, 不删第一个(它决定当天方向); 删"绕路最多 / 优先级最低"的
        worst = max(
            (s for s in stops[1:] if s.kind == "attraction"),
            key=lambda s: insertion_cost_km(prev(s), s, next(s)) / max(priority(s), 0.1),
        )
        dropped.append(worst.name)
        stops.remove(worst)                 # 重算 travel_minutes
    return day.with_stops(stops), Overrun(day.index, elapsed, window_minutes, dropped)
```

三条纪律：

1. **只删不换**：换景点是 Layer 2 的事。校正器引入新 POI 就等于在校正器里做生成，无法解释。
2. **必留 1 个景点**：删到只剩 1 个仍超时 → 标 `tight=true` 并把 `visit_duration` 压到下限（60 分钟），不再删。
3. **全量记账**：`feasibility_report = {day_index, planned_minutes, budget_minutes, dropped:[{name, reason, saved_km, saved_min}], tight}` 写进响应，前端直接展示"已自动移出 2 个景点（超出 1h50m）：黑龙潭(绕路 62km)、清凉谷(绕路 71km)"。

### 3.3 前置改进：给 Layer 2 喂"距离"，而不是只喂坐标

校正器是兜底，正解在**上游**（P2-1 根因 2）：

- Layer 1 之后做**确定性空间聚类**：候选景点按经纬度 k-means 聚成 `k = travel_days` 簇（haversine，不引入 LLM），每簇带 `cluster_id` 与"中心点距市中心 X km"。
- `_build_planner_query` 增加两块**代码算出来的**信息：每个候选景点的 `distance_from_center_km` / `cluster_id`；一张簇间距离矩阵（k×k）。
- prompt 约束改成可校验形式："每天的景点必须来自同一簇（或相邻两簇），否则请说明理由"。
- `_rank_hotels` 已有"离大多数景点近"的评分 ✅，把同一套距离矩阵复用给景点排序即可。

### 3.4 验收指标

| 指标 | 定义 | 现在 | 目标 |
| --- | --- | --- | --- |
| 日程可行性率 | `Σ停留 + Σ交通 + 缓冲 ≤ 每日窗口` 的天数 / 总天数（双分母：全部天 / 非半天日） | `[待实测]` | ≥ 95% |
| 单日总里程 P90 | 每天所有段 haversine 之和 | `[待实测]`（327km 是已知坏样本） | ≤ 60 km 市内 / ≤ 120 km 含近郊 |
| 单段最长里程 P90 | 段距离 max | `[待实测]`（81.8km） | ≤ 40 km |
| 校正触发率 | 触发 repair 的天数 / 总天数 | 0（机制不存在） | 10-30%（为 0 说明约束太松） |
| 校正后仍不可行率 | repair 后仍超时的天 / 触发 repair 的天 | 0 | ≤ 2% |

**这四个数字就是简历上那句话**：

> 新增 Layer 3.5 可行性校正器与空间聚类：单日总里程 P90 从 `[__]` km 降到 `[__]` km，日程可行性率 `[__]% → [__]%`（分母 `__` 天，其中 `__` 个半天日单独统计）。

---

## 4. 旗舰改进二：四层评测门禁

> 面试必问"你怎么知道它是对的"。现在这个项目答不出来；补完之后能答 5 分钟。

### 4.1 为什么不能靠"人工看着还行"

多 Agent + 工具 + 非确定性 → **文本层无法回归**（同一 prompt 两次输出不同）。评测必须落在**可判定的结构**上：坐标真不真、路线连不连、时段对不对、预算加不加得上、这趟走不走得完。

### 4.2 四层：成本递增、职责不重叠

| 层 | 回答什么问题 | 入口 | 成本 | 进 CI |
| --- | --- | --- | --- | --- |
| **L0 纯函数单测** | 时段/餐次/停靠点/预算/JSON 解析算得对不对 | `pytest backend/tests` | `[待实测: ~5s]`，离线 | ✅ |
| **L1 约束断言** | 录下来的轨迹（TripPlan JSON）满不满足 10 条硬约束 | `evals/run_constraints.py` | `[待实测: <2s]`，纯 JSON | ✅ |
| **L2 轨迹回放** | 资源层固定时整条管线是否确定 | `evals/run_replay.py` | 秒级，需 LLM | ❌ 手动 |
| **L3 LLM-judge + 人工** | 文案质量、偏好匹配、建议是否有用 | `evals/run_judge.py` | 分钟级 + 计费 | ❌ nightly |
| **L4 端到端** | 真实 HTTP + 真实高德 + 真实 LLM | `evals/run_e2e.py` | 10+ 分钟 + 计费 | ❌ nightly |

**关键设计：L1 是纯 JSON 断言，不需要网络、不需要 LLM。** 所以 2 秒内能跑完、能挂到每个 PR、也能拿**历史轨迹**回放（这就是 P1-4 里那张 `plans` 表的用处）。

### 4.3 L1 约束断言清单（C1–C10，双分母）

| # | 约束 | 判定 | 分母 |
| --- | --- | --- | --- |
| C1 | **坐标真实性** | 每个 POI 有 `poi_id`；`detail(poi_id)` 坐标与本行程坐标偏差 ≤ 50m | POI 总数 / **有 poi_id 的 POI 数**（双分母） |
| C2 | **城市包围盒** | 每个 POI 距城市中心 ≤ 60 km | POI 总数 |
| C3 | **路线连续性** | `routes[i].to_name == routes[i+1].from_name`；`arrival` 只在首、`departure` 只在尾 | 天 |
| C4 | **餐次合法** | 餐次集合 == `required_meals(...)`；breakfast ≤9:00、lunch ≤14:00、dinner ≤20:00 | 天 / **适用天** |
| C5 | **景点数量** | 2≤n≤3（半天日 1≤n≤2） | 天 / **适用天** |
| C6 | **去重** | 跨天无重复景点；同 `category` ≤ 2 个/天 | plan |
| C7 | **预算一致** | `budget.total == Σ门票+Σ酒店+Σ餐饮+Σ交通`（±0）；交通费不含 `arrival/departure` 缓冲 | plan |
| C8 | **时间可行性** | `Σ visit_duration + Σ route.duration/60 + 缓冲 ≤ 每日窗口` | 天 / **适用天** |
| C9 | **酒店稳定** | 全程 ≤1 家，或换店当天景点 ≤2 且上午在旧店 3km 内 | plan |
| C10 | **降级诚实** | `distance==0 且 route_type∉{arrival,departure}` 的段必须标估算；任何 fallback 必须 `degraded=true`；不得出现 `.*景点\d` 名字 | 失败样本 |

**为什么必须双分母**：C5 在"上午就走的末日"天然只能排 1 个景点。只报 `12/15`（分母=天）会得出"景点数量不达标"的错误结论；报 `13/13`（分母=适用天）才对。这条纪律在 policy-lens 里已经吃过一次亏，这里直接沿用。

### 4.4 L0 单测清单（先写这 6 个文件）

| 文件 | 覆盖 | 至少 |
| --- | --- | --- |
| `test_slots.py` | `available_slots` / `day_window` / `parse_hour` / `period_label` | 12（单日游叠加、18:00 到达、08:00 离开、空值） |
| `test_meals.py` | `meal_allowed` / `required_meals` / `ensure_required_meals` / `filter_and_order_nodes` | 15（先吃后玩排序、越界餐次被丢、补占位） |
| `test_stops.py` | `extract_day_stop_sequence` / `rebuild_stops` | 15（换酒店、删中间景点后餐次锚点、无坐标餐食跳过） |
| `test_budget.py` | `compute_budget` | 6（含"缓冲段不计交通费"——**就是现在日志算错的那件事**） |
| `test_parse.py` | `extract_json_object` / `extract_json_array` | 12（坏 JSON 6 例） |
| `test_feasibility.py` | 校正器 | 12（超时删点、优先级、必留 1 个、紧行程不删） |

合计 ≥ 70 个用例，**纯离线、无网络、无 LLM**。

### 4.5 金标集怎么造（12 条请求，覆盖边界）

| 类型 | 例子 | 覆盖 |
| --- | --- | --- |
| 标准 3 日 | 北京 / 公共交通 / 历史文化+美食 | baseline |
| 单日游 | 上海 / 同日到达离开 | 时段叠加边界（C4/C5 双分母） |
| 晚到 | 成都 / 20:00 到达 | `available_slots` 只剩晚上 |
| 早走 | 西安 / 09:00 离开 | 末日只剩上午 |
| 近郊偏好 | 北京 / 自然风光 | **远郊混排复现（327km 那类）** |
| 自驾 + 预算 | 杭州 / 自驾 / 80 元/天 | `_select_transport_mode` 预算硬约束 |
| 重排 smart | "下雨了想室内" | 增量重算 |
| 重排 single_day | 只改第 2 天 | `change_set` |
| 编辑模式 | 拖动 + 删一个景点 | `LOCAL_PLACEHOLDER` → 后端重算 |
| 注入样本 | `free_text_input` 带 `[TOOL_CALL:...]` | P2-3 |
| 超长文本 | 500 字额外要求 | prompt 预算 |
| 天数上限 | 31 天 | pydantic 边界 |

每条跑一次 → 存 `plans` 表 → 导出 `evals/fixtures/<run_id>/*.json` → **之后所有 C1-C10 都在 fixture 上跑，不再花钱**。

### 4.6 反证纪律（照抄 policy-lens 的教训）

**没有区分度的断言比没有断言更危险。** 每个断言都要做一次"关掉机制应该变红"的验证：

| 断言 | 关掉什么应该红 |
| --- | --- |
| C8 可行性 | 关掉 Layer 3.5 → 可行性率必须掉 |
| C2 包围盒 | 半径 60→500km 应该仍绿（说明测的是代码不是配置）；**关掉聚类必须红** |
| C4 餐次 | `filter_and_order_nodes` 换 identity → 必须红 |
| C10 降级诚实 | 把路线异常改成 `distance=0` → 必须红 |

写进 `evals/AB.md`：**预期 / 实测 / 结论** 三列，防止半年后有人"优化"掉机制还不知道为什么掉。

### 4.7 CI 门禁（目标：PR 反馈 < 60s）

```yaml
# .github/workflows/ci.yml
- run: ruff check backend && mypy backend/app/agents/utils.py backend/app/models
- run: pytest -q backend/tests                       # L0, ~5s
- run: python evals/run_constraints.py --fixtures evals/fixtures/baseline --strict
                                                     # L1, <2s, 任一失败 exit 1
- run: cd frontend && npm ci && npm run build        # vue-tsc 类型检查
- run: gitleaks detect --no-git -v
```

> L2/L3/L4 **故意不进 CI**：要钱、要网络、不稳定。能被反复跑的才算门禁；花钱的只能是诊断工具。这条边界要想清楚再写进 README。

---

## 5. 工程化与运维补齐

### 5.1 可观测性：日志 + 指标

**日志**（`loguru` 已在依赖里 ✅）：一条请求一个 `request_id`，贯穿 `X-Request-ID`。

```
plan_started    {request_id, city, days, transportation, arrival, departure}
layer1_done     {request_id, attractions, hotels, restaurants, weather_source, ms}
layer2_done     {request_id, parse_ok, repair_attempts, days, ms}
layer3_progress {request_id, day, segment, mode, distance, duration, ms}
feasibility     {request_id, day, planned_min, budget_min, dropped, tight}
plan_finished   {request_id, total_ms, llm_calls, amap_calls, tokens_est, degraded}
```

**指标**（前缀 `trip_planner_`，`/metrics` 出 Prometheus 文本，`?format=json` 给前端）：

| 组 | 指标 | 为什么需要 |
| --- | --- | --- |
| HTTP | `http_requests_total{path,status}`, `http_latency_seconds` | 基线 |
| 阶段 | `stage_duration_seconds{stage="layer1..4"}` | 回答"慢在哪"——现在只能从 132 个 print 里翻 |
| LLM | `llm_calls_total{agent}`, `llm_tokens_estimated_total`, `llm_retries_total`, `llm_parse_failed_total` | 成本与稳定性 |
| 高德 | `amap_calls_total{api}`, `amap_errors_total{code}`, `amap_throttled_total` | 配额、限流是否真生效 |
| 质量 | `feasibility_overrun_minutes`, `feasibility_dropped_total{reason}`, `constraint_violations_total{check}` | **把 L1 断言搬进运行时**，线上也能看见违规 |
| 计划 | `plan_requests_total{outcome}`, `plan_degraded_total{reason}`, `inflight_plans` | 降级必须可数 |
| 重排 | `replan_requests_total{mode}`, `replan_recomputed_days` | 证明"增量重算"真的生效（应为 1，不是 total_days） |
| 缓存 | `cache_hits_total{layer,hit}` | 命中率 |

**token 计量**：`HelloAgentsLLM` 不一定返回 `usage` → 估算口径 **CJK ≈ 1 字/token，latin ≈ 4 字符/token**。用于趋势与回归对比，不用于账单。

### 5.2 韧性策略表

| 机制 | 规则 | 为什么这么定 |
| --- | --- | --- |
| 重试 | `tenacity` 指数退避 + jitter（0.3–4s，2 次） | 外部抖动是常态 |
| 谁重试 | 连接错误 / 超时 / 429 / 5xx | "再来一次可能好"的错误 |
| 谁不重试 | 4xx 业务错（无效 Key、POI 不存在） | 重试只会放大计费 |
| 限流 | 全局令牌桶 3 QPS（高德个人配额友好） | **替换 `sleep(1)`**，成为真正的背压 |
| 超时 | 连接 3s / 读 8s；阶段预算 L1 60s、L2 90s、L3 120s、总 240s | 超时就降级，不吊死 |
| 熔断 | 连续 5 次失败 → 开 30s → 半开单探针 | 高德抽风时快速失败 |
| 并发 | `Semaphore(4)` 计划级 + `max_workers=4` 段级 | 保护下游与内存 |
| 取消 | `finally` 置标志，Layer 3 段循环检查 | 线程杀不掉，但能早停 |
| 降级阶梯 | 餐饮 Agent 挂→around-search 兜底（已有 ✅）；天气挂→Agent 天气 + `source` 标注；路线挂→haversine 估算 + 标注；规划挂→503 | **每一级都可见**，不编数据 |

### 5.3 部署与配置

- `Dockerfile`（backend `python:3.11-slim` + `uv sync`；frontend 多阶段 build → nginx），`docker-compose.yml` 一键起前后端。
- `/healthz`（进程存活，0 依赖）与 `/readyz`（高德 Key 可通、MCP 工具就绪、带 30s 缓存）。
- 配置分级：`APP_ENV=dev|prod`，prod 缺 Key 直接 fail-fast；dev 允许降级启动（现在缺 Key 直接抛，连单测都起不来）。
- 把 `backend/days_data` 移出仓库（进 `evals/fixtures/` 或直接删），清掉本地 `dist`/`.DS_Store` 残留。

---

## 6. 执行计划（两轮冲刺，每轮都能产出简历数字）

### Round 1 · 正确性与可信度（约 3-4 天）

| 顺序 | 任务 | 产出物 | 可写进简历的数字 | 状态 |
| --- | --- | --- | --- | --- |
| 1 | 轮换 Key + 脱敏 + `gitleaks` | 安全提交 | "清理 4 个泄露凭证，CI 加密钥扫描" | ⏭️ 未做（**面试前必须做，否则别公开仓库**） |
| 2 | 修 `get_weather` / 删 `get_weather1` / `weather_source` | `tests/test_weather.py` | "天气来源 100% 可追溯（amap/agent/none）" | ✅ 已完成（15 例） |
| 3 | 请求态显式化 + 线程池 + `Semaphore` | `tests/test_concurrency.py` | "并发 4 请求下无状态串台（改前必红用例）" | ✅ 已完成（15 例） |
| 4 | 降级诚实化（`degraded` / `notices` / hav兜底） | `tests/test_degradation.py` | "失败路径 0 编造数据，全部带 degradation_reason" | ✅ 已完成（25 例） |
| 5 | L0 单测 70+ 例 + CI | `backend/tests/`、`.github/workflows/ci.yml` | "0 → **207** 纯离线用例，`pytest -q` 0.7s，PR 即拦" | ✅ 已完成（207 例） |

> Round 1 的逐条实施记录（问题 / 改动 / 效果 / 反证测试）见 [`PROGRESS.md`](./PROGRESS.md)。

### Round 2 · 质量与成本（约 3-4 天）

| 顺序 | 任务 | 产出物 | 可写进简历的数字 |
| --- | --- | --- | --- |
| 1 | `feasibility.py` + Layer 3.5 接入 + `feasibility_report` | 前端"已自动移出 X"提示 | 可行性率 `[__]% → [__]%` |
| 2 | 空间聚类 + 距离矩阵进 prompt | `cluster_id` / 矩阵 | 单日里程 P90 `[__] → [__]` km |
| 3 | 三级缓存 + `plans` 表 + `PROMPT_VERSION` | `tests/test_cache.py` | 缓存命中 `[__]%`，P50 延迟 `[__] → [__]` ms |
| 4 | 令牌桶 + 重试 + 熔断 + 超时预算 | `tests/test_ratelimit.py` | 移除 18s 空等；429 率 `[__]% → [__]%` |
| 5 | 结构化日志 + `/metrics` | 一次请求的完整 profile | "14 个指标覆盖 4 层 + 质量/成本" |
| 6 | L1 约束断言 + fixture 采集 | `evals/` | "10 条约束 × `__` 条轨迹，违规 `[__]` 条" |

### 需要提前决定的 3 件事

1. **预算**：Round 2 的评测采集要跑 12 条请求 × 2 轮，约 `[待实测: __ 次 LLM 调用 / __ 元]`。先小规模（3 条）验证脚本，再全量。
2. **时间**：如果只有 2 天，只做 Round 1 的 1/2/3/4 —— 正确性比亮点更能撑住追问。
3. **公开仓库**：若要放 GitHub，必须先把 `.env.example` 历史清掉，否则简历链接等于自曝。

---

## 7. 简历呈现

### 7.1 新版 bullet 草稿（占位符 `[__]` 待实测填）

**中文（5 条，按"能扛追问"排序）**

1. **多 Agent 编排**：设计 4 层 Agent 流水线（资源采集 → LLM 决策 → 纯代码路线 → 纯代码组装），按数据依赖画并行边界（景点/天气并行、酒店依赖景点、餐饮依赖动线），落实"**LLM 决定去哪，代码决定怎么走**"的分工，工具层故障半径收敛到单层。
2. **硬约束工程化**：把到达/离开时间窗、餐次时段、每日景点数、预算、路线连续性从 prompt 挪进代码，新增 Layer 3.5 可行性校正器（按 VRP 插入代价删点并给出可解释原因），日程可行性率 `[__]% → [__]%`，单日总里程 P90 `[__] → [__]` km（分母 `__` 天）。
3. **增量重排**：实现 smart / single_day / 本地编辑三种重排，用 `change_set` 只重算受影响的天（`replan_recomputed_days` 从 `total_days` 降到 1），前端以 `LOCAL_PLACEHOLDER` 契约声明待重算天，差异引擎在内容层比对（忽略 LLM 文案重写噪声）。
4. **评测与门禁**：建立四层评测（70+ 纯函数单测 / 10 条轨迹约束断言 / 轨迹回放 / LLM-judge + 人工抽检），断言含坐标真实性、包围盒、路线连续性、时间可行性、降级诚实性；L0+L1 < `[__]` 秒进 CI，约束违规 `[__] → [__]` 条。
5. **成本与可观测性**：三级缓存（POI 24h / 路线段 7d / 计划 content-addressed）、令牌桶替换 `sleep(1)`、重试分类 + 熔断 + 超时预算；14 个指标覆盖各层耗时与 token，请求 P50 `[__] → [__]` ms，重复请求成本 `[__] → 0`。

**English (5 bullets)**

1. Built a 4-layer agent pipeline (resource collection → LLM planning → code-computed routing → code-based assembly) with dependency-driven parallelism (attractions ∥ weather, hotels after attractions, restaurants after the route skeleton), enforcing the split "**the model decides where, code decides how to get there**" and containing tool failures to a single layer.
2. Moved hard constraints (arrival/departure windows, meal time bands, per-day attraction counts, budget, route continuity) out of prompts and into code; added a Layer 3.5 feasibility repairer that drops stops by VRP insertion cost with an explainable reason, lifting day-level feasibility from `[__]%` to `[__]%` and cutting P90 daily distance from `[__]` to `[__]` km (n = `__` days).
3. Implemented incremental replanning (smart / single-day / local edit): a `change_set` recomputes only affected days (`replan_recomputed_days` 1 vs `total_days`), with a `LOCAL_PLACEHOLDER` front-end contract and a content-level diff engine that ignores LLM prose rewrites.
4. Built a 4-tier eval harness (70+ pure-function unit tests, 10 trajectory-level constraint checks, fixture replay, LLM-judge + human spot checks) covering coordinate authenticity, city bounding box, route continuity, time feasibility and honest degradation; L0+L1 run in `[__]`s in CI, constraint violations `[__]` → `[__]`.
5. Added 3-tier caching (POI 24h / route segments 7d / content-addressed plans), token-bucket rate limiting in place of `sleep(1)`, classified retries, circuit breaking and per-stage timeouts; 14 metrics instrument every layer, p50 latency `[__]` → `[__]` ms and repeated-request cost to zero.

### 7.2 诚实矩阵（**面试前必须过一遍**）

| 能力 | 状态 | 面试怎么说 |
| --- | --- | --- |
| 四层编排 / 决策与事实分离 | ✅ 已实现 | 直接讲，可以画图 |
| 依赖图并行边界 | ✅ 已实现 | 直接讲"为什么不是 4 个一起跑" |
| 确定性时段/餐次/预算护栏 | ✅ 已实现 | 直接讲，能指出函数名 |
| 增量重排 + 前端占位契约 + 内容级 diff | ✅ 已实现 | **最深的 5 分钟**，优先讲 |
| 坐标反查兜底（反幻觉） | ✅ 已实现（不完整） | 讲三级回填，主动说"但缺第 3 道评测闸门" |
| 天气确定性 | ✅ 已修复（Round 1-2） | 讲"这条链路原本是静默断的（`get_weather` 是 TODO），我定位后修掉，并让来源永远可追溯（amap/agent/none）" |
| 可行性校正 / 空间聚类 | 🚧 未实现 | 说"这是我的下一步，验收口径是这个数字"，别用过去时 |
| 单元测试 / CI | ✅ 已实现（Round 1-5） | "207 例纯离线用例，0.7s，`pytest -q` 一把跑完，CI 每次提交都跑" |
| 评测 L1–L4 / 指标 / 缓存 | 🚧 未实现 | 同上：讲设计 + 验收标准，不讲"已完成" |
| 并发安全 | ✅ 已修复（Round 1-3） | 主动讲"原来有单例状态污染 + 事件循环阻塞，我用 PlanContext 显式传参 + 每 Agent 一把锁 + 429 快速失败修掉，并写了 AST 静态断言防回退" |
| 降级诚实性 | ✅ 已实现（Round 1-4） | 讲"失败不再编造数据：`degraded` + `notices` + haversine 估算值标注" |

> 一句话原则：**"我发现 / 我定位 / 我规划 / 我验收" 都可以说；"我实现" 只能用在 ✅ 那几行。**

### 7.3 面试大概率追问的 5 个点 + 需要准备的证据

| 追问 | 你要拿出的东西 |
| --- | --- |
| "凭什么说路线必须由代码算？" | `_select_transport_mode` 的三层决策（<1km / 直达对比 1.5 倍与 15 分钟 / 雨天与预算）+ 一个 LLM 算错距离的例子 |
| "327 公里那天是怎么发生的？" | `days_data` 的逐段表 + 三条根因（候选无聚类 / prompt 无距离 / 无事后校验） |
| "你的评测是不是自己给自己打分？" | C1-C10 清单 + 反证表（关掉机制必须变红）+ 双分母原因 |
| "并发出问题你怎么知道的？" | 单例 `_current_city` 的具体代码行 + 那个"改前必红"的测试 |
| "重排凭什么快？" | `change_set` 只含 `day_index >= start_day`；`replan_recomputed_days` 指标 |

---

## 8. 明确不做（non-goals）与已否决清单

写清"为什么不"，比多做一个功能更能体现判断力：

| 不做 | 为什么 |
| --- | --- |
| 换 LangGraph / AutoGen 重写 | 编排是固定 DAG + 一条条件分支，框架帮不到"把约束从 prompt 挪进代码"这件核心事，反而加一层黑盒（详见 INTERVIEW §5） |
| 多模型投票 / self-consistency | 3 倍成本换边际准确率；本项目的错误源是**信息缺失（距离/时段）**，不是采样方差 |
| 向量检索 / RAG | 用户要的是"当下真实的 POI"，不是"语义相似的文档"——这里正确答案在实时 API 里 |
| 学习式重排（LTR） | 没有点击日志、没有足够样本；先有确定性校正和评测，再谈学习 |
| 自建 POI 数据库 | 数据新鲜度无法维护，高德就是 ground truth |
| 微服务化 / K8s | 单实例足够；过早分布式会让"取消/缓存/指标"复杂三倍 |
| 全量重写 `Result.vue` | 416 个交互细节最容易回归；只做"抽纯函数 + 拆 4 个组件"的低风险拆解 |

---

## 9. 附录

### 9.1 一次性验证命令（把本文档里的数字复现出来）

```bash
# 代码规模
find backend -name '*.py' | xargs wc -l | tail -1
wc -l frontend/src/views/Result.vue

# 当前"三无"证据
find . -path ./frontend/node_modules -prune -o -name 'test*' -print | head
grep -rn "print(" backend --include=*.py | wc -l
grep -rn "except Exception" backend --include=*.py | wc -l
grep -rn "time.sleep" backend --include=*.py
ls .github/workflows 2>/dev/null || echo "no CI"

# 密钥泄露（只看文件名与键名，不要把值打印到屏幕）
git show HEAD:backend/.env.example | cut -d= -f1
git show HEAD:frontend/.env.example | cut -d= -f1

# badcase 复现（327km 那天）
python - <<'PY'
import ast, math
d = ast.literal_eval(open('backend/days_data').read())
f = lambda a,b: 2*6371000*math.asin(math.sqrt(
    math.sin(math.radians(b[1]-a[1])/2)**2 +
    math.cos(math.radians(a[1]))*math.cos(math.radians(b[1]))*
    math.sin(math.radians(b[0]-a[0])/2)**2))
for day in d:
    pts=[(day['hotel']['location']['longitude'], day['hotel']['location']['latitude'])] + \
        [(n['location']['longitude'], n['location']['latitude']) for n in day['nodes'] if n.get('location')]
    print(day['day_index'], round(sum(f(pts[i],pts[i+1]) for i in range(len(pts)-1))/1000), 'km')
PY
```

### 9.2 关键文件索引（改代码时按图索骥）

| 想改什么 | 去哪 |
| --- | --- |
| 编排/并行边界 | `agents/trip_planner_agent.py` 的 `plan_trip` / `_collect_*` |
| 时段与餐次规则 | `agents/utils.py` 的 `available_slots` / `required_meals` / `filter_and_order_nodes` |
| 交通方式决策 | `_select_transport_mode` / `_recommend_default_mode` |
| 重排 | `replan_trip` / `_apply_manual_edits` / `_calculate_routes_for_days` |
| 提示词 | `agents/prompts.py`（改完记得 bump `PROMPT_VERSION`） |
| 高德封装 | `services/amap_service.py`（`get_weather` / `plan_route_by_coordinates`） |
| 契约 | `models/schemas.py` |
| 前端时间线 | `Result.vue` 的 `buildTimeline` → 抽 `utils/timeline.ts` |
| 前端差异 | `utils/diff.ts` |

### 9.3 建议新增的目录

```
backend/tests/            # L0 纯函数单测（进 CI）
backend/app/agents/feasibility.py
backend/app/services/weather.py     # WeatherProvider 协议 + 两实现
backend/app/core/                    # logging.py / metrics.py / ratelimit.py / cache.py
evals/
  datasets/requests.jsonl
  fixtures/<run_id>/
  run_constraints.py
  run_judge.py
  AB.md
.github/workflows/ci.yml
Dockerfile  docker-compose.yml
```
