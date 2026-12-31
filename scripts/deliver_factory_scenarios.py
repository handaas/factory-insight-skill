#!/usr/bin/env python3
"""Bespoke V2 multi-format deliverables for `sourcing` and `compare` factory scenarios (plus shared `.docx`).

Generates synchronized institutional deliverables reusing factory-insight-skill's
offline ECharts SVG pre-rendering (`static_charts.py`) and dual-track risk split
(`risk_time_split.py`), with zero forbidden tech jargon and zero empty UI shells:
  1. Dual-Mode Interactive HTML + native `@media print` A4/PDF
  2. Multi-sheet Styled Excel Workbook (`.xlsx`)
  3. Editable Word Report (`.docx`) with institutional cover & 2x Retina ECharts figures
  4. Executive IM Decision Brief (`.md`)
"""
from __future__ import annotations

import html
import io
import json
import math
import pathlib
import re
import tempfile
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from factory_scenarios import get_scenario_meta, resolve_scenario_mode
import risk_time_split as _rts
from static_charts import embed_static_charts
from v2_visual_kit import (
    DOMAIN_GLOSSARY,
    V2_ENHANCE_CSS,
    _extract_caliber,
    get_domain_glossary,
    highlight_conclusion_html,
    highlight_conclusion_markdown,
    sanitize_scope_copy,
)

# --------------------------------------------------------------------------- #
# Scenario glossaries
# --------------------------------------------------------------------------- #

_SCENARIO_GLOSSARY: Dict[str, List[Tuple[str, str]]] = {
    "sourcing": [
        ("OEM / ODM 寻源初筛评分（推算）", "基于公开字段构建的 100 分制初筛模型（产能规模30分 + 产品匹配20分 + 认证资质30分 + 时效合规20分），用于多备选工厂排序与分层，不替代实地验厂与样品验证。"),
        ("工厂准入建议", "出现任一情形时建议暂缓准入：当前有失信或限制高消费记录，近12个月有至少2条行政处罚、至少2条动产抵押或至少3条被执行记录。其余工厂按合规记录、资质、规模及初筛得分决定后续核查或试产安排。"),
        ("企业字号地市推算", "候选工厂检索列表默认不逐条返回详细地址；候选样本的产业带分布按企业注册字号估计；深度核验工厂优先采用来源地址。"),
        ("ISO13485 与 CE 认证", "ISO13485 为医疗器械行业专属质量管理体系标准，CE 为欧盟市场准入标志；现场验厂须核对原件有效期、认证覆盖产品范围及对应医疗器械生产许可证。"),
        ("多页资质全量去重", "企业研发与创新资质按单页上限 10 条连续翻页采集全部记录，并按资质类型、级别、发布年份与认定机构联合去重，防止重复入库虚增资质体量。"),
        ("风险记录的时间范围", "以报告生成日前 12 个月为窗口切分点，严格区分当前存续/近12月新增风险（如有效动产抵押、近12月行政处罚与被执行）与 12 个月前/已注销历史记录。"),
    ],
    "compare": [
        ("制造规模与面积背离提示", "交叉比对企业登记规模、人员体量与登记厂房面积；大型集团母公司常出现仅录入单车间面积或未录下属基地的现象，须结合实地生产基地核实真实产能。"),
        ("集团母体与子公司边界", "大型上市制造集团的母公司本级侧重研发、品牌与统筹管理，部分 ISO 体系认证、高新技术企业认定及实体产线登记在下属制造子公司名下。"),
        ("多页研发资质全量核查", "按单页上限 10 条逐页拉取全部国家级/省级企业技术中心、重点实验室、工程研究中心与单项冠军等资质，并自动去重披露原始总数与有效唯一数。"),
        ("高新技术企业有效状态", "严格区分「有效期内」与「历史已过期」高新技术企业认定证书，避免将过期历史认定误计为当前有效资质。"),
        ("近期及历史合规记录", "将动产抵押、行政处罚、失信限高与被执行按近12个月/当前存续与12个月前历史陈案分层对比，同时隔离超前异常占位日期（如 2099-12-31）。"),
        ("五维制造竞争力雷达（相对分）", "以参与对标主体中各维度最高值为 100 分进行相对归一化计算的对照视图，反映同行间相对长短板而非全行业绝对排名。"),
    ],
}


_SCENARIO_GLOSSARY_SOURCING_POOL_ONLY: List[Tuple[str, str]] = [
    ("企业字号地市推算", "候选工厂检索列表默认不逐条返回详细地址；候选样本的产业带分布按企业注册字号估计。"),
    ("区域候选样本池", "按产品关键词与目标区域检索归集的制造企业样本名录，用于分析产业带集聚度、成立年限与注册资本梯队。"),
    ("现场验厂", "公开工厂名录用于前期寻源初筛。正式确定合作前建议完成样品测试、生产许可核验与现场审核。"),
]


def _get_scenario_glossary(mode: str, payload: Optional[Mapping[str, Any]] = None) -> List[Tuple[str, str]]:
    if mode == "sourcing":
        core = (payload.get("core_analysis") or {}) if isinstance(payload, Mapping) else {}
        ds = (payload.get("data_source") or {}) if isinstance(payload, Mapping) else {}
        enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), Mapping) else {}
        m = core.get("factory_sourcing") if isinstance(core.get("factory_sourcing"), Mapping) else {}
        deep_on = bool(enabled.get("deep_probe_enabled", bool(m.get("audited_shortlist"))))
        if not deep_on:
            return list(_SCENARIO_GLOSSARY_SOURCING_POOL_ONLY)
    return list(_SCENARIO_GLOSSARY.get(mode, DOMAIN_GLOSSARY))


# --------------------------------------------------------------------------- #
# Shared HTML helpers
# --------------------------------------------------------------------------- #

def _admission_label(row: Dict[str, Any]) -> str:
    label = str(row.get("gate_label") or "待核查")
    return {
        "红灯 · 暂缓准入": "暂缓准入",
        "黄灯 · 合规复核": "合规事项待复核",
        "黄灯 · 补证复核": "补证后复核",
        "黄灯 · 试产备选": "备选试产",
        "绿灯 · 优先入库": "建议优先入库",
        "黄灯 · 常规核验": "列入常规复核",
        "待深化": "待核查",
    }.get(label, label)


_INTERACTIVE_JS = r"""
function filterTableRows(inputId, bodyId, selId, selCol){
  var q = (document.getElementById(inputId) ? document.getElementById(inputId).value : '').trim().toLowerCase();
  var sv = (selId && document.getElementById(selId)) ? document.getElementById(selId).value : '';
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var filtering = !!(q || sv);
  var shown = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var okQ = !q || tr.textContent.toLowerCase().indexOf(q) >= 0;
    var okS = true;
    if(sv && typeof selCol === 'number'){
      var td = tr.children[selCol];
      okS = td ? (td.dataset.filterValue ? td.dataset.filterValue === sv : td.textContent.trim().indexOf(sv) >= 0) : false;
    }
    var okFold = filtering || tr.getAttribute('data-expanded') === '1' || !tr.classList.contains('row-extra');
    var vis = okQ && okS && okFold;
    tr.style.display = vis ? 'table-row' : 'none';
    if(vis) shown++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + shown + ' 条';
}

function toggleFoldRows(bodyId, btn){
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var nextOpen = btn.getAttribute('data-open') !== '1';
  btn.setAttribute('data-open', nextOpen ? '1' : '0');
  tbody.querySelectorAll('tr.row-extra').forEach(function(tr){
    tr.setAttribute('data-expanded', nextOpen ? '1' : '0');
    tr.style.display = nextOpen ? 'table-row' : 'none';
  });
  var tot = btn.getAttribute('data-total') || '';
  var lim = btn.getAttribute('data-limit') || '20';
  btn.textContent = nextOpen ? ('收起至前 ' + lim + ' 条') : ('展开全部 ' + tot + ' 条');
  var vis = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(!tr.classList.contains('empty-row') && window.getComputedStyle(tr).display !== 'none') vis++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + vis + ' 条';
}

function exportScenarioCsv(tableId, filename){
  var tbl = document.getElementById(tableId);
  if(!tbl) return;
  var rows = [];
  tbl.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    if(tr.style.display === 'none' && !tr.classList.contains('row-extra')) return;
    var cols = [];
    tr.querySelectorAll('th,td').forEach(function(cell){
      var t = (cell.textContent || '').replace(/\s+/g, ' ').trim().replace(/"/g, '""');
      cols.push('"' + t + '"');
    });
    if(cols.length) rows.push(cols.join(','));
  });
  var blob = new Blob(['\uFEFF' + rows.join('\n')], {type: 'text/csv;charset=utf-8;'});
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 300);
}

(function(){
  if(typeof echarts === 'undefined' || typeof handaasChartOption !== 'function') return;
  var charts = [];
  document.querySelectorAll('.chart-frame').forEach(function(frame){
    var c = frame.querySelector('.chart-canvas');
    if(!c) return;
    try{
      var spec = JSON.parse(c.getAttribute('data-spec') || 'null');
      var opt = handaasChartOption(spec);
      if(!opt) return;
      var inst = echarts.init(c);
      inst.setOption(opt);
      frame.setAttribute('data-chart-state', 'ready');
      charts.push(inst);
    }catch(e){}
  });
  if(charts.length){
    window.addEventListener('resize', function(){
      charts.forEach(function(ch){ try{ ch.resize(); }catch(e){} });
    });
  }
})();
"""


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else "-"), quote=True)


def _sec_head_html(num: str, title: str, sub: str = "", badge: str = "") -> str:
    badge_h = f'<span class="v2-badge">{_esc(badge)}</span>' if badge else ""
    sub_h = f'<p class="bv-sec-sub">{_esc(sanitize_scope_copy(sub))}</p>' if sub else ""
    return (
        '<div class="bv-sec-head"><div>'
        f'<div class="bv-sec-title-row"><span class="bv-sec-num">{_esc(num)}</span><h2 class="bv-sec-h2">{_esc(title)}</h2></div>'
        f'{sub_h}</div>{badge_h}</div>'
    )


def _caliber_bento_html(cf: Mapping[str, Any]) -> str:
    attn_pts = [str(p).strip() for p in (cf.get("attention_points") or []) if str(p).strip()]
    attn_cards = "".join(
        f'<div class="bv-attn-item"><span class="bv-attn-num">{i:02d}</span><span>{highlight_conclusion_html(pt)}</span></div>'
        for i, pt in enumerate(attn_pts, start=1)
    )
    attn_block = (
        '<div class="bv-cal-attn"><div class="bv-cal-k">需要注意的点</div>'
        f'<div class="bv-attn-grid">{attn_cards}</div></div>'
        if attn_cards else ""
    )
    return (
        '<div class="bv-bento-caliber">'
        '<div class="bv-cal-top">'
        f'<div class="bv-cal-box"><div class="bv-cal-k">数据范围</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("data_scope") or "-")}</div></div>'
        f'<div class="bv-cal-box ref"><div class="bv-cal-k">参考依据</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("reference_basis") or "-")}</div></div>'
        '</div>'
        f'{attn_block}'
        '</div>'
    )


def _data_hygiene_html(hyg: Mapping[str, Any]) -> str:
    raw_c = int(hyg.get("raw_records") or hyg.get("raw_count") or 0)
    cln_c = int(hyg.get("clean_records") or hyg.get("clean_count") or 0)
    ded_c = int(hyg.get("dedup_removed") or 0)
    ano_c = int(hyg.get("anomaly_count") or 0)
    funnel = (
        '<div class="bv-funnel">'
        f'<div class="bv-fcard"><div class="bv-flbl">原始核查记录</div><div class="bv-fval">{raw_c} 条</div></div>'
        f'<div class="bv-fcard ok"><div class="bv-flbl">清洗有效可用</div><div class="bv-fval">{cln_c} 条</div></div>'
        f'<div class="bv-fcard info"><div class="bv-flbl">去重归并拦截</div><div class="bv-fval">{ded_c} 条</div></div>'
        f'<div class="bv-fcard warn"><div class="bv-flbl">校准/标记异常</div><div class="bv-fval">{ano_c} 处</div></div>'
        '</div>'
    ) if (raw_c or cln_c or ded_c or ano_c) else ""
    findings = list(hyg.get("findings_and_actions") or [])
    if not findings:
        findings = [{
            "问题类型": "数据核查通过",
            "发现情况": str(hyg.get("summary_text") or "已完成全部记录去重、格式化与异常标定。"),
            "处理方式": "全部有效记录已直接进入下游建模与可视化展示。",
        }]
    cards = "".join(
        '<article class="bv-issue-card">'
        f'<div class="bv-issue-head"><span class="bv-issue-title">{_esc(it.get("问题类型") or "数据核查")}</span><span class="bv-issue-badge">已核查处理</span></div>'
        f'<div class="bv-issue-find"><strong>发现情况：</strong>{highlight_conclusion_html(it.get("发现情况") or "-")}</div>'
        f'<div class="bv-issue-fix"><strong>处理方式：</strong>{highlight_conclusion_html(it.get("处理方式") or "-")}</div>'
        '</article>'
        for it in findings
    )
    return f'{funnel}<div class="bv-issue-grid">{cards}</div>'


