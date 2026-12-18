"""Recover failed search pages by verifying and reading individual positions."""

from contextlib import ExitStack
import os
from pathlib import Path
from typing import Any, Callable

from common import _pagination_total, billing_unconfirmed
from factory_hygiene import norm_key
from page_checkpoint import CheckpointUnavailable, PageCheckpoint, checkpoint_source, open_page_checkpoint


_SEARCH_WINDOW_ROWS = 1000
# Verified on the source against the failing position and its readable neighbors.
_ROW_QUERY_ERROR = 51000


def is_factory_search_window_boundary(payload: Any, page_size: int, page: int, total: int | None) -> bool:
    return (total is not None and total > _SEARCH_WINDOW_ROWS and (page - 1) * page_size == _SEARCH_WINDOW_ROWS
            and isinstance(payload, dict) and set(payload) <= {"resultList", "total"}
            and payload.get("resultList", []) == [] and payload.get("total") is None)


def mark_factory_search_window(result: dict) -> None:
    info = result["_pagination"]
    info.update(
        observed_window_rows=_SEARCH_WINDOW_ROWS, reported_total=info["upstream_total"],
        stop_reason="suspected_display_window", source_exhausted=False, latest_total=None,
        upstream_total=None, total_pages=None, estimated_calls=None,
        remaining_rows=None, remaining_pages=None, unfetched_rows=None,
    )
    result.pop("total", None)


def search_failure_details(payload: Any) -> dict:
    if isinstance(payload, dict) and not (payload.get("_mcp_error") or payload.get("isError") is True):
        raw = payload.get("_raw", payload)
        if isinstance(raw, dict) and raw.get("isError") is not True and raw.get("code") in (
            "API_ERROR", "ACCESS_DENIED", "PARAMETER_ERROR", "INVALID_RESPONSE",
            "HTTP_ERROR", "CONNECT_TIMEOUT", "TRANSPORT_ERROR",
        ):
            failure = {"failure_code": raw["code"]}
            gateway_code = raw.get("gateway_code")
            if type(gateway_code) is int and 0 <= gateway_code <= 999999:
                failure["gateway_code"] = gateway_code
            http_status = raw.get("http_status")
            if type(http_status) is int and 400 <= http_status <= 599:
                failure["http_status"] = http_status
            return failure
    return {}


def is_confirmed_row_query_failure(details: dict) -> bool:
    return details.get("failure_code") == "API_ERROR" and details.get("gateway_code") == _ROW_QUERY_ERROR


