# HelloAgents 智能旅行助手 🌍✈️

[![CI](https://github.com/bonnie519/trip-planner/actions/workflows/ci.yml/badge.svg)](https://github.com/bonnie519/trip-planner/actions/workflows/ci.yml)

基于 HelloAgents 框架构建的智能旅行规划助手，集成高德地图 MCP 服务，提供个性化的旅行计划生成。

> **四层规划架构 · 207 个纯离线单测 · 降级可见 · 并发安全**

## ✨ 功能特点

- 🤖 **AI 驱动的旅行规划**: 基于 HelloAgents 框架的 SimpleAgent, 智能生成详细的多日旅程
- 🍜 **美食Agent**: 独立的美食推荐Agent, 先自行推荐再通过高德获取真实餐厅与精确经纬度
- 🧭 **四层规划架构**: 资源采集(并行Agent) → 行程规划(LLM, 含综合建议) → 路径计算(纯代码) → 整合组装(纯代码)
- 🗺️ **高德地图集成**: 通过MCP协议接入高德地图服务,支持景点搜索、路线规划、天气查询
- 🛣️ **真实路径规划**: 逐段调用高德路径规划, 汇总耗时/费用/换乘细节
- 🧠 **智能工具调用**: Agent自动调用高德地图MCP工具,获取实时POI、路线和天气信息
- 🎨 **现代化前端**: Vue3 + TypeScript + Vite,响应式设计,流畅的用户体验
- 📱 **完整功能**: 包含住宿、交通、餐饮和景点游览时间推荐
- 🧪 **207 个纯离线单测**: 不联网、不需要 API Key、0.7 秒跑完，GitHub Actions 每次 push 自动拦
- 🛡️ **降级可见**: 天气/路线拿不到时返回 `degraded` + `notices`，**不编造数据**；兜底距离标注"估算值"
- 🔒 **并发安全**: 请求状态走 `PlanContext` 显式传递（不用 `self._current_city`），`Semaphore` 满时快失败 429 + `Retry-After`

## 🏗️ 技术栈

### 后端
- **框架**: HelloAgents (基于SimpleAgent)
- **API**: FastAPI
- **MCP工具**: amap-mcp-server (高德地图)
- **LLM**: 支持多种LLM提供商(OpenAI, DeepSeek等)

### 前端
- **框架**: Vue 3 + TypeScript
- **构建工具**: Vite
- **UI组件库**: Ant Design Vue
- **地图服务**: 高德地图 JavaScript API
- **HTTP客户端**: Axios

### 测试与质量
- **测试**: pytest（207 例，全离线；`respx`/网络/MCP 均不参与）
- **CI**: GitHub Actions（后端 L0 单测 + 前端 `vue-tsc` + `vite build`）
- **密钥扫描**: gitleaks（pre-commit + `.gitleaks.toml`，模板文件也不例外）

## 📁 项目结构

```
trip-planner/
├── .github/workflows/ci.yml     # CI: 后端 L0 单测 + 前端构建
├── .gitleaks.toml               # 密钥扫描规则
├── .pre-commit-config.yaml      # 提交前闸门
├── IMPROVEMENTS.md              # 10 维度缺陷清单 + 两轮改进计划
├── INTERVIEW.md                 # 设计决策与 21 条问答
├── backend/                     # 后端服务
│   ├── app/
│   │   ├── agents/
│   │   │   ├── trip_planner_agent.py   # 四层架构主流程
│   │   │   ├── context.py              # PlanContext: 请求态显式载体
│   │   │   ├── prompts.py
│   │   │   └── utils.py
│   │   ├── api/
│   │   │   ├── main.py
│   │   │   └── routes/
│   │   │       ├── trip.py             # /plan, /stream(SSE), /replan
│   │   │       ├── map.py
│   │   │       └── poi.py
│   │   ├── services/
│   │   │   ├── amap_service.py         # 高德 REST + MCP
│   │   │   ├── weather.py              # 天气降级链(amap → agent → none)
│   │   │   ├── llm_service.py
│   │   │   └── unsplash_service.py
│   │   ├── models/schemas.py
│   │   └── config.py
│   ├── tests/                   # 207 例，7 个文件
│   ├── pytest.ini
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   └── .env.example
├── frontend/                    # 前端应用
│   ├── src/
│   │   ├── services/
│   │   ├── types/
│   │   └── views/
│   ├── package.json
│   ├── vite.config.ts
│   └── .env.example
└── README.md
```

## 🚀 快速开始

### 前提条件

- Python 3.10+
- Node.js 16+
- 高德地图API密钥 (Web服务API和Web端(JS API))
- LLM API密钥 (OpenAI/DeepSeek等)

### 后端安装

1. 进入后端目录
```bash
cd backend
```

2. 创建虚拟环境
```bash
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
```

3. 安装依赖
```bash
pip install -r requirements.txt
```

4. 配置环境变量
```bash
cp .env.example .env.local
# 编辑 .env.local, 填入你的 API 密钥
# (.env 和 .env.local 都会被加载, .env.local 优先级更高)
```

5. 启动后端服务
```bash
uvicorn app.api.main:app --reload --host 0.0.0.0 --port 8000
```

### 前端安装

1. 进入前端目录
```bash
cd frontend
```

2. 安装依赖
```bash
npm install
```

3. 配置环境变量
```bash
cp .env.example .env.local
# 填写 VITE_AMAP_WEB_JS_KEY (服务平台必须选「Web端(JS API)」)
# 和 VITE_AMAP_SECURITY_CODE (配套的 jscode, 见 src/main.ts)
#
# 注: 高德域名白名单只接受域名, 不支持 localhost / IP ——
#     本地开发不要配白名单, 只用安全密钥即可
```

4. 启动开发服务器
```bash
npm run dev
```

5. 打开浏览器访问 `http://localhost:5173`

## 📝 使用指南

1. 在首页填写旅行信息:
   - 目的地城市
   - 旅行日期和天数
   - 交通方式偏好
   - 住宿偏好
   - 旅行风格标签

2. 点击"生成旅行计划"按钮

3. 系统将:
   - 调用HelloAgents Agent生成初步计划
   - Agent自动调用高德地图MCP工具搜索景点
   - Agent获取天气信息和路线规划
   - 整合所有信息生成完整行程

4. 查看结果:
   - 每日详细行程
   - 景点信息与地图标记
   - 交通路线规划
   - 天气预报
   - 餐饮推荐

## 🔧 核心实现

### 四层规划架构

```
Layer 1  资源采集层(景点/天气/酒店/餐厅 Agent, 并行调用)
         ↓ 输出结构化候选数据(含真实经纬度)
Layer 2  行程规划层(LLM 规划 Agent)
         决定每天去哪些景点、住哪家酒店、吃哪家餐厅
         ↓ 输出每日节点顺序
Layer 3  路径计算层(纯代码, 确定性)
         逐段调用高德路径规划, 汇总耗时/费用/换乘细节
         ↓ 输出带真实路线的行程
Layer 4  整合组装层(纯代码)
         汇总Layer2节点顺序 + Layer3真实路线; 综合建议由Layer2给出
```

### 可靠性：降级必须可见

| 场景 | 旧行为（问题） | 现在 |
| --- | --- | --- |
| 高德天气不可用 | 静默 `return []`，`rainy → 打车` 规则永不触发 | `weather_source=none` + `degraded=true` + notice |
| 路线规划失败 | 静默跳过，行程缺距离/费用 | haversine 估算 + `note="估算值(…)"` + notice |
| LLM 规划失败 | 返回**编造的行程** | `days=[]` + `degradation_reason=planner_failed`，**不编造 POI** |
| 并发请求 | `self._current_city` 互相覆盖且不报错 | `PlanContext` 参数传递 + 每 Agent 一把锁 |
| 并发过载 | 无限排队直到超时 | `Semaphore(4)` 快失败 → `429` + `Retry-After: 5` |

```json
{
  "degraded": true,
  "degradation_reason": "route_failed",
  "weather_source": "amap",
  "notices": ["部分路段路线规划失败(AmapError), 已用直线距离估算"]
}
```

前端 `Result.vue` 用 `a-alert` 把 `notices` 直接展示给用户——降级从"日志里一句 warning"变成"界面上一条提示"。

### 测试：207 例，0.7 秒，零依赖

```bash
cd backend && pytest -q     # 207 passed in 0.66s
```

**为什么要强调"离线"**：这 207 例不打网络、不启动 MCP 子进程、不需要任何 API Key。
`amap_service`、`_run_agent`、`requests.get` 全部 monkeypatch —— CI 上**不需要配任何 secret** 就能跑。

| 文件 | 例数 | 覆盖的机制 |
| --- | --- | --- |
| `test_parse.py` | 54 | JSON 提取、时间解析、日期推算 |
| `test_schedule.py` | 42 | 时间轴排布、跨天边界 |
| `test_stops_budget.py` | 46 | 停靠点抽取、预算汇总 |
| `test_degradation.py` | 25 | 兜底行程不编造、haversine 估算、notice 去重 |
| `test_concurrency.py` | 15 | AST 断言"没有 `self._current_city`"、双线程不串味、429 |
| `test_weather.py` | 15 | REST 解析、source 优先级、异常不静默 |
| `test_plan_flow.py` | 10 | 端到端编排（假采集 + 真 Layer3/4） |

**反证纪律**：每个机制都有"关掉就变红"的对照测试，且**断言结构，不断言文案**：

```python
assert ctx.degraded is True
assert any("估算" in n for n in plan.notices)
assert not hasattr(AmapService, "get_weather1")            # 旧错误实现已删除
assert "_current_city" not in self_attributes_assigned()    # AST 扫描源码
```

写测试过程中实际抓出 3 个真 bug：`resolve_weather` 不兜 provider 异常、
`_estimate_segment` 假定 `location` 一定是 dict（遇 pydantic `Location` 直接崩）、
`as_dicts()` 假定元素一定是 `WeatherInfo`。

### HelloAgents Agent集成

```python
from hello_agents import SimpleAgent, HelloAgentsLLM
from hello_agents.tools import MCPTool

# 创建高德地图MCP工具
amap_tool = MCPTool(
    name="amap",
    server_command=["uvx", "amap-mcp-server"],
    env={"AMAP_MAPS_API_KEY": "your_api_key"},
    auto_expand=True
)

# 创建旅行规划Agent
agent = SimpleAgent(
    name="旅行规划助手",
    llm=HelloAgentsLLM(),
    system_prompt="你是一个专业的旅行规划助手..."
)

# 添加工具
agent.add_tool(amap_tool)
```

### MCP工具调用

Agent可以自动调用以下高德地图MCP工具:
- `maps_text_search`: 搜索景点POI
- `maps_weather`: 查询天气
- `maps_direction_walking_by_address`: 步行路线规划
- `maps_direction_driving_by_address`: 驾车路线规划
- `maps_direction_transit_integrated_by_address`: 公共交通路线规划

## 📄 API文档

启动后端服务后,访问 `http://localhost:8000/docs` 查看完整的API文档。

主要端点:
- `POST /api/trip/plan` - 生成旅行计划
- `POST /api/trip/stream` - SSE 流式进度（含 keep-alive）
- `POST /api/trip/replan` - 基于已有计划重规划
- `GET /api/map/poi` - 搜索POI
- `GET /api/map/weather` - 查询天气
- `POST /api/map/route` - 规划路线
- `GET /health` - 轻量存活探针（不启动 Agent，可直接给 k8s/负载均衡用）

## 🤝 贡献指南

欢迎提交Pull Request或Issue!

### 开发前必做

```bash
# 1) 密钥闸门
pip install pre-commit && pre-commit install

# 2) 提交前自测
cd backend && pytest -q
cd ../frontend && npm run build
```

> 真实凭据只放在 `.env` / `.env.local`（已被 `.gitignore` 忽略）。
> `.env.example` 只能写占位符——它会被提交进仓库。

## ⚠️ 已知限制

- **日行程距离未做空间约束**：3 天北京样例的单日 Haversine 总里程 288–327 km，最长单段 81.8 km。
  根因是 Layer 2 的 prompt 里没有距离矩阵，Layer 3 也不校验可行性。
  改进方向：空间聚类 + 距离矩阵喂给 LLM + Layer 3.5 可行性校正器（见 `IMPROVEMENTS.md` §3）。
- **SSE 客户端断开后任务继续执行**：`finally` 会释放信号量，但已提交的 `work` 不会中断，仍会消耗 LLM/高德配额。
  改进方向：`PlanContext` 持 `cancel_event`，在各层之间检查。
- **无指标/无追踪**：目前只有日志，没有 Prometheus `/metrics`（见 `IMPROVEMENTS.md` §5）。

## 📜 开源协议

CC BY-NC-SA 4.0

## 🙏 致谢

- [HelloAgents](https://github.com/datawhalechina/Hello-Agents) - 智能体教程
- [HelloAgents框架](https://github.com/jjyaoao/HelloAgents) - 智能体框架
- [高德地图开放平台](https://lbs.amap.com/) - 地图服务
- [amap-mcp-server](https://github.com/sugarforever/amap-mcp-server) - 高德地图MCP服务器

---

**HelloAgents智能旅行助手** - 让旅行计划变得简单而智能 🌈

