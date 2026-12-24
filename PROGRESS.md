# Round 1 实施进度

> 依据 [`IMPROVEMENTS.md`](./IMPROVEMENTS.md) §6 Round 1 执行计划。
> 每个条目记录：**做了什么 / 改了哪些文件 / 怎么验证 / 遗留问题**。

## 任务看板

| # | 任务 | 状态 | 验证方式 |
| --- | --- | --- | --- |
| 1 | 轮换 Key + 脱敏 + gitleaks | 🟡 **代码侧已完成 / 轮换与清历史待人工** | `pre-commit run --all-files` + `gitleaks git --log-opts="--all"` |
| 2 | 天气链路修复（`get_weather` + `weather_source`） | ✅ 完成 | `tests/test_weather.py` |
| 3 | 请求态显式化 + 线程池 + `Semaphore` | ✅ 完成 | `tests/test_concurrency.py` |
| 4 | 降级诚实化（`degraded`/`notices`/haversine 兜底） | ✅ 完成 | `tests/test_degradation.py` |
| 5 | L0 单测 70+ 例 + CI | ✅ 完成（**207 例**） | `cd backend && pytest -q` / `.github/workflows/ci.yml` |

## 变更日志

### 2025-xx-xx 条目 2：天气链路修复

**问题**：`AmapService.get_weather()` 是 `return []` 的 TODO，真正能用的实现被错命名为
`get_weather1()` 且**从未被调用** → 高德预报从未生效，`rainy → 打车` 规则永远不触发，
`/api/map/weather` 永远返回空数组。

**改动**：
- `app/services/amap_service.py`：把 REST 解析逻辑收回 `get_weather()`，删除 `get_weather1()`；
  预报空时退回实时天气；失败返回空列表（不静默编造）。
- `app/services/weather.py`（新）：`WeatherResolver` 核心是 `resolve_weather()` ——
  高德优先 → Agent 备份 → 无，并**总是**返回 `source`(amap/agent/none) 与 `notices`。
- `app/models/schemas.py`：`TripPlan.weather_source` 新增，前端可直接展示“天气来源：高德”。
- `plan_trip()` 改用 `resolve_weather()`，不再写 `self._last_weather`。

**效果**：天气是确定性数据而非模型幻觉；不可用时用户能看到「已回退模型天气/天气不可用」。

### 2025-xx-xx 条目 3：请求态显式化 + 线程池 + 限流

**问题**：单例规划器把 `self._current_city` / `self._last_weather` 当请求态 → 并发请求
互相覆盖且不报错；`async def` 端点里直接跑阻塞代码 → 一个请求卡住整个事件循环。

**改动**：
- `app/agents/context.py`（新）：`PlanContext(city, weather, weather_source, notices, degradation_reasons)`，
  由 `plan_trip`/`replan_trip` 创建并**逐层传参**（`_normalize_candidates` / `_enrich_poi_location` /
  `_calculate_routes_for_days` / `_rebuild_day_routes` / `_assemble_plan` / `_apply_manual_edits`）。
  全文件已无 `self._current_city` / `self._last_weather` 写入（有守护测试）。
- 共享 `SimpleAgent` 的 `clear_history()+run()` 用**每 Agent 一把 `threading.Lock`** 串行化
  （`_agent_lock`），不同 Agent 之间仍并行（Layer1 景点∥天气不变）。
- `app/api/routes/trip.py`：全部阻塞调用改 `run_in_threadpool`；全局 `Semaphore(max_concurrency)`
  获取超时 50ms 即返回 **429**（不排队拖死进程）；SSE 改用**进程级共享线程池**
  （原来每请求 new 1 个 `ThreadPoolExecutor`）+ 15s `: keep-alive` 心跳注释帧。
- `map.py` / `poi.py`：同样改为 `run_in_threadpool`；两个 `/health` 改为轻量探活
  （不再为了探活去启动 MCP 子进程 / 读私有属性 `_available_tools`）。
- `app/config.py`：新增 `max_concurrency`(4) 与 `route_throttle_seconds`(1.0，可调小)。

**效果**：并发安全从“靠运气”变成“靠结构”——请求态不进单例，共享 Agent 有锁，事件循环不被阻塞。

### 2025-xx-xx 条目 4：降级诚实化

**问题**：规划失败时 `_create_fallback_plan` 编造「北京景点1/2」、写死 `116.4,39.9` 坐标、
返回 `success=True`；路由 `except` 分支产出 `distance=0/duration=0/cost=0`，预算静默偏小。

