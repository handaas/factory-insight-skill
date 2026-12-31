#!/usr/bin/env python3
"""V3 Step 3 — Deliverable Quality Gate for `factory-insight-skill` (Word .docx + data.json only)."""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any, Dict, List

from report_layout_flow import has_ordered_insight_copy

_VISIBLE_MCP_RE = re.compile(r"(?:\bMCP\b|[a-z]+(?:-[a-z]+)*-mcp-server)", re.I)

_VISIBLE_SKILL_META_RE = re.compile(
    r"(?:智能模式识别|当前自动启用|自动路由依据|识别依据：自动识别"
    r"|\b[a-z]+(?:-[a-z]+)+-skill\b|本\s*Skill|专项\s*Skill"
    r"|--max-pages|--deep-probe|--sweep-top|china-geo\.json|无外链\s*CDN|回归审查工具"
    r"|公开接口(?:返回|不返回|不覆盖|原始)|接口返回|上游接口|未调用[^\n，。；]{0,16}接口"
    r"|扩展接口|静态接口记录|登记接口返回|名录接口)",
    re.I,
)

_DRY_BODY_BADGE_RE = re.compile(
    r"(?:【样例(?:演练)?[^】]*】|[（(]样例(?:演练|数据)?[）)]|[（(]离线样例[^）)]*[）)]|\[样例\])"
)

_DISABLED_DEEP_ENT_PHRASES = (
    "动产抵押", "行政处罚", "高新技术企业", "研发资质", "司法记录", "被执行",
    "资质及合规核查明细", "处罚、司法及资质核查", "环保处罚", "近12月/历史合规",
)
_DISABLED_EXT_ENT_PHRASES = (
    "产品类目统计", "主营产品类目结构", "候选工厂与区域对照", "同业候选地区分布",
    "同业对照", "候选工厂寻源列表", "工厂产品类目", "工厂检索候选",
)
_DISABLED_DEEP_SOURCING_PHRASES = (
    "动产抵押", "行政处罚", "高新技术企业", "研发资质",
    "资质及合规核查明细", "深度审厂评分短名单", "建议优先入库", "近12月合规",
)

_VISIBLE_TIER_LEAK_RE = re.compile(
    r"(?:(?:穿透|核验|核查|投资|股东|关联|风控|传导|取证)\s*[（(]L[1-4][)）]"
    r"|(?<![A-Za-z0-9/-])L[34](?![店层楼号铺室区座馆期门])(?=[\u4e00-\u9fff]{2}))"
)

FORBIDDEN_PHRASES = (
    "MCP 回数质检与清洗",
    "回数质检与清洗",
    "MCP回数质检与清洗",
    "数据问题发现以及处理方式",
    "不能据此推断总体",
    "明细含未完整采集的来源",
    "数据草稿（待AI语义审校）",
    "严禁将样本金额",
    "V2 旗舰",
    "旗舰出版级",
    "出版级",
    "作战驾驶舱",
    "按需模块直隐",
    "未选即直隐",
    "零空壳",
    "严禁甩锅",
    "草稿黄条",
    "宿主 AI",
    "跨源核验",
    "跨源穿透",
    "上游开放标记",
    "-公开数据源",
    "AI 潜在机会",
    "AI 机会排雷",
    "多因子智能研判",
    "客户心智占位",
    "商业落地抓手",
)

RETIRED_EXTS = (".html", ".xlsx", ".md", ".pdf", ".pptx")


def _find_visible_mcp_leaks(text: str) -> List[str]:
    if not text or "mcp" not in text.lower():
        return []
    hits: List[str] = []
    for m in _VISIBLE_MCP_RE.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


