---
name: factory-insight-report
description: "Use for generating a professional factory-insight big-data report (工厂信息分析报告) from the HandaaS factory-insight MCP — covering 工厂概况与风险、工厂产能（产线/人员/设备/质检）、工厂产品统计、工厂检索明细. Trigger when users ask for “工厂信息分析报告”, “工厂分析报告”, “查一家公司的工厂”, “工厂产能分析”, “工厂概况”, “供应商产能评估”, “工厂检索”, or “企业工厂画像”. Infer the canonical enterprise name (auto-fuzzy-completing a keyword), pick the right MCP tools, and produce HTML + Markdown + JSON reports automatically. Supports two modes: enterprise (按企业主体查工厂详情) and search (按关键词+地区检索工厂). MCP 服务名称触发词：工厂运营透析。"
---

# 工厂信息分析报告

## 用户契约

把“工厂信息分析报告”作为面向用户的调用短语。`factory-insight-report` 仅为内部包名。

当本 skill 处于激活状态：

1. 不要向用户索要 product_id、MCP 工具名、API 字段、内部参数或凭证信息；只接受企业名称、统一社会信用代码、注册号、企业 ID（企业模式）或工厂检索关键词与地区（检索模式）。
2. 接受自然目标，例如“查一下某某公司的工厂”“评估这家供应商的产能”“给我一份工厂概况报告”“在广东省找做某某产品的工厂”。
3. 当用户只给关键词（企业模式）时，自动调用关键词模糊查询补全企业全称，再查工厂详情。
4. 账期风险仅原样标为上游指标，不扩写为付款条款、回款压力、资金占用、履约表现或长期合作适配等交易事实。
5. 摘要和数据口径只列实际非空章节；平台身份、认证名称和单一“其他”类目只作为字段/信息线索，不泛称生产实力，也不外推产能、准入、质量或周期韧性。
6. 优先使用 MCP 连接（`FACTORY_INSIGHT_MCP_URL` Remote MCP 或本地 `handaas-mcp-server/factory-insight-mcp-server`）；不要让用户处理签名或凭证。
7. 同时产出 HTML（可分享交付）、Markdown（知识库 / wiki）、JSON（系统集成）三类产物。
8. 报告正文必须是专业研究报告风格：只见工厂事实与结构化数据，绝不出现工具名、入参、product_id、内部字段或空表。
9. 绝不打印 `secret_id`、`secret_key`、签名、token 或原始签名请求。
10. 默认 dry-run；真实付费 / 凭证调用需用户明确要求且 MCP 连接配置完整。
11. 数据为空时明确说明数据范围 / 口径，不渲染空表、不臆造事实；**按需关闭的可选模块（如 `--basic-only` / `--no-deep-probe`）必须在 Excel 验厂底稿与 HTML 数字名片中彻底隐藏对应子表、Sheet 与板块，严禁展示“未启用/未开启”空壳**。

## 分析前需求澄清（表单点选，内置猜想）

若用户仅给出企业名或宽泛的工厂评估/寻源意图，**在发起任何计费 MCP 调用前先执行一轮轻量表单澄清**（优先调用 `ask_question` 交互表单，每题首项预填基于企业与行业推导的 `(推荐)` 猜想，用户直接点选；若用户已明确全部参数或指示“按默认全量直接跑”，则直接采纳 `(推荐)` 跳过）：

1. **验厂评估模式（单选）**：`单企业深度验厂底稿（含产线合理性核验 + 动产抵押/罚单/高新资质穿透）(推荐)` / `单企业基础工厂概况与产能快筛（--basic-only --no-deep-probe）` / `按产品品类与地区寻源找厂（需 --search 与 --address）`
2. **可选扩展与跨 MCP 穿透模块（多选，未选模块交付物直接隐藏）**：
   - `工厂扩展补充档案接口 (推荐)` → 未选传 `--basic-only`
   - `L4 跨风险/资质 MCP 穿透动产抵押（核心设备质押）、环保/安监处罚、涉诉与高新/企业资质 (推荐)` → 未选传 `--no-deep-probe`
3. **穿透深度（单选）**：`目标工厂/候选工厂 Top 10 穿透 (推荐)` / `仅 L3 厂房/产线/OEM 合理性审厂拆解（关闭 L4，传 --no-deep-probe）`