def _exec_strip_html(cards: Sequence[Mapping[str, Any]], gen_date: str, pill_title: str) -> str:
    items = "".join(
        f'<article class="exec-card tone-{_esc(c.get("tone") or "navy")}">'
        f'<div class="exec-head"><span class="exec-tag">{_esc(c.get("tag") or "核心结论")}</span>'
        f'<strong class="exec-title">{_esc(c.get("title") or "")}</strong></div>'
        f'<div class="exec-body">{highlight_conclusion_html(c.get("body") or "")}</div>'
        '</article>'
        for c in cards[:4]
    )
    return (
        '<section class="exec-strip" id="sec-exec">'
        '<div class="exec-strip-head">'
        f'<span class="exec-strip-pill">{_esc(pill_title)}</span>'
        f'<span class="exec-strip-meta">数据生成日期：{_esc(gen_date)} ｜ 多维度交叉核验</span>'
        '</div>'
        f'<div class="exec-grid">{items}</div>'
        '</section>'
    )


def _chart_card_html(title: str, subtitle: str, spec: Mapping[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    sub = f'<div class="chart-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return (
        '<div class="chart-card">'
        f'<div class="panel-title"><span>{_esc(title)}</span><span class="badge">矢量图表</span></div>'
        f'{sub}'
        f'<div class="chart-canvas" data-chart="{_esc(spec.get("type", "bar"))}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def _glossary_html(glossary: Sequence[Tuple[str, str]]) -> str:
    items = "".join(
        f'<div class="bv-gloss-item"><div class="bv-gloss-term">{_esc(term)}</div><div class="bv-gloss-def">{_esc(defn)}</div></div>'
        for term, defn in glossary
    )
    return f'<div class="bv-gloss-grid">{items}</div>'


def _scenario_html_shell(
    *,
    title: str,
    subject_name: str,
    hero_sub: str,
    hero_pill: str,
    nav_links: Sequence[Tuple[str, str]],
    body_html: str,
    gen_date: str,
) -> str:
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""
    nav_html = (
        '<nav class="v2-quicknav" aria-label="板块直达"><div class="v2-quicknav-in">'
        '<span style="font-size:11.5px;font-weight:700;color:var(--muted);">板块直达：</span>'
        + "".join(f'<a class="v2-qlink" href="{h}">{_esc(l)}</a>' for h, l in nav_links)
        + '</div></nav>'
    )
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(subject_name)} · {_esc(title)}</title>
<style>
:root {{
  --bg:#f4f7fb; --card:#ffffff; --ink:#0f172a; --muted:#64748b;
  --navy:#0f3a6e; --accent:#0284c7; --border:#dbe5f0; --badge:#e8f2fc; --badge-fg:#0b4f94;
}}
body.theme-dark {{
  --bg:#09111f; --card:#101c30; --ink:#e2e8f0; --muted:#94a3b8;
  --navy:#1d4ed8; --accent:#38bdf8; --border:#1e304d; --badge:#172b4d; --badge-fg:#93c5fd;
}}
*{{box-sizing:border-box;}}
html{{scroll-behavior:smooth;}}
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;background:var(--bg);color:var(--ink);line-height:1.55;}}
.topbar{{background:linear-gradient(120deg,#082040,#0f4c81 62%,#0284c7);color:#fff;padding:20px 26px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:14px;}}
.topbar-title-row{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;}}
.topbar h1{{margin:0;font-size:21px;letter-spacing:.2px;}}
.hero-pill{{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.32);color:#fff;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;}}
.sub{{font-size:12px;opacity:.92;margin-top:5px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.12);color:#fff;padding:7px 12px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn:hover{{background:rgba(255,255,255,.24);}}
.btn-primary{{background:#ffffff;color:#0b2952;border-color:#ffffff;font-weight:700;}}
.btn-mini{{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:4px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini:hover{{background:var(--navy);color:#fff;border-color:var(--navy);}}
.wrap{{max-width:1380px;margin:0 auto;padding:18px 20px 44px;display:flex;flex-direction:column;gap:16px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin-bottom:14px;}}
.kpi{{background:var(--card);border:1px solid var(--border);border-top:3px solid var(--navy);border-radius:10px;padding:13px 15px;}}
.kpi .label{{font-size:12px;color:var(--muted);font-weight:600;}}
.kpi .val{{font-size:20px;font-weight:800;color:var(--navy);margin:4px 0;font-variant-numeric:tabular-nums;}}
body.theme-dark .kpi .val{{color:var(--accent);}}
.kpi .hint{{font-size:11.5px;color:var(--muted);line-height:1.45;}}
.chart-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;}}
@media (max-width:920px){{.chart-grid{{grid-template-columns:1fr;}}}}
.chart-card,.card{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:16px 18px;scroll-margin-top:56px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14.5px;margin-bottom:8px;border-bottom:2px solid var(--border);padding-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-sub{{font-size:11.5px;color:var(--muted);margin:-2px 0 8px;}}
.chart-canvas{{width:100%;height:305px;}}
.card-head-row{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar input[type="search"],.filter-bar select{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12.5px;}}
.filter-bar input[type="search"]{{min-width:240px;}}
.cnt-pill{{font-size:11.5px;color:var(--muted);margin-left:auto;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}}
th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;font-weight:600;white-space:nowrap;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
tbody tr:nth-child(even){{background:rgba(148,163,184,.05);}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;white-space:nowrap;}}
.pill-ok{{display:inline-block;padding:2px 9px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-warn{{display:inline-block;padding:2px 9px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-risk{{display:inline-block;padding:2px 9px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-size:11px;font-weight:700;white-space:nowrap;}}
.row-extra{{display:none;}}tr.row-extra[data-expanded="1"],tr.row-extra[data-open="1"]{{display:table-row;}}
.num-col{{text-align:right;font-variant-numeric:tabular-nums;font-weight:700;white-space:nowrap;}}
.tag-chip{{display:inline-block;padding:2px 8px;margin:2px 4px 2px 0;border-radius:999px;background:var(--bg);border:1px solid var(--border);font-size:11.5px;color:var(--ink);}}
{V2_ENHANCE_CSS}
@media print{{
  .row-extra{{display:table-row !important;}}
  .chart-grid{{grid-template-columns:repeat(2,minmax(0,1fr)) !important;gap:10px !important;}}
  .chart-frame{{height:245px !important;}}
  .btn-mini{{display:none !important;}}
}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <div class="topbar-title-row">
      <h1>{_esc(subject_name)} · {_esc(title)}</h1>
      <span class="hero-pill">{_esc(hero_pill)}</span>
    </div>
    <div class="sub">{_esc(hero_sub)}</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">深浅切换</button>
    <button class="btn btn-primary" onclick="window.print()">打印 / 导出 PDF</button>
  </div>
</header>
{nav_html}
<main class="wrap">
{body_html}
<footer class="v2-print-footer">{_esc(subject_name)} · {_esc(title)}（A4 规范打印视图） · 生成日期 {_esc(gen_date)}</footer>
</main>
<script>{vendor_js}</script>
<script>{_INTERACTIVE_JS}</script>
</body>
</html>"""
    if 'class="chart-canvas"' in doc:
        return embed_static_charts(doc, vendor_path)
    return doc


# --------------------------------------------------------------------------- #
# 1. HTML Renderers: `sourcing` & `compare`
# --------------------------------------------------------------------------- #

def _sourcing_total_display(kpis: Mapping[str, Any]) -> str:
    total = kpis.get("upstream_total")
    if total is None and kpis.get("reported_total") is not None:
        return f"来源披露 {int(kpis['reported_total']):,} 条"
    return f"{int(total):,} 家" if total is not None else "待核实"


def render_sourcing_cockpit_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("factory_sourcing") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(m.get("subject_name") or "区域工厂寻源")
    kpis = m.get("kpis") or {}
    shortlist: List[Dict[str, Any]] = list(m.get("audited_shortlist") or [])
    enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), Mapping) else {}
    deep_on = bool(enabled.get("deep_probe_enabled", bool(shortlist))) and bool(shortlist)
    pool: List[Dict[str, Any]] = list(m.get("pool_ledger") or [])
    charts = m.get("charts") or {}
    top_tags = list(m.get("top_product_tags") or [])

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "OEM/ODM 寻源核心决策摘要"))

    # 01 Caliber
    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_head_html("01", "口径与边界", "列明区域匹配范围、样本数量与使用边界" if not deep_on else "列明区域匹配范围、样本数量、深度核验与准入规则", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )

    # 02 Data Issues
    hyg = m.get("data_hygiene") or {}
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_head_html("02", "数据问题发现以及处理方式", str(hyg.get("summary_text") or ""), "透明披露 · 自动净化")
        + _data_hygiene_html(hyg)
        + '</section>'
    )

    # 03 Risk Dual Track (only when deep_on)
    dual = (m.get("risk_dual_track") or payload.get("risk_dual_track") or {}) if deep_on else {}
    dual_inner = _rts.render_risk_dual_track_html(dual) if (deep_on and dual) else ""
    if dual_inner:
        blocks.append(
            '<section class="card" id="sec-risk-dual">'
            + _sec_head_html("03", "风险时效分层（当前存续 / 近12月 vs 历史已结）", "区分深度核验工厂近12个月新增实质风险与历史记录", "当前与历史记录")
            + dual_inner
            + '</section>'
        )

    # 04 KPI Strip + Offline SVG Charts
    if deep_on:
        kpi_html = (
            '<div class="kpi-grid">'
            f'<div class="kpi"><div class="label">区域匹配总量</div><div class="val">{_sourcing_total_display(kpis)}</div><div class="hint">{_esc(m.get("region_label"))}「{_esc(m.get("product"))}」主营产品池</div></div>'
            f'<div class="kpi"><div class="label">抽样画像 / 深度审厂</div><div class="val">{kpis.get("pool_count", 0)} 家 / Top {kpis.get("audited_count", 0)}</div><div class="hint">10年以上成熟厂约 {kpis.get("mature_10y_pct", 0)}% · 千万级资本约 {kpis.get("cap_1000w_pct", 0)}%</div></div>'
            f'<div class="kpi"><div class="label">建议优先入库</div><div class="val">{kpis.get("green_count", 0)} 家</div><div class="hint">审核待定 {kpis.get("yellow_count", 0)} 家 ｜ 暂缓准入 {kpis.get("red_count", 0)} 家</div></div>'
            f'<div class="kpi"><div class="label">头部集聚地市</div><div class="val">{_esc(kpis.get("top_city", "-"))}（约 {kpis.get("top_city_pct", 0)}%）</div><div class="hint">有效高新 {kpis.get("hitech_valid_count", 0)} 家 / 体系认证 {kpis.get("iso_cert_count", 0)} 家</div></div>'
            '</div>'
        )
    else:
        kpi_html = (
            '<div class="kpi-grid">'
            f'<div class="kpi"><div class="label">区域匹配总量</div><div class="val">{_sourcing_total_display(kpis)}</div><div class="hint">{_esc(m.get("region_label"))}「{_esc(m.get("product"))}」主营产品池</div></div>'
            f'<div class="kpi"><div class="label">纳入样本池</div><div class="val">{kpis.get("pool_count", 0)} 家</div><div class="hint">区域产业带与结构分布统计样本</div></div>'
            f'<div class="kpi"><div class="label">头部集聚地市</div><div class="val">{_esc(kpis.get("top_city", "-"))}（约 {kpis.get("top_city_pct", 0)}%）</div><div class="hint">按企业注册字号地市推算</div></div>'
            f'<div class="kpi"><div class="label">成熟厂 / 千万资本</div><div class="val">约 {kpis.get("mature_10y_pct", 0)}% / {kpis.get("cap_1000w_pct", 0)}%</div><div class="hint">10年以上成熟厂及1000万以上注册资本占比</div></div>'
            '</div>'
        )
    tag_chips = "".join(f'<span class="tag-chip">{_esc(t["tag"])} ({t["count"]})</span>' for t in top_tags[:12])
    tag_strip = f'<div style="margin-top:12px;padding:10px 12px;background:var(--bg);border:1px solid var(--border);border-radius:8px;font-size:12px;"><strong>{len(pool)} 家样本池高频细分产品标签：</strong>{tag_chips}</div>' if tag_chips else ""
    chart_parts = [
        _chart_card_html(f"{m.get('region_label')} {m.get('product')}产业带地市分布", f"基于 {len(pool)} 家样本池（按企业注册字号归属地市统计）", charts.get("city_bar") or {}),
        _chart_card_html("候选工厂注册资本梯队结构", f"{len(pool)} 家样本池资本层级分布（外币按参考汇率折算分档）", charts.get("capital_pie") or {}),
    ]
    if deep_on:
        chart_parts.append(_chart_card_html(f"Top {len(shortlist)} OEM/ODM 综合评分拆解（推算）", "产能规模(30) + 产品匹配(20) + 认证资质(30) + 时效合规(20)", charts.get("shortlist_score_bar") or {}))
        chart_parts.append(_chart_card_html(f"Top {len(shortlist)} 产品广度与研发资质对照", "主营产品数、多页去重研发资质数与有效高新证书对比", charts.get("qual_prod_bar") or {}))
    charts_html = '<div class="chart-grid">' + "".join(chart_parts) + '</div>'
    blocks.append(
        '<section class="card" id="sec-charts">'
        + _sec_head_html(
            "04" if deep_on else "03",
            "区域产业带结构与候选工厂综合评分" if deep_on else "区域产业带地市分布与资本结构画像",
            "比较样本地市分布与深度核验工厂的四维评分" if deep_on else "按地市与注册资本梯队统计区域候选工厂样本结构",
            "产业带 · 四维评分" if deep_on else "产业带 · 资本结构",
        )
        + kpi_html
        + charts_html
        + tag_strip
        + '</section>'
    )

    # 05 Top N Scored Shortlist Table (ONLY when deep_on)
    if deep_on:
        sl_rows_html: List[str] = []
        for x in shortlist:
            pill_cls = f"pill-{x.get('gate_tone', 'warn')}"
            cap_meta = f"{x.get('factory_scale', '-')} ｜ {x.get('reg_capital_display', '-')} ｜ {x.get('turnover', '-')}"
            if x.get("assembly_line") not in (None, "", "-") or x.get("proofing") == "支持打样":
                cap_meta += f"<br>产线：{x.get('assembly_line', '-')} ｜ {x.get('proofing', '-')}"
            qual_meta = f"{x.get('quality_certs_display', '-')}<br>资质：{x.get('qual_dedup_count', 0)}项（国{x.get('national_qual_count', 0)}/省{x.get('provincial_qual_count', 0)}）｜高新有效：{x.get('hitech_valid_count', 0)}"
            risk_meta = (
                f"近12月：罚{x.get('current_penalty', 0)} / 押{x.get('current_mortgage', 0)} / 执{x.get('current_enforcement', 0)}<br>"
                f"历史：罚{x.get('historical_penalty', 0)} / 押{x.get('historical_mortgage', 0)} / 执{x.get('historical_enforcement', 0)} ｜ 失信{x.get('dishonest_count', 0)}"
            )
            sl_rows_html.append(
                f'<tr><td class="num-col">{x.get("rank", "-")}</td>'
                f'<td><strong>{_esc(x.get("name"))}</strong><div style="font-size:11px;color:var(--muted);">{_esc(x.get("city"))}（{_esc(x.get("city_basis"))}）｜ 成立：{_esc(x.get("found_time"))}</div></td>'
                f'<td data-filter-value="{_esc(x.get("gate_tone", "warn"))}"><span class="{pill_cls}">{_esc(_admission_label(x))}</span><div style="font-size:11px;color:var(--muted);margin-top:3px;">推算 {x.get("total_score", 0)} 分</div></td>'
                f'<td>{cap_meta}</td>'
                f'<td class="num-col">{x.get("main_product_count", 0)} 项</td>'
                f'<td>{qual_meta}</td>'
                f'<td>{risk_meta}</td>'
                f'<td><strong>{_esc(x.get("gate_reason"))}</strong><div style="font-size:11px;color:var(--muted);margin-top:2px;">现场核验：{_esc(x.get("onsite_focus"))}</div></td></tr>'
            )
        sl_tbody = "".join(sl_rows_html) or '<tr class="empty-row"><td colspan="8" style="color:var(--muted);">当前无深度核验候选工厂。</td></tr>'
        blocks.append(
            '<section class="card" id="sec-shortlist">'
            + _sec_head_html("05", f"Top {len(shortlist)} OEM/ODM 候选工厂深度审厂评分短名单", "优先候选安排打样和询价，其余按表中事项复核或暂缓准入", f"共 {len(shortlist)} 家深审")
            + '<div class="card-head-row"><div></div>'
            + f'<button class="btn-mini" onclick="exportScenarioCsv(\'shortlistTable\',\'OEM寻源短名单_{_esc(sname)}.csv\')">导出短名单 CSV</button></div>'
            + '<div class="filter-bar">'
            + '<input id="slFilter" type="search" placeholder="筛选工厂名称、城市、认证或审厂要点..." oninput="filterTableRows(\'slFilter\',\'slBody\',\'slGateSel\',2)">'
            + '<select id="slGateSel" onchange="filterTableRows(\'slFilter\',\'slBody\',\'slGateSel\',2)"><option value="">全部准入档位</option><option value="ok">建议优先入库</option><option value="warn">审核待定</option><option value="risk">暂缓准入</option></select>'
            + f'<span class="cnt-pill" id="slBody_cnt">当前显示 {len(shortlist)} 条</span></div>'
            + '<div style="overflow-x:auto;"><table id="shortlistTable"><thead><tr><th>#</th><th>候选工厂与属地</th><th>准入档位 / 推算分</th><th>规模与产线概况</th><th>主营产品</th><th>体系认证与创新资质</th><th>时效合规（近12月/历史）</th><th>准入理由与现场验厂要点</th></tr></thead>'
            + f'<tbody id="slBody">{sl_tbody}</tbody></table></div>'
            + '</section>'
        )

    # 06 Full Pool Ledger (collapsible + filterable + CSV)
    p_lim = 20
    p_rows_html: List[str] = []
    cities_for_sel = sorted({r["city"] for r in pool if r.get("city")})
    for idx, r in enumerate(pool):
        ec = ' class="row-extra"' if idx >= p_lim else ""
        g_lbl = _admission_label(r)
        if g_lbl == "建议优先入库":
            g_cls = "pill-ok"
        elif g_lbl == "暂缓准入":
            g_cls = "pill-risk"
        else:
            g_cls = "pill-warn" if r.get("audited") else "badge"
        p_rows_html.append(
            f'<tr{ec}><td class="num-col">{r.get("index")}</td>'
            f'<td><strong>{_esc(r.get("name"))}</strong></td>'
            f'<td>{_esc(r.get("city"))}</td>'
            f'<td style="white-space:nowrap;">{_esc(r.get("found_time"))}</td>'
            f'<td class="num-col">{_esc(r.get("reg_capital_display"))}</td>'
            f'<td>{_esc(r.get("main_products"))}</td>'
            f'<td><span class="{g_cls}">{_esc(g_lbl)}</span></td></tr>'
        )
    p_tbody = "".join(p_rows_html) or '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">当前无候选工厂检索记录。</td></tr>'
    city_opts = "".join(f'<option value="{_esc(c)}">{_esc(c)}</option>' for c in cities_for_sel[:15])
    fold_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(pool)}" data-limit="{p_lim}" '
        f'onclick="toggleFoldRows(\'poolBody\',this)">展开全部 {len(pool)} 条</button>'
        if len(pool) > p_lim else ""
    )
    blocks.append(
        '<section class="card" id="sec-pool">'
        + _sec_head_html("06", f"区域候选工厂抽样池全量台账（{len(pool)} 家 / 命中 {_sourcing_total_display(kpis)}）", "支持按企业名、主营产品词与所属地市实时筛选及 CSV 导出", f"样本池 {len(pool)} 家")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{fold_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'poolTable\',\'候选工厂样本池_{_esc(sname)}.csv\')">导出样本池 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="poolFilter" type="search" placeholder="筛选工厂名称或主营产品关键词..." oninput="filterTableRows(\'poolFilter\',\'poolBody\',\'poolCitySel\',2)">'
        + f'<select id="poolCitySel" onchange="filterTableRows(\'poolFilter\',\'poolBody\',\'poolCitySel\',2)"><option value="">全部地市</option>{city_opts}</select>'
        + f'<span class="cnt-pill" id="poolBody_cnt">当前显示 {min(len(pool), p_lim)} 条</span></div>'
        + '<div style="overflow-x:auto;"><table id="poolTable"><thead><tr><th>#</th><th>企业名称</th><th>所属地市</th><th>成立日期</th><th>注册资本</th><th>主营产品标签摘要</th><th>核验状态</th></tr></thead>'
        + f'<tbody id="poolBody">{p_tbody}</tbody></table></div>'
        + '</section>'
    )

    # 07 Glossary
    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_head_html("注释", "指标口径与专业术语注释", "统一采购寻源、SQE 审厂与供应链团队口径定义", "术语注释")
        + _glossary_html(_get_scenario_glossary("sourcing", payload))
        + '</section>'
    )

    nav_links = [
        ("#sec-exec", "主要发现"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        *(
            [("#sec-risk-dual", "近期及历史合规记录"), ("#sec-charts", "产业带与评分"), ("#sec-shortlist", "深度核验短名单")]
            if deep_on
            else [("#sec-charts", "产业带与结构")]
        ),
        ("#sec-pool", "候选池台账"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="OEM/ODM 寻源短名单与验厂看板",
        subject_name=sname,
        hero_sub=f"生成时间：{gen_date} ｜ 数据模式：{'样例演练' if ds.get('dry_run') else '真实数据'} ｜ 区域：{m.get('region_label')} ｜ 匹配总量：{_sourcing_total_display(kpis)}",
        hero_pill="OEM/ODM 寻源短名单",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


def render_compare_cockpit_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("factory_compare") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(m.get("subject_name") or "制造能力横向对标")
    facts: List[Dict[str, Any]] = list(m.get("factories") or [])
    qual_ledger: List[Dict[str, Any]] = list(m.get("qual_ledger") or [])
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "制造能力横向对标主要发现"))

    # 01 Caliber
    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_head_html("01", "口径与边界", "明确对标主体范围、多页资质全量去重规则及近12月/历史合规切分口径", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )

    # 02 Data Issues
    hyg = m.get("data_hygiene") or {}
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_head_html("02", "数据问题发现以及处理方式", str(hyg.get("summary_text") or ""), "透明披露 · 自动净化")
        + _data_hygiene_html(hyg)
        + '</section>'
    )

    # 03 Risk Dual Track
    dual = m.get("risk_dual_track") or payload.get("risk_dual_track") or {}
    dual_inner = _rts.render_risk_dual_track_html(dual) if dual else ""
    if dual_inner:
        blocks.append(
            '<section class="card" id="sec-risk-dual">'
            + _sec_head_html("03", "风险时效分层（当前存续 / 近12月 vs 历史已结）", "严格区分近12个月新增执行/处罚/抵押与12个月前历史陈案，避免新旧风险混谈", "当前与历史记录")
            + dual_inner
            + '</section>'
        )

    # 04 KPI Strip + Side-by-Side Matrix + 4 Offline SVG Charts
    prod_split_hint = " / ".join(f"{f['short_name']} {f['main_product_count']}项" for f in facts)
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">参与对标制造主体</div><div class="val">{kpis.get("factory_count", len(facts))} 家</div><div class="hint">{" ｜ ".join(f["short_name"] for f in facts)}</div></div>'
        f'<div class="kpi"><div class="label">主营产品规模合计</div><div class="val">{int(kpis.get("combined_products") or 0):,} 项</div><div class="hint">{_esc(prod_split_hint)}</div></div>'
        f'<div class="kpi"><div class="label">多页去重研发资质</div><div class="val">{int(kpis.get("combined_quals_dedup") or 0)} 项</div><div class="hint">原始 {int(kpis.get("combined_quals_raw") or 0)} 项 · 国家级合计 {int(kpis.get("combined_national_quals") or 0)} 项</div></div>'
        f'<div class="kpi"><div class="label">近12月被执行 / 抵押处罚</div><div class="val">{int(kpis.get("combined_current_enf") or 0)} 笔 / {int(kpis.get("combined_pen_cm") or 0)} 笔</div><div class="hint">12个月前历史被执行合计 {int(kpis.get("combined_hist_enf") or 0)} 笔</div></div>'
        '</div>'
    )

    def _row(label: str, vals: Sequence[str]) -> str:
        tds = "".join(f'<td>{v}</td>' for v in vals)
        return f'<tr><td><strong>{_esc(label)}</strong></td>{tds}</tr>'

    th_facts = "".join(f'<th>{_esc(f["name"])}</th>' for f in facts)
    matrix_rows = [
        _row("工厂规模 / 人员 / 营收", [f"{_esc(f['factory_scale'])} ｜ {_esc(f['staff_scale'])} ｜ {_esc(f['turnover'])}" for f in facts]),
        _row("注册资本 / 成立时间", [f"<strong>{_esc(f['reg_capital_display'])}</strong> ｜ {_esc(f['found_time'])}" for f in facts]),
        _row("登记厂房面积 / 核验提示", [
            f"{_esc(f['plant_area'])}" + (f'<br><span class="pill-warn">{_esc(f["area_anomaly"])}</span>' if f.get("area_anomaly") else "")
            for f in facts
        ]),
        _row("OEM 模式 / 产线与打样", [f"OEM模式：{_esc(f['oem_mode'])} ｜ 产线：{_esc(f['assembly_line'])} ｜ 打样：{_esc(f['proofing'])}" for f in facts]),
        _row("主营产品广度与简介线索", [
            f"<strong>{f['main_product_count']} 项</strong>（已分类 {f['product_cat_sum']} 项）"
            + (f"<br>简介产品线索：{_esc('、'.join(f['desc_products'][:5]))}" if f.get("desc_products") else "")
            for f in facts
        ]),
        _row("体系认证与平台身份", [f"{_esc(f['quality_certs_display'])}<br><span style='font-size:11px;color:var(--muted);'>平台标记：{_esc('、'.join(f['ent_certs'][:6]) or '-')}</span>" for f in facts]),
        _row("多页研发资质（去重/原始）", [
            f"<strong>{f['qual_dedup_count']} 项</strong>（原始 {f['qual_raw_total']} 项）<br>国家级 <strong>{f['national_qual_count']}</strong> 项 ｜ 省级 <strong>{f['provincial_qual_count']}</strong> 项"
            for f in facts
        ]),
        _row("高新技术企业有效状态", [
            f'<span class="pill-ok">有效（至 {_esc(f["hitech_latest_expire"])} · 累计{f["hitech_total"]}次）</span>'
            if f["hitech_valid_count"] > 0 else
            f'<span class="badge">母体未检出有效高新（累计{f["hitech_total"]}次）</span>'
            for f in facts
        ]),
        _row("近12月动产抵押 / 行政处罚", [
            f'<span class="{"pill-risk" if (f["current_mortgage"] + f["current_penalty"]) > 0 else "pill-ok"}">抵押 {f["current_mortgage"]} 笔 ｜ 处罚 {f["current_penalty"]} 笔</span>'
            f'<br><span style="font-size:11px;color:var(--muted);">历史抵押 {f["historical_mortgage"]} / 历史处罚 {f["historical_penalty"]}</span>'
            for f in facts
        ]),
        _row("近12月被执行 vs 历史被执行", [
            f'<span class="{"pill-warn" if f["current_enforcement"] > 0 else "pill-ok"}">近12月 {f["current_enforcement"]} 笔</span> ｜ 历史 {f["historical_enforcement"]} 笔'
            f'<br><span style="font-size:11px;color:var(--muted);">最新立案日：{_esc(f["latest_enforcement_date"])} ｜ 失信 {f["dishonest_count"]} / 限高 {f["limited_count"]}</span>'
            for f in facts
        ]),
        _row("累计商事涉诉体量", [f"裁判文书 {f['judgment_total']:,} 份 ｜ 开庭公告 {f['kaiting_total']:,} 条" for f in facts]),
        _row("平台账期标签 / 审厂结论", [f"账期风险：{_esc(f['account_period_risk'])}<br><span class='badge'>{_esc(f['audit_verdict'])}</span>" for f in facts]),
    ]
    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card_html("核心产品广度与多页研发资质对比", "主营产品数、多页去重研发资质（国/省）及高新认定次数对照", charts.get("core_metrics_bar") or {})
        + _chart_card_html("当前近12月 vs 历史合规涉诉对比", "区分近12月新增被执行与历史陈案，并列一般商事裁判/开庭量级", charts.get("risk_dual_bar") or {})
        + _chart_card_html("注册资本与企业成立年限对比", "企业资本体量（亿元）与制造积淀年限（年）横向对照", charts.get("capital_age_bar") or {})
        + _chart_card_html("五维制造竞争力相对雷达图", "组内各维度最高值基准 100 分相对归一化", charts.get("radar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-matrix">'
        + _sec_head_html("04", "多制造主体全景指标矩阵与四维可视化对标", "从制造规模、产品广度、国家级/省级研发资质与时效合规全维对比", "全景对标 · 四图联析")
        + kpi_html
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>制造能力与合规全景对照矩阵</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'cmpMatrixTable\',\'制造能力对标矩阵_{_esc(sname)}.csv\')">导出矩阵 CSV</button></div>'
        + f'<div style="overflow-x:auto;"><table id="cmpMatrixTable"><thead><tr><th style="width:190px;">核验与对标维度</th>{th_facts}</tr></thead><tbody>{"".join(matrix_rows)}</tbody></table></div>'
        + charts_html
        + '</section>'
    )

    # 05 Full Multi-Page Qualifications Ledger (collapsible + filterable + CSV)
    q_lim = 20
    q_rows_html: List[str] = []
    for idx, q in enumerate(qual_ledger):
        ec = ' class="row-extra"' if idx >= q_lim else ""
        lvl = str(q.get("level") or "-")
        l_cls = "pill-ok" if "国家" in lvl else ("badge" if "省" in lvl else "pill-warn")
        q_rows_html.append(
            f'<tr{ec}><td><span class="badge">{_esc(q["company"])}</span></td>'
            f'<td><strong>{_esc(q["type"])}</strong></td>'
            f'<td><span class="{l_cls}">{_esc(lvl)}</span></td>'
            f'<td>{_esc(q["classes"])}</td>'
            f'<td style="white-space:nowrap;">{_esc(q["year"])} / {_esc(q["date"])}</td>'
            f'<td>{_esc(q["agency"])}</td></tr>'
        )
    q_tbody = "".join(q_rows_html) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">暂未检出国家级或省级研发资质记录。</td></tr>'
    comp_opts = "".join(f'<option value="{_esc(f["short_name"])}">仅看 {_esc(f["short_name"])}</option>' for f in facts)
    q_fold_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(qual_ledger)}" data-limit="{q_lim}" '
        f'onclick="toggleFoldRows(\'qualBody\',this)">展开全部 {len(qual_ledger)} 条</button>'
        if len(qual_ledger) > q_lim else ""
    )
    blocks.append(
        '<section class="card" id="sec-quals">'
        + _sec_head_html("05", f"国家级/省级企业研发与创新资质全量明细（去重共 {len(qual_ledger)} 项）", "按单页上限 10 条翻页拉取完整资质清单并自动去重，支持按主体与关键词筛选导出", f"共 {len(qual_ledger)} 项资质")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{q_fold_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'qualTable\',\'多厂研发资质明细_{_esc(sname)}.csv\')">导出资质 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="qualFilter" type="search" placeholder="筛选资质名称（如技术中心/实验室）、级别或认定机构..." oninput="filterTableRows(\'qualFilter\',\'qualBody\',\'qualCompSel\',0)">'
        + f'<select id="qualCompSel" onchange="filterTableRows(\'qualFilter\',\'qualBody\',\'qualCompSel\',0)"><option value="">全部对标企业</option>{comp_opts}</select>'
        + f'<span class="cnt-pill" id="qualBody_cnt">当前显示 {min(len(qual_ledger), q_lim)} 条</span></div>'
        + '<div style="overflow-x:auto;"><table id="qualTable"><thead><tr><th>企业主体</th><th>资质类型</th><th>资质级别</th><th>资质分类</th><th>发布年份 / 日期</th><th>认定机构</th></tr></thead>'
        + f'<tbody id="qualBody">{q_tbody}</tbody></table></div>'
        + '</section>'
    )

    # 06 Glossary
    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_head_html("注释", "指标口径与专业术语注释", "便于供应链、采购与投研团队统一对标口径", "术语注释")
        + _glossary_html(_SCENARIO_GLOSSARY["compare"])
        + '</section>'
    )

    nav_links = [
        ("#sec-exec", "主要发现"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-risk-dual", "时效合规"),
        ("#sec-matrix", "全景与图表"),
        ("#sec-quals", "资质明细"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="制造能力横向对标看板",
        subject_name=sname,
        hero_sub=f"生成时间：{gen_date} ｜ 数据模式：{'样例演练' if ds.get('dry_run') else '真实数据'} ｜ 对标主体：{'、'.join(m.get('full_names') or [])}",
        hero_pill="多厂横向对标",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


# --------------------------------------------------------------------------- #
# 2. Excel Workbook Renderers (`sourcing` & `compare`)
# --------------------------------------------------------------------------- #

_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_SUB_FILL = PatternFill("solid", fgColor="FF1E4E79")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0B3768")
_HDR_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")
_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _line_est(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _xl_banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    ws.cell(1, 1, sanitize_scope_copy(title)).font = _TITLE_FONT
    ws.cell(2, 1, sanitize_scope_copy(subtitle)).font = _MUTED_FONT
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 22
    return 4


def _xl_table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    fill: PatternFill = _NAVY_FILL,
) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 25
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = fill
        c.font = _HDR_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, "当前未返回明细记录。")
        c.fill = _ZEBRA_FILL
        c.font = _MUTED_FONT
        for idx in range(1, len(headers) + 1):
            ws.cell(start_row + 1, idx).border = _BORDER
        ws.row_dimensions[start_row + 1].height = 22
        return start_row + 3
    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        for c_i, val in enumerate(row, start=1):
            clean_v = sanitize_scope_copy(val) if isinstance(val, str) else val
            cell = ws.cell(cur, c_i, clean_v if clean_v not in (None, "") else "-")
            cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
            cell.font = _BOLD_FONT if c_i == 1 else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _line_est(str(cell.value), widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(21, min(115, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def _xl_append_caliber_sheet(
    wb: openpyxl.Workbook,
    *,
    subject_name: str,
    cf: Mapping[str, Any],
    hyg: Mapping[str, Any],
    glossary: Sequence[Tuple[str, str]],
) -> None:
    ws = wb.create_sheet("数据口径与术语注释")
    r = _xl_banner(ws, 3, f"{subject_name} · 数据口径、清洗处理与专业术语注释", "透明披露采样范围、去重校准逻辑及核心指标定义。")
    r = _xl_table(
        ws, r,
        ["口径项", "详细说明", "备注"],
        [
            ["数据范围", cf.get("data_scope") or "-", "覆盖统计与深审边界"],
            ["参考依据", cf.get("reference_basis") or "-", "公开权威数据源"],
            ["需要注意的点", cf.get("attention_text") or "-", "审厂与使用提示"],
        ],
        [20, 62, 22], wrap_cols={2, 3},
    )
    ws.cell(r, 1, "数据问题发现以及处理方式").font = _SEC_FONT
    r += 1
    fa_rows = [
        [x.get("问题类型", "-"), x.get("发现情况", "-"), x.get("处理方式", "-")]
        for x in (hyg.get("findings_and_actions") or [])
    ] or [["核查总览", hyg.get("summary_text") or "核查通过", "已按统一口径入账"]]
    r = _xl_table(ws, r, ["问题类型", "发现情况", "处理方式"], fa_rows, [22, 48, 48], wrap_cols={2, 3}, fill=_SUB_FILL)
    ws.cell(r, 1, "指标口径与专业术语注释").font = _SEC_FONT
    r += 1
    _xl_table(ws, r, ["专业术语 / 指标", "口径定义与解读提示", "适用范围"], [[t, d, "全报告通用"] for t, d in glossary], [26, 66, 16], wrap_cols={2}, center_cols={3})
    ws.freeze_panes = "A5"


def build_sourcing_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), Mapping) else {}
    m = core.get("factory_sourcing") or {}
    sname = str(m.get("subject_name") or "区域寻源")
    kpis = m.get("kpis") or {}
    shortlist = list(m.get("audited_shortlist") or [])
    deep_on = bool(enabled.get("deep_probe_enabled", bool(shortlist))) and bool(shortlist)
    pool = list(m.get("pool_ledger") or [])

    wb = openpyxl.Workbook()
    # Sheet 1: 寻源总览与核心结论
    ws1 = wb.active
    ws1.title = "寻源总览与核心结论"
    s1_sub = (
        f"匹配总量 {_sourcing_total_display(kpis)} ｜ 样本池 {len(pool)} 家 ｜ 深度审厂 Top {len(shortlist)}"
        if deep_on
        else f"匹配总量 {_sourcing_total_display(kpis)} ｜ 样本池 {len(pool)} 家"
    )
    r = _xl_banner(ws1, 3, f"{sname} · OEM/ODM 工厂寻源总览与核心结论", s1_sub)
    ws1.cell(r, 1, "一、主要发现").font = _SEC_FONT
    r += 1
    r = _xl_table(
        ws1, r, ["核查事项", "结论标题", "核心依据与行动建议"],
        [[c.get("tag", "-"), c.get("title", "-"), c.get("body", "-")] for c in (m.get("executive_highlights") or [])],
        [20, 34, 62], wrap_cols={2, 3},
    )
    ws1.cell(r, 1, "二、区域产业带与成熟度结构摘要").font = _SEC_FONT
    r += 1
    dist_rows = [[f"地市：{c['city']}", c["count"], f"约 {c['pct']}%"] for c in (m.get("city_dist") or [])[:8]]
    dist_rows += [[f"年限：{a['bucket']}", a["count"], f"约 {a['pct']}%"] for a in (m.get("age_dist") or [])]
    dist_rows += [[f"资本：{c['bucket']}", c["count"], f"约 {c['pct']}%"] for c in (m.get("capital_dist") or [])]
    _xl_table(ws1, r, ["结构维度", "样本家数", "占样本池比例(推算)"], dist_rows, [32, 16, 22], center_cols={2, 3}, fill=_SUB_FILL)
    ws1.freeze_panes = "A5"

    if deep_on:
        # Sheet 2: 深度审厂评分短名单
        ws2 = wb.create_sheet("深度审厂评分短名单")
        r = _xl_banner(ws2, 11, f"{sname} · Top {len(shortlist)} 候选工厂 OEM/ODM 评分短名单", "优先候选安排打样和询价，其余按表中事项复核或暂缓准入。")
        sl_rows = [
            [
                x.get("rank"), x.get("name"), x.get("city"), _admission_label(x), x.get("total_score"),
                f"产{x.get('score_capacity')}/品{x.get('score_product')}/资{x.get('score_qual')}/合{x.get('score_compliance')}",
                f"{x.get('factory_scale')} ｜ {x.get('reg_capital_display')} ｜ {x.get('turnover')}",
                x.get("main_product_count", 0),
                x.get("quality_certs_display"),
                f"近12月(罚{x.get('current_penalty')}/押{x.get('current_mortgage')}/执{x.get('current_enforcement')})｜历史执{x.get('historical_enforcement')}",
                f"{x.get('gate_reason')}；核验：{x.get('onsite_focus')}",
            ]
            for x in shortlist
        ]
        _xl_table(
            ws2, r,
            ["排名", "工厂全称", "地市", "准入档位", "综合分(推算)", "四维分拆", "规模/资本/营收", "主营产品", "体系与出口认证", "时效合规(近12月/历史)", "准入理由与现场验厂要点"],
            sl_rows, [8, 30, 12, 16, 13, 22, 30, 11, 24, 28, 44],
            wrap_cols={2, 7, 9, 10, 11}, center_cols={1, 3, 4, 5, 8},
        )
        ws2.freeze_panes = "A5"

        # Sheet 3: 资质及合规核查明细
        ws3 = wb.create_sheet("资质及合规核查明细")
        r = _xl_banner(ws3, 7, f"{sname} · Top {len(shortlist)} 国家级/省级研发资质与高新有效状态明细", "多页翻页（单页上限10条）拉取全量资质并去重。")
        q_rows: List[List[Any]] = []
        for x in shortlist:
            for q in (x.get("qualifications_list") or [])[:15]:
                q_rows.append([
                    x.get("short_name"), q.get("qualificationType"), q.get("qualificationLevel"),
                    q.get("qualificationClasses"), q.get("publishYear"), q.get("publishDate"), q.get("agency"),
                ])
        r = _xl_table(ws3, r, ["候选工厂", "资质类型", "资质级别", "资质分类", "发布年份", "发布日期", "认定机构"], q_rows, [20, 26, 12, 20, 11, 13, 30], wrap_cols={2, 7}, center_cols={3, 5, 6})
        ws3.cell(r, 1, "高新技术企业证书有效状态汇总").font = _SEC_FONT
        r += 1
        hi_rows: List[List[Any]] = []
        for x in shortlist:
            for h in (x.get("hitech_certs") or []):
                hi_rows.append([x.get("short_name"), h.get("certId"), h.get("certStatus"), h.get("certPublishTime"), h.get("certExpireTime"), h.get("certAuthority"), "-"])
        _xl_table(ws3, r, ["候选工厂", "证书编号", "证书状态", "颁证日期", "截止日期", "认定机构", "备注"], hi_rows, [20, 22, 12, 13, 13, 28, 10], wrap_cols={6}, center_cols={3, 4, 5}, fill=_SUB_FILL)
        ws3.freeze_panes = "A5"

    # Sheet 4: 区域候选池与产业带分布
    ws4 = wb.create_sheet("区域候选池台账")
    r = _xl_banner(ws4, 7, f"{sname} · 区域候选工厂抽样池（共 {len(pool)} 家 / 命中 {_sourcing_total_display(kpis)}）", "地市列标注按实采地址或企业字号地市推算，供扩大二供备选池使用。")
    p_rows = [[x["index"], x["name"], x["city"], x["city_basis"], x["found_time"], x["reg_capital_display"], x["main_products"]] for x in pool]
    _xl_table(ws4, r, ["序号", "企业名称", "所属地市", "地市口径", "成立日期", "注册资本", "主营产品标签摘要"], p_rows, [8, 32, 14, 18, 13, 20, 44], wrap_cols={2, 7}, center_cols={1, 3, 4, 5})
    ws4.freeze_panes = "A5"

    # Sheet 5: 口径与术语
    _xl_append_caliber_sheet(wb, subject_name=sname, cf=m.get("caliber_formal") or {}, hyg=m.get("data_hygiene") or {}, glossary=_get_scenario_glossary("sourcing", payload))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def build_compare_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    core = payload.get("core_analysis") or {}
    m = core.get("factory_compare") or {}
    sname = str(m.get("subject_name") or "制造能力横向对标")
    facts = list(m.get("factories") or [])
    qual_ledger = list(m.get("qual_ledger") or [])

    wb = openpyxl.Workbook()
    # Sheet 1: 对标总览与核心结论
    ws1 = wb.active
    ws1.title = "对标总览与核心结论"
    r = _xl_banner(ws1, 3, f"{sname} · 多制造主体横向对标总览", f"对标主体：{'、'.join(m.get('full_names') or [])}")
    ws1.cell(r, 1, "一、主要对比结果").font = _SEC_FONT
    r += 1
    r = _xl_table(
        ws1, r, ["核查事项", "结论标题", "核心依据与审厂建议"],
        [[c.get("tag", "-"), c.get("title", "-"), c.get("body", "-")] for c in (m.get("executive_highlights") or [])],
        [22, 36, 62], wrap_cols={2, 3},
    )
    ws1.cell(r, 1, "二、五维制造竞争力相对得分（组内归一化，最高100分）").font = _SEC_FONT
    r += 1
    dims = ["资本与规模", "产品广度", "研发资质", "认证与OEM", "近12月合规"]
    r_rows = [[d] + [(f.get("radar_scores") or {}).get(d, 0) for f in facts] for d in dims]
    _xl_table(ws1, r, ["竞争力维度"] + [f["short_name"] for f in facts], r_rows, [22] + [18] * len(facts), center_cols=set(range(2, 2 + len(facts))), fill=_SUB_FILL)
    ws1.freeze_panes = "A5"

    # Sheet 2: 产能规模产品与认证对照
    ws2 = wb.create_sheet("产能规模产品与认证对照")
    r = _xl_banner(ws2, 1 + len(facts), f"{sname} · 产能规模、主营产品与认证体系全维对照", "并列展示客观档案字段，规模/面积背离已显式标出。")
    mat_rows = [
        ["企业全称"] + [f["name"] for f in facts],
        ["工厂规模"] + [f["factory_scale"] for f in facts],
        ["员工规模"] + [f["staff_scale"] for f in facts],
        ["年营收量级"] + [f["turnover"] for f in facts],
        ["注册资本"] + [f["reg_capital_display"] for f in facts],
        ["成立时间"] + [f["found_time"] for f in facts],
        ["登记厂房面积"] + [f"{f['plant_area']}" + (f"（{f['area_anomaly']}）" if f.get("area_anomaly") else "") for f in facts],
        ["OEM / 产线 / 打样"] + [f"OEM：{f['oem_mode']} ｜ 产线：{f['assembly_line']} ｜ 打样：{f['proofing']}" for f in facts],
        ["主营产品数量"] + [f"{f['main_product_count']} 项（已分类 {f['product_cat_sum']} 项）" for f in facts],
        ["简介提取产品线索"] + ["、".join(f.get("desc_products") or []) or "-" for f in facts],
        ["体系与出口认证"] + [f["quality_certs_display"] for f in facts],
        ["平台身份认证"] + ["、".join(f.get("ent_certs") or []) or "-" for f in facts],
        ["多页去重研发资质"] + [f"去重 {f['qual_dedup_count']} 项（原始 {f['qual_raw_total']} 项；国家级 {f['national_qual_count']} / 省级 {f['provincial_qual_count']}）" for f in facts],
        ["高新技术企业状态"] + [f"有效 {f['hitech_valid_count']} 项（至 {f['hitech_latest_expire']}，累计 {f['hitech_total']} 次）" for f in facts],
        ["账期风险标签"] + [f["account_period_risk"] for f in facts],
        ["综合审厂结论"] + [f["audit_verdict"] for f in facts],
    ]
    _xl_table(ws2, r, ["对标维度"] + [f["short_name"] for f in facts], mat_rows, [22] + [44] * len(facts), wrap_cols=set(range(2, 2 + len(facts))))
    ws2.freeze_panes = "A5"

    # Sheet 3: 研发资质与高新证书明细
    ws3 = wb.create_sheet("研发资质与高新证书明细")
    r = _xl_banner(ws3, 6, f"{sname} · 多页全量去重企业研发资质（共 {len(qual_ledger)} 项）与高新证书明细", "按单页上限10条翻页全量采集并去重。")
    q_rows = [[q["company"], q["type"], q["level"], q["classes"], f"{q['year']} / {q['date']}", q["agency"]] for q in qual_ledger]
    r = _xl_table(ws3, r, ["企业主体", "资质类型", "级别", "分类", "发布年份/日期", "认定机构"], q_rows, [18, 26, 12, 20, 18, 34], wrap_cols={2, 6}, center_cols={3, 5})
    ws3.cell(r, 1, "高新技术企业认定证书历史明细").font = _SEC_FONT
    r += 1
    hi_rows: List[List[Any]] = []
    for f in facts:
        for h in (f.get("hitech_certs") or []):
            hi_rows.append([f["short_name"], h.get("certId"), h.get("certStatus"), h.get("certPublishTime"), h.get("certExpireTime"), h.get("certAuthority")])
    _xl_table(ws3, r, ["企业主体", "证书编号", "状态", "颁证日期", "截止日期", "认定机构"], hi_rows, [18, 22, 12, 14, 14, 34], wrap_cols={6}, center_cols={3, 4, 5}, fill=_SUB_FILL)
    ws3.freeze_panes = "A5"

    # Sheet 4: 当前与历史合规风险对比
    ws4 = wb.create_sheet("当前与历史合规风险对比")
    r = _xl_banner(ws4, 9, f"{sname} · 当前近12个月 vs 12个月前历史合规风险对照", "严格隔离历史陈案与超前占位日期，聚焦当前真实履约与资产安全。")
    rk_rows = [
        [
            f["name"], f["current_mortgage"], f["historical_mortgage"],
            f["current_penalty"], f["historical_penalty"],
            f["current_enforcement"], f["historical_enforcement"],
            f"{f['dishonest_count']} / {f['limited_count']}",
            f"裁判 {f['judgment_total']:,} / 开庭 {f['kaiting_total']:,}（最新被执行：{f['latest_enforcement_date']}）",
        ]
        for f in facts
    ]
    _xl_table(
        ws4, r,
        ["企业全称", "有效/近12月抵押", "历史抵押", "近12月处罚", "历史处罚", "近12月被执行", "历史被执行", "失信/限高", "累计涉诉与最新执行日"],
        rk_rows, [30, 15, 11, 13, 11, 14, 12, 12, 34],
        wrap_cols={1, 9}, center_cols={2, 3, 4, 5, 6, 7, 8},
    )
    ws4.freeze_panes = "A5"

    # Sheet 5: 口径与术语
    _xl_append_caliber_sheet(wb, subject_name=sname, cf=m.get("caliber_formal") or {}, hyg=m.get("data_hygiene") or {}, glossary=_SCENARIO_GLOSSARY["compare"])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 3. Editable Word (.docx) Renderer (`sourcing`, `compare`, and `enterprise`)
# --------------------------------------------------------------------------- #

_C_NAVY = "0B3768"
_C_ACCENT = "0369A1"
_C_INK = "0F172A"
_C_MUTED = "64748B"
_C_UP = "047857"
_C_WARN = "B45309"
_C_RISK = "B91C1C"

_DOC_TONE = {
    "navy": (_C_NAVY, "E8F1FA"),
    "accent": (_C_ACCENT, "E0F2FE"),
    "ok": (_C_UP, "ECFDF5"),
    "warn": (_C_WARN, "FEF3C7"),
    "risk": (_C_RISK, "FEE2E2"),
}


def _dx_font(run, *, size: float = 9.0, bold: bool = False, color: str = _C_INK) -> None:
    run.font.name = "PingFang SC"
    r_pr = run._r.get_or_add_rPr()
    rf = r_pr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        r_pr.insert(0, rf)
    for attr in ("ascii", "hAnsi", "eastAsia"):
        rf.set(qn(f"w:{attr}"), "PingFang SC")
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _dx_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    tc_pr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>'))


def _dx_margins(cell, top: int = 70, bottom: int = 70, left: int = 100, right: int = 100) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tm = OxmlElement("w:tcMar")
    for side, v in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        n = OxmlElement(f"w:{side}")
        n.set(qn("w:w"), str(v))
        n.set(qn("w:type"), "dxa")
        tm.append(n)
    tc_pr.append(tm)


def _dx_table_borders(table, inner: str = "CBD5E1") -> None:
    tbl_pr = table._tbl.tblPr
    for old in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(old)
    tbl_pr.append(parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{_C_NAVY}"/>'
        '<w:left w:val="none"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{_C_NAVY}"/>'
        '<w:right w:val="none"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{inner}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{inner}"/>'
        '</w:tblBorders>'
    ))


def _dx_cover(doc: docx.Document, *, title: str, subtitle: str, badge: str, gen_date: str, kpis: Sequence[Tuple[str, str]] = ()) -> None:
    _ = kpis  # KPI overview strip is rendered cleanly inside Chapter 1 so Page 2 always opens with 「数据洞察」
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    c = tbl.cell(0, 0)
    c.width = Cm(17.0)
    _dx_shading(c, "0B2545")
    _dx_margins(c, top=220, bottom=220, left=200, right=200)
    p0 = c.paragraphs[0]
    p0.paragraph_format.space_after = Pt(6)
    _dx_font(p0.add_run(sanitize_scope_copy(badge)), size=9.5, bold=True, color="93C5FD")
    p1 = c.add_paragraph()
    p1.paragraph_format.space_after = Pt(6)
    _dx_font(p1.add_run(sanitize_scope_copy(title)), size=18.0, bold=True, color="FFFFFF")
    p2 = c.add_paragraph()
    p2.paragraph_format.space_after = Pt(4)
    _dx_font(p2.add_run(sanitize_scope_copy(subtitle)), size=9.5, color="CBD5E1")
    p3 = c.add_paragraph()
    _dx_font(p3.add_run(f"生成日期：{gen_date} ｜ 供应链寻源与审厂决策专报"), size=8.5, color="94A3B8")


def _dx_kpi_strip(doc: docx.Document, kpis: Sequence[Tuple[str, str]]) -> None:
    """Render a compact 4-card KPI strip cleanly inside Chapter 1 with balanced widths."""
    items = [(str(lbl), str(val)) for lbl, val in kpis[:4] if lbl]
    if not items:
        return
    kt = doc.add_table(rows=1, cols=len(items))
    kt.alignment = WD_TABLE_ALIGNMENT.CENTER
    kt.autofit = False
    _dx_table_borders(kt, inner="DBE5F0")
    kt.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    # Weight column widths slightly by value length so long dates (e.g. 有效（至2026-12-28）) never wrap awkwardly
    weights = [max(3.4, min(5.4, 2.8 + len(val) * 0.14)) for _, val in items]
    w_sum = sum(weights) or 1.0
    col_ws = [round(17.0 * w / w_sum, 2) for w in weights]
    for i, ((lbl, val), cw) in enumerate(zip(items, col_ws)):
        cell = kt.cell(0, i)
        cell.width = Cm(cw)
        _dx_shading(cell, "F8FAFC")
        _dx_margins(cell, top=75, bottom=75, left=85, right=85)
        pk1 = cell.paragraphs[0]
        pk1.paragraph_format.space_after = Pt(2)
        _dx_font(pk1.add_run(sanitize_scope_copy(lbl)), size=8.0, color=_C_MUTED)
        pk2 = cell.add_paragraph()
        pk2.paragraph_format.space_after = Pt(0)
        val_sz = 9.5 if len(val) >= 12 else 11.0
        _dx_font(pk2.add_run(sanitize_scope_copy(val)), size=val_sz, bold=True, color=_C_NAVY)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _dx_sub_head(doc: docx.Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _dx_font(p.add_run(sanitize_scope_copy(title)), size=10.0, bold=True, color=_C_ACCENT)


def _dedup_qualifications(q_list: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Deduplicate R&D qualifications while canonicalizing '中华人民共和国' ministry name variants."""
    seen: set[tuple[str, str, str, str]] = set()
    out: List[Dict[str, Any]] = []
    for q in q_list:
        if not isinstance(q, Mapping):
            continue
        qt = str(q.get("qualificationType") or q.get("type") or "").strip()
        ql = str(q.get("qualificationLevel") or q.get("level") or "").strip()
        qy = str(q.get("publishYear") or q.get("year") or q.get("publishDate") or "").strip()[:4]
        qa_raw = str(q.get("agency") or "").strip()
        qa_norm = qa_raw.replace("中华人民共和国", "").replace(" ", "")
        key = (qt, ql, qy, qa_norm)
        if not qt or key in seen:
            continue
        seen.add(key)
        out.append(dict(q))
    return out


def _dx_sec_head(doc: docx.Document, title: str, sub: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    _dx_font(p.add_run(sanitize_scope_copy(title)), size=12.0, bold=True, color=_C_NAVY)
    if sub:
        ps = doc.add_paragraph()
        ps.paragraph_format.space_after = Pt(4)
        ps.paragraph_format.keep_with_next = True
        _dx_font(ps.add_run(sanitize_scope_copy(sub)), size=8.5, color=_C_MUTED)


def _dx_callout(doc: docx.Document, title: str, body: str, tone: str = "navy") -> None:
    bd, bg = _DOC_TONE.get(tone, _DOC_TONE["navy"])
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    c = tbl.cell(0, 0)
    c.width = Cm(17.0)
    _dx_shading(c, bg)
    _dx_margins(c, top=75, bottom=75, left=120, right=110)
    tc_pr = c._tc.get_or_add_tcPr()
    tc_pr.append(parse_xml(
        f'<w:tcBorders {nsdecls("w")}>'
        '<w:top w:val="none"/><w:bottom w:val="none"/><w:right w:val="none"/>'
        f'<w:left w:val="single" w:sz="18" w:space="0" w:color="{bd}"/>'
        '</w:tcBorders>'
    ))
    p = c.paragraphs[0]
    p.paragraph_format.space_after = Pt(2)
    _dx_font(p.add_run(sanitize_scope_copy(title)), size=9.5, bold=True, color=bd)
    p2 = c.add_paragraph()
    _dx_font(p2.add_run(sanitize_scope_copy(body)), size=8.8, color=_C_INK)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(3)


def _dx_clean(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    txt = sanitize_scope_copy(str(val))
    txt = re.sub(r"\*\*(.*?)\*\*", r"\1", txt).replace("**", "")
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt or default


def _dx_table(
    doc: docx.Document,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    col_widths_cm: Sequence[float],
    *,
    keep_together: bool = False,
) -> None:
    if not rows:
        rows = [["暂无记录"] + ["-"] * (len(headers) - 1)]
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _dx_table_borders(tbl)
    hdr_tr = tbl.rows[0]._tr.get_or_add_trPr()
    hdr_tr.append(OxmlElement("w:tblHeader"))
    hdr_tr.append(OxmlElement("w:cantSplit"))
    for j, (h, w) in enumerate(zip(headers, col_widths_cm)):
        cell = tbl.cell(0, j)
        cell.width = Cm(w)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _dx_shading(cell, _C_NAVY)
        _dx_margins(cell, top=60, bottom=60, left=75, right=75)
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        if keep_together:
            p.paragraph_format.keep_with_next = True
        _dx_font(p.add_run(_dx_clean(h, "")), size=8.5, bold=True, color="FFFFFF")
    for i, r in enumerate(rows, start=1):
        tbl.rows[i]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        zebra = i % 2 == 0
        for j, (val, w) in enumerate(zip(r, col_widths_cm)):
            cell = tbl.cell(i, j)
            cell.width = Cm(w)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            if zebra:
                _dx_shading(cell, "F8FBFF")
            _dx_margins(cell, top=55, bottom=55, left=75, right=75)
            raw_s = str(val) if val not in (None, "", [], {}) else "-"
            # Preserve intentional multi-line bullet blocks (e.g. 需要注意的点) as crisp sub-paragraphs
            lines = [ln.strip() for ln in raw_s.split("\n") if ln.strip()] if "\n" in raw_s else [raw_s]
            for li, ln in enumerate(lines):
                p = cell.paragraphs[0] if li == 0 else cell.add_paragraph()
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(2.5 if li < len(lines) - 1 else 0)
                if keep_together and i < len(rows):
                    p.paragraph_format.keep_with_next = True
                txt = _dx_clean(ln, "-")
                _dx_font(p.add_run(txt), size=8.2, bold=(j == 0), color=_C_INK if txt != "-" else _C_MUTED)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _extract_chart_svgs(cockpit_html: str) -> List[Tuple[str, str, str]]:
    """Extract (cid, title, svg_str) pairs from embedded static charts in flagship HTML."""
    out: List[Tuple[str, str, str]] = []
    pat = re.compile(
        r'<div class="chart-card">.*?<div class="panel-title">(.*?)</div>.*?<div class="chart-static">(<svg\b.*?</svg>)</div>',
        flags=re.S,
    )
    for idx, m in enumerate(pat.finditer(cockpit_html or ""), start=1):
        raw_title = re.sub(r"<[^>]+>", " ", m.group(1))
        raw_title = html.unescape(
            re.sub(r"\s+", " ", raw_title)
            .replace("离线矢量图", "")
            .replace("矢量图表", "")
            .replace("ECharts", "")
        ).strip()
        out.append((f"fig_{idx}", raw_title or f"分析图表 {idx}", m.group(2)))
    return out


from chart_evidence import bind_chart_sources, launch_chart_browser


@bind_chart_sources
def _rasterize_svgs_to_png(items: Sequence[Tuple[str, str, str]]) -> Dict[str, bytes]:
    if not items:
        return {}
    blocks = "".join(
        f'<div id="{cid}" style="width:980px;background:#ffffff;padding:8px;">{svg}</div>'
        for cid, _t, svg in items
    )
    page_html = f'<!doctype html><html><body style="margin:0;background:#fff;">{blocks}</body></html>'
    pngs: Dict[str, bytes] = {}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = launch_chart_browser(p)
            try:
                page = browser.new_page(viewport={"width": 1060, "height": 900}, device_scale_factor=2)
                page.set_content(page_html, wait_until="load")
                page.wait_for_timeout(150)
                for cid, _t, _svg in items:
                    loc = page.locator(f"#{cid}")
                    if loc.count():
                        pngs[cid] = loc.screenshot(type="png")
            finally:
                browser.close()
    except Exception:
        return {}
    return pngs


def _dx_add_figures(doc: docx.Document, cockpit_html: str) -> None:
    items = _extract_chart_svgs(cockpit_html)
    png_map = _rasterize_svgs_to_png(items)
    for idx, (cid, title, _svg) in enumerate(items, start=1):
        png = png_map.get(cid)
        if not png:
            continue
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(2)
        p.add_run().add_picture(io.BytesIO(png), width=Cm(15.8))
        cap = doc.add_paragraph()
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cap.paragraph_format.space_after = Pt(6)
        _dx_font(cap.add_run(f"图 {idx}：{sanitize_scope_copy(title)}"), size=8.5, color=_C_MUTED)


def build_factory_docx(
    payload: Mapping[str, Any],
    output_path: pathlib.Path,
    *,
    cockpit_html: str = "",
) -> pathlib.Path:
    """Build an editable A4 Word memo for `sourcing`, `compare`, or `enterprise` factory analysis."""
    mode = resolve_scenario_mode(payload)
    meta = get_scenario_meta(mode)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    doc = docx.Document()
    sec0 = doc.sections[0]
    sec0.page_width = Cm(21.0)
    sec0.page_height = Cm(29.7)
    sec0.top_margin = Cm(1.8)
    sec0.bottom_margin = Cm(1.8)
    sec0.left_margin = Cm(2.0)
    sec0.right_margin = Cm(2.0)

    if mode == "sourcing":
        m = core.get("factory_sourcing") or {}
        sname = str(m.get("subject_name") or "区域OEM寻源")
        kpis = m.get("kpis") or {}
        sl = list(m.get("audited_shortlist") or [])
        enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), Mapping) else {}
        deep_on = bool(enabled.get("deep_probe_enabled", bool(sl))) and bool(sl)
        if deep_on:
            _dx_cover(
                doc,
                title=f"{sname} · {meta['docx_prefix']}",
                subtitle=f"地区 {m.get('region_label')} ｜ 区域匹配总量 {_sourcing_total_display(kpis)} · Top {len(sl)} 工厂审查与准入建议",
                badge="OEM / ODM 区域寻源与准入决策专报",
                gen_date=gen_date,
            )

            _dx_sec_head(doc, "一、区域寻源量化总览与候选工厂审厂短名单", "按准入建议和初筛得分排序，满分100分。企业名称采用工商登记全称。")
            _dx_kpi_strip(
                doc,
                [
                    ("区域匹配总量", _sourcing_total_display(kpis)),
                    ("抽样 / 深审", f"{kpis.get('pool_count', 0)} / Top {kpis.get('audited_count', 0)}"),
                    ("建议优先入库", f"{kpis.get('green_count', 0)} 家"),
                    ("有效高新 / 认证", f"{kpis.get('hitech_valid_count', 0)} / {kpis.get('iso_cert_count', 0)} 家"),
                ],
            )
            _dx_table(
                doc,
                ["#", "候选工厂全称", "推算分", "准入建议", "规模/资本", "体系与研发资质", "近12月/历史合规", "现场验厂要点"],
                [
                    [
                        str(x.get("rank")),
                        x.get("name") or x.get("short_name"),
                        str(x.get("total_score")),
                        _admission_label(x),
                        f"{x.get('factory_scale')} / {x.get('reg_capital_display')}",
                        f"{x.get('quality_certs_display')}｜资质{x.get('qual_dedup_count')}项｜高新{x.get('hitech_valid_count')}",
                        f"近12月(罚{x.get('current_penalty')}/押{x.get('current_mortgage')}/执{x.get('current_enforcement')})｜历执{x.get('historical_enforcement')}",
                        x.get("onsite_focus"),
                    ]
                    for x in sl
                ],
                [0.7, 3.1, 1.1, 1.7, 2.1, 2.7, 2.4, 3.2],
            )

            _dx_sec_head(doc, "二、工厂分布与四项评分", "按地市和注册资本比较候选工厂，列出各项得分、产品和资质")
            _dx_add_figures(doc, cockpit_html)

            pool = list(m.get("pool_ledger") or [])
            if pool:
                _dx_sec_head(doc, f"三、区域样本池候选工厂代表名录（精选前 {min(len(pool), 25)} / 共 {len(pool)} 家）", "按综合相关度与深审状态排序，供采购寻源团队直接联络排摸")
                _dx_table(
                    doc,
                    ["#", "候选制造企业全称", "归属地市", "成立日期", "注册资本", "主营产品方向", "准入/核验状态"],
                    [
                        [
                            str(x.get("index") or idx),
                            x.get("name") or "-",
                            x.get("city") or "-",
                            str(x.get("found_time") or "-")[:10],
                            x.get("reg_capital_display") or "-",
                            re.sub(r"[…\.]+$", "等", str(x.get("main_products") or "-").strip()),
                            f"{_admission_label(x)}（{x.get('total_score')}分）" if x.get("audited") else "区域样本池备选",
                        ]
                        for idx, x in enumerate(pool[:25], start=1)
                    ],
                    [0.8, 3.8, 1.8, 1.8, 2.2, 4.0, 2.6],
                )
        else:
            _dx_cover(
                doc,
                title=f"{sname} · {meta['docx_prefix']}",
                subtitle=f"地区 {m.get('region_label')} ｜ 区域匹配总量 {_sourcing_total_display(kpis)} · 区域样本池产业带、年限与资本结构画像",
                badge="OEM / ODM 区域寻源候选名录专报",
                gen_date=gen_date,
            )

            _dx_sec_head(doc, "一、区域产业带分布与样本池结构图表", "按地市、成立年限和注册资本梯队统计区域候选工厂样本结构")
            _dx_kpi_strip(
                doc,
                [
                    ("区域匹配总量", _sourcing_total_display(kpis)),
                    ("纳入样本池", f"{kpis.get('pool_count', 0)} 家"),
                    ("头部集聚地市", f"{kpis.get('top_city', '-')}（约 {kpis.get('top_city_pct', 0)}%）"),
                    ("10年以上成熟厂", f"约 {kpis.get('mature_10y_pct', 0)}%"),
                ],
            )
            _dx_add_figures(doc, cockpit_html)

            pool = list(m.get("pool_ledger") or [])
            if pool:
                _dx_sec_head(doc, f"二、区域样本池候选工厂代表名录（精选前 {min(len(pool), 25)} / 共 {len(pool)} 家）", "按检索相关度排列，供采购寻源团队初步联络排摸")
                _dx_table(
                    doc,
                    ["#", "候选制造企业全称", "归属地市", "成立日期", "注册资本", "主营产品方向"],
                    [
                        [
                            str(x.get("index") or idx),
                            x.get("name") or "-",
                            x.get("city") or "-",
                            str(x.get("found_time") or "-")[:10],
                            x.get("reg_capital_display") or "-",
                            re.sub(r"[…\.]+$", "等", str(x.get("main_products") or "-").strip()),
                        ]
                        for idx, x in enumerate(pool[:25], start=1)
                    ],
                    [0.9, 4.4, 2.0, 2.0, 2.5, 5.2],
                )

        cf = m.get("caliber_formal") or {}
        attn_pts = [str(pt).strip() for pt in (cf.get("attention_points") or []) if str(pt).strip()]
        attn_txt = "\n".join(f"{i}. {pt}" for i, pt in enumerate(attn_pts, start=1)) if attn_pts else (cf.get("attention_text") or "-")
        _dx_sec_head(doc, "口径与边界", "数据范围、参考依据与使用边界")
        _dx_table(doc, ["口径项目", "详细说明"], [
            ["数据范围", cf.get("data_scope") or "-"],
            ["参考依据", cf.get("reference_basis") or "-"],
            ["需要注意的点", attn_txt],
        ], [3.4, 13.6], keep_together=True)

        _dx_sec_head(doc, "指标口径与专业术语注释", "")
        _dx_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in _get_scenario_glossary("sourcing", payload)], [4.2, 12.8], keep_together=True)

    elif mode == "compare":
        m = core.get("factory_compare") or {}
        sname = str(m.get("subject_name") or "制造能力对标")
        facts = list(m.get("factories") or [])
        kpis = m.get("kpis") or {}
        _dx_cover(
            doc,
            title=f"{sname} · {meta['docx_prefix']}",
            subtitle=f"对标制造主体：{'、'.join(m.get('full_names') or [])} · 产能规模、产品广度、多页研发资质与时效合规全维对比",
            badge="多制造主体横向对标与审厂决策专报",
            gen_date=gen_date,
        )

        _dx_sec_head(doc, "一、制造能力、研发资质与时效合规全景对照", "聚焦产品广度、国家级/省级研发资质及近12个月合规分化")
        _dx_kpi_strip(
            doc,
            [
                ("对标主体", f"{len(facts)} 家"),
                ("主营产品合计", f"{int(kpis.get('combined_products') or 0)} 项"),
                ("去重研发资质", f"{int(kpis.get('combined_quals_dedup') or 0)} 项"),
                ("近12月执行/处罚", f"{int(kpis.get('combined_current_enf') or 0)} / {int(kpis.get('combined_pen_cm') or 0)} 笔"),
            ],
        )
        col_w = [3.6] + [13.4 / max(1, len(facts))] * len(facts)
        _dx_table(
            doc,
            ["核验维度"] + [f["short_name"] for f in facts],
            [
                ["企业全称"] + [f["name"] for f in facts],
                ["规模 / 人员 / 营收"] + [f"{f['factory_scale']} ｜ {f['staff_scale']} ｜ {f['turnover']}" for f in facts],
                ["注册资本 / 成立日期"] + [f"{f['reg_capital_display']} ｜ {f['found_time']}" for f in facts],
                ["登记厂房面积 / OEM"] + [f"{f['plant_area']} ｜ OEM：{f['oem_mode']}" + (f"（{f['area_anomaly']}）" if f.get("area_anomaly") else "") for f in facts],
                ["主营产品广度"] + [f"{f['main_product_count']} 项（已分类 {f['product_cat_sum']} 项）" for f in facts],
                ["研发资质（去重/原始）"] + [f"{f['qual_dedup_count']} 项（原始 {f['qual_raw_total']}；国{f['national_qual_count']}/省{f['provincial_qual_count']}）" for f in facts],
                ["高新技术企业有效状态"] + [
                    f"有效 {f['hitech_valid_count']} 项（至 {f['hitech_latest_expire']}，累计 {f['hitech_total']} 次）"
                    if int(f.get("hitech_valid_count") or 0) > 0
                    else f"母体未检出有效证书（累计 {f['hitech_total']} 次）"
                    for f in facts
                ],
                ["近12月抵押 / 处罚"] + [f"抵押 {f['current_mortgage']} 笔 ｜ 处罚 {f['current_penalty']} 笔（历史 {f['historical_mortgage']}/{f['historical_penalty']}）" for f in facts],
                ["近12月 vs 历史被执行"] + [f"近12月 {f['current_enforcement']} 笔 ｜ 历史 {f['historical_enforcement']} 笔（最新 {f['latest_enforcement_date']}）" for f in facts],
                ["审厂合规结论"] + [f["audit_verdict"] for f in facts],
            ],
            col_w,
        )

        _dx_sec_head(doc, "二、四维横向对标可视化图表", "产品与研发资质对比、近12月合规对照、资本年限及五维制造竞争力雷达")
        _dx_add_figures(doc, cockpit_html)

        qual_ledger = _dedup_qualifications(list(m.get("qual_ledger") or []))
        if qual_ledger:
            _dx_sec_head(doc, f"三、多页研发与创新资质明细对照（去重精选前 {min(len(qual_ledger), 25)} / 共 {len(qual_ledger)} 项）", "按主体与认定年份倒序展示核心国家级/省级创新资质")
            _dx_table(
                doc,
                ["对标主体", "研发与创新资质类型", "级别", "认定年份", "认定机构"],
                [
                    [
                        q.get("company") or "-",
                        q.get("type") or q.get("qualificationType") or "-",
                        q.get("level") or q.get("qualificationLevel") or "-",
                        str(q.get("year") or q.get("publishYear") or "-"),
                        q.get("agency") or "-",
                    ]
                    for q in qual_ledger[:25]
                ],
                [2.2, 4.4, 1.8, 1.8, 6.8],
            )

        cf = m.get("caliber_formal") or {}
        attn_pts = [str(pt).strip() for pt in (cf.get("attention_points") or []) if str(pt).strip()]
        attn_txt = "\n".join(f"{i}. {pt}" for i, pt in enumerate(attn_pts, start=1)) if attn_pts else (cf.get("attention_text") or "-")
        _dx_sec_head(doc, "口径与边界", "数据范围、参考依据与注意事项")
        _dx_table(doc, ["口径项目", "详细说明"], [
            ["数据范围", cf.get("data_scope") or "-"],
            ["参考依据", cf.get("reference_basis") or "-"],
            ["需要注意的点", attn_txt],
        ], [3.4, 13.6], keep_together=True)

        _dx_sec_head(doc, "指标口径与专业术语注释", "")
        _dx_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in _SCENARIO_GLOSSARY["compare"]], [4.2, 12.8], keep_together=True)

    else:
        # Single-enterprise institutional audit Word report
        subj = payload.get("subject") or {}
        sname = str(subj.get("enterprise") or subj.get("match_raw") or "目标工厂")
        metrics = [m for m in (payload.get("metrics") or []) if isinstance(m, Mapping)]
        f_prof = core.get("factory_profile") if isinstance(core.get("factory_profile"), Mapping) else {}
        f_cap = core.get("factory_capabilities") if isinstance(core.get("factory_capabilities"), Mapping) else {}
        f_ext = core.get("factory_info_ext") if isinstance(core.get("factory_info_ext"), Mapping) else {}
        f_aud = core.get("factory_audit") if isinstance(core.get("factory_audit"), Mapping) else {}
        forensics = core.get("factory_forensics") if isinstance(core.get("factory_forensics"), Mapping) else {}
        enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), Mapping) else {}
        ext_on = bool(enabled.get("extended_enabled", forensics.get("extended_enabled", True)))
        deep_on = bool(enabled.get("deep_probe_enabled", forensics.get("deep_probe_enabled", True)))
        cn_nums = ("一", "二", "三", "四", "五", "六")
        ch_idx = 0

        cover_sub = (
            "工厂档案核验、产线与规模合理性交叉评估、多页研发资质与近12月/历史合规排查"
            if deep_on
            else "工厂档案核验、产线与规模合理性交叉评估与现场审厂核查清单"
        )
        _dx_cover(
            doc,
            title=f"{sname} · {meta['docx_prefix']}",
            subtitle=cover_sub,
            badge="制造业工厂能力与审厂决策专报",
            gen_date=gen_date,
        )

        # Chapter 1: Factory Profile & Basic Manufacturing Capacity (with sleek KPI strip inside Ch1!)
        prof_rows: List[List[str]] = []
        for k in ("企业名称", "成立时间", "注册资本", "工厂规模", "工厂类型", "工厂地址", "工厂地址说明", "账期风险"):
            if f_prof.get(k) not in (None, "", "-"):
                prof_rows.append([k, str(f_prof.get(k))])
        if ext_on:
            if f_ext.get("enterpriseScaleAlgValueV2"):
                prof_rows.append(["人员规模区间", str(f_ext.get("enterpriseScaleAlgValueV2"))])
            if f_ext.get("annualTurnoverAlgValueV2"):
                prof_rows.append(["年营业额区间", str(f_ext.get("annualTurnoverAlgValueV2"))])
            if f_ext.get("factoryAreaValue"):
                prof_rows.append(["登记厂房面积", str(f_ext.get("factoryAreaValue"))])
            if core.get("main_product_count") not in (None, "", 0, "0"):
                prof_rows.append(["主营产品数", f"{core.get('main_product_count')} 项（已分类统计 {core.get('product_category_total', '-')} 项）"])
        for k, v in f_cap.items():
            if v not in (None, "", "-"):
                prof_rows.append([str(k), str(v)])
        _dx_sec_head(doc, f"{cn_nums[ch_idx]}、工厂档案与基础制造能力核验", "工厂登记信息、认证情况和公开产能记录")
        ch_idx += 1
        _dx_kpi_strip(doc, [(str(m.get("label")), str(m.get("value"))) for m in metrics[:4]])
        _dx_table(doc, ["核验字段", "核验结果"], prof_rows, [4.2, 12.8])

        # Chapter 2: Capacity Sanity Checks & OEM/ODM Onsite Audit Checklist
        sc_rows = list(forensics.get("capacity_sanity_checks") or [])
        oem_rows = list(forensics.get("oem_odm_breakdown") or [])
        sub_facts = [x for x in (f_aud.get("subsidiary_factories") or forensics.get("subsidiary_factories") or []) if isinstance(x, Mapping)]
        if sc_rows or oem_rows or sub_facts:
            c2_num = ch_idx + 1
            _dx_sec_head(doc, f"{cn_nums[ch_idx]}、产能规模交叉核验与 OEM/ODM 现场审厂清单", "交叉识别面积/规模背离并列出实地验厂必查动作")
            ch_idx += 1
            sub_idx = 1
            if sc_rows:
                _dx_sub_head(doc, f"{c2_num}.{sub_idx} " + ("产能规模、产品结构与口径交叉核验" if ext_on else "产能规模与口径交叉核验"))
                sub_idx += 1
                _dx_table(
                    doc,
                    ["核验维度", "观测指标", "核验状态", "审厂边界提示"],
                    [[x.get("dimension"), x.get("observed_values"), x.get("audit_status"), x.get("note")] for x in sc_rows],
                    [3.2, 5.2, 2.8, 5.8],
                )
            if oem_rows:
                _dx_sub_head(doc, f"{c2_num}.{sub_idx} OEM / ODM 制造能力与品控现场稽核必查清单")
                sub_idx += 1
                _dx_table(
                    doc,
                    ["制造与品控项", "公开线索", "现场稽核必查动作"],
                    [[x.get("capability"), x.get("clue"), x.get("onsite_check")] for x in oem_rows],
                    [3.6, 5.4, 8.0],
                )
            if sub_facts:
                _dx_sub_head(doc, f"{c2_num}.{sub_idx} 核心制造子公司工厂档案补充")
                _dx_table(
                    doc,
                    ["制造子公司主体", "工厂规模", "厂房面积", "产线数", "主营产品/类目", "体系认证"],
                    [[x.get("entity"), x.get("factory_scale"), x.get("plant_area"), x.get("production_lines"), x.get("product_categories") or x.get("main_products"), x.get("certs")] for x in sub_facts[:10]],
                    [4.0, 2.0, 2.4, 1.8, 4.0, 2.8],
                )

        # Chapter 3: Dual-Track Risk & Deep Compliance / R&D Qualifications (strictly gated on deep_on)
        dual = (payload.get("risk_dual_track") if isinstance(payload.get("risk_dual_track"), Mapping) else {}) if deep_on else {}
        f_probes = [x for x in (forensics.get("factory_probes") or []) if isinstance(x, Mapping)] if deep_on else []
        if deep_on and (dual or f_probes):
            c3_num = ch_idx + 1
            _dx_sec_head(
                doc,
                f"{cn_nums[ch_idx]}、风险时效分层与动产、涉诉及研发资质核查",
                f"切分点：{dual.get('cutoff_date', '-')} ｜ {dual.get('verdict', '-')}" if dual else "严格区分当前近12个月与12个月前历史合规记录",
            )
            ch_idx += 1
            c3_idx = 1
            if dual:
                dual_rows = (
                    [["当前/近12月", x.get("category"), str(x.get("count", "-")), x.get("label")] for x in (dual.get("current_items") or [])]
                    + [["历史/12月前", x.get("category"), str(x.get("count", "-")), x.get("label")] for x in (dual.get("historical_items") or [])]
                )
                if dual_rows:
                    _dx_sub_head(doc, f"{c3_num}.{c3_idx} 当前及历史司法记录明细")
                    c3_idx += 1
                    _dx_table(doc, ["时效层级", "风险类别", "条数", "核查详情"], dual_rows, [2.6, 3.4, 1.5, 9.5])
            if f_probes:
                _dx_sub_head(doc, f"{c3_num}.{c3_idx} 动产抵押、行政处罚与合规核查总评")
                c3_idx += 1
                _dx_table(
                    doc,
                    ["核查主体", "动产抵押(当前/历史)", "行政处罚(近12月/历史)", "被执行(近12月/历史)", "研发资质去重", "合规结论"],
                    [
                        [
                            x.get("name"),
                            f"{x.get('current_mortgage_count', 0)} / {x.get('historical_mortgage_count', 0)}",
                            f"{x.get('current_penalty_count', 0)} / {x.get('historical_penalty_count', 0)}",
                            f"{x.get('current_enforcement_count', 0)} / {x.get('historical_enforcement_count', 0)}",
                            f"{x.get('qualifications_deduped_count', 0)} 项(国{x.get('national_qual_count', 0)}/省{x.get('provincial_qual_count', 0)})",
                            x.get("audit_verdict") or x.get("litigation_summary") or "-",
                        ]
                        for x in f_probes[:6]
                    ],
                    [3.6, 2.4, 2.4, 2.4, 2.8, 3.4],
                )
                q_list = _dedup_qualifications(list(f_probes[0].get("qualifications_list") or []))
                if q_list:
                    _dx_sub_head(doc, f"{c3_num}.{c3_idx} 企业研发与创新资质明细（规范化去重精选前 {min(len(q_list), 20)} / 共 {len(q_list)} 项）")
                    c3_idx += 1
                    _dx_table(
                        doc,
                        ["研发与创新资质类型", "级别", "认定年份", "认定机构"],
                        [
                            [
                                q.get("qualificationType") or q.get("type") or "-",
                                q.get("qualificationLevel") or q.get("level") or "-",
                                q.get("publishYear") or q.get("publishDate") or "-",
                                q.get("agency") or "-",
                            ]
                            for q in q_list[:20]
                        ],
                        [4.6, 2.2, 2.2, 8.0],
                    )
                hi_list = [h for h in (f_probes[0].get("hitech_certs") or []) if isinstance(h, Mapping)]
                if hi_list:
                    _dx_sub_head(doc, f"{c3_num}.{c3_idx} 高新技术企业认定证书有效状态与历次复审记录（共 {len(hi_list)} 次）")
                    _dx_table(
                        doc,
                        ["证书编号", "证书状态", "颁证日期", "截止日期", "认定机构"],
                        [
                            [
                                h.get("certId") or "-",
                                h.get("certStatus") or "-",
                                h.get("certPublishTime") or "-",
                                h.get("certExpireTime") or "-",
                                h.get("certAuthority") or "-",
                            ]
                            for h in hi_list[:10]
                        ],
                        [3.4, 2.0, 2.6, 2.6, 6.4],
                    )

        # Embedded High-DPI Visual Charts (dynamic chapter numbering & subtitle!)
        chart_sub = (
            "研发创新资质细分类型、资质层级构成与风险时效分层可视化对照"
            if deep_on
            else ("主营产品类目结构与工厂基础能力可视化对照" if ext_on else "工厂档案与基础制造能力覆盖可视化概览")
        )
        _dx_sec_head(doc, f"{cn_nums[ch_idx]}、核心可视化分析图谱", chart_sub)
        _dx_add_figures(doc, cockpit_html)

        # Bottom Appendices: ONLY Caliber & Glossary
        cal = _extract_caliber(payload)
        attn_pts = [str(pt).strip() for pt in (cal.get("attention_points") or []) if str(pt).strip()]
        attn_txt = "\n".join(f"{i}. {pt}" for i, pt in enumerate(attn_pts, start=1)) if attn_pts else (cal.get("attention_text") or "-")
        ref_fallback = (
            "公开工厂档案、产线认证、研发资质及风险画像数据。"
            if deep_on
            else "公开工厂档案、厂房与产线设备信息及质量管理体系认证数据。"
        )
        _dx_sec_head(doc, "口径与边界", "数据范围、参考依据与注意事项")
        _dx_table(doc, ["口径项目", "详细说明"], [
            ["数据范围", cal.get("data_scope") or "-"],
            ["参考依据", cal.get("reference_basis") or ref_fallback],
            ["需要注意的点", attn_txt],
        ], [3.4, 13.6], keep_together=True)
        _dx_sec_head(doc, "指标口径与专业术语注释", "")
        _dx_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in get_domain_glossary(payload)], [4.2, 12.8], keep_together=True)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 4. IM Decision Brief Markdown Renderer (`sourcing` & `compare`)
# --------------------------------------------------------------------------- #

def render_scenario_brief_markdown(payload: Mapping[str, Any]) -> str:
    mode = resolve_scenario_mode(payload)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    metrics = [m for m in (payload.get("metrics") or []) if isinstance(m, Mapping)]

    if mode == "sourcing":
        m = core.get("factory_sourcing") or {}
        sname = str(m.get("subject_name") or "区域OEM寻源")
        cf = m.get("caliber_formal") or {}
        hyg = m.get("data_hygiene") or {}
        dual = m.get("risk_dual_track") or {}
        sl = list(m.get("audited_shortlist") or [])
        lines: List[str] = [
            f"# OEM寻源速报 · {sname}",
            "",
            "## 一、寻源摘要",
            "",
        ]
        for c in (m.get("executive_highlights") or [])[:4]:
            lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
        lines.extend([
            "",
            "## 二、口径与边界",
            "",
            f"- **数据范围**：{highlight_conclusion_markdown(cf.get('data_scope', '-'))}",
            f"- **参考依据**：{sanitize_scope_copy(cf.get('reference_basis', '-'))}",
            f"- **需要注意的点**：{sanitize_scope_copy(cf.get('attention_text', '-'))}",
            "",
            "## 三、核心量化指标一览",
            "",
            "| 指标 | 数值 | 口径说明 |",
            "| --- | --- | --- |",
        ])
        for it in metrics:
            lines.append(f"| **{it['label']}** | `{it['value']}` | {sanitize_scope_copy(it.get('hint', '-'))} |")
        lines.extend([
            "",
            f"## 四、Top {len(sl)} OEM/ODM 准入评分短名单",
            "",
            "| # | 候选工厂 | 地市 | 准入档位 | 推算分 | 规模 / 注册资本 | 主营产品 | 认证与资质 | 近12月合规 |",
            "| ---: | --- | --- | --- | ---: | --- | ---: | --- | --- |",
        ])
        for x in sl:
            lines.append(
                f"| {x.get('rank')} | **{x.get('short_name')}** | {x.get('city')} | {_admission_label(x)} | `{x.get('total_score')}` "
                f"| {x.get('factory_scale')} / {x.get('reg_capital_display')} | {x.get('main_product_count')}项 "
                f"| {x.get('quality_certs_display')}；资质{x.get('qual_dedup_count')}项；有效高新{x.get('hitech_valid_count')} "
                f"| 罚{x.get('current_penalty')}/押{x.get('current_mortgage')}/执{x.get('current_enforcement')} |"
            )
        if dual:
            lines.extend([
                "",
                "## 五、风险时效分层（当前存续/近12月 vs 历史已结）",
                "",
                f"- **核查结果**：{dual.get('verdict', '-')}（时间切分点：{dual.get('cutoff_date', '-')}）",
                "- **当前存续 / 近12个月**：" + ("；".join(f"{x.get('category', '')}：{x.get('label', '')}" for x in (dual.get("current_items") or [])[:6]) or "未检出新增实质风险"),
                "- **历史已结 / 12个月前**：" + ("；".join(f"{x.get('category', '')}：{x.get('label', '')}" for x in (dual.get("historical_items") or [])[:6]) or "未检出历史风险记录"),
            ])
        lines.extend([
            "",
            "## 六、数据问题发现以及处理方式",
            "",
            f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}",
        ])
        for fa in (hyg.get("findings_and_actions") or []):
            lines.append(f"- **{fa.get('问题类型', '-')}**：{fa.get('发现情况', '-')} → 处理方式：{fa.get('处理方式', '-')}")
        lines.extend(["", "## 七、指标口径与专业术语注释", ""])
        for t, d in _get_scenario_glossary("sourcing", payload):
            lines.append(f"- **{t}**：{d}")
        lines.extend(["", "---", f"注：完整交互式筛选看板、矢量图表、Excel 审厂台账与可编辑 Word 专报请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成日期：{gen_date}）。"])
        return "\n".join(lines).rstrip() + "\n"

    # compare
    m = core.get("factory_compare") or {}
    sname = str(m.get("subject_name") or "制造能力横向对标")
    cf = m.get("caliber_formal") or {}
    hyg = m.get("data_hygiene") or {}
    dual = m.get("risk_dual_track") or {}
    facts = list(m.get("factories") or [])
    lines = [
        f"# 制造能力对标速报 · {sname}",
        "",
        "## 一、主要对比结果",
        "",
    ]
    for c in (m.get("executive_highlights") or [])[:4]:
        lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
    lines.extend([
        "",
        "## 二、口径与边界",
        "",
        f"- **数据范围**：{highlight_conclusion_markdown(cf.get('data_scope', '-'))}",
        f"- **参考依据**：{sanitize_scope_copy(cf.get('reference_basis', '-'))}",
        f"- **需要注意的点**：{sanitize_scope_copy(cf.get('attention_text', '-'))}",
        "",
        "## 三、核心量化指标一览",
        "",
        "| 指标 | 数值 | 口径说明 |",
        "| --- | --- | --- |",
    ])
    for it in metrics:
        lines.append(f"| **{it['label']}** | `{it['value']}` | {sanitize_scope_copy(it.get('hint', '-'))} |")
    lines.extend([
        "",
        "## 四、多制造主体核心能力与合规横向对比",
        "",
        "| 对标企业 | 规模 / 注册资本 | 主营产品 | 多页去重研发资质（国/省） | 有效高新 | 近12月执行/处罚/抵押 | 历史被执行 |",
        "| --- | --- | ---: | --- | --- | --- | ---: |",
    ])
    for f in facts:
        lines.append(
            f"| **{f['short_name']}** | {f['factory_scale']} / {f['reg_capital_display']} | `{f['main_product_count']} 项` "
            f"| `{f['qual_dedup_count']} 项`（国{f['national_qual_count']}/省{f['provincial_qual_count']}） "
            f"| {'有效至' + f['hitech_latest_expire'] if f['hitech_valid_count'] > 0 else '母体未检出'} "
            f"| `执{f['current_enforcement']} / 罚{f['current_penalty']} / 押{f['current_mortgage']}` | `{f['historical_enforcement']} 笔` |"
        )
    if dual:
        lines.extend([
            "",
            "## 五、风险时效分层（当前存续/近12月 vs 历史已结）",
            "",
            f"- **核查结果**：{dual.get('verdict', '-')}（时间切分点：{dual.get('cutoff_date', '-')}）",
            "- **当前存续 / 近12个月**：" + ("；".join(f"{x.get('category', '')}：{x.get('label', '')}" for x in (dual.get("current_items") or [])[:6]) or "未检出新增实质风险"),
            "- **历史已结 / 12个月前**：" + ("；".join(f"{x.get('category', '')}：{x.get('label', '')}" for x in (dual.get("historical_items") or [])[:6]) or "未检出历史风险记录"),
        ])
    lines.extend([
        "",
        "## 六、数据问题发现以及处理方式",
        "",
        f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}",
    ])
    for fa in (hyg.get("findings_and_actions") or []):
        lines.append(f"- **{fa.get('问题类型', '-')}**：{fa.get('发现情况', '-')} → 处理方式：{fa.get('处理方式', '-')}")
    lines.extend(["", "## 七、指标口径与专业术语注释", ""])
    for t, d in _SCENARIO_GLOSSARY["compare"]:
        lines.append(f"- **{t}**：{d}")
    lines.extend(["", "---", f"注：完整交互式对比看板、矢量图表、Excel 台账与可编辑 Word 专报请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成日期：{gen_date}）。"])
    return "\n".join(lines).rstrip() + "\n"