**改动**：
- `_create_fallback_plan` → `_degraded_plan()`：`days=[]`，`degraded=True`，
  `degradation_reason="planner_failed"`，`notices=[...]`，**不编造任何 POI**。
- 新增 `_estimate_segment()`：高德失败时用 haversine 直线距离 × 方式速度估算
  （walking 1.2 / transit 5.5 / driving 8.3 m/s），写入 `note="估算值(...)"` + `degraded`
  + `notices`，不再输出全 0 的“完美”路段。
- `TripPlan` 新增 `degraded` / `degradation_reason` / `notices`；`/trip/plan` 的 message
  会带上「（存在降级）」。
- 修复日志 `total_duration` 把每段 7200s 的到达/离开缓冲算进了“总耗时”（虚增约 4 小时）。

**效果**：坏数据不再伪装成好数据——四个维度（天气/路线/规划/预算）都有可断言的降级信号。

### 2025-xx-xx 条目 5：L0 单测 207 例 + CI

**问题**：仓库 0 个测试、0 个 CI。所有断言都靠"打开浏览器点一遍"，
重构（条目 2–4 这种级别）根本无法证明没改坏，也没法防回归。

**改动**：
- `backend/tests/conftest.py`：**全离线**测试夹具 —— `FakeAmapService`
  （可编程 `distance`/`fail_routes`/`weather`/`weather_by_city`，记录
  `route_calls`/`geocode_calls`/`weather_calls`；`geocode` 返回**随城市变化**的经度，
  用来抓"串台"）、`make_planner()` 用 `MultiAgentTripPlanner.__new__` 跳过
  Agent/MCP 启动、`_throttle` 置空；环境变量 `ROUTE_THROTTLE_SECONDS=0`。
- 7 个测试文件、**207 例**（`pytest -q` 0.7s 跑完，无网络、无 Key、无 LLM）：

  | 文件 | 例数 | 守住的东西 |
  | --- | --- | --- |
  | `test_parse.py` | 54 | JSON 抽取（脏输出/代码块/截断）、时间解析、`to_location` 兼容 dict 与 `"lng,lat"` |
  | `test_schedule.py` | 42 | 时间轴推算、到达/离开缓冲、跨天、雨天规则、营业时间 |
  | `test_stops_budget.py` | 46 | 站点序列、预算四则、交通方式选择、`arrival/departure` 跳过 |
  | `test_weather.py` | 15 | `get_weather` 真解析 REST（预报 + 实时兜底）、`resolve_weather` 三来源与降级 |
  | `test_concurrency.py` | 15 | AST 静态断言单例无请求态、双线程不串台、`_run_agent` 原子性、429、SSE 心跳、3 并发不被串行化 |
  | `test_degradation.py` | 25 | `_degraded_plan` 不编造 POI、`_estimate_segment` haversine/费用/缺坐标、路线失败 → 预算不少算 |
  | `test_plan_flow.py` | 10 | 用假 Agent 跑通四层流水线（真实 Layer3/4 + 真实天气解析） |

- 断言风格：**断言结构，不断言文案**（`days == []`、`degraded is True`、
  `distance > 0`、`weather_source == "amap"`），文案只做弱匹配（`"估算" in note`）。
- 每个机制都配了**"关掉就变红"的反证测试**：
  `assert not hasattr(AmapService, "get_weather1")`、
  `assert not hasattr(planner, "_create_fallback_plan")`、
  `assert "_current_city" not in self_attributes_assigned(...)`
  （AST 扫描源码）、`assert weather == 2`（原实现恒为 `[]`）。
- 测试专用的两个"缝"是刻意留的、且**不改变生产行为**：`settings.route_throttle_seconds`
  默认 1.0（与原 `time.sleep(1)` 等价）、`_throttle()` 方法可被实例覆盖。
- `backend/pytest.ini`：`testpaths=tests`，过滤第三方 `DeprecationWarning`（否则门禁会被噪声淹掉）。
- `backend/requirements-dev.txt`：`-r requirements.txt` + `pytest`（**不引入 respx 等新依赖**）。
- `.github/workflows/ci.yml`：`backend-l0`（装依赖 → `pytest -q`，`ROUTE_THROTTLE_SECONDS=0`）
  + `frontend-build`（`npm ci` → `npm run build`，含 `vue-tsc` 类型检查）。

