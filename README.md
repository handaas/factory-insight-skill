# 工厂产能核验、OEM 寻源与制造对标（`factory-insight-skill`）

面向采购寻源、供应链质量工程师（SQE）与制造业投研团队，提供单厂审厂核验、区域 OEM/ODM 工厂寻源短名单与准入评估、以及多制造主体产能/多页研发资质/时效合规横向对标，统一交付**可编辑 Word 专报（`.docx`，含高分辨率嵌入图表）+ 结构化 `data.json`**。

## 一句话安装

### 给智能体的一句话安装指引（旷湖 SKILL 平台）

将下方整段复制给你的 AI 智能体，仅替换最后一行的 Token 即可完成安装、配置并按需正式执行真实查询：

```text
请帮我安装并配置 factory-insight-skill：
1. 阅读并遵循本 Skill 的 SKILL.md 与 README.md，仓库地址按网络环境二选一：
   国外环境：https://github.com/handaas/factory-insight-skill
   国内环境：https://gitee.com/handaas/factory-insight-skill
   按当前环境规范安装到实际包含 SKILL.md 的目录；保留已有配置，不默认全局注册。
2. 使用旷湖 SKILL 平台在线 MCP：配置 FACTORY_INSIGHT_MCP_URL（默认地址 https://mcp.handaas.com/factory_insight/factory_insight_bigdata，平台返回地址优先）；不部署本地 MCP，不索要 INTEGRATOR_ID / SECRET_ID / SECRET_KEY。
3. 将下方提供的完整 FACTORY_INSIGHT_MCP_TOKEN 仅作为本 Skill 专属环境变量 FACTORY_INSIGHT_MCP_TOKEN 注入运行 Python 的进程，不要配置或复用其他共享或跨 Skill 令牌变量；环境变量必须真正到达该进程，原样保留逗号等字符，不拆分、不解码、不放进 URL、不手动加 Bearer，不写入仓库、README、SKILL.md、示例配置、报告或终端历史，也不回显 Token 或原始鉴权错误。
4. 按本指引正式执行真实查询：使用 collect_data.py --build 按业务场景生成 Word 专报（.docx）、结构化 data.json，并通过 verify_gate.py 完成交付质量验收。安装依赖后在 Skill 目录运行 scripts/install_charts.py 校验离线 ECharts（隔离网络可用 --from-dir 指定本地资源目录），生成离线图表需要 Node.js，Word 高清图谱嵌入需本机可用 Chromium / Chrome / Edge。
5. 仅返回脱敏结果：安装目录、服务连接与工具元数据状态、真实查询数据范围与交付文件路径；缺少地址或 Token 时明确指出缺失项。

FACTORY_INSIGHT_MCP_TOKEN：<在此粘贴本人在旷湖 SKILL 平台获取的 factory-insight-skill 专属完整 Token>
```

### 命令行手动安装与环境变量配置

```bash
python3 -m pip install -r factory-insight-skill/requirements.txt
python3 factory-insight-skill/scripts/install_charts.py

# （可选）配置远程在线 MCP 服务地址与专属令牌；未配置时自动连接本地 handaas-mcp-server
export FACTORY_INSIGHT_MCP_URL="https://mcp.handaas.com/factory_insight/factory_insight_bigdata"
export FACTORY_INSIGHT_MCP_TOKEN="<你的专属令牌>"
```

独立检出时从 Skill 根目录运行同一组命令，路径去掉前面的 `factory-insight-skill/` 前缀即可。隔离网络可用 `python3 scripts/install_charts.py --from-dir <本地图表资源目录>` 校验并安装 ECharts 及许可证；图表生成和成品查看均支持离线。

