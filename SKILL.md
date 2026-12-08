---
name: factory-insight-skill
description: >-
  基于公开工厂档案、产线设备与 OEM/ODM 标签数据，核验目标制造主体的厂房面积、产线配置、主营产品类目、规模合理性与动产抵押/行政处罚风险；支持通过 --include-subsidiaries 自动补充集团下属核心制造子公司工厂档案，输出交互网页看板、A4 PDF 报告、Excel 验厂底稿、文字速报与 data.json。
  触发词：工厂核验、审厂底稿、产线产能查询、OEM代工厂评估、设备抵押核查、制造能力画像。
---

# 工厂产能核验与审厂底稿（`factory-insight-skill`）

面向采购寻源、供应链质量工程师（SQE）与制造业投研人员，整理目标企业的工厂规模、产线设备、OEM/ODM 代工能力与细分产品线索，并对照动产抵押、环保/安监处罚及高新资质生成现场验厂核对清单。

## 一、适用业务场景

- **供应商远程预审与现场验厂准备**：核验登记厂房面积、人员规模、年产值区间与产线设备匹配度，提示面积与人员背离等异常点，形成现场审厂必查清单。
- **设备资产安全与生产合规排查**：严格区分动产抵押、行政处罚、失信限高与一般商业涉诉，避免无抵押/无处罚企业误触发设备查封预警。
- **集团控股企业制造子公司档案补充（`--include-subsidiaries` / 自动触发）**：当查询集团母公司未登记厂房或产线时，自动识别并补充核心制造子公司的工厂档案，分列展示避免遗漏集团真实制造基地。

## 二、常用命令与参数

```bash
# 1. 离线样例快速验证（不调用外部接口）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "示例智能制造有限公司" \
  --dry-run --output-dir <输出目录> --build

# 2. 单家制造企业审厂底稿生成（含 PDF）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --output-dir <输出目录> \
  --build --pdf

# 3. 集团控股主体补充核心制造子公司工厂档案
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "<集团企业全称>" \
  --include-subsidiaries \
  --output-dir <输出目录> \
  --build --pdf

# 4. 单独执行交付质量检查
python3 <SKILL_DIR>/scripts/verify_gate.py --dir <输出目录>
```

常用可选参数：
- `--include-subsidiaries`：补充检索下属核心制造子公司工厂档案并在看板与 Excel 中分列展示（母体档案稀疏时自动触发）。
- `--search`：按产品关键词检索候选工厂名录。
- `--no-deep-probe`：跳过动产抵押、行政处罚与高新资质核查。
- `--pdf`：同步导出 A4 排版 PDF 报告。

## 三、交付物清单

1. **工厂能力网页看板与 PDF（`工厂能力与验厂看板_<企业>.html` / `.pdf`）**：含产能与规模交叉核验卡片、细分主营产品结构、核心制造子公司档案补充（如有）及 OEM/ODM 验厂核对表。
2. **Excel 验厂底稿（`工厂验厂底稿与设备清单_<企业>.xlsx`）**：含工厂档案与产能核验（含制造子公司补充）、产线设备与 OEM 拆解、主营产品类目结构（含工厂简介提取的细分产品）、动产抵押处罚与资质核查（以及检索模式下的候选工厂对照表）。
3. **文字速报（`工厂能力速报_<企业>.md`）**：核心验厂关注点、设备抵押/处罚核查结论与关键指标表。
4. **结构化数据包（`data.json`）**：完整清洗数据与 `quality_report`。

## 四、数据口径与边界说明

- **登记字段与现场差异**：平台登记的厂房面积偶见仅录入单一车间或截断值的情况，出现与人员规模明显背离时需以实地园区面积与开机产线为准。
- **风险分类边界**：仅在检出动产抵押、行政处罚或失信限高时触发高关注设备/合规提示；一般商事涉诉单独列示。

## 五、环境配置

本目录仅连接工厂洞察专属数据服务，读取环境变量 `FACTORY_INSIGHT_MCP_URL` 与 `FACTORY_INSIGHT_MCP_TOKEN`（未配置时自动连接本地 `handaas-mcp-server/factory-insight-mcp-server`）。详见 `references/deliverable-spec.md`。