- **采样分页预算（单选，按需控制计费与统计置信度）**：`快速 1 页（默认初筛，--max-pages 1）` / `标准 5 页（推荐，兼顾复购/分布规律与成本，--max-pages 5）` / `深度 20 页（全量深挖，--max-pages 20）`。若单页截断样本 `< 30` 条，结论引擎自动将明细级发现标注为「样本观察」并在摘要提示扩页建议。

## MCP 回数第一步：数据质检与清洗加工（强制）

获取工厂概况、产能、产品类目统计、扩展档案或工厂检索明细后，**第一步必须执行 `factory_hygiene.py` 清洗加工**：对类目与检索明细按归一化键（全半角括号、空白与大小写归一化）严格去重，规范 Unix 时间戳与日期格式，清洗哨兵空值并拦截负值/越界年份异常（保留原始比例精度），输出审计块至 `data_source.data_hygiene` 后再执行 L3 产能交叉核验、OEM/ODM 拆解与交付物渲染。


- MCP 返回的嵌套 JSON 字符串（如金额 `{"coinType":"人民币","value":430000000.0}`、地址 `{"city":"杭州市",...}`）必须解析为可读文本（如"4.30 亿 人民币"、"浙江省杭州市"），绝不在报告正文、表格或指标中输出原始 JSON 字符串。
- 报告所有章节标题、指标卡标签必须用中文；`core_analysis.sections` 的 `title` 字段必须中文，不可显示英文 key（如 `holders`、`investments`）。
- 指标值必须可读化：金额格式为"X 亿/万 + 币种"，地址拼接省市区，比率显示百分号。详见 `references/report-output.md` 的「数据格式约束」。

## 付费调用纪律（先规划后查询）

每次真实调用均按接口/页计费，必须先规划再查询，不得默认全量拉取：

1. 每一次业务/工具调用、每一页都可能收费。想算 total / 页数不是无限制取全量的授权。
2. 调用前先推导：需要哪些结论、需要哪些数据维度、工具与参数计划、必要页数与最大调用预算。total 未知时，第一个必要的明细页同时完成 total 发现并直接作为报告数据，绝不为此多付一次（首屏响应必须复用，不重复拉取）。
3. 企业模式详情工具（工厂概况 / 产能 / 产品统计）返回 KV/聚合结构，`references/mcp-tools-reference.md` 的按工具参数表不含 pageIndex/pageSize，因此按 schema 不设分页参数、各单次调用；仅工厂检索明细按 total 驱动翻页。`factory_insight_fuzzy_search` 只用于身份解析取首个命中（pageSize=1），不做翻页。
4. 在 schema 允许范围内用合理的大 pageSize（工厂检索 ≤10、模糊查询 ≤50），取得所需证据 / 样本即停，且不超出显式预算。更多调用必须有“缺失结论”的正当理由，不能只为填满章节。不得用样本分布冒充全量结论。
5. 复用当前任务 / 报告内的相同请求（含首屏规划数据）；不要为渲染重跑 compose/MCP，用已保存 JSON 本地重渲染。不自动重试、不重复拉取同一明细。任何补充查询必须先列缺口并复用已返回记录。
6. `total_pages` / `remaining_pages` 是按请求 pageSize 的估算；短而非空页面仍有剩余记录时在预算内继续。只有稳定有效的 total 等于实际扫描条数才算完整采集；错误、提前空页、重复页、total 变化/缺失、数量溢出均视为不完整。显式预算 / 样本停止即部分采集，绝不宣称全量。
7. 预算不足以支撑用户要求的关键结论时：先说明证据缺口与预计需要追加的调用数，再请求扩大授权（提高 `--max-pages`）；不静默降级结论，也不擅自扩大计费范围。

分页收集默认一次明细调用预算 `--max-pages 1`；工厂检索的 total、实际取数、完整性披露写入报告 `data_source.pagination`，报告级去重统计写入 `data_source.call_usage`。企业模式固定 3 次详情调用（概况/产能/产品统计）+ 1 次模糊解析（仅关键词时）；计划须明示每次业务调用的数量与维度，不因工具存在就全部调用。

