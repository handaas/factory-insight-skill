#!/usr/bin/env python3
"""First-step MCP data hygiene (dedup, normalization, anomaly flags) for factory-insight-skill."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

_SENTINELS = {"", "-", "—", "--", "null", "none", "n/a", "暂无", "无", "未知"}


def norm_key(val: Any) -> str:
    if val in (None, ""):
        return ""
    s = str(val).strip().replace("（", "(").replace("）", ")").replace("　", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return "" if s.casefold() in _SENTINELS else s.casefold()


def _normalize_date(val: Any) -> Tuple[str, str | None]:
    if val in (None, "", "-"):
        return "", None
    now_year = dt.datetime.now().year
    s = str(val).strip()
    if s.casefold() in _SENTINELS:
        return "", None
    if re.fullmatch(r"-?\d{10,13}", s):
        try:
            iv = int(s)
            ts = iv / 1000.0 if abs(iv) >= 10**11 else float(iv)
            d = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).date()
            if d.year < 1949 or d.year > now_year + 5:
                return d.isoformat(), f"时间戳年份越界({val}->{d.isoformat()})"
            return d.isoformat(), None
        except (ValueError, OSError, OverflowError):
            return s, f"时间戳异常({val})"
    m = re.search(r"(\d{4})[-/.年](\d{1,2})(?:[-/.月](\d{1,2}))?", s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        da = int(m.group(3)) if m.group(3) else 1
        if y < 1949 or y > now_year + 5:
            return s, f"日期年份异常({s})"
        if 1 <= mo <= 12 and 1 <= da <= 31:
            return f"{y:04d}-{mo:02d}-{da:02d}" if m.group(3) else f"{y:04d}-{mo:02d}", None
    return s, None


def clean_kv_payload(payload: Any, *, dataset: str) -> Tuple[Any, Dict[str, Any]]:
    """Inspect & normalize KV factory profile/capability payload without altering ratio precision."""
    if not isinstance(payload, Mapping):
        return payload, {"dataset": dataset, "raw_count": 0, "dedup_removed": 0, "clean_count": 0, "anomaly_count": 0, "anomalies": []}

    container = payload.get("result") if isinstance(payload.get("result"), Mapping) else payload
    nested = isinstance(payload.get("result"), Mapping)
    cleaned: Dict[str, Any] = {}
    anomalies: List[Dict[str, str]] = []
    raw_fields = 0

    for k, v in container.items():
        if v not in (None, "", [], {}):
            raw_fields += 1
        if isinstance(v, str) and v.strip().casefold() in _SENTINELS:
            cleaned[k] = None
            continue
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v < 0:
            anomalies.append({"dataset": dataset, "item": str(k), "issue": f"负值异常({v})"})
        if any(dk in str(k).lower() for dk in ("date", "time")) and isinstance(v, (str, int)):
            nd, err = _normalize_date(v)
            if err:
                anomalies.append({"dataset": dataset, "item": str(k), "issue": err})
            cleaned[k] = nd if nd else v
            continue
        cleaned[k] = v

    audit = {
        "dataset": dataset,
        "raw_count": 1 if raw_fields else 0,
        "dedup_removed": 0,
        "clean_count": 1 if raw_fields else 0,
        "anomaly_count": len(anomalies),
        "anomalies": anomalies[:8],
    }
    if nested:
        out = dict(payload)
        out["result"] = cleaned
        return out, audit
    return cleaned, audit


def clean_records_payload(
    payload: Any,
    *,
    dataset: str,
    key_fields: Sequence[str],
    date_fields: Sequence[str] = ("foundTime", "esDate", "publishDate", "成立日期"),
    num_fields: Sequence[str] = ("count", "num", "数量", "regCapital"),
) -> Tuple[Any, Dict[str, Any]]:
    """Deduplicate list-carrying factory MCP payloads while preserving original envelope & precision."""
    if not isinstance(payload, (Mapping, list)):
        return payload, {"dataset": dataset, "raw_count": 0, "dedup_removed": 0, "clean_count": 0, "anomaly_count": 0, "anomalies": []}

    list_key: str | None = None
    container = payload
    nested_result = False
    if isinstance(payload, list):
        rows = payload
    else:
        if isinstance(payload.get("result"), Mapping):
            container = payload["result"]
            nested_result = True
        elif isinstance(payload.get("result"), list):
            rows = payload["result"]
            list_key = "result"
        if list_key is None:
            rows = []
            for k in ("resultList", "categoryStats", "productStats", "items", "list", "records", "rows", "data"):
                if isinstance(container.get(k), list):
                    list_key = k
                    rows = container[k]
                    break
            if list_key is None:
                return payload, {"dataset": dataset, "raw_count": 0, "dedup_removed": 0, "clean_count": 0, "anomaly_count": 0, "anomalies": []}

    raw_count = 0
    dedup_removed = 0
    seen: set[Tuple[str, ...]] = set()
    cleaned: List[Any] = []
    anomalies: List[Dict[str, str]] = []

    for row in rows:
        if not isinstance(row, Mapping):
            continue
        raw_count += 1
        sig = tuple(norm_key(row.get(k)) for k in key_fields)
        if any(sig):
            if sig in seen:
                dedup_removed += 1
                continue
            seen.add(sig)

        item_label = next((str(row.get(k))[:36] for k in key_fields if row.get(k) not in (None, "")), "-")
        out_row = dict(row)

        for dk in date_fields:
            if dk in out_row and out_row[dk] not in (None, "", "-"):
                nd, err = _normalize_date(out_row[dk])
                if nd:
                    out_row[dk] = nd
                if err:
                    anomalies.append({"dataset": dataset, "item": item_label, "issue": err})

        for nk in num_fields:
            nv = out_row.get(nk)
            if nv not in (None, "", "-") and not isinstance(nv, bool):
                m = re.search(r"-?\d+(?:\.\d+)?", str(nv).replace(",", ""))
                if m and float(m.group(0)) < 0:
                    anomalies.append({"dataset": dataset, "item": item_label, "issue": f"数值为负({nk}={nv})"})

        cleaned.append(out_row)

    audit = {
        "dataset": dataset,
        "raw_count": raw_count,
        "dedup_removed": dedup_removed,
        "clean_count": len(cleaned),
        "anomaly_count": len(anomalies),
        "anomalies": anomalies[:8],
    }
    if isinstance(payload, list):
        return cleaned, audit
    if nested_result:
        out_top = dict(payload)
        out_res = dict(container)
        out_res[list_key] = cleaned
        out_top["result"] = out_res
        return out_top, audit
    out = dict(payload)
    out[list_key] = cleaned
    return out, audit


def summarize_hygiene(audits: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    raw_total = sum(int(a.get("raw_count") or 0) for a in audits)
    dedup_total = sum(int(a.get("dedup_removed") or 0) for a in audits)
    clean_total = sum(int(a.get("clean_count") or 0) for a in audits)
    anoms: List[Dict[str, str]] = []
    for a in audits:
        anoms.extend(a.get("anomalies") or [])
    parts = [f"核查工厂原始记录/档案 {raw_total} 项，清洗后有效 {clean_total} 项"]
    if dedup_total:
        parts.append(f"去重剔除 {dedup_total} 条")
    if anoms:
        parts.append(f"标注日期/负值异常 {len(anoms)} 处")
    return {
        "raw_records": raw_total,
        "dedup_removed": dedup_total,
        "clean_records": clean_total,
        "anomaly_count": len(anoms),
        "anomalies": anoms[:10],
        "datasets": [dict(a) for a in audits],
        "summary_text": "；".join(parts) + "。",
    }