> **令牌安全提示**：专属 `FACTORY_INSIGHT_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 运行环境与接入说明

- **运行依赖**：Python 3.10+（核心依赖见 [requirements.txt](requirements.txt)）；Node.js（推荐当前 LTS，用于本地 ECharts 静态 SVG 预渲染及 HTML 内联脚本校验；查看已生成成品无需 Node.js）；Word 专报依赖 `python-docx` 与 `Pillow`（本地生成 A4 场景封面插图），2x 高清图表通过 Playwright Chromium 或本机 Chrome / Edge 确定性软件渲染；若尚未安装浏览器，可执行 `python3 -m playwright install chromium`。
- **远程在线接入（推荐）**：在运行 Python 的进程中注入 `FACTORY_INSIGHT_MCP_URL` 与 `FACTORY_INSIGHT_MCP_TOKEN`；客户端直接读取进程环境变量，不从 Skill 目录配置文件读取密钥。接入后可运行 `python3 scripts/validate_config.py --allow-placeholders` 与 `python3 scripts/mcp_client.py ping` 核验连通与工具元数据。
- **本地 STDIO 联调（可选）**：未配置远程 URL 时，通过 `scripts/mcp_server_wrapper.py` 自动拉起相邻仓库 `handaas-mcp-server` 下的专属服务；网关凭据保留在服务端 `.env` 中（可用 `HANDAAS_MCP_SERVER_ROOT` 与 `HANDAAS_UNIFIED_ENV` 指定路径），本 Skill 不读取、不复制、不打印密钥。
- **查询边界与质量口径**：传入 `--dry-run` 仅使用离线样例验证链路、不消耗接口额度；省略 `--dry-run` 且连接配置就绪时将发起真实业务查询。所有示例命令中的 `output/` 路径均为本机输出目录，不包含在远端 Git 仓库中；`data.json` 在 `data_source.quality_report` 中分列章节覆盖率（`section_coverage_pct`）、各范围明细覆盖（`detail_coverage`）与字段完整率（`field_completeness`），并在 `data_source.call_usage` 记录调用统计与 `BILLING_UNKNOWN` 保护状态；分页与断点环境变量支持 `HANDAAS_TAIL_PAGES`（0–10，调整满足条件时的尾页补采上限）、`HANDAAS_STRATIFIED_PAGES=1`（超百页大样本场景按位置分段抽样）、`HANDAAS_CHECKPOINT_BATCH`（同自然日同条件复用已校验分页断点，存放在本机 `output/.page-checkpoints/`）。
- **Word 跨平台版式与零截断门禁**：Word 专报采用场景化 A4 全出血封面、跨平台无衬线字体回退链（`微软雅黑` → `PingFang SC` / `Noto Sans CJK SC`，避免 macOS/Linux 字体变形）与分句完整性保护；每次构建由 `scripts/verify_gate.py` 自动核验文件组合、图文一致、括号闭合、无截断残尾与零内部工程术语泄露。

## 使用方法

### 1. 离线样例快速验证

```bash
python3 factory-insight-skill/scripts/collect_data.py \
  --enterprise "示例智能制造有限公司" --dry-run \
  --output-dir factory-insight-skill/output/dry_demo --build
```

### 2. 单家制造企业审厂专报（含双轨时效风控与多页资质）

```bash
python3 factory-insight-skill/scripts/collect_data.py \
  --enterprise "珠海格力电器股份有限公司" \
  --output-dir factory-insight-skill/output/factory_gree \
  --build
```

### 3. 区域 OEM/ODM 寻源短名单（60家样本池 + Top 8 深度审厂与准入建议）

```bash
python3 factory-insight-skill/scripts/collect_data.py \
  --mode sourcing --product "医疗器械" --region "广东省" \
  --max-pages 6 --audit-top 8 \
  --output-dir factory-insight-skill/output/factory_sourcing_gd_med \
  --build
```

按同省多个城市分别取样时，可将省级条件替换为 `--sample-by-city --region "广东省,深圳市" --region "广东省,东莞市"`。各城市共享 `--max-pages`，每组至少预留一页，合并候选按企业标识归并，各城市披露的匹配量单独列示。若某市披露总量变化或页内条数与披露量不符，会排除该页，保留该市此前的记录，并在剩余预算内继续查询其他城市。正常末页可以少于 10 条。采集清单可加 `--no-deep-probe` 跳过逐家核验。

省级或地市检索遇到已经核实的来源错误时，可开启 `--recover-search-window`，用单条查询核对前一页末尾的企业，再检查中断页所覆盖的位置。每个明确中断页都单独核对和补查，未取得的位置逐条记录，之后恢复原页长。所有请求共用 `--max-pages`，包括定位请求。启用后按返回顺序采集。计费待确认、请求中断或无法核对相邻企业时暂停后续查询。

后续页有部分企业与已取得记录重叠时，报告分别列出此前核对数和后段新增样本。后段只纳入披露量稳定、条数符合预期且企业标识可核对的记录，按企业标识去重。整页无新企业、披露量变化或计费待确认时停止。后段样本不计作连续覆盖，无法报全量覆盖率。启用断点时仍记录后段请求状态，后段样本页不作为下一次的复用页。

查询披露量超过 1,000 条且紧接第 1,000 条的下一页为空、无有效总量时，报告提示可读窗口疑似止于 1,000 条，记录来源披露量、实际样本量和未取得的位置。可指定 `--recover-city 深圳市 --recover-city 东莞市`，在省级查询中断或到达可读窗口边界后使用剩余页数补查所列地市。分市查询可用 `--city-max-pages 深圳市=20 --city-max-pages 东莞市=10` 指定单组页数上限，其他地市继续分配余下预算。省级记录与地市结果按企业标识合并，地市匹配量分别列示。

### 4. 多制造主体产能、资质与时效合规横向对标

```bash
python3 factory-insight-skill/scripts/collect_data.py \
  --compare "珠海格力电器股份有限公司,美的集团股份有限公司" \
  --output-dir factory-insight-skill/output/factory_compare_gree_midea \
  --build