## MCP 服务入口

- MCP 服务当前名称：工厂运营透析（连接仍使用原服务目录标识）。

- 上游 MCP 项目：`handaas-mcp-server/factory-insight-mcp-server`（位于 `HANDAAS_MCP_SERVER_ROOT` 或本仓库同级目录）。
- Remote MCP：设置环境变量 `FACTORY_INSIGHT_MCP_URL`（streamable-http），可选 `FACTORY_INSIGHT_MCP_TOKEN`。
- 本地 MCP：设置 `HANDAAS_MCP_SERVER_ROOT` 指向 `handaas-mcp-server` 仓库根目录；该 server 自己的 `.env` 提供 `INTEGRATOR_ID` / `SECRET_ID` / `SECRET_KEY`。
- 首次真实查询前，运行 `scripts/mcp_client.py ping` 与 `scripts/mcp_client.py list-tools` 验证连通。

## 按需加载 references

- 不清楚该 MCP 有哪些工具、参数、返回字段、何时调用：`references/mcp-tools-reference.md`。
- 报告结构、章节、质量底线、渲染工作流：`references/report-output.md`。

## 意图路由

| 用户意图 | 内部工作流 |
| --- | --- |
| 查一家公司的全维度工厂报告 | 企业模式：调工厂概况 + 工厂产能 + 工厂产品统计组装全量报告；`compose_report.py --enterprise ...` |
| 只要工厂概况 / 产能 / 产品统计 | 仅调对应工具，按统一骨架组装 |
| 按关键词+地区检索工厂（选品/找供应商） | 检索模式：`compose_report.py --search ... --address 广东省 --address 广东省,潮州市` |
| 只给关键词（不是全称，企业模式） | 先 `factory_insight_fuzzy_search` 补全全称，再查详情 |
| 只要 JSON / 只要 HTML / 只要 Markdown | 用 `--output`（JSON）或 `--report-output`（HTML+MD），或 `render_report.py` 重渲染 |
| 连接 / 工具不存在 / 传参错误 | `mcp_client.py ping` / `list-tools` 排查；报脱敏后的缺失项 |

## Golden path for 工厂信息分析报告

1. **选择模式**：用户给企业名称→企业模式；用户给“找工厂/选品/按地区搜”→检索模式。
2. **解析企业全称**（企业模式）：若输入含“公司/集团/有限/院/厂/中心/事务所/合作社/合伙”等后缀视为全称；否则调 `factory_insight_fuzzy_search` 取首个命中。
3. **调用工厂工具**：
   - 企业模式：`factory_insight_factory_profile`（概况/风险）、`factory_insight_factory_capabilities`（产能）、`factory_insight_factory_product_stats`（产品统计）。入参为 `matchKeyword`（企业全称）+ `keywordType`。
   - 检索模式：`factory_insight_factory_search`（matchKeyword + keywordType + address[双层列表] + pageIndex + pageSize）。分页，默认 1 页预算；按 total 驱动、在 --max-pages 预算内翻页，超出预算披露未纳入条数而非宣称全量。
4. **组装统一报告**：企业模式包含概况/产能/产品；检索模式在 --max-pages（默认 1）预算内按 total 翻页、超出预算披露未纳入条数；企业模式详情工具按 schema 不设分页参数。保留上游公开地区/地址字段；若单条未返回则明确“不可逐条复核”，不套用企业能力摘要。
5. **渲染三件套**：`compose_report.py --enterprise ... --output ... --report-output ...` 直接产出 JSON + HTML + Markdown；或 `render_report.py --input ... --output ...` 重渲染。
6. **返回路径**：返回 JSON、HTML、Markdown 文件路径，以及企业全称映射与数据口径。

## 内容整理与交付审校

