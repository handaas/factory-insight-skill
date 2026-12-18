#!/usr/bin/env python3
"""Cross-MCP deep factory chattel mortgage, EHS penalties, litigation & qualification probe for factory-insight-skill."""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import threading
import time
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mcp_server_wrapper import local_stdio_env


# 单 MCP 闭环配置：生产环境严格仅连接当前 Skill 专属 MCP 服务（factory-insight-mcp-server）；
# 仅在研发测试阶段显式设置 HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP=1 时才允许跨源实验探查。
OWN_ENV_PREFIX = 'FACTORY_INSIGHT'
OWN_SERVER_DIR = 'factory-insight-mcp-server'
SINGLE_MCP_ONLY = True
OWN_ALLOWED_TOOLS = frozenset(['factory_insight_chattel_mortgage', 'factory_insight_enterprise_qualifications', 'factory_insight_factory_capabilities', 'factory_insight_factory_info', 'factory_insight_factory_product_stats', 'factory_insight_factory_profile', 'factory_insight_factory_search', 'factory_insight_fuzzy_search', 'factory_insight_hitech_enterprise_cert', 'factory_insight_litigation_risk_profile', 'factory_insight_penalties'])
PRUNED_TOOLS = frozenset(['enterprise_risk_insight_score'])


def _allow_experimental_cross_mcp() -> bool:
    return os.environ.get("HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP", "").strip().lower() in ("1", "true", "yes")


def _is_placeholder(value: str) -> bool:
    t = (value or "").strip().lower()
    return not t or "your_" in t or "example" in t or t in {"todo", "xxx"}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT", "").strip()
    if env_root:
        p = pathlib.Path(env_root).expanduser()
        if p.exists():
            return p
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "handaas-mcp-server"
        if cand.is_dir():
            return cand
    return None


def _get_own_connection() -> Optional[Dict[str, str]]:
    url = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_URL", "").strip() or os.environ.get("HANDAAS_MCP_URL", "").strip()
    if url and not _is_placeholder(url):
        tok = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_TOKEN", "").strip()
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / OWN_SERVER_DIR / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


def _get_experimental_connection(domain: str) -> Optional[Dict[str, str]]:
    if not _allow_experimental_cross_mcp():
        return None
    raw_map = os.environ.get("HANDAAS_EXPERIMENTAL_CROSS_SERVERS", "").strip()
    if not raw_map:
        return None
    try:
        mapping = json.loads(raw_map)
    except Exception:
        return None
    cfg = mapping.get(domain) if isinstance(mapping, dict) else None
    if isinstance(cfg, dict):
        url = str(cfg.get("url") or "").strip()
        if url and not _is_placeholder(url):
            return {"mode": "remote", "url": url, "token": str(cfg.get("token") or "").strip()}
        sdir = str(cfg.get("server_dir") or "").strip()
        repo_root = _find_repo_root()
        if sdir and repo_root:
            spath = repo_root / sdir / "server" / "mcp_server.py"
            if spath.is_file():
                return {"mode": "local", "server_path": str(spath)}
    return None


def _get_connection(domain: str = "own") -> Optional[Dict[str, str]]:
    if domain in ("", "own", OWN_SERVER_DIR):
        return _get_own_connection()
    return _get_experimental_connection(domain)


def _resolve_wrapper_path() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent / "mcp_server_wrapper.py"

def _sys_exec() -> str:
    py = os.environ.get("HANDAAS_MCP_PYTHON", "").strip()
    if py:
        return py
    repo_root = _find_repo_root()
    if repo_root:
        venv_py = repo_root / "mcp_env" / "bin" / "python"
        if venv_py.is_file():
            return str(venv_py)
    return sys.executable or "python3"


