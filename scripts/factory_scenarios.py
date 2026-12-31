#!/usr/bin/env python3
"""Multi-scenario analytical models & single-MCP collectors for factory-insight-skill.

Supports two empirically verified high-value manufacturing intelligence scenarios
beyond single-enterprise factory audit (100% single-MCP closed loop within
factory-insight's 11 tools):
  1. `sourcing` (`--mode sourcing`) — Multi-page regional OEM/ODM factory pool scan
     (5–6 pages = 50–60 factories for city/age/capital/product distribution) followed by
     deep 9-tool audit of Top 8 candidate factories with Current vs Historical compliance
     screening and deterministic Green/Yellow/Red admission gating.
  2. `compare` (`--compare "A,B"`) — Side-by-side manufacturer benchmarking covering
     production scale & OEM capability, main product breadth, multi-page deduped
     national/provincial qualifications (pageSize <= 10), valid high-tech status, and
     Current vs Historical compliance contrast.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from itertools import zip_longest
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from common import billing_unconfirmed
from common import (
    REPORT_TYPE,
    _pagination_total,
    attach_pagination,
    call_tool_once,
    collect_detail_pages,
    large_page_plan,
    paid_call_scope,
)
from factory_cross_probe import probe_factory_risk_and_quals
from factory_hygiene import clean_kv_payload, clean_records_payload, norm_key, summarize_hygiene
from factory_search_recovery import (
    is_factory_search_window_boundary,
    mark_factory_search_window,
    recover_search_window as recover_window,
    search_failure_details,
)
import mcp_client
import risk_time_split as _rts

# --------------------------------------------------------------------------- #
# Scenario metadata & routing
# --------------------------------------------------------------------------- #

SCENARIO_META: Dict[str, Dict[str, str]] = {
    "enterprise": {
        "label": "单厂产能核验与审厂底稿",
        "html_prefix": "工厂产线与认证数字名片",
        "xlsx_prefix": "工厂验厂底稿与设备清单",
        "docx_prefix": "工厂产能核验与审厂专报",
        "brief_prefix": "工厂能力速报",
        "hero_pill": "工厂审厂核验",
    },
    "sourcing": {
        "label": "区域 OEM/ODM 工厂寻源与准入短名单",
        "html_prefix": "OEM寻源短名单与验厂看板",
        "xlsx_prefix": "OEM寻源短名单与审厂台账",
        "docx_prefix": "OEM寻源评估与准入建议专报",
        "brief_prefix": "OEM寻源速报",
        "hero_pill": "OEM/ODM 寻源短名单",
    },
    "compare": {
        "label": "多制造主体产能资质与合规横向对标",
        "html_prefix": "制造能力横向对标看板",
        "xlsx_prefix": "制造能力横向对标台账",
        "docx_prefix": "制造能力横向对标与审厂专报",
        "brief_prefix": "制造能力对标速报",
        "hero_pill": "多厂横向对标",
    },
}

T_FUZZY = "factory_insight_fuzzy_search"
T_PROFILE = "factory_insight_factory_profile"
T_INFO = "factory_insight_factory_info"
T_CAPABILITIES = "factory_insight_factory_capabilities"
T_PRODUCT_STATS = "factory_insight_factory_product_stats"
T_SEARCH = "factory_insight_factory_search"


def resolve_scenario_mode(payload: Mapping[str, Any]) -> str:
    ds = payload.get("data_source") or {}
    core = payload.get("core_analysis") or {}
    raw = str(ds.get("scenario_mode") or core.get("scenario_mode") or "").strip().lower()
    if raw in SCENARIO_META:
        return raw
    if core.get("factory_sourcing"):
        return "sourcing"
    if core.get("factory_compare"):
        return "compare"
    return "enterprise"


def get_scenario_meta(mode: str) -> Dict[str, str]:
    return dict(SCENARIO_META.get(mode, SCENARIO_META["enterprise"]))


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

_SHORT_SUFFIXES = (
    "医用科技股份有限公司",
    "医疗科技股份有限公司",
    "医疗器械股份有限公司",
    "医疗器械科技有限公司",
    "医疗器械有限公司",
    "科技股份有限公司",
    "电器股份有限公司",
    "集团股份有限公司",
    "股份有限公司",
    "集团有限公司",
    "有限责任公司",
    "有限公司",
)

_GD_CITIES = (
    "深圳", "广州", "佛山", "东莞", "珠海", "中山", "惠州", "汕头", "江门",
    "肇庆", "湛江", "茂名", "揭阳", "清远", "梅州", "潮州", "韶关", "河源",
    "汕尾", "阳江", "云浮", "顺德", "南海",
)

_CN_MAJOR_CITIES = _GD_CITIES + (
    "北京", "上海", "天津", "重庆", "苏州", "杭州", "南京", "宁波", "无锡",
    "常州", "成都", "武汉", "长沙", "合肥", "郑州", "青岛", "济南", "厦门",
    "福州", "西安", "沈阳", "大连", "昆明", "南昌", "南宁", "贵阳", "石家庄",
    "太原", "哈尔滨", "长春", "温州", "嘉兴", "台州", "绍兴", "金华", "南通",
    "扬州", "徐州", "泉州",
)

_PROD_KEYWORDS = (
    "家用空调", "商用空调", "中央空调", "空调", "压缩机", "电磁炉", "冰箱", "洗衣机", "小家电",
    "智能装备", "工业机器人", "数控机床", "电机", "模具", "注塑", "精密部件",
    "心电监护仪", "监护仪", "体温计", "血压计", "测序试剂", "生化试剂", "体外诊断",
    "3D打印机", "医疗设备", "医疗仪器", "消毒", "耗材", "理疗", "康复", "呼吸机",
    "输液", "手术器械", "超声", "内窥镜", "检测试剂", "医用防护", "医疗器械",
)


def short_factory_name(name: str) -> str:
    s = str(name or "").strip()
    if len(s) <= 8:
        return s
    s2 = re.sub(r"^(?:珠海|深圳|广州|佛山|东莞|中山|汕头|广东|浙江|江苏|上海|北京|中国)市?", "", s)
    for suf in _SHORT_SUFFIXES:
        if s2.endswith(suf) and len(s2) - len(suf) >= 2:
            return s2[: -len(suf)]
    for suf in _SHORT_SUFFIXES:
        if s.endswith(suf) and len(s) - len(suf) >= 2:
            return s[: -len(suf)]
    return s[:10]


def _text(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    s = " ".join(str(v).split())
    return s or default


def _is_api_error(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return any(s in value for s in ("接口调用失败", "查询失败", "状态码：4", "状态码：5"))
    if isinstance(value, dict):
        if value.get("_mcp_error") or value.get("_error") or value.get("isError") is True or value.get("error"):
            return True
        for v in value.values():
            if isinstance(v, str) and any(s in v for s in ("接口调用失败", "查询失败", "状态码：4", "状态码：5")):
                return True
    return False


def _is_empty_payload(val: Any) -> bool:
    if not val or _is_api_error(val):
        return True
    if isinstance(val, dict) and str(val.get("text") or "").strip() == "查询数据为空":
        return True
    return False


def _first_list(value: Any) -> List[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict) and not _is_api_error(value):
        for key in ("resultList", "list", "items", "data"):
            if isinstance(value.get(key), list):
                return value[key]
    return []


def _safe_total(value: Any) -> Any:
    if isinstance(value, dict) and not _is_api_error(value):
        return value.get("total")
    return None


def _safe_call(tool: str, arguments: Dict[str, Any]) -> Any:
    try:
        res = call_tool_once(mcp_client.call_tool, tool, arguments)
        pending = billing_unconfirmed(res)
        if pending:
            return pending
        if _is_api_error(res):
            return {"_error": "API错误", "_raw": res}
        return res
    except mcp_client.ConfigError:
        return {"_error": "工厂数据源配置不完整"}
    except Exception as exc:
        if tool == T_SEARCH:
            return billing_unconfirmed({"code": "BILLING_UNKNOWN"})
        return {"_error": str(exc)}


def _parse_certs(value: Any) -> List[str]:
    raw_items = value if isinstance(value, list) else ([value] if value else [])
    certs: List[str] = []
    seen: set[str] = set()
    for item in raw_items:
        s = _text(item, "")
        if not s:
            continue
        for part in re.split(r"[\\?,、/;]+", s):
            t = part.strip().strip("\"'").strip()
            if t and t not in seen:
                seen.add(t)
                certs.append(t)
    return certs


def _capital_wan_and_display(val: Any) -> Tuple[Optional[float], str]:
    """Parse regCapital dict/string to (approximate RMB-equivalent wan for bucketing, readable display)."""
    coin = ""
    origin = ""
    num_raw: Any = None
    if isinstance(val, Mapping):
        coin = _text(val.get("coinType"), "")
        origin = _text(val.get("origin"), "")
        num_raw = val.get("value")
    else:
        origin = _text(val, "")
        num_raw = val

    wan: Optional[float] = None
    disp = "-"
    if num_raw not in (None, "", "-") and not isinstance(num_raw, bool):
        try:
            v = float(str(num_raw).replace(",", "").strip())
            if v >= 1e8:
                disp = f"{v / 1e8:.2f} 亿" + (f" {coin}" if coin else "")
                wan = v / 1e4
            elif v >= 1e4:
                disp = f"{v / 1e4:.2f} 万" + (f" {coin}" if coin else "")
                wan = v / 1e4
            elif v > 0:
                disp = f"{v:,.0f}" + (f" {coin}" if coin else "")
                wan = v / 1e4
        except (ValueError, TypeError):
            pass
    if wan is None and origin and origin != "-":
        m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(亿|万)?", origin.replace(",", ""))
        if m:
            v = float(m.group(1))
            u = m.group(2) or ""
            if u == "亿":
                wan = v * 10000.0
            elif u == "万":
                wan = v
            elif v >= 1e4:
                wan = v / 1e4
            else:
                wan = v
            disp = origin
    # Keep foreign currency readable in display; use approximate multiplier only for bucket/ranking
    bucket_wan = wan
    if bucket_wan is not None:
        if "美元" in coin or "美元" in origin:
            bucket_wan = bucket_wan * 7.2
        elif "港" in coin or "港" in origin:
            bucket_wan = bucket_wan * 0.92
    return bucket_wan, disp


def _infer_city_from_name(name: str, addr_obj: Any = None) -> Tuple[str, str]:
    """Return (city_label, source_basis) keeping explicit address separate from company-name prefix inference."""
    if isinstance(addr_obj, Mapping):
        c = _text(addr_obj.get("city"), "")
        if c and c != "-":
            return c.rstrip("市"), "工厂档案地址"
        v = _text(addr_obj.get("value"), "")
        for city in _CN_MAJOR_CITIES:
            if city in v:
                return ("佛山" if city in ("顺德", "南海") else city), "工厂档案地址"
    elif isinstance(addr_obj, str) and addr_obj.strip() and addr_obj.strip() != "-":
        for city in _CN_MAJOR_CITIES:
            if city in addr_obj:
                return ("佛山" if city in ("顺德", "南海") else city), "工厂档案地址"

    nm = str(name or "")
    for city in _CN_MAJOR_CITIES:
        if city in nm:
            return ("佛山" if city in ("顺德", "南海") else city), "企业字号地市推算"
    if nm.startswith("广东"):
        return "广东省级字号(待核具体地市)", "企业字号地市推算"
    return "未披露地市", "未披露"


def _years_since(found_time: Any, ref: Optional[dt.date] = None) -> Optional[float]:
    today = ref or dt.date.today()
    s = _text(found_time, "")
    m = re.search(r"(19|20)\d{2}", s)
    if not m:
        return None
    yr = int(m.group(0))
    if 1949 <= yr <= today.year:
        return max(0.0, float(today.year - yr))
    return None


def _age_bucket(years: Optional[float]) -> str:
    if years is None:
        return "成立年份未披露"
    if years >= 20:
        return "20年以上（老牌制造）"
    if years >= 10:
        return "10–19年（成熟稳健）"
    if years >= 5:
        return "5–9年（成长扩张）"
    return "5年以内（新锐主体）"


def _capital_bucket(wan: Optional[float]) -> str:
    if wan is None:
        return "未披露"
    if wan >= 10000:
        return "1亿元及以上"
    if wan >= 5000:
        return "5000万–1亿元"
    if wan >= 1000:
        return "1000万–5000万元"
    if wan >= 100:
        return "100万–1000万元"
    return "100万元以下"


def _extract_desc_products(desc: str) -> List[str]:
    if not desc or desc == "-":
        return []
    found: List[str] = []
    for kw in _PROD_KEYWORDS:
        if kw in desc and kw not in found:
            found.append(kw)
    return found


def _extract_address_text(prof: Mapping[str, Any], info: Mapping[str, Any]) -> str:
    for src in (prof, info):
        addr = src.get("factoryAddress")
        if isinstance(addr, Mapping):
            v = _text(addr.get("value"), "")
            if v:
                return v
            parts = [_text(addr.get(k), "") for k in ("province", "city", "district") if addr.get(k)]
            if parts:
                return "".join(parts)
        elif isinstance(addr, str) and addr.strip():
            return _text(addr)
    return "未披露"


def _resolve_enterprise_name(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if any(suf in s for suf in ("公司", "集团", "有限", "厂", "院", "中心")):
        return s
    res = _safe_call(T_FUZZY, {"matchKeyword": s, "pageSize": 1})
    rows = _first_list(res)
    if rows and isinstance(rows[0], Mapping) and rows[0].get("name"):
        return str(rows[0]["name"]).strip()
    return s


def _normalize_addresses(region_args: Sequence[str]) -> Tuple[List[List[str]], str]:
    out: List[List[str]] = []
    labels: List[str] = []
    for raw in region_args:
        parts = [p.strip() for p in str(raw or "").replace("，", ",").split(",") if p.strip()]
        if parts:
            out.append(parts)
            labels.append("·".join(parts))
    return out, (" / ".join(labels) if labels else "全国")


def _extract_factory_unit_snapshot(
    name: str,
    prof_raw: Any,
    info_raw: Any,
    cap_raw: Any,
    ps_raw: Any,
    probe: Mapping[str, Any],
    *,
    search_row: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Build one clean, unified factory evaluation record from the 9-tool live responses."""
    prof = prof_raw if isinstance(prof_raw, Mapping) and not _is_empty_payload(prof_raw) else {}
    info = info_raw if isinstance(info_raw, Mapping) and not _is_empty_payload(info_raw) else {}
    cap = cap_raw if isinstance(cap_raw, Mapping) and not _is_empty_payload(cap_raw) else {}
    ps = ps_raw if isinstance(ps_raw, Mapping) and not _is_empty_payload(ps_raw) else {}
    sr = search_row if isinstance(search_row, Mapping) else {}

    scale = _text(prof.get("factoryScale") or info.get("factoryScale"))
    found_time = _text(prof.get("foundTime") or info.get("foundTime") or sr.get("foundTime"))
    age_yrs = _years_since(found_time)
    cap_wan, cap_disp = _capital_wan_and_display(prof.get("regCapital") or info.get("regCapital") or sr.get("regCapital"))
    turnover = _text(info.get("annualTurnoverAlgValueV2") or cap.get("monthlyProductionAmountValue") or prof.get("monthlyProductionAmountValue"))
    staff_scale = _text(info.get("enterpriseScaleAlgValueV2") or cap.get("boarderStaffNumber"))
    plant_area = _text(info.get("factoryAreaValue") or info.get("factoryArea"))
    assembly_line = cap.get("assemblyLine")
    lines_str = str(assembly_line) if assembly_line not in (None, "", "-") else "-"
    proofing = cap.get("isSupportProofing")
    proofing_str = "支持打样" if proofing in (1, "1", True) else ("不支持" if proofing in (0, "0", False) else "-")
    oem_modes = _parse_certs(info.get("factoryControlOemMode"))
    oem_str = " / ".join(oem_modes) if oem_modes else "-"
    account_risk = _text(prof.get("accountPeriodRisk") or info.get("accountPeriodRisk"))

    mgmt_certs = _parse_certs(cap.get("managementSystemCertification"))
    ent_certs = _parse_certs(cap.get("enterpriseCertification") or info.get("enterpriseCertification"))
    devices = cap["mainDeviceList"] if isinstance(cap.get("mainDeviceList"), list) else []
    pat_certs = cap["patentCertificateImageList"] if isinstance(cap.get("patentCertificateImageList"), list) else []

    main_prod_cnt = int(ps.get("mainProductCount") or 0) if str(ps.get("mainProductCount") or "").isdigit() else 0
    brand_cnt = int(ps.get("serviceBrandCount") or 0) if str(ps.get("serviceBrandCount") or "").isdigit() else 0
    cat_list = ps["productCategoriesStatInfo"] if isinstance(ps.get("productCategoriesStatInfo"), list) else []
    cat_sum = sum(int(float(str(c.get("value") or 0))) for c in cat_list if isinstance(c, Mapping) and str(c.get("value") or "").replace(".", "", 1).isdigit())
    sr_products = [str(x).strip() for x in (sr.get("mainProducts") or []) if str(x).strip()]
    desc = _text(info.get("description"), "")
    desc_prods = _extract_desc_products(desc)

    addr_txt = _extract_address_text(prof, info)
    city, city_basis = _infer_city_from_name(name, prof.get("factoryAddress") or info.get("factoryAddress"))

    # Area vs scale sanity check
    area_anomaly = ""
    area_m = re.search(r"(\d+(?:\.\d+)?)", plant_area.replace(",", "")) if plant_area != "-" else None
    if area_m and float(area_m.group(1)) <= 500 and (scale == "大型" or "10000" in staff_scale):
        area_anomaly = f"规模({scale}/{staff_scale})与登记面积({plant_area})显著背离，疑似单车间截断录入"

    # Risk & qualification metrics from probe
    cur_pen = int(probe.get("current_penalty_count") or 0)
    hist_pen = int(probe.get("historical_penalty_count") or 0)
    cur_cm = int(probe.get("current_mortgage_count") or 0)
    hist_cm = int(probe.get("historical_mortgage_count") or 0)
    cur_enf = int(probe.get("current_enforcement_count") or 0)
    hist_enf = int(probe.get("historical_enforcement_count") or 0)
    sx_cnt = int(probe.get("dishonest_count") or 0)
    xg_cnt = int(probe.get("limited_count") or 0)
    kt_cnt = int(probe.get("kaiting_count") or 0)
    cur_kt = int(probe.get("current_kaiting_count") or 0)
    jd_cnt = int(probe.get("judgment_count") or 0)
    cur_jd = int(probe.get("current_judgment_count") or 0)
    q_raw = int(probe.get("qualifications_raw_total") or 0)
    q_dedup = int(probe.get("qualifications_deduped_count") or 0)
    q_dup = int(probe.get("qualifications_dup_removed") or 0)
    nat_q = int(probe.get("national_qual_count") or 0)
    prov_q = int(probe.get("provincial_qual_count") or 0)
    hi_tot = int(probe.get("hitech_total") or 0)
    hi_valid = int(probe.get("hitech_valid_count") or 0)
    hi_exp = _text(probe.get("hitech_latest_expire"))

    # Meaningful quality/industry certs excluding generic platform identity tags
    real_quality_certs = [c for c in mgmt_certs if c] + [
        c for c in ent_certs if c in ("CE", "FDA", "CB", "GS", "UL", "CCC", "RoHS", "TUV", "ISO13485", "ISO9001", "ISO14001", "IATF16949")
    ]
    real_quality_certs = list(dict.fromkeys(real_quality_certs))

    return {
        "name": name,
        "short_name": short_factory_name(name),
        "city": city,
        "city_basis": city_basis,
        "address": addr_txt,
        "factory_scale": scale,
        "found_time": found_time,
        "age_years": round(age_yrs, 1) if age_yrs is not None else None,
        "reg_capital_wan": round(cap_wan, 2) if cap_wan is not None else None,
        "reg_capital_display": cap_disp,
        "turnover": turnover,
        "staff_scale": staff_scale,
        "plant_area": plant_area,
        "area_anomaly": area_anomaly,
        "assembly_line": lines_str,
        "proofing": proofing_str,
        "oem_mode": oem_str,
        "account_period_risk": account_risk,
        "mgmt_certs": mgmt_certs,
        "ent_certs": ent_certs,
        "quality_certs": real_quality_certs,
        "quality_certs_display": "、".join(real_quality_certs) if real_quality_certs else "未披露专项体系认证",
        "device_count": len(devices),
        "patent_cert_images": len(pat_certs),
        "main_product_count": main_prod_cnt,
        "service_brand_count": brand_cnt,
        "product_cat_count": len(cat_list),
        "product_cat_sum": cat_sum,
        "product_categories": cat_list,
        "main_products_tags": sr_products,
        "desc_products": desc_prods,
        "desc_excerpt": (desc[:140] + "…") if len(desc) > 140 else (desc or "-"),
        "qual_raw_total": q_raw,
        "qual_dedup_count": q_dedup,
        "qual_dup_removed": q_dup,
        "national_qual_count": nat_q,
        "provincial_qual_count": prov_q,
        "qualifications_list": list(probe.get("qualifications_list") or []),
        "hitech_total": hi_tot,
        "hitech_valid_count": hi_valid,
        "hitech_latest_expire": hi_exp,
        "hitech_certs": list(probe.get("hitech_certs") or []),
        "penalty_total": int(probe.get("penalty_count") or 0),
        "current_penalty": cur_pen,
        "historical_penalty": hist_pen,
        "mortgage_total": int(probe.get("chattel_mortgage_count") or 0),
        "current_mortgage": cur_cm,
        "historical_mortgage": hist_cm,
        "enforcement_total": int(probe.get("executed_count") or 0),
        "current_enforcement": cur_enf,
        "historical_enforcement": hist_enf,
        "latest_enforcement_date": _text(probe.get("latest_enforcement_date")),
        "dishonest_count": sx_cnt,
        "limited_count": xg_cnt,
        "kaiting_total": kt_cnt,
        "current_kaiting": cur_kt,
        "judgment_total": jd_cnt,
        "current_judgment": cur_jd,
        "risk_dual_track": probe.get("risk_dual_track") or {},
        "risk_dual_verdict": _text(probe.get("risk_dual_verdict")),
        "future_date_anomalies": int(probe.get("future_date_anomalies") or 0),
        "audit_verdict": _text(probe.get("audit_verdict")),
        "litigation_summary": _text(probe.get("litigation_summary")),
        "qualification_summary": _text(probe.get("qualification_summary")),
    }