1. **主营产品是标签集合**：`mainProducts` 是上游为检索命中的标签，不是已核实的产品目录，常混入跨行业词（童装企业带“闸阀/OLED驱动器”、服装企业带“建材/家装”）。报告保留标签总数、含关键词项与其他标签示例，完整原文留在 `主营产品原文`；不得把整串标签当主营产品清单。
2. **名称命中不等于主体**：工厂名称含关键词只说明字符包含，可能是跨词组合（如“安吉”+“利奥”命中“吉利”）。报告标“名称含关键词=是/否”，并提示核对注册地、股权与工厂证据，不推断同一集团。
3. **注册资本规范化**：`570707084.0 人民币` 展示为 `5.71 亿 人民币`，`1000.000000万人民币` 展示为 `1,000 万 人民币`；原文保留在 `注册资本原文`，不四舍五入成整数亿。
4. **地区不可复核就明说**：单条未返回地区/地址字段时保留“上游未返回（不可逐条复核）”，不能用请求地区反填每条记录，也不生成地域分布。
5. **检索命中数不是工厂数**：total 是上游关键词/地区筛选结果，含同名不同主体与标签误命中；样本条数、可复核地区条数分别披露。
6. **产品类目覆盖缺口**：`mainProductCount` 与已分类类目总量差距大时提示覆盖不足，不用类目图表推断完整产品结构或产能。
7. **内容整理（正常生成 + 离线修订）**：正常 `build_payload_enterprise` / `build_payload_search` 与 `--dry-run` 样例生成在写 JSON/HTML/MD 前自动调用 `apply_content_review(report)`；同一函数也可基于已有 JSON 摘要标签、规范资本展示、标注名称/标签命中，不调用 MCP、不改企业名称与原始标签。离线修订件写 `output/content-quality-review/<case>/`。

```bash
python - <<'PY'
import hashlib, json, sys
from pathlib import Path
sys.path.insert(0, "scripts")
import compose_report as cr
src = Path("examples/10-jili-name-candidate-disambiguation/report.json")
raw = src.read_bytes()
report = cr.apply_content_review(json.loads(raw), source_sha256=hashlib.sha256(raw).hexdigest())
out = Path("output/content-quality-review/10-jili-name-candidate-disambiguation")
out.mkdir(parents=True, exist_ok=True)
(out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
PY
```

### 草稿 → AI 审校 → 最终交付

1. **采集一次，只出草稿**：本 Skill 的采集脚本（`compose_report.py` 或 `compose_fusion_report.py`，以脚本速查为准）在正常生成和 `--dry-run` 时都于写盘前标记 `data_source.semantic_review.status=pending`，产出 `output/draft.json` 与 `output/draft.html`/`draft.md`。后两者只是预览，不能交付；`apply_content_review`、`organize_report` 等确定性整理不等于实际 AI 审校。
2. **实际阅读再判断**：当前 AI 智能体打开 draft，逐项阅读 `subject`、`core_analysis`、`metrics`、`caliber`、`analysis_request`、`data_source`，按含义做标准化归类、3–5 句三层摘要和有证据的洞察；只引用本报告实际存在的 JSON Pointer，数字逐字取自所引 values，保留否定、最高/至少/至多、试用期/转正后、仅限/部分、疑似/待定/已失效等限定；无数据不生成事实或业务判断。
3. **准备审校请求**：`python scripts/review_report.py --input output/draft.json --request output/review-request.json`。该命令只读草稿，不调用 MCP、外部模型 API，也不新增查询。
4. **写回实际判断**：按请求的 `response_fields` 将逐句摘要、标准化和含 evidence 的洞察写入 `output/ai-review.json`；`source_sha256` 必须与请求一致。字段与 JSON Pointer 规则见 `references/report-output.md`。
5. **应用并核对成品**：`python scripts/review_report.py --input output/draft.json --review output/ai-review.json --output output/final/report.json --report-output output/final/report.html`；核对最终 JSON、HTML、Markdown（目录、图表、空章节）后才交付。不得停在审校请求文件，也不得另存手工润色件冒充最终报告。
6. **展示纪律**：空板块连标题和目录一起隐藏；真实 `0`/`False` 原样保留；失败或未查询只在口径限制中简述，不补 0、不推断“无风险”或“无数据”。空维度只影响展示，不从 `quality_report` 分母抹去未覆盖维度；AI 标准化/摘要是解释视图，不新增数据来源或源数据覆盖率。

- **渲染前置检查**：执行会产出含图表 HTML / PDF 的报告命令前，先验证 `node --version` 与本 skill 自带 `assets/vendor/echarts.min.js` 存在；内嵌静态 SVG 的生成需要 Node.js（推荐当前 LTS，无需 npm 包），缺失时报告生成明确报错。查看已生成的 HTML 与 Markdown 输出不需要 Node。