def _plain(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return _plain(obj.model_dump())
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    return obj


def _extract_result(res: Any) -> Any:
    raw = _plain(res)
    if isinstance(raw, dict):
        sc = raw.get("structuredContent")
        if sc is not None:
            return sc
        for blk in raw.get("content") or []:
            if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                txt = blk["text"].strip()
                try:
                    return json.loads(txt)
                except Exception:
                    return {"text": txt}
    return raw


def _as_result(raw: Any) -> Any:
    if isinstance(raw, dict) and isinstance(raw.get("result"), (dict, list)):
        return raw["result"]
    return raw


def _is_err(res: Any) -> bool:
    return isinstance(res, dict) and "_error" in res


def _text(v: Any, limit: int = 0) -> str:
    if v in (None, "", [], {}):
        return ""
    s = " ".join(str(v).split())
    return s[:limit] if limit and len(s) > limit else s


def _int_val(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (ValueError, TypeError):
        return None


def _pick_int(d: Mapping[str, Any], *keys: str) -> Optional[int]:
    for k in keys:
        if k in d and d[k] not in (None, ""):
            iv = _int_val(d[k])
            if iv is not None:
                return iv
    return None


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    obj = _as_result(raw)
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, dict):
        for k in ("resultList", "punishmentList", "mortgageInfoList", "mortgageList", "items", "list", "rows", "records", "data"):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def _total_of(raw: Any, fallback_len: int) -> int:
    obj = _as_result(raw)
    if isinstance(obj, dict):
        for k in ("total", "totalCount", "count", "punishmentCount", "mortgageCount"):
            iv = _int_val(obj.get(k))
            if iv is not None:
                return iv
    return fallback_len


def _make_sse_safe_http_client(httpx_mod: Any, **kwargs: Any) -> Any:
    """Create an httpx.AsyncClient whose SSE aiter_lines splits ONLY on CR/LF (immune to U+2028/U+2029)."""
    class _SseSafeAsyncClient(httpx_mod.AsyncClient):
        async def send(self, request: Any, *args: Any, **send_kwargs: Any) -> Any:
            resp = await super().send(request, *args, **send_kwargs)
            ctype = (resp.headers.get("content-type") or "").lower()
            if "text/event-stream" in ctype:
                orig_aiter_text = resp.aiter_text

                async def _safe_aiter_lines():
                    buf = ""
                    async for chunk in orig_aiter_text():
                        buf += chunk
                        start = 0
                        i = 0
                        n = len(buf)
                        while i < n:
                            ch = buf[i]
                            if ch == "\n":
                                yield buf[start:i]
                                i += 1
                                start = i
                            elif ch == "\r":
                                if i + 1 < n:
                                    yield buf[start:i]
                                    i += 2 if buf[i + 1] == "\n" else 1
                                    start = i
                                else:
                                    break
                            else:
                                i += 1
                        buf = buf[start:]
                    if buf:
                        yield buf.rstrip("\r")

                resp.aiter_lines = _safe_aiter_lines  # type: ignore[assignment]
            return resp

    return _SseSafeAsyncClient(**kwargs)


DEFAULT_PRODUCT_QPS = 5.0

_TOOL_PRODUCT_IDS: Dict[str, tuple[str, ...]] = {
    "factory_insight_enterprise_qualifications": ("67f3b410ac893a1d33dadef5",),
    "factory_insight_hitech_enterprise_cert": ("669f8ec259dda752d9799950",),
    "factory_insight_chattel_mortgage": ("66a0e19aa84e3d948a9fc373",),
    "factory_insight_litigation_risk_profile": ("66bb1aa834d3cd3e43928163",),
    "factory_insight_penalties": ("66a24a59515324c521d6610d",),
}


def _resolve_product_qps(default: float = DEFAULT_PRODUCT_QPS) -> float:
    raw = os.environ.get("HANDAAS_PRODUCT_QPS")
    if raw is None or not str(raw).strip():
        return default
    try:
        val = float(str(raw).strip())
    except ValueError:
        return default
    if val != val or val == float("inf") or val == float("-inf"):
        return default
    return val


def _product_keys_for_tool(tool: str) -> tuple[str, ...]:
    return _TOOL_PRODUCT_IDS.get(tool) or (tool,)


class _AsyncProductRateLimiter:
    """相同 product_id 的异步频率限制器（默认 5 QPS，不同商品互不阻塞）。"""

    def __init__(self, qps: Optional[float] = None) -> None:
        self._fixed_qps = qps
        self._lock = threading.Lock()
        self._next_allowed: Dict[str, float] = {}

    def _qps(self) -> float:
        return _resolve_product_qps() if self._fixed_qps is None else self._fixed_qps

    def _reserve_wait(self, product_ids: Sequence[str]) -> float:
        qps = self._qps()
        keys = tuple(dict.fromkeys(pid for pid in product_ids if pid))
        if qps <= 0 or not keys:
            return 0.0
        interval = 1.0 / qps
        with self._lock:
            now = time.monotonic()
            if len(self._next_allowed) > 1024:
                self._next_allowed = {k: v for k, v in self._next_allowed.items() if v > now}
            scheduled = max([now, *(self._next_allowed.get(k, now) for k in keys)])
            next_slot = scheduled + interval
            for k in keys:
                self._next_allowed[k] = next_slot
            return max(0.0, scheduled - now)

    async def acquire(self, *product_ids: str) -> float:
        wait = self._reserve_wait(product_ids)
        if wait > 0:
            await asyncio.sleep(wait)
        return wait

    def reset(self, product_id: Optional[str] = None) -> None:
        with self._lock:
            if product_id is None:
                self._next_allowed.clear()
            else:
                self._next_allowed.pop(product_id, None)


_PRODUCT_RATE_LIMITER = _AsyncProductRateLimiter()


class _SiblingClient:
    """Persistent multi-server client scoped strictly to enterprise-risk and qualification."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
        self._domain_locks: Dict[str, asyncio.Lock] = {}
        self._tools: Dict[str, set[str]] = {}
        self._stack = contextlib.AsyncExitStack()

    async def __aenter__(self) -> "_SiblingClient":
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        try:
            await self._stack.__aexit__(*exc)
        except BaseException:
            pass
        self._sessions.clear()

    async def ensure(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        lock = self._domain_locks.setdefault(domain, asyncio.Lock())
        async with lock:
            return await self._ensure_locked(domain)

    async def _ensure_locked(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        conn = _get_connection(domain)
        if not conn:
            return None
        try:
            from mcp import ClientSession, StdioServerParameters
            if conn["mode"] == "remote":
                import httpx
                from mcp.client.streamable_http import streamable_http_client

                headers: Dict[str, str] = {}
                tok = conn.get("token", "")
                if tok and "token=" not in conn["url"]:
                    headers["Authorization"] = f"Bearer {tok}"
                hc = await self._stack.enter_async_context(
                    _make_sse_safe_http_client(httpx, headers=headers, timeout=httpx.Timeout(60, read=120), follow_redirects=True)
                )
                streams = await self._stack.enter_async_context(streamable_http_client(url=conn["url"], http_client=hc))
                r, w, *_ = streams
            else:
                from mcp.client.stdio import stdio_client

                spath = pathlib.Path(conn["server_path"])
                cwd = str(spath.resolve().parents[1])
                wp = _resolve_wrapper_path()
                wrapper_args = [str(wp), str(spath)]
                params = StdioServerParameters(command=_sys_exec(), args=wrapper_args, env=local_stdio_env(), cwd=cwd)
                streams = await self._stack.enter_async_context(stdio_client(params))
                r, w, *_ = streams
            session = await self._stack.enter_async_context(ClientSession(r, w))
            await session.initialize()
            tlist = _plain(await session.list_tools())
            self._tools[domain] = {str(t.get("name")) for t in (tlist.get("tools") or []) if isinstance(t, dict) and t.get("name")}
            self._sessions[domain] = session
            return session
        except Exception:
            return None

    async def call(self, domain: str, tool: str, args: Dict[str, Any], *, timeout: int = 45) -> Any:
        if tool in PRUNED_TOOLS:
            return {"_pruned": True, "_error": f"已剔除低价值冗余工具: {tool}"}
        if tool in OWN_ALLOWED_TOOLS:
            target_domain = "own"
        elif _allow_experimental_cross_mcp():
            target_domain = domain
        else:
            return {"_error": f"单MCP闭环模式已禁止运行时跨源调用: {tool}"}
        sess = await self.ensure(target_domain)
        if sess is None:
            return {"_error": f"{OWN_SERVER_DIR} MCP 不可用"}
        if self._tools.get(target_domain) and tool not in self._tools[target_domain]:
            return {"_error": f"{OWN_SERVER_DIR}:{tool} 未注册"}
        try:
            await _PRODUCT_RATE_LIMITER.acquire(*_product_keys_for_tool(tool))
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{OWN_SERVER_DIR}:{tool}] {exc}"}


async def _fetch_all_qualifications(
    cli: _SiblingClient,
    nm: str,
    *,
    max_pages: int = 6,
    page_size: int = 10,
) -> Dict[str, Any]:
    """Fetch enterprise qualifications with strict upstream pageSize <= 10 cap and multi-page pagination."""
    ps = max(1, min(int(page_size or 10), 10))
    mp = max(1, int(max_pages or 6))
    p1 = await cli.call(
        "qualification",
        "factory_insight_enterprise_qualifications",
        {"matchKeyword": nm, "keywordType": "name", "pageIndex": 1, "pageSize": ps},
    )
    if _is_err(p1):
        return {"rows": [], "deduped": [], "total": 0, "fetched": 0, "pages": 1, "dup_removed": 0, "error": p1.get("_error")}
    rows = list(_first_list(p1))
    total = _total_of(p1, len(rows))
    pages_fetched = 1
    if total > len(rows) and rows:
        needed_pages = min(mp, (total + ps - 1) // ps)
        for pg in range(2, needed_pages + 1):
            px = await cli.call(
                "qualification",
                "factory_insight_enterprise_qualifications",
                {"matchKeyword": nm, "keywordType": "name", "pageIndex": pg, "pageSize": ps},
            )
            pages_fetched += 1
            if _is_err(px):
                break
            prows = _first_list(px)
            if not prows:
                break
            rows.extend(prows)
            if len(rows) >= total:
                break

    deduped: List[Dict[str, Any]] = []
    seen: set[tuple[str, ...]] = set()
    dup_removed = 0
    for r in rows:
        if not isinstance(r, Mapping):
            continue
        q_type = _text(r.get("qualificationType") or r.get("qualificationName") or r.get("title"))
        q_lvl = _text(r.get("qualificationLevel"))
        q_cls = _text(r.get("qualificationClasses"))
        q_yr = _text(r.get("publishYear"))
        q_dt = _text(r.get("publishDate"))
        q_ag = _text(r.get("agency"))
        sig = (q_type, q_lvl, q_yr, q_dt, q_ag)
        if any(sig) and sig in seen:
            dup_removed += 1
            continue
        seen.add(sig)
        deduped.append({
            "qualificationType": q_type or "-",
            "qualificationLevel": q_lvl or "-",
            "qualificationClasses": q_cls or "-",
            "publishYear": q_yr or "-",
            "publishDate": q_dt or "-",
            "agency": q_ag or "-",
            "highTechIndustryList": list(r.get("highTechIndustryList") or []) if isinstance(r.get("highTechIndustryList"), list) else [],
            "greenProducts": _text(r.get("greenProducts")),
        })
    return {
        "rows": rows,
        "deduped": deduped,
        "total": total,
        "fetched": len(rows),
        "pages": pages_fetched,
        "dup_removed": dup_removed,
        "error": None,
    }


def _count_future_date_anomalies(lt: Mapping[str, Any]) -> int:
    """Count sentinel placeholder dates (e.g. 2099-12-31) sanitized in litigation lists."""
    import datetime as _dt
    hi_yr = _dt.date.today().year + 2
    cnt = 0
    for lk, dk in (("caList", "caPublishDate"), ("jdList", "jdPublishDate"), ("enforcementList", "efCaseCreateTime")):
        lst = lt.get(lk)
        if not isinstance(lst, list):
            continue
        for item in lst:
            if not isinstance(item, Mapping):
                continue
            raw_d = str(item.get(dk) or "").strip()
            if len(raw_d) >= 4 and raw_d[:4].isdigit() and int(raw_d[:4]) > hi_yr:
                cnt += 1
    return cnt


async def _probe_async(targets: Sequence[str], max_entities: int, *, max_qual_pages: int = 6) -> Dict[str, Any]:
    import risk_time_split as _rts

    errors: List[str] = []
    uniq_targets: List[str] = []
    for t in targets:
        n = _text(t)
        if n and n != "-" and n not in uniq_targets:
            uniq_targets.append(n)
        if len(uniq_targets) >= max_entities:
            break
    if not uniq_targets:
        return {"factory_probes": [], "probed_count": 0, "alert_count": 0, "errors": []}

    async with _SiblingClient(["own"]) as cli:
        async def _one(nm: str) -> Dict[str, Any]:
            cm_res, pen_res, lt_res, hi_res, qual_pack = await asyncio.gather(
                cli.call("enterprise-risk", "factory_insight_chattel_mortgage", {"matchKeyword": nm, "keywordType": "name"}),
                cli.call("enterprise-risk", "factory_insight_penalties", {"matchKeyword": nm, "keywordType": "name"}),
                cli.call("enterprise-risk", "factory_insight_litigation_risk_profile", {"matchKeyword": nm, "keywordType": "name"}),
                cli.call("qualification", "factory_insight_hitech_enterprise_cert", {"matchKeyword": nm, "keywordType": "name", "pageIndex": 1, "pageSize": 50}),
                _fetch_all_qualifications(cli, nm, max_pages=max_qual_pages, page_size=10),
            )
            if _is_err(cm_res) and _is_err(pen_res) and _is_err(lt_res) and _is_err(hi_res):
                errors.append(f"{nm}: 风控与资质核查失败")

            lt = _as_result(lt_res) if not _is_err(lt_res) else {}
            lp = lt.get("profile") if isinstance(lt, dict) and isinstance(lt.get("profile"), dict) else (lt if isinstance(lt, dict) else {})
            cm_obj = _as_result(cm_res) if not _is_err(cm_res) else {}
            pen_obj = _as_result(pen_res) if not _is_err(pen_res) else {}

            cm_rows = _first_list(cm_res) if not _is_err(cm_res) else []
            pen_rows = _first_list(pen_res) if not _is_err(pen_res) else []
            hi_rows = _first_list(hi_res) if not _is_err(hi_res) else []
            q_deduped = list(qual_pack.get("deduped") or [])

            cm_cnt = _total_of(cm_res, len(cm_rows)) if not _is_err(cm_res) else 0
            pen_cnt = _total_of(pen_res, len(pen_rows)) if not _is_err(pen_res) else 0
            hi_cnt = _total_of(hi_res, len(hi_rows)) if not _is_err(hi_res) else 0
            q_raw_tot = int(qual_pack.get("total") or 0)
            q_dedup_cnt = len(q_deduped)
            q_dup_removed = int(qual_pack.get("dup_removed") or 0)

            ex_cnt = _pick_int(lp, "enforcementTotal", "executedCount", "bzxrCount") or 0
            sx_cnt = _pick_int(lp, "edTotal", "dishonestCount", "sxCount") or 0
            xg_cnt = _pick_int(lp, "limitedTotal", "limitHighCount", "xgCount") or 0
            kt_cnt = _pick_int(lp, "caKaitingTotal", "courtCount", "ktggCount") or 0
            jd_cnt = _pick_int(lp, "jdTotal") or 0
            ca_cnt = _pick_int(lp, "caTotal") or 0

            # Dual-track Current (近12月/当前存续) vs Historical (12月前/已注销) split
            future_date_anoms = _count_future_date_anomalies(lp if isinstance(lp, Mapping) else {})
            dual = _rts.analyze_risk_bundle_dual(
                litigation_profile=lp if isinstance(lp, Mapping) and lp.get("text") != "查询数据为空" else None,
                penalties=pen_obj if isinstance(pen_obj, Mapping) and pen_obj.get("text") != "查询数据为空" else None,
                chattel_mortgage=cm_obj if isinstance(cm_obj, Mapping) and cm_obj.get("text") != "查询数据为空" else None,
            )
            dims = dual.get("dimensions") or {}
            cur_pen = int((dims.get("penalties") or {}).get("current") or 0)
            hist_pen = int((dims.get("penalties") or {}).get("historical") or 0)
            cur_cm = int((dims.get("chattel_mortgage") or {}).get("current") or 0)
            hist_cm = int((dims.get("chattel_mortgage") or {}).get("historical") or 0)
            cur_enf = int((dims.get("enforcement") or {}).get("current") or 0)
            hist_enf = int((dims.get("enforcement") or {}).get("historical") or 0)
            cur_jd = int((dims.get("judgments") or {}).get("current") or 0)
            hist_jd = int((dims.get("judgments") or {}).get("historical") or 0)
            cur_kt = int((dims.get("court_hearings") or {}).get("current") or 0)
            hist_kt = int((dims.get("court_hearings") or {}).get("historical") or 0)
            latest_enf_date = str((dims.get("enforcement") or {}).get("latest_current") or (dims.get("enforcement") or {}).get("latest_historical") or "")

            # High-tech enterprise certificate status
            hi_certs: List[Dict[str, str]] = []
            hi_valid = 0
            hi_expired = 0
            hi_latest_exp = ""
            for r in hi_rows:
                st = _text(r.get("certStatus")) or "-"
                exp = _text(r.get("certExpireTime")) or "-"
                pub = _text(r.get("certPublishTime")) or "-"
                if "有效" in st:
                    hi_valid += 1
                    if exp != "-" and (not hi_latest_exp or exp > hi_latest_exp):
                        hi_latest_exp = exp
                else:
                    hi_expired += 1
                hi_certs.append({
                    "certId": _text(r.get("certId")) or "-",
                    "certType": _text(r.get("certType")) or "高新技术企业",
                    "certStatus": st,
                    "certPublishTime": pub,
                    "certExpireTime": exp,
                    "certAuthority": _text(r.get("certAuthority")) or "-",
                })

            # Qualification level & type summary (deduped)
            nat_cnt = sum(1 for q in q_deduped if "国家" in str(q.get("qualificationLevel") or ""))
            prov_cnt = sum(1 for q in q_deduped if "省" in str(q.get("qualificationLevel") or ""))
            other_lvl_cnt = max(0, q_dedup_cnt - nat_cnt - prov_cnt)
            uniq_q_types: List[str] = []
            for q in q_deduped:
                qt = str(q.get("qualificationType") or "").strip()
                ql = str(q.get("qualificationLevel") or "").strip()
                lbl = f"{ql}{qt}" if ql and ql != "-" and ql not in qt else qt
                if lbl and lbl != "-" and lbl not in uniq_q_types:
                    uniq_q_types.append(lbl)

            qual_summary_parts: List[str] = []
            if hi_valid > 0:
                qual_summary_parts.append(f"有效高新技术企业（有效期至{hi_latest_exp or '未披露'}，累计认定{hi_cnt}次）")
            elif hi_cnt > 0:
                qual_summary_parts.append(f"历史高新技术企业（{hi_cnt}次，当前无有效记录）")
            if q_dedup_cnt > 0:
                lvl_str = f"国家级{nat_cnt}项/省级{prov_cnt}项" if (nat_cnt or prov_cnt) else f"{q_dedup_cnt}项"
                qual_summary_parts.append(f"企业资质{q_dedup_cnt}项（{lvl_str}：{'、'.join(uniq_q_types[:4])}）")
            qualification_summary = "；".join(qual_summary_parts) if qual_summary_parts else "未检出高新或省/国家级研发资质记录"

            risk_clues: List[str] = []
            if cur_cm > 0:
                risk_clues.append(f"有效/近12月动产抵押({cur_cm}条)")
            elif hist_cm > 0:
                risk_clues.append(f"历史/已注销动产抵押({hist_cm}条)")
            if cur_pen > 0:
                risk_clues.append(f"近12月行政处罚({cur_pen}条)")
            elif hist_pen > 0:
                risk_clues.append(f"历史行政处罚({hist_pen}条)")
            if sx_cnt > 0 or xg_cnt > 0:
                risk_clues.append(f"失信/限高({sx_cnt}/{xg_cnt})")
            if cur_enf > 0:
                risk_clues.append(f"近12月被执行({cur_enf}条，最新{latest_enf_date}；历史{hist_enf}条)")
            elif hist_enf > 0:
                risk_clues.append(f"历史被执行({hist_enf}条，近12月0条，最新{latest_enf_date})")
            elif ex_cnt > 0:
                risk_clues.append(f"被执行({ex_cnt}条)")
            if kt_cnt > 0:
                risk_clues.append(f"开庭累计({kt_cnt}条，近期样本{cur_kt}条)")

            has_current_hard = bool(sx_cnt > 0 or xg_cnt > 0 or cur_cm > 0 or cur_pen > 0)
            has_current_enf = bool(cur_enf > 0)
            has_alert = bool(has_current_hard or has_current_enf)
            if has_current_hard:
                audit_verdict = "优先现场核实当前或近12个月的设备抵押、行政处罚及失信、限高记录"
            elif has_current_enf:
                audit_verdict = f"关注复核（近12月新增被执行 {cur_enf} 条，无抵押/处罚）"
            elif hist_cm > 0 or hist_pen > 0 or hist_enf > 0:
                audit_verdict = "常规验厂（近12月清洁，仅存12个月前历史记录）"
            else:
                audit_verdict = "常规验厂（当前及历史均未见抵押、处罚与被执行记录）"

            return {
                "name": nm,
                "chattel_mortgage_count": cm_cnt,
                "current_mortgage_count": cur_cm,
                "historical_mortgage_count": hist_cm,
                "penalty_count": pen_cnt,
                "current_penalty_count": cur_pen,
                "historical_penalty_count": hist_pen,
                "executed_count": ex_cnt,
                "current_enforcement_count": cur_enf,
                "historical_enforcement_count": hist_enf,
                "latest_enforcement_date": latest_enf_date or "-",
                "dishonest_count": sx_cnt,
                "limited_count": xg_cnt,
                "kaiting_count": kt_cnt,
                "current_kaiting_count": cur_kt,
                "historical_kaiting_count": hist_kt,
                "judgment_count": jd_cnt,
                "current_judgment_count": cur_jd,
                "historical_judgment_count": hist_jd,
                "court_annc_count": ca_cnt,
                "litigation_summary": f"被执行 {ex_cnt}（近12月 {cur_enf} / 历史 {hist_enf}）｜失信 {sx_cnt}｜限高 {xg_cnt}｜开庭 {kt_cnt}｜裁判 {jd_cnt}",
                "qualifications_raw_total": q_raw_tot,
                "qualifications_fetched": int(qual_pack.get("fetched") or 0),
                "qualifications_pages": int(qual_pack.get("pages") or 0),
                "qualifications_deduped_count": q_dedup_cnt,
                "qualifications_dup_removed": q_dup_removed,
                "national_qual_count": nat_cnt,
                "provincial_qual_count": prov_cnt,
                "other_qual_count": other_lvl_cnt,
                "qualifications_list": q_deduped,
                "hitech_total": hi_cnt,
                "hitech_valid_count": hi_valid,
                "hitech_expired_count": hi_expired,
                "hitech_latest_expire": hi_latest_exp or "-",
                "hitech_certs": hi_certs,
                "qualification_summary": qualification_summary,
                "risk_clues": "；".join(risk_clues) or "当前及历史均未检出动产抵押、行政处罚或被执行记录",
                "risk_dual_track": dual,
                "risk_dual_verdict": str(dual.get("verdict") or "-"),
                "current_risk_count": int(dual.get("current_count") or 0),
                "historical_risk_count": int(dual.get("historical_count") or 0),
                "future_date_anomalies": future_date_anoms,
                "audit_verdict": audit_verdict,
                "has_alert": has_alert,
            }

        results = await asyncio.gather(*(_one(nm) for nm in uniq_targets))

    return {
        "factory_probes": list(results),
        "probed_count": len(results),
        "alert_count": sum(1 for x in results if x["has_alert"]),
        "total_qual_dups_removed": sum(int(x.get("qualifications_dup_removed") or 0) for x in results),
        "total_future_date_anomalies": sum(int(x.get("future_date_anomalies") or 0) for x in results),
        "errors": errors[:10],
    }


def probe_factory_risk_and_quals(
    targets: Sequence[str],
    *,
    max_entities: int = 10,
    max_qual_pages: int = 6,
) -> Dict[str, Any]:
    """Synchronously probe target factory (or top candidate factories) using factory-insight's own risk & qualification tools."""
    if not targets or max_entities <= 0:
        return {"factory_probes": [], "probed_count": 0, "alert_count": 0, "errors": []}
    try:
        return asyncio.run(_probe_async(targets, max_entities=max_entities, max_qual_pages=max_qual_pages))
    except Exception as exc:
        return {"factory_probes": [], "probed_count": 0, "alert_count": 0, "errors": [f"工厂风控与资质核查异常: {exc}"]}