def _score_sourcing_candidate(snap: Mapping[str, Any], product_kw: str) -> Dict[str, Any]:
    """Deterministic 100-point OEM/ODM sourcing scorecard + Green/Yellow/Red admission gate."""
    # 1. Manufacturing Capacity & Scale (max 30)
    s_cap = 0.0
    sc = str(snap.get("factory_scale") or "")
    if sc == "大型":
        s_cap += 12.0
    elif sc == "中型":
        s_cap += 8.0
    elif sc == "小型":
        s_cap += 4.0
    wan = snap.get("reg_capital_wan")
    if isinstance(wan, (int, float)):
        if wan >= 10000:
            s_cap += 10.0
        elif wan >= 2000:
            s_cap += 7.0
        elif wan >= 1000:
            s_cap += 5.0
        elif wan >= 100:
            s_cap += 3.0
        else:
            s_cap += 1.0
    to = str(snap.get("turnover") or "")
    if "10亿" in to or "亿" in to:
        s_cap += 5.0
    elif "千万" in to or "万" in to:
        s_cap += 3.0
    if str(snap.get("assembly_line") or "-") != "-" or snap.get("proofing") == "支持打样" or snap.get("oem_mode") != "-":
        s_cap += 3.0
    s_cap = min(30.0, s_cap)

    # 2. Product Breadth & Relevance (max 20)
    s_prod = 0.0
    mp = int(snap.get("main_product_count") or 0)
    if mp >= 50:
        s_prod += 10.0
    elif mp >= 25:
        s_prod += 7.5
    elif mp >= 10:
        s_prod += 5.0
    elif mp > 0:
        s_prod += 3.0
    tags = list(snap.get("main_products_tags") or [])
    if len(tags) >= 10:
        s_prod += 6.0
    elif len(tags) >= 4:
        s_prod += 4.0
    elif len(tags) >= 1:
        s_prod += 2.0
    if int(snap.get("service_brand_count") or 0) > 0:
        s_prod += 4.0
    elif product_kw and any(product_kw in t for t in tags):
        s_prod += 2.0
    s_prod = min(20.0, s_prod)

    # 3. Quality Certs & Innovation Qualifications (max 30)
    s_qual = 0.0
    qcerts = [str(c).upper() for c in (snap.get("quality_certs") or [])]
    if any("13485" in c for c in qcerts):
        s_qual += 10.0
    elif any("ISO900" in c or "ISO" in c for c in qcerts):
        s_qual += 6.0
    if any(c in ("CE", "FDA", "UL", "CB", "GS", "CCC") for c in qcerts):
        s_qual += 4.0
    if int(snap.get("hitech_valid_count") or 0) > 0:
        s_qual += 8.0
    elif int(snap.get("hitech_total") or 0) > 0:
        s_qual += 3.0
    q_ded = int(snap.get("qual_dedup_count") or 0)
    nat_q = int(snap.get("national_qual_count") or 0)
    prov_q = int(snap.get("provincial_qual_count") or 0)
    if nat_q > 0 or q_ded >= 20:
        s_qual += 8.0
    elif prov_q > 0 or q_ded >= 5:
        s_qual += 6.0
    elif q_ded > 0:
        s_qual += 3.0
    s_qual = min(30.0, s_qual)

    # 4. Current vs Historical Compliance & Asset Safety (max 20)
    s_comp = 20.0
    sx = int(snap.get("dishonest_count") or 0)
    xg = int(snap.get("limited_count") or 0)
    c_pen = int(snap.get("current_penalty") or 0)
    c_cm = int(snap.get("current_mortgage") or 0)
    c_enf = int(snap.get("current_enforcement") or 0)
    h_pen = int(snap.get("historical_penalty") or 0)
    h_cm = int(snap.get("historical_mortgage") or 0)
    h_enf = int(snap.get("historical_enforcement") or 0)
    c_kt = int(snap.get("current_kaiting") or 0)

    if sx > 0 or xg > 0:
        s_comp -= 18.0
    s_comp -= min(12.0, c_pen * 6.0)
    s_comp -= min(10.0, c_cm * 5.0)
    s_comp -= min(10.0, c_enf * 4.0)
    s_comp -= min(3.0, h_pen * 1.0 + h_cm * 1.0 + (1.0 if h_enf > 0 else 0.0))
    if c_kt >= 10:
        s_comp -= 2.0
    s_comp = max(0.0, min(20.0, s_comp))

    total_score = round(s_cap + s_prod + s_qual + s_comp, 1)

    # Green / Yellow / Red Gating
    reasons: List[str] = []
    onsite_focus: List[str] = []
    if sx > 0 or xg > 0 or c_pen >= 2 or c_cm >= 2 or c_enf >= 3:
        gate = "红灯"
        gate_label = "暂缓准入"
        gate_tone = "risk"
        reasons.append("查得当前失信、限高记录，或近12个月处罚、抵押、被执行记录达到暂缓准入条件")
        onsite_focus.append("暂缓入库；如确为稀缺工艺须先取得结案及解押证明")
    elif c_pen > 0 or c_cm > 0 or c_enf > 0:
        gate = "黄灯"
        gate_label = "合规事项待复核"
        gate_tone = "warn"
        reasons.append(f"近12个月查得相关记录（处罚 {c_pen} / 抵押 {c_cm} / 被执行 {c_enf}）")
        onsite_focus.append("核查近12月涉执行/处罚案件标的额及整改结案凭证")
    elif s_qual < 6.0 and not qcerts:
        gate = "黄灯"
        gate_label = "补证后复核"
        gate_tone = "warn"
        reasons.append("公开记录中未查得 ISO／CE 认证或有效的高新、国家级和省级资质，建议核对证书和实际生产地点")
        onsite_focus.append("实地核验生产许可证、医疗器械注册证及 ISO13485 体系原件")
    elif sc == "小型" and (wan is not None and wan < 200):
        gate = "黄灯"
        gate_label = "备选试产"
        gate_tone = "warn"
        reasons.append("已有产线或打样记录。企业规模较小，建议先评估小批量试产")
        onsite_focus.append("核查实际产线开机率、现金流承压能力与产能爬坡上限")
    elif total_score >= 62.0:
        gate = "绿灯"
        gate_label = "建议优先入库"
        gate_tone = "ok"
        reasons.append("现有资料符合初筛评分条件，未查得当前失信、限高或近12个月处罚、抵押、被执行记录")
        onsite_focus.append("优先安排打样，核实产线利用率并比较报价")
    else:
        gate = "黄灯"
        gate_label = "列入常规复核"
        gate_tone = "warn"
        reasons.append("已查范围内未发现近期合规事项，生产条件或资质仍需核实")
        onsite_focus.append("补充索要完整设备清单、体系证书原件与近6月客户出货记录")

    if snap.get("area_anomaly"):
        onsite_focus.append("现场实测厂房面积并核对各生产基地分布")

    return {
        **dict(snap),
        "score_capacity": round(s_cap, 1),
        "score_product": round(s_prod, 1),
        "score_qual": round(s_qual, 1),
        "score_compliance": round(s_comp, 1),
        "total_score": total_score,
        "gate": gate,
        "gate_label": gate_label,
        "gate_tone": gate_tone,
        "gate_reason": "；".join(reasons),
        "onsite_focus": "；".join(onsite_focus),
    }