**效果**：
- 回归防护：条目 2–4 的每个机制都有对应红灯路径，不是"改完看着没问题"。
- 面试可用的一句话：**"207 个纯离线用例 0.7 秒跑完，不用任何 Key，CI 上提交即拦。"**
- 顺带修出两个真问题：`resolve_weather` 原先不兜 provider 抛异常；
  `_estimate_segment` 原先假定 `location` 一定是 dict，遇到 pydantic `Location` 会崩。

### 2025-xx-xx 前端：降级信号可见（配合条目 4）

**问题**：后端已经返回 `degraded` / `notices` / `weather_source`，但前端类型里没有这些字段，
用户看到的仍然是"一切正常"的行程。

**改动**：
- `frontend/src/types/index.ts`：`TripPlan` 增补 `weather_source` / `degraded` /
  `degradation_reason` / `notices`（全部可选，向后兼容旧响应）。
- `frontend/src/views/Result.vue`：概览卡片右上角按来源显示
  `天气: 高德预报`(绿) / `天气: 模型生成`(橙)；`degraded` 时插入 `a-alert` 列出全部 `notices`。
- `npx vue-tsc --noEmit` 通过（0 error）。

**效果**：降级从"日志里的一句 warning"变成"用户界面上的一条提示"。

### 2025-xx-xx 条目 1（部分）：凭据收尾 + gitleaks 闸门

> 完整背景：仓库是 **PRIVATE**（无公开泄露），但简历项目早晚要公开。
> 本节只完成**代码侧**；**轮换 Key** 与**清历史**必须人工做（见下）。

**做了什么**：

| 文件 | 改动 |
| --- | --- |
| `.gitignore`（仓库根） | `# 环境变量` 段扩充：加 `.env.*` + `!.env.example` + `!.env.sample` + `*.pem` + `*.key` + `credentials*.json`，并注释"gitignore 不追溯已跟踪文件" |
| `trip-planner/backend/.env.example` | `LLM_API_KEY` / `UNSPLASH_ACCESS_KEY` / `UNSPLASH_SECRET_KEY` / `AMAP_API_KEY` 改为占位符；`CORS_ORIGINS` 去掉内网 IP `192.168.124.19` |
| `trip-planner/frontend/.env.example` | 删除未使用的 `VITE_AMAP_WEB_KEY`（后端 Web服务 Key 被抄到前端）；新增 `VITE_AMAP_SECURITY_CODE` 与三条注释 |
| `.gitleaks.toml`（新，仓库根） | `useDefault = true` + allowlist 只放构建产物/锁文件；**刻意不 allowlist `.env.example`** |
| `.pre-commit-config.yaml`（新，仓库根） | `language: system` 调本机 gitleaks，`--pre-commit --staged --redact` |
| `.git/hooks/pre-commit` | `pre-commit install` 已写入 |
| `.env`（仓库根） | `git rm --cached`，磁盘文件保留，不再被跟踪 |

**关键设计判断：不给 `*.env.example` 加 allowlist。**
这次事故的根因恰恰是模板文件里填了真 key；占位符熵低不会误报（已验证下面两个反证）。
把模板放进 allowlist，等于把最容易出事的地方专门放行。

**反证测试（关掉就变红）**：

| 输入 | 结果 |
| --- | --- |
| 植入含假 key 的 `leak_probe.py` 并 `git add` | `Failed` / `exit=1` / `RuleID: generic-api-key` / `Entropy: 5.17` |
| 4 个干净配置文件（`.gitleaks.toml` 等） | `Passed` / `exit=0` |

**扫描结果（清理前 vs 期望）**：

- 历史 `gitleaks git --log-opts="--all"`：**10 处**命中
  - `.env` ×3 → root commit `452f27b`
  - `trip-planner/backend/.env.example` ×5、`frontend/.env.example` ×2 → `d7704dd`
- 工作区 `.env.local` 的命中属**预期噪音**（本地私有文件、已 gitignore、不进版本库）

**未完成（必须人工）**：

1. **轮换 6 个凭据**（ModelScope / DeepSeek / Unsplash×2 / AMap Web服务 / AMap JS API）
   —— 不做这一步，清历史毫无意义（旧 key 仍然有效）。
2. **清历史**：`git filter-repo --invert-paths --path .env --path .../.env.example` + `push --force-with-lease`。
3. `AI-town/backend/.env.example` 的 `QDRANT_URL` / `QDRANT_API_KEY` 仍是真值 —— 不处理会被 pre-commit 拦下。

**环境注记**：`brew install gitleaks` 失败（formulae.brew.sh 不可达），
改用 `GOPROXY=https://goproxy.cn go install github.com/zricethezav/gitleaks/v8@v8.30.1` 成功
（注意 module path 仍是旧名 `zricethezav`，新路径 `gitleaks/gitleaks` 会报 version constraints conflict）。

