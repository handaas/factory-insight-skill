#!/usr/bin/env python3
"""Factory Audit, Equipment & Product Catalog model for factory-insight-skill."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    t = " ".join(str(v).split())
    return t or default


def _fmt_nested(v: Any) -> Any:
    if isinstance(v, Mapping):
        if "coinType" in v and "value" in v:
            coin = str(v.get("coinType") or "").strip()
            try:
                num = float(v.get("value"))
                if num >= 1e8:
                    s = f"{num / 1e8:.2f} 亿"
                elif num >= 1e4:
                    s = f"{num / 1e4:.2f} 万"
                else:
                    s = f"{num:g}"
                return f"{s} {coin}".strip()
            except (TypeError, ValueError):
                return _s(v.get("value"))
        if any(k in v for k in ("province", "city", "district", "address")):
            parts = [str(v.get(k) or "").strip() for k in ("province", "city", "district", "address") if v.get(k)]
            return "".join(parts) or "-"
        return "；".join(f"{k}:{_fmt_nested(val)}" for k, val in v.items() if val not in (None, "", [], {})) or "-"
    if isinstance(v, list):
        return "、".join(str(_fmt_nested(x)) for x in v if x not in (None, "", [], {})) or "-"
    return v


def build_factory_audit_model(payload: Mapping[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Normalize factory profile, capabilities, product mix, and extended factory_info fields."""
    subj = payload.get("subject") or {}
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), Mapping) else {}
    ext_on = bool(enabled.get("extended_enabled", True))
    canon = _s(subj.get("enterprise") or subj.get("match_raw"), "目标工厂")

    profile = dict(core.get("factory_profile") or {})
    cap = dict(core.get("factory_capabilities") or {})
    product_stats = [dict(r) for r in (core.get("product_stats") or []) if isinstance(r, Mapping)] if ext_on else []
    search_rows = [dict(r) for r in (core.get("search_records") or []) if isinstance(r, Mapping)] if ext_on else []
    raw_info_ext = (core.get("factory_info_ext") or {}) if ext_on else {}
    info_ext = {k: _fmt_nested(v) for k, v in raw_info_ext.items()} if isinstance(raw_info_ext, Mapping) else {}

    return {
        "subject_name": canon,
        "dry_run": dry_run,
        "audit_note": (
            "本档案所涉产线数、月产值、设备型号、管理体系认证与账期标签均来自公开工厂档案数据；"
            "平台填报字段不得替代现场验厂（真实开机率、计量检定、体系证书原件与财报审计）。"
        ),
        "profile": profile or {"企业名称": canon},
        "capabilities": cap,
        "info_ext": info_ext,
        "product_stats": product_stats,
        "search_rows": search_rows,
        "subsidiary_factories": [dict(x) for x in (core.get("subsidiary_factory_profiles") or []) if isinstance(x, Mapping)],
        "subsidiary_aggregation": dict(core.get("subsidiary_aggregation") or {}) if isinstance(core.get("subsidiary_aggregation"), Mapping) else {},
        "certs": [str(x) for x in (core.get("management_certs") or []) if x] or ([_s(cap.get("管理体系认证"))] if _s(cap.get("管理体系认证")) != "-" else []),
        "account_period_risk": _s(core.get("account_period_risk") or profile.get("账期风险") or info_ext.get("accountPeriodRisk")),
    }
