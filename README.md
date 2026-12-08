# 工厂产能核验与审厂底稿（`factory-insight-skill`）

面向采购寻源与供应链审厂团队，梳理制造企业的工厂规模、厂房面积、产线设备、OEM/ODM 代工能力与细分主营产品，对照动产抵押、环保处罚与高新资质生成现场验厂清单，并支持集团控股主体补充下属核心制造子公司工厂档案，输出交互网页看板、A4 PDF 报告、Excel 验厂底稿、文字速报与 `data.json`。

## 一句话安装

```bash
pip install -r factory-insight-skill/requirements.txt

# （可选）配置远端工厂洞察 MCP 服务地址与令牌；未配置时自动连接本地 handaas-mcp-server
export FACTORY_INSIGHT_MCP_URL="https://mcp.handaas.com/factory_insight/factory_insight_bigdata"
export FACTORY_INSIGHT_MCP_TOKEN="<你的专属令牌>"
```

> **令牌安全提示**：专属 `FACTORY_INSIGHT_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，请勿写入 URL、代码仓库、日志或对话记录中，如发生泄露请立即轮换。

## 使用方法

### 1. 离线样例快速验证

```bash
python3 factory-insight-skill/scripts/collect_data.py \
  --enterprise "示例智能制造有限公司" --dry-run \
  --output-dir factory-insight-skill/output/v2/dry_demo --build
```

### 2. 单家制造企业审厂底稿生成

```bash
python3 factory-insight-skill/scripts/collect_data.py \
  --enterprise "珠海格力电器股份有限公司" \
  --output-dir factory-insight-skill/output/v2/factory_case \
  --build --pdf
```

### 3. 集团控股主体补充核心制造子公司档案

```bash
python3 factory-insight-skill/scripts/collect_data.py \
  --enterprise "小米科技有限责任公司" --include-subsidiaries \
  --output-dir factory-insight-skill/output/v2/factory_xiaomi_subs \
  --build --pdf
```

### 4. 交付质量检查

```bash
python3 factory-insight-skill/scripts/verify_gate.py --dir factory-insight-skill/output/v2/factory_case
```