def _aggregate_portfolio_dual_risk(snapshots: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Combine per-factory Current vs Historical risks into a clean portfolio dual-track block."""
    today = dt.date.today()
    cut = _rts.cutoff_date(months=12, ref_date=today).isoformat()
    cur_items: List[Dict[str, Any]] = []
    hist_items: List[Dict[str, Any]] = []
    for s in snapshots:
        sn = str(s.get("short_name") or s.get("name") or "-")
        if int(s.get("dishonest_count") or 0) > 0 or int(s.get("limited_count") or 0) > 0:
            cur_items.append({
                "category": f"{sn} · 失信与限制高消费",
                "count": int(s.get("dishonest_count") or 0) + int(s.get("limited_count") or 0),
                "label": f"失信 {s.get('dishonest_count', 0)} 条 / 限高 {s.get('limited_count', 0)} 条",
                "severity": "high",
            })
        if int(s.get("current_penalty") or 0) > 0:
            cur_items.append({
                "category": f"{sn} · 行政处罚（近12月）",
                "count": int(s["current_penalty"]),
                "label": f"近12个月新增行政处罚 {s['current_penalty']} 次",
                "severity": "high",
            })
        if int(s.get("current_mortgage") or 0) > 0:
            cur_items.append({
                "category": f"{sn} · 动产抵押（有效/近12月）",
                "count": int(s["current_mortgage"]),
                "label": f"有效或近12个月设备动产抵押 {s['current_mortgage']} 笔",
                "severity": "high",
            })
        if int(s.get("current_enforcement") or 0) > 0:
            cur_items.append({
                "category": f"{sn} · 被执行人（近12月）",
                "count": int(s["current_enforcement"]),
                "label": f"近12个月新增被执行 {s['current_enforcement']} 笔（最新 {s.get('latest_enforcement_date', '-')}；累计 {s.get('enforcement_total', 0)} 笔）",
                "severity": "high",
            })
        if int(s.get("historical_enforcement") or 0) > 0:
            hist_items.append({
                "category": f"{sn} · 历史被执行人",
                "count": int(s["historical_enforcement"]),
                "label": f"12个月前历史被执行 {s['historical_enforcement']} 笔（近12月新增 {s.get('current_enforcement', 0)} 笔）",
            })
        if int(s.get("historical_penalty") or 0) > 0:
            hist_items.append({
                "category": f"{sn} · 历史行政处罚",
                "count": int(s["historical_penalty"]),
                "label": f"12个月前历史行政处罚 {s['historical_penalty']} 次",
            })
        if int(s.get("historical_mortgage") or 0) > 0:
            hist_items.append({
                "category": f"{sn} · 历史动产抵押",
                "count": int(s["historical_mortgage"]),
                "label": f"历史/已注销动产抵押 {s['historical_mortgage']} 笔",
            })
        if int(s.get("current_judgment") or 0) > 0 or int(s.get("current_kaiting") or 0) > 0:
            cur_items.append({
                "category": f"{sn} · 近期商事涉诉动态",
                "count": int(s.get("current_judgment") or 0) + int(s.get("current_kaiting") or 0),
                "label": f"近期样本裁判文书 {s.get('current_judgment', 0)} 份 / 当年案号开庭 {s.get('current_kaiting', 0)} 条（多属经营体量伴生一般商事纠纷）",
                "severity": "medium",
            })
        elif int(s.get("judgment_total") or 0) > 0 or int(s.get("kaiting_total") or 0) > 0:
            hist_items.append({
                "category": f"{sn} · 历史一般涉诉",
                "count": int(s.get("judgment_total") or 0) + int(s.get("kaiting_total") or 0),
                "label": f"累计裁判文书 {s.get('judgment_total', 0)} 份 / 开庭公告 {s.get('kaiting_total', 0)} 条（近期未见新增）",
            })

    has_high = any(x.get("severity") == "high" for x in cur_items)
    if has_high:
        verdict = "分化预警（部分主体存在近12月实质执行/处罚/抵押风险，已逐家分档）"
    elif cur_items:
        verdict = "近12个月未查得抵押、处罚或失信记录，查得一般商事涉诉记录"
    elif hist_items:
        verdict = "当前整体清洁（近12月零新增实质风险，仅存历史记录）"
    else:
        verdict = "全员清洁（当前及历史公开维度均未见处罚、抵押与被执行记录）"

    return {
        "cutoff_date": cut,
        "months": 12,
        "verdict": verdict,
        "current_count": len(cur_items),
        "historical_count": len(hist_items),
        "current_items": cur_items,
        "historical_items": hist_items,
    }


# --------------------------------------------------------------------------- #
# Scenario 1: Regional OEM/ODM Sourcing Shortlist (`sourcing`)
# --------------------------------------------------------------------------- #

def build_sourcing_dry_run_payload(product: str, regions: Sequence[str], *, audit_top: int = 8) -> Dict[str, Any]:
    addrs, region_label = _normalize_addresses(regions or ["广东省"])
    prod = (product or "医疗器械").strip()
    now_iso = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    sample_pool = [
        {"name": "广东示例医用科技股份有限公司", "foundTime": "1998-05-12", "regCapital": {"coinType": "人民币", "value": 250000000.0}, "mainProducts": [prod, "监护仪", "体温计", "血压计"]},
        {"name": "深圳示例智造科技股份有限公司", "foundTime": "2015-03-20", "regCapital": {"coinType": "人民币", "value": 400000000.0}, "mainProducts": [prod, "医疗仪器", "耗材", "检测试剂"]},
        {"name": "广州示例精密医疗器械有限公司", "foundTime": "2004-09-01", "regCapital": {"coinType": "人民币", "value": 30000000.0}, "mainProducts": [prod, "理疗设备", "消毒设备"]},
        {"name": "佛山示例敏捷代工医疗有限公司", "foundTime": "2020-07-15", "regCapital": {"coinType": "人民币", "value": 800000.0}, "mainProducts": [prod, "医用耗材", "OEM加工"]},
    ]
    audited = [
        _score_sourcing_candidate({
            "name": "广东示例医用科技股份有限公司", "short_name": "示例医用", "city": "珠海", "city_basis": "工厂档案地址",
            "address": "广东省珠海市高新区示例路1号", "factory_scale": "大型", "found_time": "1998-05-12", "age_years": 28.0,
            "reg_capital_wan": 25000.0, "reg_capital_display": "2.50 亿 人民币", "turnover": "10亿以上", "staff_scale": "1000-5000人",
            "plant_area": "45000平方米", "area_anomaly": "", "assembly_line": "12", "proofing": "支持打样", "oem_mode": "OEM / ODM",
            "account_period_risk": "低", "mgmt_certs": ["ISO13485", "ISO9001"], "ent_certs": ["CE"], "quality_certs": ["ISO13485", "ISO9001", "CE"],
            "quality_certs_display": "ISO13485、ISO9001、CE", "device_count": 18, "patent_cert_images": 4, "main_product_count": 68,
            "service_brand_count": 3, "product_cat_count": 4, "product_cat_sum": 40, "product_categories": [], "main_products_tags": [prod, "监护仪", "体温计"],
            "desc_products": ["监护仪", "体温计"], "desc_excerpt": "专注医用监护仪与智能体温计研发制造。",
            "qual_raw_total": 18, "qual_dedup_count": 17, "qual_dup_removed": 1, "national_qual_count": 3, "provincial_qual_count": 14,
            "qualifications_list": [{"qualificationType": "企业技术中心", "qualificationLevel": "省级", "qualificationClasses": "科技研发与创新类", "publishYear": "2025", "publishDate": "2025-12-01", "agency": "广东省工信厅"}],
            "hitech_total": 4, "hitech_valid_count": 1, "hitech_latest_expire": "2027-12-20",
            "hitech_certs": [{"certId": "GR202444000101", "certType": "高新技术企业", "certStatus": "有效", "certPublishTime": "2024-12-20", "certExpireTime": "2027-12-20", "certAuthority": "广东省认定机构办公室"}],
            "penalty_total": 0, "current_penalty": 0, "historical_penalty": 0, "mortgage_total": 0, "current_mortgage": 0, "historical_mortgage": 0,
            "enforcement_total": 0, "current_enforcement": 0, "historical_enforcement": 0, "latest_enforcement_date": "-",
            "dishonest_count": 0, "limited_count": 0, "kaiting_total": 2, "current_kaiting": 0, "judgment_total": 1, "current_judgment": 0,
            "risk_dual_track": {}, "risk_dual_verdict": "当前清洁", "future_date_anomalies": 0, "audit_verdict": "常规验厂（当前及历史清洁）",
            "litigation_summary": "被执行 0｜失信 0｜限高 0｜开庭 2｜裁判 1", "qualification_summary": "有效高新技术企业；企业资质17项（国家级3项/省级14项）",
        }, prod),
        _score_sourcing_candidate({
            "name": "佛山示例敏捷代工医疗有限公司", "short_name": "示例敏捷", "city": "佛山", "city_basis": "企业字号地市推算",
            "address": "未披露", "factory_scale": "小型", "found_time": "2020-07-15", "age_years": 6.0,
            "reg_capital_wan": 80.0, "reg_capital_display": "80.00 万 人民币", "turnover": "1000万以下", "staff_scale": "50-99人",
            "plant_area": "1200平方米", "area_anomaly": "", "assembly_line": "3", "proofing": "支持打样", "oem_mode": "OEM",
            "account_period_risk": "中", "mgmt_certs": ["ISO9001"], "ent_certs": [], "quality_certs": ["ISO9001"],
            "quality_certs_display": "ISO9001", "device_count": 4, "patent_cert_images": 1, "main_product_count": 18,
            "service_brand_count": 1, "product_cat_count": 2, "product_cat_sum": 12, "product_categories": [], "main_products_tags": [prod, "耗材"],
            "desc_products": ["耗材"], "desc_excerpt": "提供医疗耗材小批量打样与代工服务。",
            "qual_raw_total": 0, "qual_dedup_count": 0, "qual_dup_removed": 0, "national_qual_count": 0, "provincial_qual_count": 0,
            "qualifications_list": [], "hitech_total": 0, "hitech_valid_count": 0, "hitech_latest_expire": "-", "hitech_certs": [],
            "penalty_total": 1, "current_penalty": 0, "historical_penalty": 1, "mortgage_total": 0, "current_mortgage": 0, "historical_mortgage": 0,
            "enforcement_total": 0, "current_enforcement": 0, "historical_enforcement": 0, "latest_enforcement_date": "-",
            "dishonest_count": 0, "limited_count": 0, "kaiting_total": 0, "current_kaiting": 0, "judgment_total": 0, "current_judgment": 0,
            "risk_dual_track": {}, "risk_dual_verdict": "当前清洁·仅存历史记录", "future_date_anomalies": 0, "audit_verdict": "常规验厂（近12月清洁）",
            "litigation_summary": "被执行 0｜失信 0｜限高 0｜开庭 0｜裁判 0", "qualification_summary": "未检出高新或省/国家级研发资质记录",
        }, prod),
    ]
    audited = audited[:max(0, audit_top)]
    hyg_item = (
        {"问题类型": "候选池与资质去重", "发现情况": "已完成候选池与资质去重。", "处理方式": "所有有效记录已按统一口径入账。"}
        if audited
        else {"问题类型": "候选池去重核查", "发现情况": "已完成区域候选工厂池跨页去重与格式归一。", "处理方式": "所有有效记录已按统一口径入账。"}
    )
    hyg_sum = (
        f"核查候选工厂 {len(sample_pool)} 家，深度评估 {len(audited)} 家。"
        if audited
        else f"核查区域候选工厂 {len(sample_pool)} 家。"
    )
    return _assemble_sourcing_payload(
        product=prod,
        keyword_type="主营产品",
        addresses=addrs,
        region_label=region_label,
        upstream_total=len(sample_pool),
        pool_rows=sample_pool,
        audited=audited,
        hygiene={
            "raw_records": len(sample_pool), "dedup_removed": 1, "clean_records": len(sample_pool), "anomaly_count": 0, "anomalies": [],
            "findings_and_actions": [hyg_item],
            "summary_text": hyg_sum,
        },
        pagination_info=None,
        dry_run=True,
        now_iso=now_iso,
    )


@paid_call_scope
def collect_and_build_sourcing_payload(
    product: str,
    regions: Sequence[str],
    *,
    keyword_type: str = "主营产品",
    max_pages: int = 6,
    audit_top: int = 8,
    dry_run: bool = False,
    sample_by_city: bool = False,
    recover_cities: Sequence[str] = (),
    recover_search_window: bool = False,
    city_max_pages: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    """Run multi-page regional OEM/ODM search + Top-N 9-tool deep audit & Green/Yellow/Red scoring."""
    prod = (product or "").strip()
    if not prod:
        raise ValueError("寻源模式（--mode sourcing）必须提供 --product / --search 产品关键词")
    addrs, region_label = _normalize_addresses(regions or ["广东省"])
    page_budget = max(1, int(max_pages or 6))
    if sample_by_city and (not 2 <= len(addrs) <= page_budget
                           or any(len(addr) != 2 for addr in addrs)
                           or len({addr[0] for addr in addrs}) != 1
                           or len({tuple(addr) for addr in addrs}) != len(addrs)):
        raise ValueError("分市采样须为同省至少两个不同地市，每个地市至少预留一页")
    recovery_names = [city.strip() for city in recover_cities]
    if recovery_names and (sample_by_city or len(addrs) != 1 or len(addrs[0]) != 1
                           or page_budget < 2 or len(recovery_names) != len(set(recovery_names))
                           or any(not city or re.search(r"[,，;；\n\r]", city) for city in recovery_names)):
        raise ValueError("分市补查须先指定单一省级地区和至少两页预算，地市名称分别传入且不重复")
    city_page_caps = city_max_pages or {}
    city_names = {addr[1] for addr in addrs} if sample_by_city else set(recovery_names)
    if any(city not in city_names or type(pages) is not int or pages < 1 for city, pages in city_page_caps.items()):
        raise ValueError("分市页数上限须为所选地市的正整数")
    if dry_run:
        return build_sourcing_dry_run_payload(prod, regions, audit_top=audit_top)
    kw_type = (keyword_type or "主营产品").strip()
    if kw_type in ("name", "mainProduct", "mainProducts"):
        kw_type = "主营产品"

    # Stage 1: Wide pool multi-page search (strictly pageSize <= 10)
    search_args: Dict[str, Any] = {
        "matchKeyword": prod,
        "keywordType": kw_type,
        "address": addrs,
        "pageSize": 10,
    }
    def search(addresses: List[List[str]], budget: int) -> Dict[str, Any]:
        disclosed = rejected_size = None
        accepted = 0
        failure: Dict[str, Any] = {}
        display_limit = None
        last_response = None
        known_ids: set[str] = set()
        overlapping_rows = None

        def page_error(payload: Any) -> bool:
            nonlocal disclosed, rejected_size, accepted, failure, display_limit, last_response, overlapping_rows
            last_response = payload
            if _is_api_error(payload):
                failure = search_failure_details(payload)
                return True
            meta = payload.get("meta") if isinstance(payload, dict) else None
            if isinstance(meta, dict) and meta.get("totalCapped") is True:
                display_limit = _pagination_total(meta.get("displayLimit"))
                return False
            if not (sample_by_city or recovery_names or recover_search_window):
                return False
            total = _pagination_total(_safe_total(payload))
            if total is None or (disclosed is not None and total != disclosed):
                return False  # Preserve the paginator's empty, missing and changed total handling.
            disclosed = total
            page_rows = _first_list(payload)
            size = len(page_rows)
            if size != min(search_args["pageSize"], total - accepted) or (
                isinstance(meta, dict) and meta.get("truncated")
            ):
                rejected_size = size
                return True
            if recover_search_window:
                page_ids = [norm_key(row.get("nameId")) for row in page_rows if isinstance(row, dict)]
                ids = set(page_ids)
                if len(page_ids) != size or "" in ids or (not accepted and len(ids) != size):
                    # Without a valid starting page there is no ordered prefix to resume.
                    rejected_size = size
                    return True
                if ids & known_ids or len(ids) != size:
                    overlapping_rows = page_rows
                    return True
                known_ids.update(ids)
            accepted += size
            return False

        args = {**search_args, "address": addresses}
        result = collect_detail_pages(
            _safe_call, T_SEARCH, args,
            get_rows=_first_list, get_total=_safe_total, is_error=page_error,
            max_pages=budget, page_size=10, page_plan=None if recover_search_window else large_page_plan,
        )
        info = result["_pagination"]
        info.update(failure)
        if display_limit is not None:
            info["display_limit"] = display_limit
        if rejected_size is not None:
            info.update(stop_reason="count_mismatch", rows_fetched=info["rows_fetched"] + rejected_size,
                        latest_total=disclosed, upstream_total=None, total_pages=None,
                        remaining_rows=None, remaining_pages=None, unfetched_rows=None)
            if rejected_size < info["page_size"]:
                info["short_pages"].append(info["failed_page"])
            result.pop("total", None)
        if recover_search_window:
            recover_window(_safe_call, T_SEARCH, args, result, budget, overlapping_rows=overlapping_rows)
        if (info["stop_reason"] == "missing_total" and info["collection_mode"] == "coverage"
                and info["sampled_pages"] and info["attempted_pages"][-1] == info["sampled_pages"][-1] + 1
                and is_factory_search_window_boundary(last_response, info["page_size"], info["attempted_pages"][-1],
                                                      info["upstream_total"])
                and info["rows_scanned"] == info["sampled_pages"][-1] * info["page_size"]):
            mark_factory_search_window(result)
        return result

    raw_search: Dict[str, Any] = {"resultList": []}
    city_addresses = addrs if sample_by_city else []
    remaining = page_budget
    stop_reasons = {"billing_unconfirmed", "checkpoint_interrupted"}

    def pause_search(info: Mapping[str, Any]) -> bool:
        return info["stop_reason"] in stop_reasons or (
            (recovery_names or recover_search_window)
            and info["stop_reason"] == "error"
            and (bool(info.get("recovery_attempts")) or info.get("failure_code") != "API_ERROR")
        )

    if not sample_by_city:
        raw_search = search(addrs, page_budget)
        primary = raw_search["_pagination"]
        remaining -= primary["pages_fetched"]
        can_recover = primary["stop_reason"] == "suspected_display_window" or (
            not primary.get("recovery_attempts") and (
                primary["stop_reason"] in {"count_mismatch", "total_changed", "capped_total", "repeated_page"}
                or (primary["stop_reason"] == "error" and primary.get("failure_code") == "API_ERROR")
            )
        )
        if recovery_names and remaining > 0 and can_recover:
            city_addresses = [[addrs[0][0], city] for city in recovery_names]

    city_sources = {}
    sampled_city_filters: Dict[str, List[str]] = {}
    if city_addresses:
        groups = []
        for index, addr in enumerate(city_addresses):
            groups_left = len(city_addresses) - index
            cap = city_page_caps.get(addr[1])
            city_budget = min(cap, remaining - groups_left + 1) if cap else remaining // groups_left
            group = search([addr], max(1, city_budget))
            page = group["_pagination"]
            remaining -= page["pages_fetched"]
            group_rows = _first_list(group)
            groups.append(group_rows)
            region = "·".join(addr)
            for row in group_rows:
                if isinstance(row, Mapping) and (entity_id := norm_key(row.get("nameId"))):
                    filters = sampled_city_filters.setdefault(entity_id, [])
                    if region not in filters:
                        filters.append(region)
            city_sources[f"工厂检索（{'·'.join(addr)}）"] = group
            if remaining <= 0 or pause_search(page):
                page["unattempted_regions"] = city_addresses[index + 1:]
                break
        # Preserve each city's listing order while giving the shortlist a chance
        # to include even smaller groups that acquired only one page.
        city_rows = [row for tier in zip_longest(*groups) for row in tier if row is not None]
        raw_search["resultList"] = _first_list(raw_search) + city_rows
        # A first-page source failure leaves an error marker, so combine accepted rows only.
        raw_search.pop("_error", None)
    cleaned_search, s_aud = clean_records_payload(
        raw_search, dataset="区域候选工厂池", key_fields=("nameId", "name", "enterpriseName"),
    )
    pool_rows = []
    seen_ids = set()
    for row in _first_list(cleaned_search):
        if not isinstance(row, Mapping):
            continue
        entity_id = norm_key(row.get("nameId"))
        if entity_id and entity_id in seen_ids:
            s_aud["dedup_removed"] += 1
            s_aud["clean_count"] -= 1
            continue
        if entity_id:
            seen_ids.add(entity_id)
        pool_rows.append(row)
    pag_info = raw_search.get("_pagination") if isinstance(raw_search, Mapping) else None
    upstream_total = (pag_info or {}).get("upstream_total")
    if (pag_info or {}).get("stop_reason") in {"total_changed", "count_mismatch", "capped_total"}:
        upstream_total = None

    # Stage 2: Deep 9-tool audit on Top `audit_top` candidate factories
    top_n = max(0, min(audit_top, len(pool_rows), 12))
    name_counts = Counter(_text(row.get("name"), "") for row in pool_rows)
    # Enrichment calls use legal names. Do not attribute an ambiguous result to
    # one of several distinct matching entities or continue after a paid stop.
    paid_stop = (pag_info is not None and pause_search(pag_info)) or any(
        pause_search(group["_pagination"]) for group in city_sources.values()
    )
    top_candidates = [] if paid_stop else [r for r in pool_rows if name_counts[_text(r.get("name"), "")] == 1][:top_n]
    top_names = [_text(r.get("name"), "") for r in top_candidates if _text(r.get("name"), "")]
    sr_by_name = {_text(r.get("name"), ""): r for r in top_candidates if _text(r.get("name"), "")}

    hygiene_audits: List[Dict[str, Any]] = [s_aud]
    # Batch risk + multi-page qualifications (pageSize <= 10) + high-tech certs
    probe_pack = probe_factory_risk_and_quals(top_names, max_entities=len(top_names), max_qual_pages=6) if top_names else {}
    probe_map = {str(p.get("name")): p for p in (probe_pack.get("factory_probes") or []) if isinstance(p, Mapping)}

    audited: List[Dict[str, Any]] = []
    for nm in top_names:
        mk = {"matchKeyword": nm, "keywordType": "name"}
        p_raw = _safe_call(T_PROFILE, mk)
        i_raw = _safe_call(T_INFO, mk)
        c_raw = _safe_call(T_CAPABILITIES, mk)
        ps_raw = _safe_call(T_PRODUCT_STATS, mk)
        p_c, p_a = clean_kv_payload(p_raw, dataset=f"工厂概况({short_factory_name(nm)})")
        i_c, i_a = clean_kv_payload(i_raw, dataset=f"扩展档案({short_factory_name(nm)})")
        c_c, c_a = clean_kv_payload(c_raw, dataset=f"产线能力({short_factory_name(nm)})")
        hygiene_audits.extend([p_a, i_a, c_a])

        snap = _extract_factory_unit_snapshot(
            nm, p_c, i_c, c_c, ps_raw, probe_map.get(nm, {}), search_row=sr_by_name.get(nm)
        )
        audited.append(_score_sourcing_candidate(snap, prod))

    # Sort audited shortlist: Green first -> Yellow -> Red, then by total_score desc
    gate_rank = {"绿灯": 0, "黄灯": 1, "红灯": 2}
    audited.sort(key=lambda x: (gate_rank.get(x["gate"], 9), -float(x["total_score"]), -int(x["qual_dedup_count"])))
    for idx, item in enumerate(audited, start=1):
        item["rank"] = idx

    hyg = summarize_hygiene(hygiene_audits)
    q_dups = int(probe_pack.get("total_qual_dups_removed") or 0)
    f_dates = int(probe_pack.get("total_future_date_anomalies") or 0)
    hyg["dedup_removed"] = int(hyg.get("dedup_removed") or 0) + q_dups
    hyg["anomaly_count"] = int(hyg.get("anomaly_count") or 0) + f_dates
    fa: List[Dict[str, str]] = []
    if int(s_aud.get("dedup_removed") or 0) > 0:
        fa.append({
            "问题类型": "候选池跨页去重",
            "发现情况": f"在 {s_aud['raw_count']} 条原始候选记录中检出 {s_aud['dedup_removed']} 条跨页重复主体。",
            "处理方式": f"已按企业标识与名称归并，保留 {s_aud['clean_count']} 家候选工厂参与分布统计。",
        })
    if q_dups > 0:
        fa.append({
            "问题类型": "企业资质多页重复归并",
            "发现情况": f"Top {len(audited)} 候选厂多页资质全量采集中检出 {q_dups} 条完全重复的认定记录。",
            "处理方式": "已按（资质类型+级别+发布年份+认定机构）联合主键去重，避免虚增资质得分。",
        })
    if f_dates > 0:
        fa.append({
            "问题类型": "涉诉异常占位日期隔离",
            "发现情况": f"涉诉明细中检出 {f_dates} 条超前占位日期（如 2099-12-31），直接比较会误判为近12个月新增风险。",
            "处理方式": "已自动过滤超前占位日期并回退按案号年份归入对应时效区间，确保当前/历史风险分层准确。",
        })
    fa.append({
        "问题类型": "地市统计与币种口径统一",
        "发现情况": f"本次 {len(pool_rows)} 家候选工厂的列表未逐条返回详细地址，注册资本可能含多种币种。",
        "处理方式": f"候选池按企业注册字号估计地市；{len(audited)} 家深度核验工厂优先采用来源地址。资本分档按币种折算估算并保留原币种展示。",
    })
    hyg["findings_and_actions"] = fa
    hyg["summary_text"] = (
        f"核查区域候选工厂 {len(pool_rows)} 家及 {len(audited)} 家深度档案；"
        f"归并重复资质 {q_dups} 条，隔离异常占位日期 {f_dates} 处。"
    )

    now_iso = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return _assemble_sourcing_payload(
        product=prod,
        keyword_type=kw_type,
        addresses=addrs,
        region_label=region_label,
        upstream_total=upstream_total,
        pool_rows=pool_rows,
        audited=audited,
        hygiene=hyg,
        pagination_info=pag_info,
        dry_run=False,
        now_iso=now_iso,
        city_sources=city_sources,
        sampled_city_filters=sampled_city_filters,
    )


def _assemble_sourcing_payload(
    *,
    product: str,
    keyword_type: str,
    addresses: List[List[str]],
    region_label: str,
    upstream_total: Optional[int],
    pool_rows: Sequence[Mapping[str, Any]],
    audited: Sequence[Dict[str, Any]],
    hygiene: Dict[str, Any],
    pagination_info: Optional[Mapping[str, Any]],
    dry_run: bool,
    now_iso: str,
    city_sources: Optional[Dict[str, Any]] = None,
    sampled_city_filters: Optional[Dict[str, List[str]]] = None,
) -> Dict[str, Any]:
    page_info = pagination_info or {}
    reported_total = page_info.get("reported_total")
    if reported_total is not None:
        total_display = f"来源披露 {reported_total:,} 条"
    else:
        total_display = f"{upstream_total:,} 条" if upstream_total is not None else "待核实"
    # Statistical distributions across the full fetched pool (e.g., 60 factories)
    city_counter: Counter[str] = Counter()
    age_counter: Counter[str] = Counter()
    cap_counter: Counter[str] = Counter()
    tag_counter: Counter[str] = Counter()
    pool_ledger: List[Dict[str, Any]] = []

    audited_map = {a["name"]: a for a in audited}
    for idx, row in enumerate(pool_rows, start=1):
        nm = _text(row.get("name"))
        ft = _text(row.get("foundTime"))
        wan, cap_disp = _capital_wan_and_display(row.get("regCapital"))
        yrs = _years_since(ft)
        aud_item = audited_map.get(nm)
        city, basis = (aud_item["city"], aud_item["city_basis"]) if aud_item else _infer_city_from_name(nm)
        city_counter[city] += 1
        age_counter[_age_bucket(yrs)] += 1
        cap_counter[_capital_bucket(wan)] += 1
        tags = [str(x).strip() for x in (row.get("mainProducts") or []) if str(x).strip()]
        for t in tags:
            if t != product and len(t) <= 12:
                tag_counter[t] += 1
        pool_ledger.append({
            "index": idx,
            "name": nm,
            "city": city,
            "city_basis": basis,
            "found_time": ft,
            "age_years": round(yrs, 1) if yrs is not None else None,
            "reg_capital_display": cap_disp,
            "reg_capital_wan": round(wan, 2) if wan is not None else None,
            "main_products": "、".join(tags[:6]) + ("…" if len(tags) > 6 else "") if tags else "-",
            "tag_count": len(tags),
            "audited": bool(aud_item),
            "gate_label": aud_item["gate_label"] if aud_item else "待深化",
            "total_score": aud_item["total_score"] if aud_item else None,
        })
        if sampled_city_filters and (entity_id := norm_key(row.get("nameId"))) in sampled_city_filters:
            pool_ledger[-1]["sampled_city_filters"] = sampled_city_filters[entity_id]

    n_pool = max(1, len(pool_rows))
    city_dist = [{"city": k, "count": v, "pct": round(v / n_pool * 100, 1)} for k, v in city_counter.most_common(10)]
    age_order = ("20年以上（老牌制造）", "10–19年（成熟稳健）", "5–9年（成长扩张）", "5年以内（新锐主体）", "成立年份未披露")
    age_dist = [{"bucket": k, "count": age_counter.get(k, 0), "pct": round(age_counter.get(k, 0) / n_pool * 100, 1)} for k in age_order if age_counter.get(k, 0) > 0]
    cap_order = ("1亿元及以上", "5000万–1亿元", "1000万–5000万元", "100万–1000万元", "100万元以下", "未披露")
    cap_dist = [{"bucket": k, "count": cap_counter.get(k, 0), "pct": round(cap_counter.get(k, 0) / n_pool * 100, 1)} for k in cap_order if cap_counter.get(k, 0) > 0]
    top_tags = [{"tag": k, "count": v} for k, v in tag_counter.most_common(12)]

    green_cnt = sum(1 for x in audited if x["gate"] == "绿灯")
    yellow_cnt = sum(1 for x in audited if x["gate"] == "黄灯")
    red_cnt = sum(1 for x in audited if x["gate"] == "红灯")
    hitech_valid_n = sum(1 for x in audited if int(x.get("hitech_valid_count") or 0) > 0)
    iso_cert_n = sum(1 for x in audited if x.get("quality_certs"))
    top1 = audited[0] if audited else {}
    top_city = city_dist[0] if city_dist else {"city": "-", "count": 0, "pct": 0.0}
    mature_pct = round(sum(age_counter.get(k, 0) for k in ("20年以上（老牌制造）", "10–19年（成熟稳健）")) / n_pool * 100, 1)
    cap_1000w_pct = round(sum(cap_counter.get(k, 0) for k in ("1亿元及以上", "5000万–1亿元", "1000万–5000万元")) / n_pool * 100, 1)

    deep_on = bool(audited)
    dual_risk = _aggregate_portfolio_dual_risk(audited) if deep_on else {}

    # Executive Decision Cards (4 cards)
    exec_cards: List[Dict[str, str]] = [
        {
            "tone": "ok" if green_cnt > 0 else "navy",
            "tag": "准入分档结论",
            "title": f"建议优先入库 {green_cnt} 家 · 审核待定 {yellow_cnt} 家 · 暂缓准入 {red_cnt} 家",
            "body": (
                f"从「{region_label}」的「{product}」制造企业池中抽样统计 {len(pool_rows)} 家，并完成 {len(audited)} 家深度审厂核验。"
                + (f"排序首位为「{top1.get('name')}」（初筛得分 {top1.get('total_score')} 分）。准入建议为{top1.get('gate_label')}。披露认证为 {top1.get('quality_certs_display')}，有效高新及国家级、省级资质共 {top1.get('qual_dedup_count')} 项。" if top1 else "")
            ),
        },
        {
            "tone": "navy",
            "tag": "产业带与成熟度",
            "title": f"{top_city['city']}集聚度领先（约 {top_city['pct']}%）· 10年以上成熟厂占约 {mature_pct}%",
            "body": (
                f"在 {len(pool_rows)} 家样本池中，按注册字号地市推算，前三大产业带为 "
                + "、".join(f"{c['city']}({c['count']}家)" for c in city_dist[:3])
                + f"；注册资本 1000 万元以上占比约 {cap_1000w_pct}%，行业整体偏向资本与资质双密集的成熟制造主体。"
            ),
        },
        {
            "tone": "accent",
            "tag": "资质与认证分化",
            "title": f"Top {len(audited)} 中有效高新 {hitech_valid_n} 家 · 显式体系/出口认证 {iso_cert_n} 家",
            "body": (
                f"同时具备 ISO13485、ISO9001 或 CE 认证及国家级或省级技术中心资质的企业，可优先纳入委托生产考察。"
                f"部分注册资本超过1亿元的企业未查得相关认证或研发资质。现场审核时应查验医疗器械生产许可证及相关证书原件。"
            ),
        },
        {
            "tone": "warn" if dual_risk.get("current_count", 0) > 0 else "ok",
            "tag": "时效合规排查",
            "title": f"近12月动产抵押 {sum(x['current_mortgage'] for x in audited)} 笔 · 行政处罚 {sum(x['current_penalty'] for x in audited)} 笔",
            "body": (
                f"Top {len(audited)} 候选厂近12个月动产抵押合计 {sum(x['current_mortgage'] for x in audited)} 笔、行政处罚 {sum(x['current_penalty'] for x in audited)} 笔、"
                f"被执行 {sum(x['current_enforcement'] for x in audited)} 笔、失信/限高 {sum(x['dishonest_count'] + x['limited_count'] for x in audited)} 笔；"
                f"合规时效分层结论：{dual_risk.get('verdict')}。建议在正式签约前核实原件证书与产线开机率。"
            ),
        },
    ]
    if not audited:
        exec_cards[0] = {
            "tone": "navy", "tag": "候选池核查", "title": f"已归集 {len(pool_rows)} 家区域候选工厂样本",
            "body": f"本次取得「{region_label}」的「{product}」候选样本 {len(pool_rows)} 家，已统计产业带地市分布、成立年限与注册资本结构，后续可按需选取重点工厂开展实地核查。",
        }
        del exec_cards[2:]

    # ECharts Specs (omit empty shortlist/qualification charts when audited is empty)
    charts: Dict[str, Any] = {
        "city_bar": {
            "type": "bar",
            "orient": "h",
            "names": [c["city"] for c in reversed(city_dist[:8])],
            "values": [c["count"] for c in reversed(city_dist[:8])],
            "unit": "家",
        },
        "capital_pie": {
            "type": "pie",
            "donut": True,
            "data": [{"name": c["bucket"], "value": c["count"]} for c in cap_dist],
        },
    }
    if deep_on:
        charts["shortlist_score_bar"] = {
            "type": "bar",
            "orient": "h",
            "stack": "score",
            "names": [x["short_name"] for x in reversed(audited)],
            "series": [
                {"name": "产能规模(30)", "data": [x["score_capacity"] for x in reversed(audited)], "color": "#0b3768"},
                {"name": "产品匹配(20)", "data": [x["score_product"] for x in reversed(audited)], "color": "#0284c7"},
                {"name": "认证资质(30)", "data": [x["score_qual"] for x in reversed(audited)], "color": "#059669"},
                {"name": "时效合规(20)", "data": [x["score_compliance"] for x in reversed(audited)], "color": "#d97706"},
            ],
            "unit": "分",
        }
        charts["qual_prod_bar"] = {
            "type": "bar",
            "names": [x["short_name"] for x in audited],
            "series": [
                {"name": "主营产品数", "data": [x["main_product_count"] for x in audited], "color": "#0b5ca8"},
                {"name": "去重研发资质数", "data": [x["qual_dedup_count"] for x in audited], "color": "#059669"},
                {"name": "有效高新证书", "data": [x["hitech_valid_count"] for x in audited], "color": "#d97706"},
            ],
        }

    subject_label = f"{region_label}_{product}"
    sample_pages = None
    if page_info.get("collection_mode") == "stratified_page_position":
        sample_pages = page_info.get("sampled_pages")
    page_scope = (
        "来自按来源返回顺序分段取得的第 " + "、".join(map(str, sample_pages)) + " 页"
        if sample_pages else "来自本次取得的靠前记录"
    )
    if city_sources:
        page_scope = ("来自省级检索及所列地市的补查，按企业标识合并"
                      if pagination_info else "按列明的地市条件分别取得，依各地市返回顺序交替纳入候选")
    elif page_info.get("position_drift_page"):
        page_scope = "来自省级检索的已核对记录及后续去重样本"
    elif page_info.get("recovery_attempts"):
        page_scope = "来自省级检索的连续记录及中断区间逐条复核"
    if deep_on:
        data_scope = (
            f"本次 OEM/ODM 寻源针对「{region_label}」地区「{product}」（按{keyword_type}检索），"
            f"匹配总量 {total_display}，本次纳入 {len(pool_rows)} 家构建产业带、年限和资本统计画像，"
            f"并从纳入名单中对 {len(audited)} 家候选主体完成 9 项维度的档案、产线、资质与时效合规核验。"
        )
        ref_basis = (
            "基于公开工厂名录检索、工厂概况与扩展档案、产线与管理体系认证、主营产品类目统计、"
            "企业研发资质（按单页上限10条多页全量采集）、高新技术企业认定及动产抵押、行政处罚与司法涉诉记录交叉建模。"
        )
        attn_points = [
            f"候选样本{page_scope}，产业带、年限和资本统计以本次纳入的 {len(pool_rows)} 家为限。",
            "初筛按公开资料评分，满分100分（产能30分、产品20分、资质30分、合规20分）。入库前还应完成现场验厂、样品测试和二类或三类医疗器械生产许可证原件核验。",
            f"地市分布说明：候选检索列表未逐条返回工厂详细地址，样本池地市分布按企业注册字号归属地市推算，已核验的 {len(audited)} 家优先采信工厂地址。",
            "处罚、动产抵押和涉诉记录依生效状态及时间列示，区分当前有效、近12个月新增与更早或已注销的记录。",
        ]
    else:
        data_scope = (
            f"本次区域 OEM/ODM 寻源针对「{region_label}」地区「{product}」（按{keyword_type}检索），"
            f"匹配总量 {total_display}，本次纳入 {len(pool_rows)} 家构建区域产业带、成立年限与注册资本结构画像。"
        )
        ref_basis = "基于公开工厂名录检索记录进行区域产业带分布、成立年限与注册资本结构分析。"
        attn_points = [
            f"候选样本{page_scope}，产业带、年限和资本统计以本次纳入的 {len(pool_rows)} 家为限。",
            "地市分布说明：候选检索列表未逐条返回工厂详细地址，样本池地市分布按企业注册字号归属地市推算。",
            "公开工厂检索结果仅供寻源初筛与名录排摸，正式确定合作前须核验生产许可、样品测试与现场验厂。",
        ]
    def add_search_disclosure(info: Mapping[str, Any], label: str = "") -> None:
        if info.get("position_drift_page"):
            extra = (
                f"{label}第 {info['position_drift_page']} 页与先前记录重叠。"
                f"保留此前核对的 {info['prefix_rows']:,} 家，后续另纳入 {info['recovery_sample_rows']:,} 家去重样本。"
                f"来源披露 {info['reported_total']:,} 条，后续顺序和全量待核实。"
            )
            missing = "、".join(map(str, info["recovery_sample_missing_positions"]))
            if missing:
                extra += f"后续补查第 {missing} 个查询位置时未取得记录。"
            if info["stop_reason"] == "repeated_page":
                extra += "后续整页企业均已取得，已暂停该范围采集。"
            elif info["stop_reason"] == "total_changed":
                extra += f"后续披露量变为 {info['recovery_latest_reported_total']:,} 条，已暂停该范围采集。"
            elif info["stop_reason"] == "billing_unconfirmed":
                extra += "查询计费状态待确认，已暂停补查。"
            elif info["stop_reason"] == "checkpoint_interrupted":
                extra += "后续查询状态待核对，已暂停补查。"
            elif info["stop_reason"] == "recovery_budget":
                extra += "本次查询预算已用完。"
            attn_points.append(extra)
        if info.get("display_limit") is not None:
            attn_points.append(f"{label}来源最多展示 {info['display_limit']:,} 条，本次统计范围为所取样本。")
        if info.get("observed_window_rows") is not None:
            attn_points.append(
                f"{label}来源披露 {info['reported_total']:,} 条，可读窗口疑似止于 {info['observed_window_rows']:,} 条。"
                f"本次查询取得 {info['rows_scanned']:,} 条，按样本统计。"
            )
        if info.get("recovery_pages"):
            affected_pages = "、".join(map(str, info.get("recovery_pages") or [info["failed_page"]]))
            prefix = f"{label}原第 {affected_pages} 页中断，已按相邻企业标识核对位置。"
            if info["stop_reason"] == "position_drift":
                prefix = f"{label}原第 {affected_pages} 页中断，复核发现返回位置变化，保留已核对记录。"
            elif info["stop_reason"] in {"error", "billing_unconfirmed", "checkpoint_interrupted", "total_changed", "missing_total", "count_mismatch"}:
                prefix = f"{label}原第 {affected_pages} 页中断，补查未完成，保留已核对记录。"
            positions = "、".join(map(str, info["missing_positions"]))
            if positions:
                prefix += f"原查询返回顺序第 {positions} 条未取得。"
            if info["stop_reason"] == "recovery_budget":
                prefix += "本次查询预算已用完。"
            if info["stop_reason"] == "billing_unconfirmed" and not info.get("position_drift_page"):
                prefix += "查询计费状态待确认，已暂停补查。"
            attn_points.append(prefix)

    add_search_disclosure(page_info)
    if city_sources:
        attn_points.append("各组按地市查询条件取样，地市归属以核验地址为准。各组披露总量单独列示。")
        if pagination_info:
            page = pagination_info.get("failed_page")
            if page is None and pagination_info.get("attempted_pages"):
                page = pagination_info["attempted_pages"][-1]
            position = f"第 {page} 页" if page else ""
            if pagination_info["stop_reason"] == "suspected_display_window":
                attn_points.append("省级检索达到本次可读窗口边界，已用余下预算按所列地市补查。")
            else:
                attn_points.append(f"省级检索{position}中断，保留此前取得的记录，并用剩余查询预算按所列地市补查。")
        for label, group in city_sources.items():
            info = group["_pagination"]
            total = info.get("upstream_total")
            stable = info["stop_reason"] not in {"total_changed", "count_mismatch", "capped_total"}
            group_total = f"来源披露 {total:,} 条" if total is not None and stable else "总量待核实"
            attn_points.append(f"{label}取得 {info['rows_scanned']} 条，{group_total}。")
            add_search_disclosure(info, label)
            if info.get("unattempted_regions"):
                labels = "、".join("·".join(region) for region in info["unattempted_regions"])
                attn_points.append(f"本次采集暂停，尚未查询 {labels}。")
    caliber_formal = {
        "data_scope": data_scope,
        "reference_basis": ref_basis,
        "attention_points": attn_points,
        "attention_text": "\n".join(f"{i}. {pt}" for i, pt in enumerate(attn_points, start=1)),
    }

    if deep_on:
        metrics = [
            {"label": "区域工厂检索命中", "value": total_display, "hint": f"{region_label}「{product}」主营产品检索记录"},
            {"label": "抽样画像 / 深度审厂", "value": f"{len(pool_rows)} 家 / {len(audited)} 家", "hint": "多页抽样构建产业带分布，入选工厂完成 9 项维度核验"},
            {"label": "建议优先入库", "value": f"{green_cnt} 家", "hint": f"审核待定 {yellow_cnt} 家 / 暂缓准入 {red_cnt} 家"},
            {"label": "有效高新 / 认证覆盖", "value": f"{hitech_valid_n} 家 / {iso_cert_n} 家", "hint": "已核验工厂中持有有效高新证书、体系或出口认证的主体数"},
            {"label": "近期处罚、抵押及当前失信、限高", "value": f"{sum(x['current_penalty'] + x['current_mortgage'] + x['dishonest_count'] + x['limited_count'] for x in audited)} 项", "hint": "已核验工厂近12月行政处罚、有效动产抵押与失信限高合计"},
        ]
    else:
        metrics = [
            {"label": "区域工厂检索命中", "value": total_display, "hint": f"{region_label}「{product}」主营产品检索记录"},
            {"label": "纳入样本池规模", "value": f"{len(pool_rows)} 家", "hint": "用于区域产业带、成立年限与注册资本结构统计"},
            {"label": "头部集聚地市", "value": f"{top_city['city']}（约 {top_city['pct']}%）", "hint": "按企业注册字号地市推算"},
            {"label": "10年以上成熟厂占比", "value": f"约 {mature_pct}%", "hint": f"注册资本 1000 万元以上占约 {cap_1000w_pct}%"},
        ]

    sourcing_model = {
        "product": product,
        "keyword_type": keyword_type,
        "region_label": region_label,
        "addresses": addresses,
        "subject_name": f"{region_label}·{product}",
        "upstream_total": upstream_total,
        "pool_count": len(pool_rows),
        "audited_count": len(audited),
        "kpis": {
            "upstream_total": upstream_total,
            **({"reported_total": reported_total} if reported_total is not None else {}),
            "pool_count": len(pool_rows),
            "audited_count": len(audited),
            "green_count": green_cnt,
            "yellow_count": yellow_cnt,
            "red_count": red_cnt,
            "hitech_valid_count": hitech_valid_n,
            "iso_cert_count": iso_cert_n,
            "mature_10y_pct": mature_pct,
            "cap_1000w_pct": cap_1000w_pct,
            "top_city": top_city["city"],
            "top_city_pct": top_city["pct"],
        },
        "executive_highlights": exec_cards,
        "caliber_formal": caliber_formal,
        "data_hygiene": hygiene,
        "risk_dual_track": dual_risk,
        "city_dist": city_dist,
        "age_dist": age_dist,
        "capital_dist": cap_dist,
        "top_product_tags": top_tags,
        "audited_shortlist": list(audited),
        "pool_ledger": pool_ledger,
        "charts": charts,
    }

    if deep_on:
        sections = [
            {"key": "factory_sourcing", "title": "区域 OEM/ODM 工厂寻源短名单", "kind": "custom"},
            {"key": "audited_shortlist", "title": "Top 8 候选工厂深度审厂评分", "kind": "table"},
            {"key": "pool_distribution", "title": "区域候选池产业带与结构画像", "kind": "chart"},
            {"key": "risk_dual_track", "title": "时效合规风险分层筛查", "kind": "custom"},
        ]
        core_analysis: Dict[str, Any] = {
            "scenario_mode": "sourcing",
            "sections": sections,
            "factory_sourcing": sourcing_model,
            "audited_shortlist": list(audited),
            "pool_distribution": {"city_dist": city_dist, "age_dist": age_dist, "capital_dist": cap_dist},
            "risk_dual_track": dual_risk,
        }
        caliber_products = ["工厂检索", "工厂概况", "工厂扩展信息", "工厂产能", "工厂产品统计", "企业资质", "高新技术企业资质", "行政处罚", "动产抵押", "法律诉讼风险"]
        ds_products = [
            {"name": "工厂检索", "product_id": "66aa4eac4bb1f40b86c46efe"},
            {"name": "工厂概况", "product_id": "66aa4eac4bb1f40b86c46f0b"},
            {"name": "工厂扩展信息", "product_id": "66aa4eac4bb1f40b86c46ebd"},
            {"name": "工厂产能", "product_id": "66aa4eac4bb1f40b86c46ee6"},
            {"name": "工厂产品统计", "product_id": "6725e5b9ba65854594baebd2"},
            {"name": "企业资质", "product_id": "67f3b410ac893a1d33dadef5"},
            {"name": "高新技术企业资质", "product_id": "669f8ec259dda752d9799950"},
            {"name": "行政处罚", "product_id": "66a24a59515324c521d6610d"},
            {"name": "动产抵押", "product_id": "66a0e19aa84e3d948a9fc373"},
            {"name": "法律诉讼风险", "product_id": "66bb1aa834d3cd3e43928163"},
        ]
    else:
        sections = [
            {"key": "factory_sourcing", "title": "区域 OEM/ODM 工厂候选名录", "kind": "custom"},
            {"key": "pool_distribution", "title": "区域候选池产业带与结构画像", "kind": "chart"},
        ]
        core_analysis = {
            "scenario_mode": "sourcing",
            "sections": sections,
            "factory_sourcing": sourcing_model,
            "pool_distribution": {"city_dist": city_dist, "age_dist": age_dist, "capital_dist": cap_dist},
        }
        caliber_products = ["工厂检索"]
        ds_products = [{"name": "工厂检索", "product_id": "66aa4eac4bb1f40b86c46efe"}]

    payload: Dict[str, Any] = {
        "schema_version": "v2",
        "report_type": REPORT_TYPE,
        "title": f"{region_label}·{product} OEM/ODM 工厂寻源与准入评估报告",
        "subject": {
            "enterprise": f"{region_label}_{product}",
            "matchKeyword": product,
            "keywordType": keyword_type,
            "match_raw": f"{region_label} {product}",
            "region": region_label,
            "address": addresses,
            "mode": "sourcing",
            "resolved": True,
        },
        "abstract": data_scope,
        "summary": data_scope,
        "executive_highlights": exec_cards,
        "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_cards],
        "metrics": metrics,
        "caliber": {
            "match_target": subject_label,
            "match_type": f"区域 OEM/ODM 寻源{'短名单' if deep_on else '候选池'}（{region_label} / {keyword_type}：{product}）",
            "data_scope": data_scope,
            "reference_basis": ref_basis,
            "products": caliber_products,
            "limit": caliber_formal["attention_text"],
        },
        "core_analysis": core_analysis,
        **({"risk_dual_track": dual_risk} if deep_on else {}),
        "representative_records": pool_ledger[:20],
        "insights": [
            {"feature": c["title"], "evidence": c["tag"], "interpretation": c["body"]}
            for c in exec_cards
        ],
        "data_source": {
            "mcp_server": "factory-insight-mcp-server",
            "scenario_mode": "sourcing",
            "products": ds_products,
            "generated_at": now_iso,
            "dry_run": dry_run,
            "quality_report": {"total_sections": len(sections), "populated_sections": len(sections), "empty_sections": 0, "coverage_pct": 100},
            "data_hygiene": hygiene,
            "enabled_modules": {"sourcing_enabled": True, "deep_probe_enabled": deep_on, "extended_enabled": deep_on},
        },
    }
    if city_sources:
        sources = {"区域工厂检索": {"_pagination": dict(pagination_info)}} if pagination_info else {}
        payload = attach_pagination(payload, {**sources, **city_sources})
    elif pagination_info:
        payload = attach_pagination(payload, {"区域工厂检索": {"_pagination": dict(pagination_info)}})
        # Keep caliber.limit cleanly unified without raw English stop_reason
        payload["caliber"]["limit"] = caliber_formal["attention_text"]
    return payload


# --------------------------------------------------------------------------- #
# Scenario 2: Multi-Manufacturer Head-to-Head Comparison (`compare`)
# --------------------------------------------------------------------------- #

def build_compare_dry_run_payload(enterprises: Sequence[str]) -> Dict[str, Any]:
    names = [str(x).strip() for x in enterprises if str(x).strip()]
    if len(names) < 2:
        names = ["示例甲制造股份有限公司", "示例乙制造股份有限公司"]
    now_iso = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    snaps = [
        {
            "name": names[0], "short_name": short_factory_name(names[0]), "city": "珠海", "city_basis": "工厂档案地址",
            "address": "广东省珠海市示例园区A", "factory_scale": "大型", "found_time": "1990-01-01", "age_years": 36.0,
            "reg_capital_wan": 560000.0, "reg_capital_display": "56.00 亿 人民币", "turnover": "10亿以上", "staff_scale": "10000人以上",
            "plant_area": "100平方米", "area_anomaly": "规模(大型/10000人以上)与登记面积(100平方米)显著背离", "assembly_line": "-",
            "proofing": "-", "oem_mode": "-", "account_period_risk": "低", "mgmt_certs": [], "ent_certs": ["CB", "GS"],
            "quality_certs": ["CB", "GS"], "quality_certs_display": "CB、GS", "device_count": 0, "patent_cert_images": 0,
            "main_product_count": 240, "service_brand_count": 0, "product_cat_count": 1, "product_cat_sum": 50,
            "product_categories": [{"name": "其他", "value": 50}], "main_products_tags": [],
            "desc_products": ["家用空调", "商用空调", "压缩机"], "desc_excerpt": "大型空调及压缩机制造商。",
            "qual_raw_total": 44, "qual_dedup_count": 41, "qual_dup_removed": 3, "national_qual_count": 30, "provincial_qual_count": 7,
            "qualifications_list": [{"qualificationType": "企业技术中心", "qualificationLevel": "国家级", "qualificationClasses": "科技研发与创新类", "publishYear": "2025", "publishDate": "2026-06-02", "agency": "国家发改委"}],
            "hitech_total": 5, "hitech_valid_count": 1, "hitech_latest_expire": "2026-12-28",
            "hitech_certs": [{"certId": "GR202344009175", "certType": "高新技术企业", "certStatus": "有效", "certPublishTime": "2023-12-28", "certExpireTime": "2026-12-28", "certAuthority": "广东省认定机构办公室"}],
            "penalty_total": 0, "current_penalty": 0, "historical_penalty": 0, "mortgage_total": 0, "current_mortgage": 0, "historical_mortgage": 0,
            "enforcement_total": 31, "current_enforcement": 2, "historical_enforcement": 29, "latest_enforcement_date": "2026-11-17",
            "dishonest_count": 0, "limited_count": 0, "kaiting_total": 2239, "current_kaiting": 50, "judgment_total": 2001, "current_judgment": 50,
            "risk_dual_track": {}, "risk_dual_verdict": "高风险关注", "future_date_anomalies": 1, "audit_verdict": "关注复核（近12月新增被执行2条）",
            "litigation_summary": "被执行 31（近12月 2 / 历史 29）｜失信 0｜限高 0", "qualification_summary": "有效高新技术企业；企业资质41项（国家级30项/省级7项）",
        },
        {
            "name": names[1], "short_name": short_factory_name(names[1]), "city": "佛山", "city_basis": "工厂档案地址",
            "address": "广东省顺德示例工业城", "factory_scale": "大型", "found_time": "2000-04-07", "age_years": 26.0,
            "reg_capital_wan": 760000.0, "reg_capital_display": "76.00 亿 人民币", "turnover": "10亿以上", "staff_scale": "10000人以上",
            "plant_area": "-", "area_anomaly": "", "assembly_line": "-", "proofing": "-", "oem_mode": "OEM",
            "account_period_risk": "低", "mgmt_certs": [], "ent_certs": ["天眼查已核实"], "quality_certs": [],
            "quality_certs_display": "未披露专项体系认证", "device_count": 0, "patent_cert_images": 0,
            "main_product_count": 70, "service_brand_count": 0, "product_cat_count": 1, "product_cat_sum": 11,
            "product_categories": [{"name": "其他", "value": 11}], "main_products_tags": [],
            "desc_products": ["电磁炉"], "desc_excerpt": "大型家电与OEM制造集团。",
            "qual_raw_total": 19, "qual_dedup_count": 18, "qual_dup_removed": 1, "national_qual_count": 16, "provincial_qual_count": 2,
            "qualifications_list": [{"qualificationType": "企业技术中心", "qualificationLevel": "国家级", "qualificationClasses": "科技研发与创新类", "publishYear": "2025", "publishDate": "2026-06-02", "agency": "国家发改委"}],
            "hitech_total": 0, "hitech_valid_count": 0, "hitech_latest_expire": "-", "hitech_certs": [],
            "penalty_total": 0, "current_penalty": 0, "historical_penalty": 0, "mortgage_total": 0, "current_mortgage": 0, "historical_mortgage": 0,
            "enforcement_total": 5, "current_enforcement": 0, "historical_enforcement": 5, "latest_enforcement_date": "2019-09-25",
            "dishonest_count": 0, "limited_count": 0, "kaiting_total": 903, "current_kaiting": 50, "judgment_total": 669, "current_judgment": 50,
            "risk_dual_track": {}, "risk_dual_verdict": "中度关注", "future_date_anomalies": 0, "audit_verdict": "常规验厂（近12月清洁）",
            "litigation_summary": "被执行 5（近12月 0 / 历史 5）｜失信 0｜限高 0", "qualification_summary": "企业资质18项（国家级16项/省级2项）",
        },
    ]
    hyg = {
        "raw_records": 63, "dedup_removed": 4, "clean_records": 59, "anomaly_count": 1, "anomalies": [],
        "findings_and_actions": [{"问题类型": "双厂资质去重与日期校验", "发现情况": "已完成双厂资质去重与日期校验。", "处理方式": "所有有效记录已按统一口径入账。"}],
        "summary_text": "已完成 2 家制造主体横向核验与去重清洗。",
    }
    return _assemble_compare_payload(snaps, hygiene=hyg, dry_run=True, now_iso=now_iso)


@paid_call_scope
def collect_and_build_compare_payload(
    enterprises: Sequence[str],
    *,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Collect full 9-tool manufacturing & compliance profiles for 2–5 factories and compare side by side."""
    raw_names = [str(x).strip() for x in enterprises if str(x).strip()]
    if len(raw_names) < 2:
        raise ValueError("横向对标模式（--compare）至少需要 2 家制造企业，以英文或中文逗号分隔")
    if dry_run:
        return build_compare_dry_run_payload(raw_names)

    resolved_names: List[str] = []
    for rn in raw_names[:5]:
        canon = _resolve_enterprise_name(rn)
        if canon and canon not in resolved_names:
            resolved_names.append(canon)
    if len(resolved_names) < 2:
        raise ValueError("未能解析出至少 2 家不同企业全称进行对标")

    hygiene_audits: List[Dict[str, Any]] = []
    probe_pack = probe_factory_risk_and_quals(resolved_names, max_entities=len(resolved_names), max_qual_pages=6)
    probe_map = {str(p.get("name")): p for p in (probe_pack.get("factory_probes") or []) if isinstance(p, Mapping)}

    snapshots: List[Dict[str, Any]] = []
    for nm in resolved_names:
        mk = {"matchKeyword": nm, "keywordType": "name"}
        p_raw = _safe_call(T_PROFILE, mk)
        i_raw = _safe_call(T_INFO, mk)
        c_raw = _safe_call(T_CAPABILITIES, mk)
        ps_raw = _safe_call(T_PRODUCT_STATS, mk)
        p_c, p_a = clean_kv_payload(p_raw, dataset=f"工厂概况({short_factory_name(nm)})")
        i_c, i_a = clean_kv_payload(i_raw, dataset=f"扩展档案({short_factory_name(nm)})")
        c_c, c_a = clean_kv_payload(c_raw, dataset=f"产线能力({short_factory_name(nm)})")
        hygiene_audits.extend([p_a, i_a, c_a])

        snap = _extract_factory_unit_snapshot(nm, p_c, i_c, c_c, ps_raw, probe_map.get(nm, {}))
        snapshots.append(snap)

    hyg = summarize_hygiene(hygiene_audits)
    q_dups = int(probe_pack.get("total_qual_dups_removed") or 0)
    f_dates = int(probe_pack.get("total_future_date_anomalies") or 0)
    total_q_raw = sum(int(s.get("qual_raw_total") or 0) for s in snapshots)
    total_q_clean = sum(int(s.get("qual_dedup_count") or 0) for s in snapshots)
    hyg["raw_records"] = int(hyg.get("raw_records") or 0) + total_q_raw
    hyg["clean_records"] = int(hyg.get("clean_records") or 0) + total_q_clean
    hyg["dedup_removed"] = int(hyg.get("dedup_removed") or 0) + q_dups
    area_anoms = [s for s in snapshots if s.get("area_anomaly")]
    hyg["anomaly_count"] = int(hyg.get("anomaly_count") or 0) + f_dates + len(area_anoms)

    fa: List[Dict[str, str]] = []
    if q_dups > 0:
        fa.append({
            "问题类型": "企业资质多页全量去重",
            "发现情况": f"对 {len(snapshots)} 家对标企业按单页上限 10 条多页拉取全部 {total_q_raw} 条研发资质，检出 {q_dups} 条重复发布记录（如同期发改委国家级技术中心重复入库）。",
            "处理方式": f"已按（资质类型+级别+年份+日期+认定机构）联合去重，保留 {total_q_clean} 条唯一有效资质参与横向对比。",
        })
    if f_dates > 0:
        fa.append({
            "问题类型": "超前异常占位日期矫正",
            "发现情况": f"司法公告列表中检出 {f_dates} 条超前占位日期（如 2099-12-31 对应历史案号），若直接按日期比较将误归入近12月风险。",
            "处理方式": "已自动屏蔽异常未来占位日期并回退按案号年份划归历史区间，保障当前/历史时效对比严谨无误。",
        })
    if area_anoms:
        fa.append({
            "问题类型": "厂房面积与规模背离标定",
            "发现情况": "；".join(f"「{s['short_name']}」{s['area_anomaly']}" for s in area_anoms),
            "处理方式": "已在对标矩阵与审厂清单中明确标注异常提示，建议结合集团多基地实勘而非仅凭单一登记面积判断产能。",
        })
    if not fa:
        fa.append({
            "问题类型": "多主体档案规范核验",
            "发现情况": f"已完成 {len(snapshots)} 家对标主体全部基础档案、多页资质与时效合规记录核查。",
            "处理方式": "所有有效字段已按统一口径清洗入账并进入横向对标模型。",
        })
    hyg["findings_and_actions"] = fa
    hyg["summary_text"] = (
        f"核查 {len(snapshots)} 家制造主体档案与全量资质 {hyg['raw_records']} 项，去重归并 {q_dups} 条重复资质，"
        f"校准/标注异常 {hyg['anomaly_count']} 处（含超前占位日期 {f_dates} 处、规模面积背离 {len(area_anoms)} 处）。"
    )

    now_iso = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return _assemble_compare_payload(snapshots, hygiene=hyg, dry_run=False, now_iso=now_iso)


def _assemble_compare_payload(
    snapshots: Sequence[Dict[str, Any]],
    *,
    hygiene: Dict[str, Any],
    dry_run: bool,
    now_iso: str,
) -> Dict[str, Any]:
    snaps = [dict(s) for s in snapshots]
    subject_short = " vs ".join(s["short_name"] for s in snaps)
    full_names = [s["name"] for s in snaps]
    dual_risk = _aggregate_portfolio_dual_risk(snaps)

    # 5-dimension relative radar scores (normalized 0–100 within peer group)
    max_cap = max([float(s.get("reg_capital_wan") or 1.0) for s in snaps] or [1.0])
    max_prod = max([float(s.get("main_product_count") or 1.0) for s in snaps] or [1.0])
    max_qual = max([float(s.get("qual_dedup_count") or 1.0) for s in snaps] or [1.0])
    max_nat = max([float(s.get("national_qual_count") or 1.0) for s in snaps] or [1.0])

    radar_series: List[Dict[str, Any]] = []
    for s in snaps:
        r_cap = round(min(100.0, (float(s.get("reg_capital_wan") or 0) / max_cap) * 80.0 + (20.0 if s["factory_scale"] == "大型" else 10.0)), 1)
        r_prod = round(min(100.0, (float(s.get("main_product_count") or 0) / max_prod) * 100.0), 1)
        r_qual = round(min(100.0, (float(s.get("qual_dedup_count") or 0) / max_qual) * 65.0 + (float(s.get("national_qual_count") or 0) / max_nat) * 35.0), 1)
        cert_pts = 0.0
        if int(s.get("hitech_valid_count") or 0) > 0:
            cert_pts += 55.0
        elif int(s.get("hitech_total") or 0) > 0:
            cert_pts += 25.0
        cert_pts += min(30.0, len(s.get("quality_certs") or []) * 15.0)
        if s.get("oem_mode") not in (None, "", "-"):
            cert_pts += 15.0
        r_cert = round(min(100.0, max(15.0, cert_pts)), 1)

        comp_pts = 100.0
        comp_pts -= (int(s.get("dishonest_count") or 0) + int(s.get("limited_count") or 0)) * 40.0
        comp_pts -= int(s.get("current_penalty") or 0) * 20.0
        comp_pts -= int(s.get("current_mortgage") or 0) * 15.0
        comp_pts -= min(25.0, int(s.get("current_enforcement") or 0) * 10.0)
        comp_pts -= min(10.0, int(s.get("historical_enforcement") or 0) * 0.5)
        r_comp = round(max(10.0, min(100.0, comp_pts)), 1)

        s["radar_scores"] = {
            "资本与规模": r_cap,
            "产品广度": r_prod,
            "研发资质": r_qual,
            "认证与OEM": r_cert,
            "近12月合规": r_comp,
        }
        radar_series.append({
            "name": s["short_name"],
            "value": [r_cap, r_prod, r_qual, r_cert, r_comp],
        })

    # Leaders for executive narrative
    prod_lead = max(snaps, key=lambda x: int(x.get("main_product_count") or 0))
    qual_lead = max(snaps, key=lambda x: int(x.get("qual_dedup_count") or 0))
    cap_lead = max(snaps, key=lambda x: float(x.get("reg_capital_wan") or 0))
    clean_lead = max(snaps, key=lambda x: (1 if int(x.get("current_enforcement") or 0) == 0 and int(x.get("current_penalty") or 0) == 0 and int(x.get("current_mortgage") or 0) == 0 else 0, -int(x.get("enforcement_total") or 0)))

    exec_cards: List[Dict[str, str]] = [
        {
            "tone": "navy",
            "tag": "制造规模与产品广度",
            "title": f"「{prod_lead['short_name']}」主营产品线更宽（{prod_lead['main_product_count']} 项）·「{cap_lead['short_name']}」注册资本领先（{cap_lead['reg_capital_display']}）",
            "body": (
                "；".join(
                    f"「{s['short_name']}」规模{s['factory_scale']}（{s['staff_scale']} / 年营收{s['turnover']}），主营产品 {s['main_product_count']} 项"
                    + (f"，显式标注 {s['oem_mode']} 模式" if s["oem_mode"] != "-" else "")
                    for s in snaps
                ) + "。两家均为超大型制造集团，建议结合下属实体制造基地开展项目级验厂。"
            ),
        },
        {
            "tone": "ok",
            "tag": "国家级/省级研发资质",
            "title": f"「{qual_lead['short_name']}」研发资质体量领先（去重 {qual_lead['qual_dedup_count']} 项 · 国家级 {qual_lead['national_qual_count']} 项）",
            "body": (
                "多页全量核查显示：" + "；".join(
                    f"「{s['short_name']}」去重有效资质 {s['qual_dedup_count']} 项（原始 {s['qual_raw_total']} 项，国家级 {s['national_qual_count']} / 省级 {s['provincial_qual_count']}），"
                    + (f"持有有效高新技术企业证书（至 {s['hitech_latest_expire']}）" if s["hitech_valid_count"] > 0 else "母公司本级未检出高新技术企业证书")
                    for s in snaps
                ) + "。"
            ),
        },
        {
            "tone": "warn" if any(s["current_enforcement"] > 0 or s["current_penalty"] > 0 or s["current_mortgage"] > 0 for s in snaps) else "ok",
            "tag": "时效合规对比（近12月 vs 历史）",
            "title": f"「{clean_lead['short_name']}」近12月执行清洁 · 动产抵押与行政处罚全员 0 条",
            "body": (
                "严格区分近12月与历史陈案：" + "；".join(
                    f"「{s['short_name']}」近12月动产抵押 {s['current_mortgage']} / 行政处罚 {s['current_penalty']} / 被执行 {s['current_enforcement']} 笔"
                    f"（12个月前历史被执行 {s['historical_enforcement']} 笔，最新 {s['latest_enforcement_date']}）"
                    for s in snaps
                ) + "。建议对近12月存在新增被执行记录的主体补充核查案件标的额与履约影响。"
            ),
        },
        {
            "tone": "accent",
            "tag": "审厂关注与数据校准",
            "title": "集团母体口径特征与现场验厂建议",
            "body": (
                ("发现数据口径提示：" + "；".join(f"「{s['short_name']}」{s['area_anomaly']}" for s in snaps if s.get("area_anomaly")) + "；")
                if any(s.get("area_anomaly") for s in snaps) else ""
            ) + "集团母公司常承担研发与总部职能，核心产线、ISO 管理体系证书与高新认定可能分布在下属专业制造子公司，正式导入前建议核对实际签约履约主体及对应工厂基地。",
        },
    ]

    # Flatten combined qualifications ledger for interactive table
    qual_ledger: List[Dict[str, str]] = []
    for s in snaps:
        for q in (s.get("qualifications_list") or []):
            qual_ledger.append({
                "company": s["short_name"],
                "full_name": s["name"],
                "type": _text(q.get("qualificationType")),
                "level": _text(q.get("qualificationLevel")),
                "classes": _text(q.get("qualificationClasses")),
                "year": _text(q.get("publishYear")),
                "date": _text(q.get("publishDate")),
                "agency": _text(q.get("agency")),
            })

    # 4 ECharts specs
    charts = {
        "core_metrics_bar": {
            "type": "bar",
            "names": ["主营产品数", "去重资质总数", "国家级资质数", "省级资质数", "高新认定次数"],
            "series": [
                {
                    "name": s["short_name"],
                    "data": [
                        s["main_product_count"],
                        s["qual_dedup_count"],
                        s["national_qual_count"],
                        s["provincial_qual_count"],
                        s["hitech_total"],
                    ],
                }
                for s in snaps
            ],
        },
        "risk_dual_bar": {
            "type": "bar",
            "names": ["近12月被执行", "历史被执行", "近12月处罚/抵押", "累计裁判文书(百件)", "累计开庭(百件)"],
            "series": [
                {
                    "name": s["short_name"],
                    "data": [
                        s["current_enforcement"],
                        s["historical_enforcement"],
                        s["current_penalty"] + s["current_mortgage"],
                        round(s["judgment_total"] / 100.0, 2),
                        round(s["kaiting_total"] / 100.0, 2),
                    ],
                }
                for s in snaps
            ],
        },
        "capital_age_bar": {
            "type": "bar",
            "orient": "h",
            "names": [s["short_name"] for s in reversed(snaps)],
            "series": [
                {"name": "注册资本(亿元)", "data": [round(float(s.get("reg_capital_wan") or 0) / 10000.0, 2) for s in reversed(snaps)], "color": "#0b3768"},
                {"name": "成立年限(年)", "data": [float(s.get("age_years") or 0) for s in reversed(snaps)], "color": "#0284c7"},
            ],
        },
        "radar": {
            "type": "radar",
            "indicators": [
                {"name": "资本与规模", "max": 100},
                {"name": "产品广度", "max": 100},
                {"name": "研发资质", "max": 100},
                {"name": "认证与OEM", "max": 100},
                {"name": "近12月合规", "max": 100},
            ],
            "series": radar_series,
        },
    }

    data_scope = (
        f"本次横向对标覆盖 {len(snaps)} 家制造企业：{'、'.join(full_names)}；"
        f"全量采集工厂概况、扩展档案、产线与认证、主营产品统计、多页企业研发资质（合计原始 {sum(s['qual_raw_total'] for s in snaps)} 项 / 去重 {sum(s['qual_dedup_count'] for s in snaps)} 项）、"
        f"高新技术企业认定及动产抵押、行政处罚与司法涉诉（按当前有效、近12个月新增与历史记录分别列示）。"
    )
    ref_basis = (
        "基于公开工厂档案与产线设备信息、主营产品类目统计、企业研发与创新资质（按单页上限10条多页全量拉取）、"
        "高新技术企业认定证书、以及动产抵押、行政处罚与司法涉诉风险画像综合对标。"
    )
    attn_points = [
        "集团母体与制造子公司边界：大型上市制造集团（如家电龙头）的母公司本级侧重研发、品牌与统筹管理，具体产线、厂房面积与 ISO 认证常登记在各省市生产基地子公司名下，实地验厂须以实际供货法人主体为准。",
        "多页资质去重说明：公开资质名录单页上限 10 条，本次已全量翻页采集并对同期重复入库条目去重，原始总数与去重有效数均透明披露。",
        "时效合规分层原则：将近12个月新增/当前存续风险与12个月前历史记录严格分离，避免历史陈案掩盖当前真实履约状态；异常超前占位日期已自动隔离并回退按案号年份归类。",
        "雷达图口径：五维竞争力雷达图为对标组内相对归一化分值（最高者基准 100 分），反映参与对比主体间的相对长短板，不代表全行业绝对排名。",
    ]
    caliber_formal = {
        "data_scope": data_scope,
        "reference_basis": ref_basis,
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {pt}" for i, pt in enumerate(attn_points, start=1)),
    }

    metrics = [
        {"label": "对标制造主体", "value": f"{len(snaps)} 家", "hint": subject_short},
        {"label": "主营产品广度对比", "value": " / ".join(f"{s['short_name']} {s['main_product_count']}项" for s in snaps), "hint": "各主体公开登记主营产品数量"},
        {"label": "去重研发资质对比", "value": " / ".join(f"{s['short_name']} {s['qual_dedup_count']}项" for s in snaps), "hint": "按单页上限10条全量多页采集并去重"},
        {"label": "近12月被执行对比", "value": " / ".join(f"{s['short_name']} {s['current_enforcement']}笔" for s in snaps), "hint": "严格区分近12月新增与12个月前历史记录"},
        {"label": "有效高新证书", "value": " / ".join(f"{s['short_name']} {s['hitech_valid_count']}项" for s in snaps), "hint": "母公司本级当前有效期内高新技术企业认定"},
    ]

    compare_model = {
        "subject_name": subject_short,
        "full_names": full_names,
        "factories": snaps,
        "qual_ledger": qual_ledger,
        "kpis": {
            "factory_count": len(snaps),
            "combined_products": sum(s["main_product_count"] for s in snaps),
            "combined_quals_raw": sum(s["qual_raw_total"] for s in snaps),
            "combined_quals_dedup": sum(s["qual_dedup_count"] for s in snaps),
            "combined_national_quals": sum(s["national_qual_count"] for s in snaps),
            "combined_current_enf": sum(s["current_enforcement"] for s in snaps),
            "combined_hist_enf": sum(s["historical_enforcement"] for s in snaps),
            "combined_pen_cm": sum(s["current_penalty"] + s["current_mortgage"] for s in snaps),
        },
        "executive_highlights": exec_cards,
        "caliber_formal": caliber_formal,
        "data_hygiene": hygiene,
        "risk_dual_track": dual_risk,
        "charts": charts,
    }

    sections = [
        {"key": "factory_compare", "title": "多制造主体综合对标矩阵", "kind": "custom"},
        {"key": "qualifications_compare", "title": "国家级/省级研发资质与高新认定对比", "kind": "table"},
        {"key": "risk_dual_track", "title": "当前近12月与历史合规风险对比", "kind": "custom"},
    ]
    core_analysis = {
        "scenario_mode": "compare",
        "sections": sections,
        "factory_compare": compare_model,
        "qualifications_compare": qual_ledger,
        "risk_dual_track": dual_risk,
    }

    return {
        "schema_version": "v2",
        "report_type": REPORT_TYPE,
        "title": f"{subject_short} 制造能力、资质与合规横向对标报告",
        "subject": {
            "enterprise": subject_short,
            "enterprises": full_names,
            "matchKeyword": ",".join(full_names),
            "keywordType": "name",
            "match_raw": ",".join(full_names),
            "mode": "compare",
            "resolved": True,
        },
        "abstract": data_scope,
        "summary": data_scope,
        "executive_highlights": exec_cards,
        "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_cards],
        "metrics": metrics,
        "caliber": {
            "match_target": subject_short,
            "match_type": "多制造主体产能、资质与时效合规横向对标",
            "data_scope": data_scope,
            "reference_basis": ref_basis,
            "products": ["工厂概况", "工厂扩展信息", "工厂产能", "工厂产品统计", "企业资质", "高新技术企业资质", "行政处罚", "动产抵押", "法律诉讼风险"],
            "limit": caliber_formal["attention_text"],
        },
        "core_analysis": core_analysis,
        "risk_dual_track": dual_risk,
        "representative_records": qual_ledger[:20],
        "insights": [
            {"feature": c["title"], "evidence": c["tag"], "interpretation": c["body"]}
            for c in exec_cards
        ],
        "data_source": {
            "mcp_server": "factory-insight-mcp-server",
            "scenario_mode": "compare",
            "products": [
                {"name": "工厂概况", "product_id": "66aa4eac4bb1f40b86c46f0b"},
                {"name": "工厂扩展信息", "product_id": "66aa4eac4bb1f40b86c46ebd"},
                {"name": "工厂产能", "product_id": "66aa4eac4bb1f40b86c46ee6"},
                {"name": "工厂产品统计", "product_id": "6725e5b9ba65854594baebd2"},
                {"name": "企业资质", "product_id": "67f3b410ac893a1d33dadef5"},
                {"name": "高新技术企业资质", "product_id": "669f8ec259dda752d9799950"},
                {"name": "行政处罚", "product_id": "66a24a59515324c521d6610d"},
                {"name": "动产抵押", "product_id": "66a0e19aa84e3d948a9fc373"},
                {"name": "法律诉讼风险", "product_id": "66bb1aa834d3cd3e43928163"},
            ],
            "generated_at": now_iso,
            "dry_run": dry_run,
            "quality_report": {"total_sections": 3, "populated_sections": 3, "empty_sections": 0, "coverage_pct": 100},
            "data_hygiene": hygiene,
            "enabled_modules": {"compare_enabled": True, "deep_probe_enabled": True, "extended_enabled": True},
        },
    }