**意外收获：`.env.local` 不被读取的真 bug**

验证测试时发现 `207 passed` 变成 `203 failed 4`，根因不在本轮改动：

- `config.py:11` 写的是 `load_dotenv()`，**只读 `.env`**；
- 而 `backend/.env` 已不存在，配置全在 `backend/.env.local`（按前端那个建议顺手改的名）；
- 于是所有 Key 被读成空字符串 → `get_weather()` 抛 `ValueError: AMAP_API_KEY未配置`。

这是"静默失效"的典型：不报错、不崩溃，只是配置永远为空。修复：

```python
load_dotenv(".env")
load_dotenv(".env.local", override=True)   # 本地私有覆盖, 与 Vite 约定一致
```

修后 `207 passed in 0.67s`，`get_settings().amap_api_key` 长度 32（能读到真值）。
同时 `.env.example` 顶部补了一句"复制为 `.env` 或 `.env.local` 均可"。

### 2025-xx-xx 条目 1（续）：清理历史 + 拔除根 .env

**前置**：用户已自行完成凭据轮换（指纹已变：`LLM_API_KEY` `ab58ac32→344b790f`、
`AMAP_API_KEY` `c5bfb20f→f03f07c0`、`UNSPLASH_*` `627c62e2/8d1911fe→d149bdc8/9403eb86`）。

**新发现的多处泄露源**：

| 位置 | 内容 | 状态 |
| --- | --- | --- |
| `AI-town/backend/.env.example` | `QDRANT_URL`(76) / `QDRANT_API_KEY`(181) 真值 | ✅ 已占位符化 |
| `AI-town/SETUP_GUIDE.md` L159 | `curl -H "Authorization: Bearer ms-…"` 里的 **ModelScope token** | ✅ 已占位符化 |
| 根 `.env` | `QWEN_API_KEY` / `DASHSCOPE_API_KEY`（同一个旧 token）+ `DEEPSEEK_API_KEY` | ✅ 值已清空 + 改成路径说明，文件保留（openaiclient.py 通过 `find_dotenv()` 也能读到） |

`SETUP_GUIDE.md` 这类**文档里的 curl 示例**比 env 文件更隐蔽 —— 它不在任何 `.env*` 里，
连 `git ls-files | grep env` 都看不到。本次是 `gitleaks dir` 扫出来的。

**清历史（monorepo 全量）**：

```bash
# 1) 备份 .git (4.2M)
cp -a .git /tmp/mypyproject-git-backup-<ts>

# 2) 保住已跟踪的未提交改动（filter-repo 会重置工作区；不要用 git stash，它存在 .git 里会被一起替换）
git add -u && git commit -m "wip: snapshot before history rewrite"

# 3) 用 gitleaks 的 JSON 报告反推出 6 个唯一凭据, 生成 literal 替换表
gitleaks git --log-opts="--all" --report-format json --report-path /tmp/leaks.json
# (python 生成 literal:旧值==>占位符, 文件 chmod 600, 不打印明文)

# 4) 重写历史（只换内容, 不删文件 → 比 --invert-paths 安全）
git filter-repo --replace-text /tmp/replacements.txt --force

# 5) filter-repo 会删 remote, 重建；然后撤销 snapshot 恢复“未提交”态
git remote add origin git@github.com:bonnie519/myPyProject.git
git reset HEAD~1

# 6) 补一个安全提交(删 .env / 模板占位符 / gitleaks 配置), 再 force push
git push --force-with-lease origin master
```

**结果**：

| 检查项 | 结果 |
| --- | --- |
| `gitleaks git --log-opts="--all"`（push 后） | ✅ `no leaks found`（5 commits） |
| 历史里的 `.env.example` | ✅ 已是占位符（`LLM_API_KEY="sk-your-modelscope-token-here"`） |
| 远程 HEAD | `fe7fc66 → d7d3cb9`（`forced update`） |
| 全新历史 | `021098c init → c8608a9 → 5cb5607 → 8b01ee7 → d7d3cb9` |
| 工作区代码完好 | ✅ `207 passed in 0.78s` |

**踩到的坑**：

1. `git push` 前用 `--log-opts="--all"` 又报了 10 处 —— 因为 `git fetch` 把旧的
   `origin/master` 拉回了本地 ref。push 后 `fetch --prune` 旧 ref 被剪掉，才回到 0。
