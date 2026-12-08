#!/usr/bin/env python3
"""Offline interactive Digital Factory Audit Card HTML generator for factory-insight-skill."""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping

from factory_audit_model import build_factory_audit_model
from static_charts import embed_static_charts


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _chart_block(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def render_factory_card_html(payload: Mapping[str, Any]) -> str:
    """Render offline interactive Digital Factory Audit, L3 Forensics & Optional L4 Risk/Qual Card HTML."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    ds_enabled = ds.get("enabled_modules") or {}
    forensics = core.get("factory_forensics") if isinstance(core.get("factory_forensics"), Mapping) else {}
    hygiene = ds.get("data_hygiene") if isinstance(ds.get("data_hygiene"), Mapping) else {}

    extended_enabled = bool(
        forensics.get("extended_enabled")
        if "extended_enabled" in forensics
        else ds_enabled.get("extended_enabled", True)
    )
    deep_probe_enabled = bool(
        forensics.get("deep_probe_enabled")
        if "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", bool(forensics.get("factory_probes")))
    )

    model = core.get("factory_audit") or build_factory_audit_model(
        payload, dry_run=bool(ds.get("dry_run"))
    )
    fkpis = forensics.get("summary_kpis") if isinstance(forensics.get("summary_kpis"), Mapping) else {}
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    ps = list(model.get("product_stats") or [])
    charts_html = ""
    if ps:
        charts_html = (
            '<div class="chart-grid">'
            + _chart_block(
                "工厂主营产品类目结构（项）",
                "pie",
                {"type": "pie", "donut": True, "data": [{"name": str(r.get("产品类目")), "value": int(r.get("数量") or 0)} for r in ps]},
            )
            + "</div>"
        )
    else:
        qr = ds.get("quality_report") or {}
        cov = int(qr.get("coverage_pct") or 0)
        pop, tot = qr.get("populated_sections", 0), qr.get("total_sections", 0)
        charts_html = (
            '<div class="chart-grid">'
            + _chart_block(
                "工厂维度证据覆盖度（实际产能待实地验厂）",
                "gauge",
                {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%（{pop}/{tot} 节）"},
            )
            + "</div>"
        )

    kv_merged = {**(model.get("profile") or {}), **(model.get("capabilities") or {})}
    if extended_enabled and model.get("info_ext"):
        for k, v in list(model["info_ext"].items())[:8]:
            kv_merged.setdefault(str(k), v)
    prof_cards = "".join(
        f'<div class="kv"><div class="k">{_esc(k)}</div><div class="v">{_esc(v)}</div></div>'
        for k, v in kv_merged.items()
    )

    hygiene_bar = (
        f'<div class="hygiene-bar"><strong>首步数据核查：</strong>{_esc(hygiene.get("summary_text"))}</div>'
        if hygiene.get("summary_text") else ""
    )

    # Core Manufacturing Subsidiary Factory Profiles Panel
    sub_agg = model.get("subsidiary_aggregation") if isinstance(model.get("subsidiary_aggregation"), Mapping) else {}
    sub_factories = [x for x in (model.get("subsidiary_factories") or []) if isinstance(x, Mapping)]
    sub_panel = ""
    if sub_agg.get("triggered") and sub_factories:
        sf_tr = "".join(
            f'<tr><td><strong>{_esc(x.get("entity"))}</strong><br><span class="badge">{_esc(x.get("relation"))}</span></td>'
            f'<td>{_esc(x.get("factory_scale"))}</td>'
            f'<td>{_esc(x.get("plant_area"))}</td>'
            f'<td>{_esc(x.get("production_lines"))}</td>'
            f'<td>{_esc(x.get("staff_scale"))}</td>'
            f'<td>{_esc(x.get("product_categories") or x.get("main_products"))}</td>'
            f'<td>{_esc(x.get("certs"))}</td></tr>'
            for x in sub_factories
        )
        sub_panel = (
            '<section class="card"><div class="panel-title">核心制造子公司工厂档案补充（独立主体口径）</div>'
            f'<div style="font-size:12px;color:var(--muted);margin-bottom:8px;">{_esc(sub_agg.get("trigger_reason"))}；{_esc(sub_agg.get("dedup_note"))}</div>'
            '<div style="overflow-x:auto;"><table><thead><tr><th>制造子公司主体</th><th>工厂规模</th><th>厂房面积</th><th>产线数</th><th>人员规模</th><th>主营产品/类目</th><th>体系认证</th></tr></thead>'
            f'<tbody>{sf_tr}</tbody></table></div></section>'
        )

    # Forensics panels
    l3_panels: List[str] = []
    sc_rows = list(forensics.get("capacity_sanity_checks") or [])
    if sc_rows:
        tr = "".join(
            f'<tr><td><strong>{_esc(x["dimension"])}</strong></td><td>{_esc(x["observed_values"])}</td>'
            f'<td><span class="badge">{_esc(x["audit_status"])}</span></td><td>{_esc(x["note"])}</td></tr>'
            for x in sc_rows
        )
        l3_panels.append(
            '<section class="card"><div class="panel-title">厂房/产线/人员/产品规模交叉合理性核验</div>'
            '<div style="overflow-x:auto;"><table><thead><tr><th>核验维度</th><th>观测指标</th><th>核验状态</th><th>审厂边界</th></tr></thead>'
            f'<tbody>{tr}</tbody></table></div></section>'
        )
    oem_rows = list(forensics.get("oem_odm_breakdown") or [])
    if oem_rows:
        tr = "".join(
            f'<tr><td><strong>{_esc(x["capability"])}</strong></td><td>{_esc(x["clue"])}</td><td>{_esc(x["onsite_check"])}</td></tr>'
            for x in oem_rows
        )
        l3_panels.append(
            '<section class="card"><div class="panel-title">OEM/ODM 制造能力拆解与现场验厂清单</div>'
            '<div style="overflow-x:auto;"><table><thead><tr><th>制造与品控项</th><th>公开线索</th><th>现场稽核必查动作</th></tr></thead>'
            f'<tbody>{tr}</tbody></table></div></section>'
        )

    # Chattel Mortgage / Penalties / Litigation / Qualifications (STRICTLY hidden when deep_probe_enabled=False)
    l4_panel = ""
    if deep_probe_enabled and forensics:
        f_probes = list(forensics.get("factory_probes") or [])
        if f_probes:
            fp_tr = "".join(
                f'<tr><td><strong>{_esc(x.get("name"))}</strong></td><td>{_esc(x.get("risk_score"))} / {_esc(x.get("risk_level"))}</td>'
                f'<td><strong>{_esc(x.get("chattel_mortgage_count", 0))}</strong></td><td>{_esc(x.get("penalty_count", 0))}</td>'
                f'<td>{_esc(x.get("litigation_summary"))}</td><td>{_esc(x.get("qualification_summary"))}</td>'
                f'<td>{_esc(x.get("risk_clues"))}</td></tr>'
                for x in f_probes
            )
            l4_panel = (
                f'<section class="card"><div class="panel-title">动产抵押、环保处罚、涉诉与高新资质穿透（已探测 {len(f_probes)} 家）</div>'
                '<div style="overflow-x:auto;"><table><thead><tr><th>工厂主体</th><th>风险评分/等级</th><th>动产抵押</th><th>行政处罚</th><th>诉讼画像</th><th>高新/企业资质</th><th>审厂风险提示</th></tr></thead>'
                f'<tbody>{fp_tr}</tbody></table></div></section>'
            )
        else:
            l4_panel = (
                '<section class="card"><div class="panel-title">动产抵押、环保处罚、涉诉与高新资质穿透</div>'
                f'<p style="font-size:12.5px;color:var(--muted);margin:0;">已深度穿透风控与资质记录 {_esc(fkpis.get("probed_factories", 0))} 家主体，暂未检出动产抵押、行政处罚或专项资质记录。</p></section>'
            )

    sr_rows = list(model.get("search_rows") or [])
    init_rows = "".join(
        f'<tr><td><strong>{_esc(r.get("企业名称"))}</strong></td>'
        f'<td>{_esc(r.get("主营产品") or r.get("主营产品原文"))}</td>'
        f'<td>{_esc(r.get("注册资本"))}</td>'
        f'<td>{_esc(r.get("成立日期"))}</td>'
        f'<td>{_esc(r.get("地区/地址"))}</td></tr>'
        for r in sr_rows
    ) or '<tr><td colspan="5" style="color:#64748b;">当前未返回同业检索候选记录。</td></tr>'

    topbar_sub = f"平台账期标签：{_esc(model.get('account_period_risk'))} ｜ 候选检索数：{len(sr_rows)} 家"
    if deep_probe_enabled and forensics:
        topbar_sub += f" ｜ 风险/资质穿透：{fkpis.get('probed_factories', 0)} 家（预警 {fkpis.get('chattel_or_penalty_alerts', 0)}）"

    fac_json = json.dumps({"subject": model.get("subject_name"), "rows": sr_rows}, ensure_ascii=False).replace("</", "<\\/")

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(model.get('subject_name'))} · 工厂数字名片与稽核卡片</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--amber-bg:#fef3c7;--amber-fg:#92400e;--badge:#e8f1fa;--badge-fg:#0b3768;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--amber-bg:#3b2d12;--amber-fg:#fcd34d;--badge:#1b2c48;--badge-fg:#93c5fd;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}} .topbar .sub{{font-size:12px;opacity:.85;margin-top:4px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1280px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.notice{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.hygiene-bar{{background:var(--card);border:1px solid var(--border);border-left:4px solid var(--accent);padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:16px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.kv-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:8px;}}
.kv{{border:1px solid var(--border);border-radius:6px;padding:8px 10px;}} .kv .k{{font-size:11px;color:var(--muted);}} .kv .v{{font-size:12.5px;font-weight:600;margin-top:2px;}}
.chart-grid{{display:grid;grid-template-columns:1fr;gap:16px;}}
.chart-card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.chart-canvas{{width:100%;height:300px;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}} th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;}}
@media print{{.actions{{display:none !important;}}}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <h1>{_esc(model.get('subject_name'))} · 工厂数字名片与产线认证看板</h1>
    <div class="sub">{topbar_sub}</div>
  </div>
  <div class="actions">
    <button class="btn" id="btnTheme" type="button">切换暗夜/晴空</button>
    <button class="btn" id="btnCsv" type="button">导出工厂检索 CSV</button>
    <button class="btn" onclick="window.print()" type="button">打印 / 存PDF</button>
  </div>
</header>
<main class="wrap">
  <div class="notice"><strong>验厂与口径提示：</strong>{_esc(model.get('audit_note'))}</div>
  {hygiene_bar}
  <section class="card"><div class="panel-title">产线、设备、质检与认证全景快照</div><div class="kv-grid">{prof_cards}</div></section>
  {sub_panel}
  {charts_html}
  {"".join(l3_panels)}
  {l4_panel}
  <section class="card">
    <div class="panel-title">候选工厂寻源列表（{len(sr_rows)} 条）</div>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>企业名称</th><th>主营产品线索</th><th>注册资本</th><th>成立日期</th><th>地区/地址</th></tr></thead>
        <tbody>{init_rows}</tbody>
      </table>
    </div>
  </section>
</main>
<script>
const FAC_DATA = {fac_json};
document.getElementById('btnTheme').onclick=()=>document.body.classList.toggle('theme-dark');
document.getElementById('btnCsv').onclick=()=>{{
  const head=['企业名称','主营产品','注册资本','成立日期','地区/地址'];
  const lines=[head.join(',')].concat(FAC_DATA.rows.map(r=>[r['企业名称'],r['主营产品']||r['主营产品原文'],r['注册资本'],r['成立日期'],r['地区/地址']].map(v=>'"'+String(v??'').replace(/"/g,'""')+'"').join(',')));
  const blob=new Blob(['\\uFEFF'+lines.join('\\n')],{{type:'text/csv;charset=utf-8;'}});
  const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=(FAC_DATA.subject||'工厂')+'_数字名片候选池.csv'; a.click();
}};
</script>
<script>{vendor_js}</script>
<script>
(function(){{
  if(typeof echarts==='undefined'||typeof handaasChartOption!=='function') return;
  document.querySelectorAll('.chart-frame').forEach(function(frame){{
    var el=frame.querySelector('.chart-canvas'); if(!el) return;
    try{{var spec=JSON.parse(el.getAttribute('data-spec')||'{{}}');var opt=handaasChartOption(spec);if(!opt)return;var ch=echarts.init(el,null,{{renderer:'svg'}});ch.setOption(opt);frame.setAttribute('data-chart-state','interactive');var st=frame.querySelector('.chart-status');if(st)st.textContent='交互视图已就绪';}}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    return embed_static_charts(html_doc, vendor_path)
