#!/usr/bin/env python3
"""V3 Step 2 — Compile data.json (+ optional ai_insights.json) into final V3 deliverables.

Final V3 confirmed deliverables for `factory-insight-skill` (all scenarios):
  1. Institutional Editable Word Report (.docx) with 2x Retina embedded charts & colored Data Insights
  2. Clean structured data.json

Retired formats (.html / .xlsx / .md / .pdf) are never emitted and any stale copies in out_dir are purged.
Automatically executes `verify_gate.py` at completion.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Set

from common import REPORT_TYPE, json_dumps, print_json
from v2_visual_kit import sanitize_scope_copy
from verify_gate import verify_directory

_KEEP_EXTS: Set[str] = {".docx", ".json"}
_RETIRED_EXTS: Set[str] = {".html", ".xlsx", ".md", ".pdf", ".pptx"}


def _purge_retired_files(out_dir: pathlib.Path, *, keep_exts: Set[str] = _KEEP_EXTS, purge_stale_docx: bool = False) -> None:
    """Remove all retired deliverable formats (and optional stale .docx before fresh build) in out_dir."""
    if not out_dir.exists():
        return
    for p in list(out_dir.iterdir()):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if p.name in ("report.html", "report.md"):
            p.unlink(missing_ok=True)
        elif ext in _RETIRED_EXTS or ext not in keep_exts:
            if p.name != "data.json":
                p.unlink(missing_ok=True)
        elif purge_stale_docx and ext == ".docx":
            p.unlink(missing_ok=True)


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "企业分析")[:40]


def _merge_ai_insights(payload: Dict[str, Any], insights: Mapping[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(payload)
    if isinstance(insights, Mapping) and isinstance(insights.get("data_insights"), list) and insights.get("data_insights"):
        out["data_insights"] = list(insights["data_insights"])
        out["data_insights_source"] = "ai_override"
    ds = out.setdefault("data_source", {})
    exec_hl = insights.get("executive_highlights")
    if isinstance(exec_hl, list) and exec_hl:
        out["executive_highlights"] = [dict(c) for c in exec_hl if isinstance(c, Mapping) and c.get("body")][:4]
    if isinstance(insights.get("executive_summary"), list) and insights["executive_summary"]:
        out["executive_summary"] = [str(x) for x in insights["executive_summary"] if str(x).strip()]
    if isinstance(insights.get("insights"), list) and insights["insights"]:
        out["insights"] = [dict(x) for x in insights["insights"] if isinstance(x, Mapping)]
    if insights.get("summary"):
        out["summary"] = str(insights["summary"])
    ds["ai_insights_applied"] = True
    ds["ai_insights_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return out


_LEGACY_REPORT_COPY = (
    ('司法与涉诉风险时效双轨明细（当前近12月 vs 12月前历史）', '当前及历史司法记录明细'),
    ('当前近12月 vs 历史双轨切分', '按当前有效、近12个月新增与历史记录分别列示'),
    ('近12月 vs 历史合规双轨', '近期及历史合规记录'),
    ('司法与涉诉风险时效双轨明细', '当前及历史司法记录明细'),
    ('当前风险 · 历史风险双轨', '当前与历史记录'),
    ('资质认证与时效风控明细', '资质及合规核查明细'),
    ('时效风控与资质核查', '处罚、司法及资质核查'),
    ('风险时效双轨切分', '风险记录的时间范围'),
    ('核心横向对标研判', '主要对比结果'),
    ('核心决策研判摘要', '主要发现'),
    ('风控与资质记录', '处罚、司法及资质记录'),
    ('核心对标研判', '主要对比结果'),
    ('核心寻源研判', '寻源摘要'),
    ('综合信用研判', '司法记录核查结果'),
    ('当前风险研判', '当前风险核查结果'),
    ('核心决策研判', '主要发现'),
    ('时效风控', '近期及历史合规记录'),
    ('产能研判', '产能核查'),
    ('研判维度', '核查事项'),
    ('综合研判', '核查结果'),
    ('核心研判', '主要发现'),
    ('研判说明', '核查说明'),
    ("整体稳健 · 局部关注（无近12月抵押/处罚/失信红线，仅存一般商事涉诉动态）",
     "近12个月未查得抵押、处罚或失信记录，查得一般商事涉诉记录"),
    ('高风险关注（存在当前存续或近12月实质红线风险）', '已查得当前或近12个月的高风险记录'),
    ('（高危红线）', ''),
    ('绿灯 · 优先入库', '建议优先入库'),
    ('黄灯 · 合规复核', '合规事项待复核'),
    ('黄灯 · 补证复核', '补证后复核'),
    ('黄灯 · 试产备选', '备选试产'),
    ('黄灯 · 常规核验', '列入常规复核'),
    ('红灯 · 暂缓准入', '暂缓准入'),
    ('绿灯优先入库', '建议优先入库'),
    ('黄灯复核', '审核待定'),
    ('红灯拦截', '暂缓准入'),
    ('近12月实质红线风险', '近期处罚、抵押及当前失信、限高'),
    ('近12月无抵押/处罚/被执行红线，且制造体量与资质认证齐全', '现有资料符合初筛评分条件，未查得当前失信、限高或近12个月处罚、抵押、被执行记录'),
    ('部分注册资本过亿但未披露体系认证或研发资质的主体已标为黄灯，建议现场验厂重点核验医疗器械生产许可证与原件证书。', '部分注册资本超过1亿元的企业未查得相关认证或研发资质。现场审核时应查验医疗器械生产许可证及相关证书原件。'),
    ('综合得分与红黄绿灯口径：100分制评分（产能30+产品20+资质30+合规20）为基于公开字段计算的推算初筛分值，用于快速排序与排雷，不得替代现场验厂、样品测试及三类/二类器械生产许可证原件核验。', '初筛按公开资料评分，满分100分（产能30分、产品20分、资质30分、合规20分）。入库前还应完成现场验厂、样品测试和二类或三类医疗器械生产许可证原件核验。'),
    ('时效风险分层：所有处罚、动产抵押与涉诉均按「当前存续/近12个月」与「12个月前/已注销」双轨切分，避免历史陈案误杀当前经营清洁的优质制造厂。', '处罚、动产抵押和涉诉记录依生效状态及时间列示，区分当前有效、近12个月新增与更早或已注销的记录。'),
    ('线上数字名片用于高效初筛与异常排雷，正式导入核心物料前建议结合样品测试与实地审核。', '公开生产资料用于选取候选工厂。核心物料正式采购前建议完成样品测试和实地审核。'),
    ('信用红线', '失信与限制高消费'),
)


def _scrub_user_copy(obj: Any, *, key: str = "") -> Any:
    if key in (
        "mcp_server", "mcp_servers", "server", "server_name", "server_dir",
        "tool", "tools", "analysis_mode", "keywordType", "schema_version", "gate",
        "report_type", "domain", "kind", "path", "url",
    ):
        return obj
    if key == "products" and isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, str):
        # Captions and report text are updated without rewriting company names or raw records.
        if key not in ("name", "enterprise", "matchKeyword", "match_raw", "buyer", "short_name", "entity_a", "entity_b", "path"):
            for old, new in _LEGACY_REPORT_COPY:
                obj = obj.replace(old, new)
        return sanitize_scope_copy(obj)
    if isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub_user_copy(v, key=str(k)) for k, v in obj.items()}
    return obj


def _clean_factory_address(addr: Any) -> str:
    """Remove duplicated leading province/city prefixes from upstream raw factory address strings."""
    s = re.sub(r"\s+", " ", str(addr or "").strip())
    if not s or s == "-":
        return "-"
    # Collapse repeated "广东珠海市广东 珠海市 珠海前山..." -> "广东省珠海市前山..."
    m = re.match(r"^(广东|江苏|浙江|山东|福建|四川|湖北|湖南|河南|河北|安徽|江西|辽宁|陕西|重庆|北京|上海|天津)(省|市)?\s*([^\s省市]{1,6}市)?\s*", s)
    if m:
        prov = m.group(1)
        city = (m.group(3) or "").strip()
        rest = s
        # Repeatedly strip duplicate province/city prefixes from the front
        for _ in range(4):
            prev = rest
            rest = re.sub(rf"^{re.escape(prov)}(?:省|市)?\s*", "", rest)
            if city:
                c_stem = city[:-1] if city.endswith("市") else city
                rest = re.sub(rf"^{re.escape(c_stem)}市?\s*", "", rest)
            if rest == prev:
                break
        if rest and len(rest) >= 4:
            if prov in ("北京", "上海", "天津", "重庆"):
                return f"{prov}市{rest}"
            return f"{prov}省{city}{rest}" if city else f"{prov}省{rest}"
    return s


def _strip_empty_factory_kv(text: str, mp_cnt: Any = None) -> str:
    """Replace stale 主营产品数：- / omit missing 产线数：- placeholders cleanly."""
    if not text:
        return text
    s = str(text)
    if mp_cnt not in (None, "", 0, "0"):
        s = s.replace("主营产品数：-", f"主营产品数：{mp_cnt} 项")
    s = s.replace("产线数：-（具体设备型号未披露）", "具体设备型号与产线数未披露")
    s = re.sub(
        r"(?:^|[｜|]\s*)(?:产线数|主营产品数|厂房面积|工厂规模|人员规模|产值/营收)[：:]\s*-(?=\s*(?:[｜|；;，,。]|$))",
        "",
        s,
    )
    s = re.sub(r"([：:]\s*)(?:[｜|]\s*)+", r"\1", s)
    s = re.sub(r"\s*[｜|]\s*[｜|]\s*", " ｜ ", s)
    s = re.sub(r"^[｜|\s]+", "", s)
    s = re.sub(r"\s*[｜|]\s*(?=[；;，,。]|$)", "", s)
    return s.strip()


def _normalize_factory_bundle(out: Dict[str, Any]) -> None:
    """Fix stale cross-field contradictions (e.g. 主营产品数：-, 产线数：-), duplicated addresses & legacy pagination text."""
    ca = out.get("core_analysis") if isinstance(out.get("core_analysis"), dict) else {}
    mp_cnt = ca.get("main_product_count")
    fp = ca.get("factory_profile") if isinstance(ca.get("factory_profile"), dict) else None
    if fp and fp.get("工厂地址"):
        fp["工厂地址"] = _clean_factory_address(fp["工厂地址"])
    ff = ca.get("factory_forensics") if isinstance(ca.get("factory_forensics"), dict) else None
    if ff:
        for sc in ff.get("capacity_sanity_checks") or []:
            if isinstance(sc, dict) and isinstance(sc.get("observed_values"), str):
                sc["observed_values"] = _strip_empty_factory_kv(sc["observed_values"], mp_cnt)
        for oem in ff.get("oem_odm_breakdown") or []:
            if isinstance(oem, dict) and isinstance(oem.get("clue"), str):
                oem["clue"] = _strip_empty_factory_kv(oem["clue"], mp_cnt)
        for syn in ff.get("synthesized_conclusions") or []:
            if isinstance(syn, dict):
                for sk in ("headline", "summary_line", "evidence"):
                    if isinstance(syn.get(sk), str):
                        syn[sk] = _strip_empty_factory_kv(syn[sk], mp_cnt)
        # Canonicalize & deduplicate qualifications_list so KPI, tables, insights, 图1 and 图2 share 100% identical counts
        for fp_item in ff.get("factory_probes") or []:
            if not isinstance(fp_item, dict):
                continue
            q_raw = fp_item.get("qualifications_list")
            if isinstance(q_raw, list) and q_raw:
                seen_q = set()
                deduped = []
                for q in q_raw:
                    if not isinstance(q, dict):
                        continue
                    qt = str(q.get("qualificationType") or q.get("type") or "").strip()
                    ql = str(q.get("qualificationLevel") or q.get("level") or "").strip()
                    qy = str(q.get("publishYear") or q.get("year") or q.get("publishDate") or "").strip()[:4]
                    qa = str(q.get("agency") or "").strip().replace("中华人民共和国", "").replace(" ", "")
                    k = (qt, ql, qy, qa)
                    if not qt or k in seen_q:
                        continue
                    seen_q.add(k)
                    deduped.append(q)
                old_cnt = int(fp_item.get("qualifications_deduped_count") or len(q_raw))
                old_nat = int(fp_item.get("national_qual_count") or 0)
                old_prov = int(fp_item.get("provincial_qual_count") or 0)
                new_cnt = len(deduped)
                new_nat = sum(1 for q in deduped if "国家" in str(q.get("qualificationLevel") or q.get("level") or ""))
                new_prov = sum(1 for q in deduped if "省" in str(q.get("qualificationLevel") or q.get("level") or ""))
                new_oth = max(0, new_cnt - new_nat - new_prov)
                fp_item["qualifications_list"] = deduped
                fp_item["qualifications_deduped_count"] = new_cnt
                fp_item["national_qual_count"] = new_nat
                fp_item["provincial_qual_count"] = new_prov
                fp_item["other_qual_count"] = new_oth
                if new_cnt != old_cnt:
                    # Sync metrics & insights text to exact canonical deduped counts
                    for m_it in out.get("metrics") or []:
                        if isinstance(m_it, dict) and "研发资质" in str(m_it.get("label") or ""):
                            m_it["value"] = f"{new_cnt} 项"
                            raw_t = fp_item.get("qualifications_raw_total") or old_cnt
                            m_it["hint"] = f"国家级 {new_nat} 项 / 省级 {new_prov} 项（原始 {raw_t} 项）"
                    for ins_it in out.get("insights") or []:
                        if isinstance(ins_it, dict) and isinstance(ins_it.get("evidence"), str):
                            ins_it["evidence"] = (
                                ins_it["evidence"]
                                .replace(f"企业资质 {old_cnt} 项（国家级 {old_nat} 项）", f"企业资质 {new_cnt} 项（国家级 {new_nat} 项）")
                                .replace(f"企业资质 {old_cnt} 项", f"企业资质 {new_cnt} 项")
                            )
    # Clean raw table-dump insights & stale empty KV placeholders across executive_summary, conclusions & insights
    if isinstance(out.get("executive_summary"), list):
        out["executive_summary"] = [
            _strip_empty_factory_kv(x, mp_cnt) if isinstance(x, str) else x
            for x in out["executive_summary"]
        ]
    conc_obj = ca.get("conclusions") if isinstance(ca.get("conclusions"), dict) else None
    if conc_obj and isinstance(conc_obj.get("items"), list):
        for cit in conc_obj["items"]:
            if not isinstance(cit, dict):
                continue
            for ck in ("headline", "summary_line", "evidence"):
                if isinstance(cit.get(ck), str):
                    cit[ck] = _strip_empty_factory_kv(cit[ck], mp_cnt)
    if isinstance(out.get("insights"), list):
        for it in out["insights"]:
            if not isinstance(it, dict):
                continue
            for k in ("evidence", "interpretation"):
                v = it.get(k)
                if not isinstance(v, str):
                    continue
                v = _strip_empty_factory_kv(v, mp_cnt)
                # Rewrite awkward raw-table insight 02 on single-enterprise product category
                if "单一“其他”类目（已从简介补提细分品）：" in v:
                    v = re.sub(
                        r"单一“其他”类目（已从简介补提细分品）：主营产品数：([^｜]+)｜\s*已分类类目合计：(\d+)（\d+\s*类）\s*｜\s*简介补提产品线索：([^；。]+)",
                        r"公开登记主营产品共 \1，其中平台细分类目仅归集 \2 项且落入「其他」兜底，经工厂简介交叉核验核心产线覆盖\3",
                        v,
                    )
                if "平台类目落入「其他」兜底时，已基于工厂简介提取细分产品线索（仅供寻源初筛，须索要完整产品型录与 BOM 清单）" in v:
                    v = v.replace(
                        "平台类目落入「其他」兜底时，已基于工厂简介提取细分产品线索（仅供寻源初筛，须索要完整产品型录与 BOM 清单）",
                        "平台细分类目归入「其他」兜底，已结合企业工厂简介补提核心细分产品方向",
                    )
                it[k] = v
    # Clean legacy pagination text & normalize attention_text line breaks across sourcing/compare models
    for mkey in ("factory_sourcing", "factory_compare"):
        mobj = ca.get(mkey) if isinstance(ca.get(mkey), dict) else None
        if not mobj:
            continue
        cf = mobj.get("caliber_formal") if isinstance(mobj.get("caliber_formal"), dict) else None
        if cf:
            pts = [
                str(pt).replace("；如需扩大备选池可调整分页与深审数量", "").strip()
                for pt in (cf.get("attention_points") or [])
                if str(pt).strip()
            ]
            if pts:
                cf["attention_points"] = pts
                cf["attention_text"] = "\n".join(f"{i}. {pt}" for i, pt in enumerate(pts, start=1))
            elif isinstance(cf.get("attention_text"), str):
                cf["attention_text"] = cf["attention_text"].replace("；如需扩大备选池可调整分页与深审数量", "")


def _clean_v2_bundle(payload: Mapping[str, Any]) -> Dict[str, Any]:
    out = _scrub_user_copy(copy.deepcopy(dict(payload)))
    out["schema_version"] = "v3"
    ds = out.setdefault("data_source", {})
    ds.pop("semantic_review", None)
    for k in ("abstract", "summary"):
        if out.get(k):
            out[k] = sanitize_scope_copy(out[k])
    if isinstance(out.get("executive_summary"), list):
        out["executive_summary"] = [sanitize_scope_copy(x) for x in out["executive_summary"]]
    if isinstance(out.get("caliber"), dict) and out["caliber"].get("limit"):
        out["caliber"]["limit"] = sanitize_scope_copy(out["caliber"]["limit"])
    _normalize_factory_bundle(out)
    return out


def _prune_disabled_modules_offline(bundle: Dict[str, Any]) -> None:
    """Enforce switch-level pruning when recompiling data.json offline via build_deliverables.py."""
    core = bundle.setdefault("core_analysis", {})
    ds = bundle.setdefault("data_source", {})
    enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), Mapping) else {}
    scen_mode = str(ds.get("scenario_mode") or core.get("scenario_mode") or "enterprise").strip().lower()

    if scen_mode == "sourcing":
        m = core.get("factory_sourcing") if isinstance(core.get("factory_sourcing"), dict) else None
        if m is None:
            return
        deep_on = bool(enabled.get("deep_probe_enabled", bool(m.get("audited_shortlist"))))
        if not deep_on:
            m["audited_shortlist"] = []
            m["audited_count"] = 0
            m["risk_dual_track"] = {}
            core.pop("audited_shortlist", None)
            core.pop("risk_dual_track", None)
            bundle.pop("risk_dual_track", None)
            charts = m.get("charts") if isinstance(m.get("charts"), dict) else {}
            charts.pop("shortlist_score_bar", None)
            charts.pop("qual_prod_bar", None)
            pool_cnt = int(m.get("pool_count") or len(m.get("pool_ledger") or []))
            region_label = str(m.get("region_label") or "")
            product = str(m.get("product") or "")
            kpis = m.get("kpis") if isinstance(m.get("kpis"), dict) else {}
            if kpis:
                kpis["audited_count"] = 0
                kpis["green_count"] = 0
                kpis["yellow_count"] = 0
                kpis["red_count"] = 0
                kpis["hitech_valid_count"] = 0
                kpis["iso_cert_count"] = 0
            # Rebuild clean pool-only caliber, highlights, insights & metrics
            data_scope = (
                f"本次区域 OEM/ODM 寻源针对「{region_label}」地区「{product}」，"
                f"本次纳入 {pool_cnt} 家构建区域产业带、成立年限与注册资本结构画像。"
            )
            ref_basis = "基于公开工厂名录检索记录进行区域产业带分布、成立年限与注册资本结构分析。"
            attn_pts = [
                f"产业带、年限和资本统计以本次纳入的 {pool_cnt} 家样本池为限。",
                "地市分布说明：候选检索列表未逐条返回工厂详细地址，样本池地市分布按企业注册字号归属地市推算。",
                "公开工厂检索结果仅供寻源初筛与名录排摸，正式确定合作前须核验生产许可、样品测试与现场验厂。",
            ]
            m["caliber_formal"] = {
                "data_scope": data_scope,
                "reference_basis": ref_basis,
                "attention_points": attn_pts,
                "attention_text": "\n".join(f"{i}. {pt}" for i, pt in enumerate(attn_pts, start=1)),
            }
            bundle["abstract"] = data_scope
            bundle["summary"] = data_scope
            cal = bundle.get("caliber")
            if isinstance(cal, dict):
                cal["data_scope"] = data_scope
                cal["reference_basis"] = ref_basis
                cal["products"] = ["工厂检索"]
                cal["limit"] = m["caliber_formal"]["attention_text"]
            pool_card = {
                "tone": "navy",
                "tag": "候选池核查",
                "title": f"已归集 {pool_cnt} 家区域候选工厂样本",
                "body": f"本次取得「{region_label}」的「{product}」候选样本 {pool_cnt} 家，已统计产业带地市分布、成立年限与注册资本结构，后续可按需选取重点工厂开展实地核查。",
            }
            kept_cards = [
                c for c in (m.get("executive_highlights") or [])
                if isinstance(c, Mapping) and str(c.get("tag") or "") == "产业带与成熟度"
            ]
            new_cards = [pool_card] + kept_cards[:1]
            m["executive_highlights"] = new_cards
            bundle["executive_highlights"] = new_cards
            bundle["executive_summary"] = [f"【{c['tag']}】{c['title']}：{c['body']}" for c in new_cards]
            bundle["insights"] = [
                {"feature": c["title"], "evidence": c["tag"], "interpretation": c["body"]}
                for c in new_cards
            ]
            bundle["metrics"] = [
                {"label": "纳入样本池规模", "value": f"{pool_cnt} 家", "hint": "用于区域产业带、成立年限与注册资本结构统计"},
                {"label": "头部集聚地市", "value": f"{kpis.get('top_city', '-')}（约 {kpis.get('top_city_pct', 0)}%）", "hint": "按企业注册字号地市推算"},
                {"label": "10年以上成熟厂占比", "value": f"约 {kpis.get('mature_10y_pct', 0)}%", "hint": f"注册资本 1000 万元以上占约 {kpis.get('cap_1000w_pct', 0)}%"},
            ]
            ds["products"] = [p for p in (ds.get("products") or []) if isinstance(p, Mapping) and p.get("name") == "工厂检索"]
            if isinstance(core.get("sections"), list):
                core["sections"] = [
                    s for s in core["sections"]
                    if not (isinstance(s, Mapping) and s.get("key") in ("audited_shortlist", "risk_dual_track"))
                ]
        return

    if scen_mode == "compare":
        return

    forensics = core.get("factory_forensics") if isinstance(core.get("factory_forensics"), dict) else None
    ext_on = bool(enabled.get("extended_enabled", forensics.get("extended_enabled", True) if forensics else True))
    deep_on = bool(enabled.get("deep_probe_enabled", forensics.get("deep_probe_enabled", True) if forensics else True))
    include_subs = bool(enabled.get("include_subsidiaries", bool((core.get("subsidiary_aggregation") or {}).get("triggered"))))

    if not ext_on:
        core.pop("factory_info_ext", None)
        core["product_stats"] = []
        core["search_records"] = []
        core["main_product_count"] = None
        core["product_category_total"] = None
        bundle["representative_records"] = []
        if isinstance(core.get("sections"), list):
            core["sections"] = [
                s for s in core["sections"]
                if not (isinstance(s, Mapping) and s.get("key") in ("product_stats", "search_records"))
            ]
        ds["products"] = [
            p for p in (ds.get("products") or [])
            if not (isinstance(p, Mapping) and p.get("name") in ("工厂产品统计", "工厂扩展信息"))
        ]
        if isinstance(bundle.get("metrics"), list):
            bundle["metrics"] = [
                m for m in bundle["metrics"]
                if not (isinstance(m, Mapping) and str(m.get("label") or "") in ("主营产品数", "服务品牌数", "产品类目数", "主营类目"))
            ]
        cal = bundle.get("caliber")
        if isinstance(cal, dict):
            if isinstance(cal.get("products"), list):
                cal["products"] = [p for p in cal["products"] if "产品类目统计" not in str(p)]
            if isinstance(cal.get("data_scope"), str):
                cal["data_scope"] = cal["data_scope"].replace("、工厂产品类目统计", "").replace("工厂产品类目统计、", "").replace("工厂产品类目统计", "")
            if isinstance(cal.get("match_type"), str):
                cal["match_type"] = re.sub(r"；工厂检索支持[^；。]*", "", cal["match_type"])
        for tk in ("abstract", "summary"):
            if isinstance(bundle.get(tk), str):
                bundle[tk] = bundle[tk].replace("、产品类目统计", "").replace("产品类目统计、", "").replace("产品类目统计", "")

    if not deep_on:
        bundle.pop("risk_dual_track", None)
        core.pop("risk_dual_track", None)
        if isinstance(bundle.get("metrics"), list):
            bundle["metrics"] = [
                m for m in bundle["metrics"]
                if not (isinstance(m, Mapping) and any(k in str(m.get("label") or "") for k in ("研发资质", "高新技术", "被执行", "动产抵押", "行政处罚")))
            ]

    if not include_subs and not (core.get("subsidiary_aggregation") or {}).get("triggered"):
        core.pop("subsidiary_factory_profiles", None)
        core.pop("subsidiary_aggregation", None)

    from factory_audit_model import build_factory_audit_model
    core["factory_audit"] = build_factory_audit_model(bundle, dry_run=bool(ds.get("dry_run")))

    if forensics is not None:
        forensics["extended_enabled"] = ext_on
        forensics["deep_probe_enabled"] = deep_on
        if not ext_on:
            forensics["peer_regional_benchmark"] = []
            forensics["capacity_sanity_checks"] = [
                sc for sc in (forensics.get("capacity_sanity_checks") or [])
                if not (isinstance(sc, Mapping) and ("类目" in str(sc.get("dimension") or "") or "主营产品" in str(sc.get("dimension") or "")))
            ]
            if isinstance(forensics.get("summary_kpis"), dict):
                forensics["summary_kpis"]["peer_sample_count"] = 0
                forensics["summary_kpis"]["sanity_check_count"] = len(forensics["capacity_sanity_checks"])
            if isinstance(forensics.get("methodology"), str):
                forensics["methodology"] = (
                    forensics["methodology"]
                    .replace("/产品", "")
                    .replace("与同业对照", "")
                )
        if not deep_on:
            forensics["factory_probes"] = []
            forensics["probe_errors"] = []
            if isinstance(forensics.get("summary_kpis"), dict):
                forensics["summary_kpis"]["probed_factories"] = 0
                forensics["summary_kpis"]["chattel_or_penalty_alerts"] = 0
            for oem in forensics.get("oem_odm_breakdown") or []:
                if isinstance(oem, dict) and isinstance(oem.get("onsite_check"), str) and "动产抵押" in oem["onsite_check"]:
                    oem["onsite_check"] = "核对关键设备铭牌、折旧年限与实际产权归属"
            if isinstance(forensics.get("methodology"), str):
                forensics["methodology"] = re.sub(r"，并同步核查[^。]*", "", forensics["methodology"])
        if not ext_on or not deep_on:
            def _keep_txt(txt: str) -> bool:
                if not deep_on and any(k in txt for k in ("动产抵押", "行政处罚", "高新技术企业", "研发资质", "被执行", "失信", "限高", "司法")):
                    return False
                if not ext_on and any(k in txt for k in ("类目统计", "产品类目", "主营产品数", "服务品牌", "同业候选", "同业对照")):
                    return False
                return True
            forensics["synthesized_conclusions"] = [
                c for c in (forensics.get("synthesized_conclusions") or [])
                if isinstance(c, Mapping) and _keep_txt(f"{c.get('layer', '')} {c.get('headline', '')} {c.get('evidence', '')}")
            ]
            bundle["executive_summary"] = [x for x in (bundle.get("executive_summary") or []) if _keep_txt(str(x))]
            bundle["insights"] = [
                i for i in (bundle.get("insights") or [])
                if isinstance(i, Mapping) and _keep_txt(f"{i.get('feature', '')} {i.get('evidence', '')} {i.get('interpretation', '')}")
            ]
    if isinstance(core.get("sections"), list):
        tot = len(core["sections"])
        pop = sum(1 for s in core["sections"] if isinstance(s, Mapping) and core.get(s.get("key")) not in (None, "", [], {}))
        ds["quality_report"] = {
            "total_sections": tot,
            "populated_sections": pop,
            "empty_sections": tot - pop,
            "coverage_pct": round(pop / max(1, tot) * 100),
        }


def compile_deliverables(
    payload: Mapping[str, Any],
    output_dir: pathlib.Path,
    *,
    ai_insights: Optional[Mapping[str, Any]] = None,
    emit_pdf: bool = False,
) -> Dict[str, Any]:
    _ = emit_pdf  # Retained strictly for CLI/caller backward compatibility; PDF is retired in V3.
    _ndg_dir = str(pathlib.Path(__file__).resolve().parent)
    if _ndg_dir not in sys.path:
        sys.path.insert(0, _ndg_dir)
    from no_data_guard import abort_if_no_data as _abort_if_no_data
    _abort_if_no_data(payload, domain_slug="factory-insight-skill", domain_label="制造业工厂与产能寻源")

    out_dir = pathlib.Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    _purge_retired_files(out_dir, keep_exts=_KEEP_EXTS, purge_stale_docx=True)

    bundle = _clean_v2_bundle(payload)
    if not bundle.get("report_type") and not bundle.get("domain"):
        bundle["report_type"] = REPORT_TYPE
    if isinstance(ai_insights, Mapping) and ai_insights:
        bundle = _merge_ai_insights(bundle, ai_insights)

    _prune_disabled_modules_offline(bundle)

    from report_evidence import enrich_report
    enrich_report(bundle, "factory-insight")

    from data_insights_engine import build_data_insights as _build_di
    bundle["data_insights"] = _build_di(bundle)

    import compose_report as _domain_entry
    raw_deliverables = list(_domain_entry.generate_deliverables(bundle, out_dir) or [])

    _purge_retired_files(out_dir, keep_exts=_KEEP_EXTS, purge_stale_docx=False)
    deliverables: List[Dict[str, str]] = [
        d for d in raw_deliverables
        if str(d.get("path") or "").lower().endswith(".docx") and pathlib.Path(str(d.get("path") or "")).is_file()
    ]

    data_path = out_dir / "data.json"
    deliverables.append({"kind": "data_json", "title": "结构化分析数据包", "path": str(data_path)})
    bundle["deliverables"] = deliverables
    data_path.write_text(json_dumps(bundle, pretty=True), encoding="utf-8")

    from report_layout_flow import apply_institutional_docx_flow as _apply_docx_flow
    for _dx_p in sorted(out_dir.glob("*.docx")):
        if _dx_p.is_file() and not _dx_p.name.startswith("~$"):
            _apply_docx_flow(_dx_p, bundle)

    _purge_retired_files(out_dir, keep_exts=_KEEP_EXTS, purge_stale_docx=False)
    gate = verify_directory(out_dir)
    return {
        "ok": gate["ok"],
        "output_dir": str(out_dir),
        "ai_insights_applied": bool((bundle.get("data_source") or {}).get("ai_insights_applied")),
        "deliverables": deliverables,
        "verify_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="V3 Step 2: Compile data.json (+ optional ai_insights.json) into Word (.docx) + data.json.")
    parser.add_argument("--input", required=True, help="Input data.json path")
    parser.add_argument("--insights", help="Optional ai_insights.json from host AI agent")
    parser.add_argument("--output-dir", required=True, help="Output directory")
    parser.add_argument("--pdf", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    payload = json.loads(pathlib.Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    ai_ins = json.loads(pathlib.Path(args.insights).expanduser().resolve().read_text(encoding="utf-8")) if args.insights else None
    res = compile_deliverables(payload, pathlib.Path(args.output_dir), ai_insights=ai_ins, emit_pdf=args.pdf)
    print_json(res)
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