2. `git reset HEAD~1` 把 snapshot 里的 `git rm --cached .env` **一并撤销**了 —— 必须重新执行一次。
3. pre-commit hook 需要 `~/.local/bin` 在 PATH 里，否则报 `Executable gitleaks not found`。
4. 含未跟踪目录（`policy-lens/`、`price-comparer/`）时**不能用 `git add -A`**，
   会把整个目录吸进 monorepo；用 `git add -u` 只处理已跟踪文件。

**遗留风险（诚实说明）**：GitHub 上被重写掉的旧 commit（`fe7fc66` 等）
在 object 缓存里可能仍可通过具体 hash 直接访问一段时间。彻底清除需删仓库重建（私有库可选）。
本地备份 `/tmp/mypyproject-git-backup-*` 含旧历史（即旧凭据），确认无误后应 `shred` 删除。

### 2025-xx-xx 拆分独立仓库 + 第 5 个真 bug（CI 零配置）

**为什么拆**：monorepo 里 4 个 commit 有 3 个是 `.idea` 清理，作为简历项目展示价值为零；
且和 `AI-town` / `policy-lens` / `price-comparer` 混在一起，链接点开看到一堆无关目录。

**动作**：新建 `/Users/wbsdog/trip-planner`（58 文件 / 16,535 行 / 740K），
单条 commit 起步 → **历史零泄露**。

复制时排除：`node_modules`(286M)、`.env.local`×2、`__pycache__`、`dist`、`.pytest_cache`、`.DS_Store`。

| 文件 | 说明 |
| --- | --- |
| `.gitignore` | 单仓库版：Python + Node + 凭据三段 |
| `.gitleaks.toml` | title 改 `trip-planner`，规则不变（**仍不给 `.env.example` 放行**） |
| `.pre-commit-config.yaml` | 同 monorepo 版，`pre-commit install` 已生效 |
| `README.md` | 230 → 338 行：CI 徽章、207 例测试表、降级对照表、已知限制 |

**第 5 个真 bug（这次是"CI 会红"的那种）**

新仓库跑 `pytest -q` → **4 failed, 203 passed**，报 `ValueError: AMAP_API_KEY未配置`。

根因：4 个 `test_weather` 用例直接构造 `AmapService()`，它读 `settings.amap_api_key`，
为空即抛。本地有 `backend/.env.local` 真 Key 所以一直是 207 passed —— 典型的
**测试对本地环境有隐式依赖**。CI 里没有 secret（也不该有），所以第一次 push 就会红。

修法：`conftest.py` 在 `import app.*` **之前** `setdefault` 假值
（`AMAP_API_KEY` / `LLM_API_KEY` / `UNSPLASH_ACCESS_KEY` / `UNSPLASH_SECRET_KEY`）。
用 `setdefault` 而非直接赋值：真有真 Key 时不覆盖，但本地与 CI 走同一条代码路径。

**三种环境验证，均 207 passed**：

| 环境 | 结果 |
| --- | --- |
| 有 `.env.local` 真 Key | ✅ 207 passed in 0.66s |
| 全新 clone（无任何 `.env`） | ✅ 207 passed in 0.65s |
| `env -u AMAP_API_KEY -u LLM_API_KEY ...`（CI 等价） | ✅ 207 passed in 0.66s |

**教训**：「测试离线」≠「测试不需要配置」，两者正交。**在干净环境跑一遍是一分钟成本、
收益极高** —— CI 配置写对了不等于第一次 push 是绿的。

**最终状态**：

```
8c9f1b6 fix(test): conftest 补齐假 Key, 让 207 例在零配置环境可跑
6ac15bd feat: AI 旅行规划器 — 四层架构 + 207 个纯离线测试
gitleaks git --log-opts="--all"  →  no leaks found
```

## 验证命令（可复现）

## 验证命令（可复现）
```bash
# 后端全量 L0（无网络、无 Key）
cd backend && pytest -q          # 207 passed in 0.7s

# 只跑某一条机制
pytest tests/test_concurrency.py -q

# 前端类型检查 + 构建
cd frontend && npm run build

# 密钥扫描（仓库根执行）
pre-commit run gitleaks --files <file>        # 单文件
pre-commit run --all-files                    # 全量

# 反证：植入假 key 应被拦
gitleaks git --pre-commit --staged --redact -v

# 历史残留
gitleaks git --log-opts="--all" --no-banner --redact -v

# "现在 push 别人 clone 到的内容"是否干净
git archive HEAD | tar -x -C /tmp/head-check && gitleaks dir /tmp/head-check --redact -v
```