def recover_search_window(
    call: Callable[[str, dict], Any],
    tool: str,
    args: dict,
    result: dict,
    budget: int,
    *,
    overlapping_rows: list[Any] | None = None,
) -> None:
    """Keep verified positions and recover each confirmed gap within the shared budget."""
    info = result["_pagination"]
    rows = result["resultList"]
    total = info["upstream_total"]
    size = args["pageSize"]
    failed = info["failed_page"]
    if (info["stop_reason"] != "error" or (overlapping_rows is None and not is_confirmed_row_query_failure(info))
            or failed is None or failed <= 1 or info["collection_mode"] != "coverage" or total is None):
        return
    first_position = (failed - 1) * size + 1
    last_position = min(failed * size, total)
    if (len(rows) != first_position - 1 or last_position < first_position
            or (overlapping_rows is None and budget <= info["pages_fetched"] + 1)):
        return
    ids = {norm_key(row.get("nameId")) for row in rows if isinstance(row, dict)}
    if "" in ids or len(ids) != len(rows):
        return

    attempts: list[dict] = []
    missing: list[int] = []
    recovery_pages: list[int] = []
    seen: set[str] = set(ids)
    reused: list[int] = []
    reason = "recovery_budget"
    root = Path(__file__).resolve().parents[1]
    drift_page: int | None = None
    prefix_rows = 0
    sample_pages: list[int] = []
    sample_missing: list[int] = []
    overlap_rows = 0
    preceding_id = norm_key(rows[-1]["nameId"])

    def begin_sample(page: int) -> None:
        nonlocal drift_page, prefix_rows
        drift_page = page
        prefix_rows = len(rows)

    def read(index: int, page_size: int, *, anchor_id: str | None = None) -> tuple[str, list[Any]]:
        cp = checkpoints.get(page_size)
        response = cp.load(index) if cp else None
        if response is not None and drift_page is not None:
            # An older ordered snapshot cannot support a post-drift sample.
            return "checkpoint_interrupted", []
        fresh = response is None
        if fresh and cp:
            if cp.billing_page is not None:
                return "billing_unconfirmed", []
            if cp.interrupted_page is not None:
                return "checkpoint_interrupted", []
            cp.begin(index)
        attempts.append({"page_index": index, "page_size": page_size})
        info["pages_fetched"] += 1
        if fresh:
            try:
                response = call(tool, {**args, "pageSize": page_size, "pageIndex": index})
            except Exception:
                response = {"code": "BILLING_UNKNOWN"}
        else:
            reused.append(index)
            attempts[-1]["checkpoint_reused"] = True
        pending = billing_unconfirmed(response)
        raw = response if isinstance(response, dict) else {}
        new_total = _pagination_total(raw.get("total"))
        records = raw.get("resultList")
        rows_on_page = records if isinstance(records, list) else []
        info["rows_fetched"] += len(rows_on_page)
        meta = raw.get("meta")
        details = search_failure_details(raw)
        attempts[-1].update(details)
        failure = details.get("failure_code")
        if pending:
            status = "billing_unconfirmed"
        elif is_confirmed_row_query_failure(details) and not rows_on_page:
            status = "upstream_error"
        elif failure or any(raw.get(key) for key in ("error", "_error", "isError", "_mcp_error")):
            status = "error"
        elif isinstance(meta, dict) and (meta.get("totalCapped") is True or meta.get("truncated")):
            status = "error"
        elif is_factory_search_window_boundary(response, page_size, index, total):
            status = "suspected_display_window"
        elif new_total is None:
            status = "missing_total"
        elif new_total != total:
            info["latest_total"] = new_total
            status = "total_changed"
        elif len(rows_on_page) != min(page_size, total - (index - 1) * page_size):
            status = "count_mismatch"
        elif not rows_on_page or not all(isinstance(row, dict) and norm_key(row.get("nameId")) for row in rows_on_page):
            status = "position_drift"
        elif anchor_id is not None:
            status = "ok" if norm_key(rows_on_page[0].get("nameId")) == anchor_id else "position_drift"
        else:
            keys = {norm_key(row["nameId"]) for row in rows_on_page}
            if page_size == size and keys <= seen:
                status = "repeated_page"
            elif keys & seen or len(keys) != len(rows_on_page):
                status = "sample_overlap" if page_size == size or drift_page is not None else "position_drift"
            else:
                status = "ok"
        attempts[-1]["status"] = status
        # Only validated pages become reusable across runs.
        if cp and fresh:
            if status == "billing_unconfirmed":
                cp.mark_billing(index)
            elif status == "ok" and drift_page is None:
                cp.save(index, {"total": total, "resultList": rows_on_page}, total=total)
            else:
                cp.finish(index)
        if cp and status in {"total_changed", "position_drift", "repeated_page"}:
            cp.invalidate()
        if status in {"ok", "sample_overlap"}:
            info["pages_succeeded"] += 1
        return status, rows_on_page

    def append(records: list[Any]) -> None:
        nonlocal preceding_id, overlap_rows
        for row in records:
            preceding_id = norm_key(row["nameId"])
            if preceding_id in seen:
                overlap_rows += 1
            else:
                seen.add(preceding_id)
                rows.append(row)

    def recover_page(page: int) -> str:
        recovery_pages.append(page)
        if info["pages_fetched"] >= budget:
            return "recovery_budget"
        preceding_position = (page - 1) * size
        if preceding_position in missing or preceding_position in sample_missing:
            return "position_drift"
        anchor, _ = read(preceding_position, 1, anchor_id=preceding_id)
        if anchor != "ok":
            return "error" if anchor == "upstream_error" else anchor
        for position in range(preceding_position + 1, min(page * size, total) + 1):
            if info["pages_fetched"] >= budget:
                return "recovery_budget"
            status, records = read(position, 1)
            if status == "upstream_error":
                (sample_missing if drift_page is not None else missing).append(position)
            elif status not in {"ok", "sample_overlap"}:
                return status
            else:
                append(records)
        return "ok"

    def continue_after_gap() -> str:
        if overlapping_rows is not None:
            info["rows_fetched"] += len(overlapping_rows)
            if {norm_key(row["nameId"]) for row in overlapping_rows} <= seen:
                return "repeated_page"
            begin_sample(failed)
            append(overlapping_rows)
            sample_pages.append(failed)
            info["pages_succeeded"] += 1
        else:
            status = recover_page(failed)
            if status != "ok":
                return status
        for page in range(failed + 1, info["total_pages"] + 1):
            if info["pages_fetched"] >= budget:
                return "recovery_budget"
            status, records = read(page, size)
            info["attempted_pages"].append(page)
            if status == "upstream_error":
                status = recover_page(page)
                if status != "ok":
                    return status
                if drift_page is not None:
                    sample_pages.append(page)
            elif status in {"ok", "sample_overlap"}:
                if status == "sample_overlap" and drift_page is None:
                    begin_sample(page)
                append(records)
                (sample_pages if drift_page is not None else info["sampled_pages"]).append(page)
            else:
                return status
        return "position_drift" if drift_page is not None else "position_gap" if missing else "total_exhausted"

    checkpoints: dict[int, PageCheckpoint | None] = {}
    try:
        with ExitStack() as stack:
            if os.getenv("HANDAAS_CHECKPOINT_BATCH"):
                source = checkpoint_source(root, tool)
                for page_size in (size, 1):
                    checkpoints[page_size] = stack.enter_context(open_page_checkpoint(
                        root, source=source, tool=tool, arguments={**args, "pageSize": page_size}, page_size=page_size,
                    ))
            reason = continue_after_gap()
    except CheckpointUnavailable:
        reason = "checkpoint_interrupted"
    accepted = len(rows)
    remaining = total - accepted if reason in {"position_gap", "total_exhausted", "recovery_budget"} else None
    info.update(
        recovery_attempts=attempts, recovery_pages=recovery_pages, missing_positions=missing, stop_reason=reason,
        rows_accepted=accepted, rows_scanned=accepted, sample_count=accepted,
        source_exhausted=reason == "total_exhausted",
        remaining_rows=remaining, unfetched_rows=remaining,
        remaining_pages=(0 if reason == "total_exhausted" else None),
    )
    if "pages_requested" in info:
        info["pages_requested"] += len(attempts) - len(reused)
        info["checkpoint_pages"].extend(reused)
    if reason == "billing_unconfirmed":
        info["billing_status"] = result["billing_status"] = "unconfirmed"
    elif reason == "suspected_display_window":
        mark_factory_search_window(result)
    if drift_page is not None:
        # Only the prefix has an ordered coverage claim.
        if reason == "total_changed":
            info["recovery_latest_reported_total"] = info["latest_total"]
        info.update(
            position_drift_page=drift_page, prefix_rows=prefix_rows, recovery_sample_rows=accepted - prefix_rows,
            recovery_sample_pages=sample_pages, recovery_sample_missing_positions=sample_missing,
            recovery_overlap_rows=overlap_rows, collection_mode="sample", reported_total=total,
            upstream_total=None, latest_total=None, total_pages=None, estimated_calls=None, source_exhausted=False,
            remaining_rows=None, remaining_pages=None, unfetched_rows=None,
        )
        result.pop("total", None)