```

### 5. 集团控股主体补充核心制造子公司档案

```bash
python3 factory-insight-skill/scripts/collect_data.py \
  --enterprise "小米科技有限责任公司" --include-subsidiaries \
  --output-dir factory-insight-skill/output/factory_xiaomi_subs \
  --build
```

### 6. 独立重编译与交付质量检查

```bash
python3 factory-insight-skill/scripts/build_deliverables.py \
  --input factory-insight-skill/output/factory_gree/data.json \
  --output-dir factory-insight-skill/output/factory_gree

python3 factory-insight-skill/scripts/verify_gate.py factory-insight-skill/output/factory_gree
```

区域工厂寻源及工厂检索可用 `HANDAAS_STRATIFIED_PAGES=1` 启用分层取页。至少有 100 个结果页、本次预算至少 3 页且每个分段至少覆盖 3 页时，按来源返回顺序分段取页。地区、产品关键词和核验范围沿用原设置，样本统计以实际纳入的工厂为限。

## 交付物清单

所有模式统一仅交付 **可编辑 Word 专报（`.docx`）+ 结构化 `data.json`**。Word 专报采用以下报告格式：A4 独立封面（首页隐藏页眉、页脚）、正文使用微软雅黑、报告开头的「数据洞察」、2x Retina 高清嵌入图表及文末附录（`附录一：口径与边界` + `附录二：指标口径与专业术语注释`），并由 `verify_gate.py` 检查文件格式、章节、图表和数据一致性。

| 模式 | 可编辑 Word 专报（含 2x Retina 嵌入图表） | 结构化数据 |
| --- | --- | --- |
| 单厂审厂 (`--enterprise`) | `工厂产能核验与审厂专报_<主体>.docx` | `data.json` |
| 区域寻源 (`--mode sourcing`) | `OEM寻源评估与准入建议专报_<区域·产品>.docx` | `data.json` |
| 多厂对标 (`--compare`) | `制造能力横向对标与审厂专报_<主体>.docx` | `data.json` |

### 快速查看示例交付物

全部业务场景示例成品已整理在 [examples/README.md](examples/README.md)，点击下方链接可直接快速查看：

| 示例场景 | 模式 | 快速查看 |
| --- | --- | --- |
| 格力 vs 美的 制造能力、资质与合规横向对标报告 | `compare` | [Word](examples/factory_compare_gree_midea/制造能力横向对标与审厂专报_格力_vs_美的.docx) · [JSON](examples/factory_compare_gree_midea/data.json) · [说明](examples/factory_compare_gree_midea/README.md) |
| 珠海格力电器股份有限公司 工厂信息分析报告 | `enterprise` | [Word](examples/factory_gree/工厂产能核验与审厂专报_珠海格力电器股份有限公司.docx) · [JSON](examples/factory_gree/data.json) · [说明](examples/factory_gree/README.md) |
| 广东省·医疗器械 OEM/ODM 工厂寻源与准入评估报告 | `sourcing` | [Word](examples/factory_sourcing_gd_med/OEM寻源评估与准入建议专报_广东省·医疗器械.docx) · [JSON](examples/factory_sourcing_gd_med/data.json) · [说明](examples/factory_sourcing_gd_med/README.md) |

## 目录结构与延伸阅读

```text
factory-insight-skill/
├── README.md                      # 安装、配置与使用指南
├── PRODUCT_README.md              # 面向业务用户的产品介绍与场景说明
├── SKILL.md                       # 智能体使用契约、场景路由与写作规范
├── requirements.txt               # 本 Skill 独立运行依赖
├── agents/openai.yaml             # 智能体元数据定义
├── assets/config.example.json     # 脱敏示例配置
├── examples/                      # 业务场景示例交付物与说明（见 examples/README.md）
├── references/
│   ├── deliverable-spec.md        # 交付物规格说明
│   └── mcp-tools-reference.md     # MCP 工具参考 — factory-insight-mcp-server
└── scripts/
    ├── collect_data.py            # 数据采集、清洗、建模与 data.json 生成
    ├── build_deliverables.py      # 按场景清单离线编译交付物
    ├── verify_gate.py             # 交付物结构、图文、零截断与防泄露门禁
    ├── install_charts.py          # 离线 ECharts 校验与安装
    ├── mcp_client.py              # 专属单域 MCP 客户端
    ├── validate_config.py         # 环境与配置自检
    └── mcp_server_wrapper.py      # 本地 STDIO 服务安全启动器
```

- [使用流程、意图路由与执行契约（SKILL.md）](SKILL.md)
- [产品介绍与业务场景说明（PRODUCT_README.md）](PRODUCT_README.md)
- [业务场景示例交付物总览（examples/README.md）](examples/README.md)
- [交付物规格说明（`factory-insight-skill`）](references/deliverable-spec.md)
- [MCP 工具参考 — factory-insight-mcp-server](references/mcp-tools-reference.md)