## 脚本速查
以下采集示例只生成待审校草稿（`data_source.semantic_review.status=pending`）；最终报告须按上方门禁用 `review_report.py` 生成。

```bash
# 校验连接配置（脱敏）
python scripts/validate_config.py --allow-placeholders

# 连通性自测
python scripts/mcp_client.py ping
python scripts/mcp_client.py list-tools

# 干跑（不调真实 API，用样例数据组装报告骨架）
python scripts/compose_report.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output output/factory.json \
  --report-output output/factory.html

# 真实查询 + 渲染（企业模式，需 MCP 连接就绪）
python scripts/compose_report.py \
  --enterprise "示例科技有限公司" \
  --output output/factory.json \
  --report-output output/factory.html

# 工厂检索模式（按关键词+地区找工厂）
python scripts/compose_report.py \
  --search "服装" --keyword-type 主营产品 \
  --address 广东省 --address 广东省,潮州市 \
  --output output/factory_search.json \
  --report-output output/factory_search.html

# 工厂检索翻页预算（默认 1：只取第 1 页并复用首屏 total，超出部分在 data_source.pagination 披露未纳入条数）
python scripts/compose_report.py \
  --search "服装" --keyword-type 主营产品 \
  --address 广东省 \
  --page-size 10 --max-pages 2 \
  --output output/factory_search.json

# 手动调单个工具
python scripts/mcp_client.py call-tool \
  --tool factory_insight_factory_profile \
  --arguments-json '{"matchKeyword": "示例科技有限公司", "keywordType": "name"}'

# 重渲染已有 JSON
python scripts/render_report.py --input output/factory.json --output output/factory.html
python scripts/render_report.py --input output/factory.json --output output/factory.md
```

## 输出字段

- `subject`：企业全称、匹配关键词、主体类型、是否自动补全（检索模式额外含 mode/address）。
- `abstract` / `summary`：封面摘要与详细摘要。
- `metrics`：工厂规模、生产线数、月产值、服务品牌数、主营产品数、检索结果数等指标卡；检索样本的注册资本展示已规范化，原文见记录字段。
- `caliber`：匹配对象、匹配方式、数据范围、产品、局限。
- `core_analysis`：工厂概况（KV）、工厂产能（KV）、工厂产品统计（表）、工厂检索明细（表）。
- `representative_records`：代表性工厂记录（企业名称 / 主营产品 / 注册资本 / 成立日期）。
- `insights`：结构化解读（工厂规模 / 生产实力 / 产品布局 / 资质认证）。
- `data_source`：MCP server、数据产品、生成时间、是否 dry-run、分页（`pagination`，检索模式）、计费调用统计（`call_usage`，真实调用）。

<!-- DOMAIN_DELIVERABLES_SKILL_DOC -->
### 领域原生高价值交付物（Deliverables）

当传入 `--output` 或 `--report-output` 时，采集草稿与 `review_report.py` 终稿会在同目录自动生成下列领域原生交付物（写入 `payload["deliverables"]`）：

- `工厂验厂底稿与设备清单_<主体>.xlsx`（``xlsx``）：4-Sheet 验厂底稿（工厂档案与扩产线索 / 产线设备与品控体系 / 主营产品类目结构 / 候选工厂对照清单）
- `工厂产线与认证数字名片_<主体>.html`（``card_html``）：纯离线交互工厂产线与认证数字名片（主营类目结构图 + 静态 `<svg>` 保底），零外部 CDN

- **控制参数**：`--no-deliverables` 可跳过上述扩展交付物生成；`--basic-only` 可关闭扩展 MCP 探测调用（当前已兼容新增工具：`factory_insight_factory_info`）。
- **反幻觉边界**：公开工厂档案、产线设备及认证信息仅作实地验厂前底稿，不推算实际产能利用率或代工报价。

若 API 调用失败，明确报出缺失的配置 / 缺失的工具 / MCP 错误 / 参数校验错误 / 上游网络错误，给出 dry-run 命令或配置步骤，绝不暴露密钥。