def _find_visible_skill_meta_leaks(text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in _VISIBLE_SKILL_META_RE.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


def _find_visible_tier_leaks(text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in _VISIBLE_TIER_LEAK_RE.finditer(text):
        s = max(0, m.start() - 8)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


def _find_matches(rx: re.Pattern[str], text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in rx.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


def _mask_raw_factory_titles(text: str, data: Dict[str, Any]) -> str:
    """Mask verbatim enterprise names and raw product tags before disabled-module scans."""
    if not text or not data:
        return text
    core = data.get("core_analysis") or {}
    subj = data.get("subject") or {}
    tokens: set[str] = set()
    for k in ("enterprise", "matchKeyword", "match_raw"):
        v = subj.get(k)
        if isinstance(v, str) and len(v.strip()) >= 4:
            tokens.add(v.strip())
    for row in (core.get("search_records") or []):
        if isinstance(row, dict) and isinstance(row.get("企业名称"), str) and len(row["企业名称"].strip()) >= 4:
            tokens.add(row["企业名称"].strip())
    sourcing = core.get("factory_sourcing") if isinstance(core.get("factory_sourcing"), dict) else {}
    for row in (sourcing.get("pool_ledger") or []):
        if isinstance(row, dict) and isinstance(row.get("name"), str) and len(row["name"].strip()) >= 4:
            tokens.add(row["name"].strip())
    masked = text
    for tok in sorted(tokens, key=len, reverse=True):
        if tok in masked:
            masked = masked.replace(tok, " ")
    return masked


def _scan_json_for_badges(obj: Any, path: str, hits: List[str]) -> None:
    if len(hits) >= 6:
        return
    if isinstance(obj, str):
        m = _DRY_BODY_BADGE_RE.search(obj)
        if m:
            hits.append(f"{path}:{m.group(0)}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _scan_json_for_badges(item, f"{path}[{i}]", hits)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _scan_json_for_badges(v, f"{path}.{k}" if path else str(k), hits)


def _check_module_switch_and_sample_hygiene(
    data: Dict[str, Any],
    *,
    docx_text: str,
    errors: List[str],
    checks: Dict[str, Any],
) -> None:
    """Enforce dry-run sample-vs-fact separation and zero disabled-module residue across data.json and Word."""
    switch_errs: List[str] = []
    sample_errs: List[str] = []
    core = data.get("core_analysis") or {}
    ds = data.get("data_source") or {}
    enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), dict) else {}
    scen_mode = str(ds.get("scenario_mode") or core.get("scenario_mode") or "enterprise").strip().lower()

    # 1. Sample-vs-fact separation (ALWAYS enforced, even when dry_run=True)
    badge_hits: List[str] = []
    _scan_json_for_badges(core, "core_analysis", badge_hits)
    _scan_json_for_badges(ds.get("data_hygiene") or {}, "data_source.data_hygiene", badge_hits)
    if badge_hits:
        sample_errs.append(f"data.json 业务记录/清洗元数据混入括号样例徽章：{'；'.join(badge_hits[:4])}")
    if docx_text:
        hits = _find_matches(_DRY_BODY_BADGE_RE, docx_text)
        if hits:
            sample_errs.append(f"Word 专报正文/表格残留括号样例徽章：{'；'.join(hits)}")

    # 2. Disabled-module zero-residue enforcement
    masked_docx = _mask_raw_factory_titles(docx_text, data) if docx_text else ""
    if scen_mode == "sourcing":
        m = core.get("factory_sourcing") if isinstance(core.get("factory_sourcing"), dict) else {}
        deep_on = bool(enabled.get("deep_probe_enabled", bool(m.get("audited_shortlist"))))
        checks["deep_probe_enabled"] = deep_on
        if not deep_on:
            if m.get("audited_shortlist") or core.get("audited_shortlist"):
                switch_errs.append("data.json 寻源模式已关闭深度审厂(--no-deep-probe/audit_top=0)但仍残留 audited_shortlist")
            if data.get("risk_dual_track") or core.get("risk_dual_track") or m.get("risk_dual_track"):
                switch_errs.append("data.json 寻源模式已关闭深度审厂但仍残留 risk_dual_track")
            if masked_docx:
                hits = [p for p in _DISABLED_DEEP_SOURCING_PHRASES if p in masked_docx]
                if hits:
                    switch_errs.append(f"Word 专报 寻源模式已关闭深度审厂(--no-deep-probe)但残留内容：{'、'.join(hits[:5])}")
    elif scen_mode in ("enterprise", "default", "search"):
        forensics = core.get("factory_forensics") if isinstance(core.get("factory_forensics"), dict) else {}
        ext_on = bool(enabled.get("extended_enabled", forensics.get("extended_enabled", True)))
        deep_on = bool(enabled.get("deep_probe_enabled", forensics.get("deep_probe_enabled", True)))
        checks["extended_enabled"] = ext_on
        checks["deep_probe_enabled"] = deep_on
        if not deep_on:
            if forensics.get("factory_probes") or data.get("risk_dual_track"):
                switch_errs.append("data.json 已关闭深度核查(--no-deep-probe)但仍残留 factory_probes / risk_dual_track")
            if masked_docx:
                hits = [p for p in _DISABLED_DEEP_ENT_PHRASES if p in masked_docx]
                if hits:
                    switch_errs.append(f"Word 专报 已关闭深度核查(--no-deep-probe)但残留内容：{'、'.join(hits[:5])}")
        if not ext_on and scen_mode != "search":
            if core.get("product_stats") or core.get("search_records") or core.get("factory_info_ext") or forensics.get("peer_regional_benchmark"):
                switch_errs.append("data.json 已关闭扩展模块(--basic-only)但仍残留 product_stats / search_records / factory_info_ext / peer_regional_benchmark")
            if masked_docx:
                hits = [p for p in _DISABLED_EXT_ENT_PHRASES if p in masked_docx]
                if hits:
                    switch_errs.append(f"Word 专报 已关闭扩展模块(--basic-only)但残留内容：{'、'.join(hits[:5])}")

    checks["module_switch_hygiene_ok"] = len(switch_errs) == 0
    checks["sample_fact_separation_ok"] = len(sample_errs) == 0
    for err in switch_errs + sample_errs:
        if err not in errors:
            errors.append(err)


def _check_cross_file_consistency(
    data: Dict[str, Any],
    *,
    docx_text: str,
    errors: List[str],
    checks: Dict[str, Any],
) -> None:
    ds = data.get("data_source") or {}
    is_dry = bool(ds.get("dry_run"))
    if not is_dry and docx_text and "样例演练" in docx_text:
        errors.append("Word 专报残留演练占位文本（样例演练），与实采 data.json 不一致")

    delivs = data.get("deliverables") or []
    retired_refs = [
        str(d.get("path") or "")
        for d in delivs
        if isinstance(d, dict) and any(str(d.get("path") or "").lower().endswith(ext) for ext in RETIRED_EXTS)
    ]
    if retired_refs:
        errors.append(f"data.json deliverables 仍登记已退场格式：{'、'.join(retired_refs)}")


def verify_directory(out_dir: pathlib.Path, *, require_ai_insights: bool = False) -> Dict[str, Any]:
    out_dir = out_dir.expanduser().resolve()
    errors: List[str] = []
    warnings: List[str] = []
    checks: Dict[str, Any] = {}

    # 1. Enforce retirement of .html / .xlsx / .md / .pdf / .pptx
    retired_found: List[str] = []
    for ext in RETIRED_EXTS:
        for p in sorted(out_dir.glob(f"*{ext}")):
            if p.is_file():
                retired_found.append(p.name)
    checks["retired_files_found"] = retired_found
    if retired_found:
        errors.append(f"目录中存在已退场格式文件（本技能仅交付 Word .docx + data.json）：{'、'.join(retired_found)}")

    data_json = out_dir / "data.json"
    docx_files = sorted(p for p in out_dir.glob("*.docx") if p.is_file() and not p.name.startswith("~$"))

    files_found = {
        "data_json": str(data_json) if data_json.is_file() else None,
        "docx": str(docx_files[0]) if docx_files else None,
    }
    if not files_found["data_json"]:
        errors.append("缺少 V3 必需交付物：data.json")
    if not files_found["docx"]:
        errors.append("缺少 V3 必需交付物：Word 专报 (.docx)")
    if len(docx_files) > 1:
        errors.append(f"目录存在多个 Word 文件（应仅保留 1 份最新专报）：{'、'.join(p.name for p in docx_files)}")

    data: Dict[str, Any] = {}
    if data_json.is_file():
        data = json.loads(data_json.read_text(encoding="utf-8"))
        ds = data.get("data_source") or {}
        checks["schema_version"] = data.get("schema_version") or "v3"
        checks["ai_insights_applied"] = bool(ds.get("ai_insights_applied"))
        if require_ai_insights and not checks["ai_insights_applied"]:
            errors.append("未检测到宿主 AI 深度研判注入（ai_insights_applied=false）")

    docx_joined = ""
    if docx_files:
        try:
            import docx
            d = docx.Document(str(docx_files[0]))
            checks["docx_paragraphs"] = len(d.paragraphs)
            checks["docx_tables"] = len(d.tables)
            checks["docx_images"] = len(d.inline_shapes)
            if checks["docx_images"] < 1:
                errors.append("Word 专报未检测到高分辨率嵌入图表（inline_shapes < 1）")
            if checks["docx_tables"] < 1:
                errors.append("Word 专报缺少结构化数据表格（docx_tables < 1）")

            d_parts = [p.text for p in d.paragraphs if p.text]
            for tb in d.tables:
                for row in tb.rows:
                    for c in row.cells:
                        if c.text:
                            d_parts.append(c.text)
            docx_joined = "\n".join(d_parts)
            para_joined = "\n".join(
                [p.text for p in d.paragraphs if p.text]
                + [c.text for t in d.tables for r in t.rows for c in r.cells if c.text]
            )

            from data_insights_engine import INSIGHTS_INSUFFICIENT_NOTICE

            has_dx_di = "数据洞察" in para_joined and (
                has_ordered_insight_copy(para_joined, data)
                or INSIGHTS_INSUFFICIENT_NOTICE in para_joined
            )
            checks["data_insights_docx_ok"] = has_dx_di
            if not has_dx_di:
                errors.append("Word 专报缺少「数据洞察」先事实后判断的条目")

            for req_label in ("口径与边界", "数据范围", "参考依据", "术语注释"):
                if req_label not in docx_joined:
                    errors.append(f"Word 专报缺少必要附录项：{req_label}")

            if "**" in docx_joined:
                errors.append("Word 专报正文中残留原始 Markdown 粗体符号（**）")

            mcp_leaks = _find_visible_mcp_leaks(docx_joined)
            if mcp_leaks:
                errors.append(f"Word 文档残留底层术语 MCP：{'；'.join(mcp_leaks)}")
            meta_leaks = _find_visible_skill_meta_leaks(docx_joined)
            if meta_leaks:
                errors.append(f"Word 文档残留 Skill 自述/工程元描述：{'；'.join(meta_leaks)}")
            tier_leaks = _find_visible_tier_leaks(docx_joined)
            if tier_leaks:
                errors.append(f"Word 文档残留内部层级标签：{'；'.join(tier_leaks)}")
            for bad in FORBIDDEN_PHRASES:
                if bad in docx_joined:
                    errors.append(f"Word 文档残留禁用文案：{bad}")
        except Exception as exc:
            errors.append(f"Word DOCX 校验失败：{exc}")

    if data:
        _check_cross_file_consistency(data, docx_text=docx_joined, errors=errors, checks=checks)
        _check_module_switch_and_sample_hygiene(data, docx_text=docx_joined, errors=errors, checks=checks)

    # Universal V3 30-point Word (.docx) + HTML JS hard-gate (cover, font, insights, appendices, zero leaks)
    _vg_scripts_dir = str(pathlib.Path(__file__).resolve().parent)
    if _vg_scripts_dir not in sys.path:
        sys.path.insert(0, _vg_scripts_dir)
    from report_layout_flow import enforce_v3_directory_quality
    enforce_v3_directory_quality(out_dir, checks, errors, files_map=files_found)

    return {
        "ok": len(errors) == 0,
        "dir": str(out_dir),
        "files": files_found,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dir_pos", nargs="?", help="V3 deliverable output directory (positional)")
    parser.add_argument("--dir", dest="dir_opt", help="V3 deliverable output directory")
    parser.add_argument("--require-ai-insights", action="store_true")
    args = parser.parse_args()
    target_dir = args.dir_opt or args.dir_pos
    if not target_dir:
        parser.error("请提供输出目录（位置参数或 --dir <目录>）")
    res = verify_directory(pathlib.Path(target_dir), require_ai_insights=args.require_ai_insights)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
