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

    ps = list(model.get("product_stats") or []) if extended_enabled else []
    chart_blocks: List[str] = []
    # Skip uninformative 100% single-slice "其他" donut; substitute R&D qualification type bar chart instead
    is_single_other_ps = (
        len(ps) == 1
        and "其他" in str(ps[0].get("产品类目") or "")
    )
    if extended_enabled and ps and not is_single_other_ps:
        chart_blocks.append(
            _chart_block(
                "工厂主营产品类目结构（项）",
                "pie",
                {"type": "pie", "donut": True, "data": [{"name": str(r.get("产品类目")), "value": int(r.get("数量") or 0)} for r in ps]},
            )
        )
    # Add R&D qualification charts when deep probes returned multi-page qualifications
    f_probes_all = list(forensics.get("factory_probes") or []) if (deep_probe_enabled and isinstance(forensics, Mapping)) else []
    if f_probes_all:
        fp0 = f_probes_all[0] if isinstance(f_probes_all[0], Mapping) else {}
        q_raw_list = [q for q in (fp0.get("qualifications_list") or []) if isinstance(q, Mapping)]
        if is_single_other_ps and q_raw_list:
            # Build horizontal bar chart of deduped R&D qualification types (Top 8)
            type_counts: Dict[str, int] = {}
            seen_q = set()
            for q in q_raw_list:
                qt = str(q.get("qualificationType") or q.get("type") or "").strip()
                ql = str(q.get("qualificationLevel") or q.get("level") or "").strip()
                qy = str(q.get("publishYear") or q.get("publishDate") or "").strip()[:4]
                qa = str(q.get("agency") or "").strip().replace("中华人民共和国", "")
                k = (qt, ql, qy, qa)
                if not qt or k in seen_q:
                    continue
                seen_q.add(k)
                type_counts[qt] = type_counts.get(qt, 0) + 1
            top_qt = sorted(type_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
            if top_qt:
                chart_blocks.append(
                    _chart_block(
                        f"企业研发与创新资质细分类型分布（去重 {len(seen_q)} 项）",
                        "bar",
                        {
                            "type": "bar",
                            "orient": "h",
                            "names": [k for k, _ in reversed(top_qt)],
                            "values": [v for _, v in reversed(top_qt)],
                            "unit": "项",
                        },
                    )
                )
        nat_q = int(fp0.get("national_qual_count") or 0)
        prov_q = int(fp0.get("provincial_qual_count") or 0)
        oth_q = int(fp0.get("other_qual_count") or 0)
        dedup_q = int(fp0.get("qualifications_deduped_count") or (nat_q + prov_q + oth_q))
        if (nat_q + prov_q + oth_q) > 0:
            q_data = [
                {"name": "国家级资质", "value": nat_q},
                {"name": "省级资质", "value": prov_q},
                {"name": "市级及其他", "value": oth_q},
            ]
            q_data = [x for x in q_data if x["value"] > 0]
            chart_blocks.append(
                _chart_block(
                    f"企业研发与创新资质层级结构（去重 {dedup_q} 项）",
                    "pie",
                    {"type": "pie", "donut": True, "data": q_data},
                )
            )
        # Dual-track compliance & litigation comparison bar chart
        c_enf = int(fp0.get("current_enforcement_count") or 0)
        h_enf = int(fp0.get("historical_enforcement_count") or 0)
        c_jd = int(fp0.get("current_judgment_count") or 0)
        h_jd = int(fp0.get("historical_judgment_count") or 0)
        c_mort = int(fp0.get("current_mortgage_count") or 0)
        h_mort = int(fp0.get("historical_mortgage_count") or 0)
        c_pen = int(fp0.get("current_penalty_count") or 0)
        h_pen = int(fp0.get("historical_penalty_count") or 0)
        if (c_enf + h_enf + c_jd + h_jd + c_mort + h_mort + c_pen + h_pen) > 0:
            chart_blocks.append(
                _chart_block(
                    "动产、处罚与司法涉诉时效分层（近12月当前 vs 12月前历史）",
                    "bar",
                    {
                        "type": "bar",
                        "names": ["被执行人", "裁判文书(样本)", "动产抵押", "行政处罚"],
                        "series": [
                            {"name": "当前/近12月", "data": [c_enf, c_jd, c_mort, c_pen], "color": "#dc2626"},
                            {"name": "12月前历史", "data": [h_enf, h_jd, h_mort, h_pen], "color": "#64748b"},
                        ],
                    },
                )
            )
    if not chart_blocks:
        qr = ds.get("quality_report") or {}
        cov = int(qr.get("coverage_pct") or 0)
        pop, tot = qr.get("populated_sections", 0), qr.get("total_sections", 0)
        chart_blocks.append(
            _chart_block(
                "工厂维度证据覆盖度（实际产能待实地验厂）",
                "gauge",
                {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%（{pop}/{tot} 节）"},
            )
        )
    charts_html = '<div class="chart-grid">' + "".join(chart_blocks) + "</div>"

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

    # Chattel Mortgage / Penalties / Litigation (Current vs Historical) & Multi-Page Qualifications
    l4_panel = ""
    qual_detail_panel = ""
    if deep_probe_enabled and forensics:
        f_probes = list(forensics.get("factory_probes") or [])
        if f_probes:
            fp_tr = "".join(
                f'<tr><td><strong>{_esc(x.get("name"))}</strong></td>'
                f'<td><strong>{_esc(x.get("current_mortgage_count", x.get("chattel_mortgage_count", 0)))}</strong> / {_esc(x.get("historical_mortgage_count", 0))}</td>'
                f'<td><strong>{_esc(x.get("current_penalty_count", x.get("penalty_count", 0)))}</strong> / {_esc(x.get("historical_penalty_count", 0))}</td>'
                f'<td><strong>{_esc(x.get("current_enforcement_count", 0))}</strong> / {_esc(x.get("historical_enforcement_count", x.get("executed_count", 0)))}</td>'
                f'<td>{_esc(x.get("litigation_summary"))}</td>'
                f'<td>{_esc(x.get("qualification_summary"))}</td>'
                f'<td><span class="badge">{_esc(x.get("audit_verdict") or x.get("risk_clues"))}</span></td></tr>'
                for x in f_probes
            )
            l4_panel = (
                f'<section class="card"><div class="panel-title">动产抵押、环保处罚、涉诉时效分层与高新资质核查（已核查 {len(f_probes)} 家）</div>'
                '<div style="overflow-x:auto;"><table><thead><tr><th>工厂主体</th><th>动产抵押（当前/历史）</th><th>行政处罚（近12月/历史）</th><th>被执行（近12月/历史）</th><th>诉讼画像全貌</th><th>高新/国家级省级资质</th><th>验厂合规结论</th></tr></thead>'
                f'<tbody>{fp_tr}</tbody></table></div></section>'
            )
            # Qualifications & High-Tech certs detail panel for primary entity
            p0 = f_probes[0]
            q_list = list(p0.get("qualifications_list") or [])
            hi_list = list(p0.get("hitech_certs") or [])
            q_blocks: List[str] = []
            if q_list:
                q_tr = "".join(
                    f'<tr><td><strong>{_esc(q.get("qualificationType"))}</strong></td>'
                    f'<td><span class="badge">{_esc(q.get("qualificationLevel"))}</span></td>'
                    f'<td>{_esc(q.get("qualificationClasses"))}</td>'
                    f'<td>{_esc(q.get("publishYear"))} / {_esc(q.get("publishDate"))}</td>'
                    f'<td>{_esc(q.get("agency"))}</td></tr>'
                    for q in q_list[:20]
                )
                q_note = (
                    f'共采集去重有效资质 {len(q_list)} 项（上游原始 {p0.get("qualifications_raw_total", len(q_list))} 项，国家级 {p0.get("national_qual_count", 0)} 项、省级 {p0.get("provincial_qual_count", 0)} 项；展示前 {min(len(q_list), 20)} 项，完整明细见同目录 Excel）。'
                )
                q_blocks.append(
                    f'<div style="font-size:12px;color:var(--muted);margin-bottom:8px;">{_esc(q_note)}</div>'
                    '<div style="overflow-x:auto;"><table><thead><tr><th>资质类型</th><th>级别</th><th>分类</th><th>发布年份 / 日期</th><th>认定机构</th></tr></thead>'
                    f'<tbody>{q_tr}</tbody></table></div>'
                )
            if hi_list:
                hi_tr = "".join(
                    f'<tr><td><strong>{_esc(h.get("certId"))}</strong></td>'
                    f'<td><span class="badge">{_esc(h.get("certStatus"))}</span></td>'
                    f'<td>{_esc(h.get("certPublishTime"))}</td>'
                    f'<td>{_esc(h.get("certExpireTime"))}</td>'
                    f'<td>{_esc(h.get("certAuthority"))}</td></tr>'
                    for h in hi_list[:10]
                )
                q_blocks.append(
                    '<div style="font-size:12.5px;font-weight:700;color:var(--navy);margin:12px 0 6px;">高新技术企业认定证书历史与有效状态</div>'
                    '<div style="overflow-x:auto;"><table><thead><tr><th>证书编号</th><th>证书状态</th><th>颁证日期</th><th>截止日期</th><th>认定机构</th></tr></thead>'
                    f'<tbody>{hi_tr}</tbody></table></div>'
                )
            if q_blocks:
                qual_detail_panel = (
                    '<section class="card"><div class="panel-title">研发创新资质与高新技术企业证书明细（多页全量核查）</div>'
                    + "".join(q_blocks)
                    + '</section>'
                )
        else:
            l4_panel = (
                '<section class="card"><div class="panel-title">动产抵押、环保处罚、涉诉与高新资质核查</div>'
                f'<p style="font-size:12.5px;color:var(--muted);margin:0;">已核查处罚、司法及资质记录 {_esc(fkpis.get("probed_factories", 0))} 家主体，暂未检出动产抵押、行政处罚或专项资质记录。</p></section>'
            )

    sr_rows = list(model.get("search_rows") or []) if extended_enabled else []
    search_panel = ""
    if sr_rows:
        init_rows = "".join(
            f'<tr><td><strong>{_esc(r.get("企业名称"))}</strong></td>'
            f'<td>{_esc(r.get("主营产品") or r.get("主营产品原文"))}</td>'
            f'<td>{_esc(r.get("注册资本"))}</td>'
            f'<td>{_esc(r.get("成立日期"))}</td>'
            f'<td>{_esc(r.get("地区/地址"))}</td></tr>'
            for r in sr_rows
        )
        search_panel = (
            f'<section class="card"><div class="panel-title">候选工厂寻源列表（{len(sr_rows)} 条）</div>'
            '<div style="overflow-x:auto;"><table>'
            '<thead><tr><th>企业名称</th><th>主营产品线索</th><th>注册资本</th><th>成立日期</th><th>地区/地址</th></tr></thead>'
            f'<tbody>{init_rows}</tbody></table></div></section>'
        )

    topbar_sub = f"平台账期标签：{_esc(model.get('account_period_risk'))}"
    if sr_rows:
        topbar_sub += f" ｜ 候选检索数：{len(sr_rows)} 家"
    if deep_probe_enabled and forensics:
        topbar_sub += f" ｜ 风险/资质核查：{fkpis.get('probed_factories', 0)} 家（当前风险预警 {fkpis.get('chattel_or_penalty_alerts', 0)}）"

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
  {qual_detail_panel}
  {search_panel}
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
