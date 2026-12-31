#!/usr/bin/env python3
"""Generate 4-Sheet Factory Production Audit & Equipment Inventory Workbook (.xlsx)."""
from __future__ import annotations

import math
import pathlib
import unicodedata
from typing import Any, Mapping, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from factory_audit_model import build_factory_audit_model


_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")

_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0B3768")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")

_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _lines(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    ws.cell(1, 1, title).font = _TITLE_FONT
    ws.cell(2, 1, subtitle).font = _MUTED_FONT
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 24
    return 4


def _table(ws, start_row: int, headers: Sequence[str], rows: Sequence[Sequence[Any]], widths: Sequence[float], *, wrap_cols: set[int] | None = None, center_cols: set[int] | None = None) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 26
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = _NAVY_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, "当前未返回明细记录（请实地验厂核对）。")
        c.fill = _ZEBRA_FILL
        c.font = _MUTED_FONT
        for idx in range(1, len(headers) + 1):
            ws.cell(start_row + 1, idx).border = _BORDER
        ws.row_dimensions[start_row + 1].height = 24
        return start_row + 3
    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        for c_i, val in enumerate(row, start=1):
            cell = ws.cell(cur, c_i, val if val not in (None, "") else "-")
            cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
            cell.font = _BOLD_FONT if c_i == 1 else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(str(cell.value), widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(22, min(110, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def build_factory_workbook(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Write Factory Capabilities, L3 Sanity Audit & Optional L4 Risk/Qual Penetration Workbook (.xlsx)."""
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
    wb = openpyxl.Workbook()

    ws1 = wb.active
    ws1.title = "工厂档案与产能核验"
    sub = model["audit_note"]
    if hygiene.get("summary_text"):
        sub += f" ｜ 首步质检：{hygiene['summary_text']}"
    r = _banner(ws1, 4, f"{model['subject_name']} · 工厂实地验厂底稿与合理性核验", sub)
    ws1.cell(r, 1, "一、工厂基本档案").font = _SEC_FONT
    r += 1
    p_rows = [[k, v, "现场审厂需核对厂房产权/租赁合同及实际场地", "基础档案"] for k, v in (model.get("profile") or {}).items()]
    if deep_probe_enabled and forensics:
        p_rows.append([
            "设备抵押与资质穿透",
            f"已穿透 {fkpis.get('probed_factories', 0)} 家（风险预警 {fkpis.get('chattel_or_penalty_alerts', 0)} 家）",
            "详见 动产抵押罚单与资质穿透 Sheet",
            "深度穿透",
        ])
    r = _table(ws1, r, ["档案字段", "平台返回线索", "审厂核对要点", "来源"], p_rows, [24, 42, 42, 14], wrap_cols={2, 3}, center_cols={4})

    sub_agg = model.get("subsidiary_aggregation") if isinstance(model.get("subsidiary_aggregation"), Mapping) else {}
    sub_factories = [x for x in (model.get("subsidiary_factories") or []) if isinstance(x, Mapping)]
    if sub_agg.get("triggered") and sub_factories:
        ws1.cell(r, 1, "二、核心制造子公司工厂档案补充（独立主体口径）").font = _SEC_FONT
        r += 1
        sf_rows = [
            [
                x.get("entity"),
                f"规模：{x.get('factory_scale', '-')} ｜ 面积：{x.get('plant_area', '-')} ｜ 产线：{x.get('production_lines', '-')} ｜ 人员：{x.get('staff_scale', '-')}",
                f"主营类目：{x.get('product_categories') or x.get('main_products') or '-'} ｜ 认证：{x.get('certs', '-')}",
                x.get("relation") or "制造子公司",
            ]
            for x in sub_factories
        ]
        r = _table(ws1, r, ["制造子公司主体", "厂房/产线/人员概况", "主营产品与认证线索", "口径标注"], sf_rows, [28, 42, 42, 18], wrap_cols={1, 2, 3}, center_cols={4})

    if forensics.get("capacity_sanity_checks"):
        chk_title = "厂房/产线/人员/产品规模交叉核验" if extended_enabled else "厂房/产线/人员规模交叉核验"
        ws1.cell(r, 1, ("三、" if (sub_agg.get("triggered") and sub_factories) else "二、") + chk_title).font = _SEC_FONT
        r += 1
        sc_rows = [[x["dimension"], x["observed_values"], x["audit_status"], x["note"]] for x in (forensics.get("capacity_sanity_checks") or [])]
        r = _table(ws1, r, ["核验维度", "交叉观测值", "核验状态", "审厂提醒"], sc_rows, [26, 44, 18, 36], wrap_cols={2, 4}, center_cols={3})

    if extended_enabled and model.get("info_ext"):
        ws1.cell(r, 1, "扩展补充档案").font = _SEC_FONT
        r += 1
        e_rows = [[k, str(v), "扩展档案返回原值", "扩展档案"] for k, v in model["info_ext"].items()]
        _table(ws1, r, ["扩展字段", "内容", "来源口径", "类别"], e_rows, [24, 48, 28, 14], wrap_cols={2}, center_cols={4})
    ws1.freeze_panes = "A5"

    ws2 = wb.create_sheet("产线设备与OEM拆解")
    r = _banner(ws2, 3, f"{model['subject_name']} · 产线设备、管理体系认证与 OEM/ODM 拆解", "重点复核认证原件有效期与产线实际开机率。")
    ws2.cell(r, 1, "一、平台披露产线与品控指标").font = _SEC_FONT
    r += 1
    c_rows = [[k, v, "须现场拍照核验铭牌/检定标识"] for k, v in (model.get("capabilities") or {}).items()]
    r = _table(ws2, r, ["制造/品控指标", "公开线索值", "现场稽核动作"], c_rows, [26, 48, 36], wrap_cols={2, 3})
    if forensics.get("oem_odm_breakdown"):
        ws2.cell(r, 1, "二、OEM/ODM 能力拆解与实地验厂清单").font = _SEC_FONT
        r += 1
        oem_rows = [[x["capability"], x["clue"], x["onsite_check"]] for x in (forensics.get("oem_odm_breakdown") or [])]
        _table(ws2, r, ["能力项", "当前公开线索", "现场验厂必查项"], oem_rows, [26, 44, 46], wrap_cols={2, 3})
    ws2.freeze_panes = "A5"

    if extended_enabled:
        ws3 = wb.create_sheet("主营产品类目结构")
        r = _banner(ws3, 3, f"{model['subject_name']} · 工厂主营产品类目与细分产品清单", "按清洗后产品类目统计聚合，并结合工厂简介补提细分产品线索。")
        ps_rows = [[x.get("产品类目"), x.get("数量"), "平台类目统计"] for x in (model.get("product_stats") or [])]
        # Extract concrete sub-products from forensics sanity checks when category is coarse/other
        if len(ps_rows) <= 2:
            for sc in (forensics.get("capacity_sanity_checks") or []):
                obs = str(sc.get("observed_values") or "")
                if "简介补提产品线索：" in obs:
                    raw_clues = obs.split("简介补提产品线索：", 1)[1].split("｜")[0]
                    for prod in [p.strip() for p in raw_clues.replace("，", "、").split("、") if p.strip()]:
                        ps_rows.append([prod, "-", "工厂简介提取主营产品"])
        _table(ws3, r, ["产品类目 / 细分产品", "记录数", "来源口径"], ps_rows, [34, 16, 26], center_cols={2})
        ws3.freeze_panes = "A5"

    sr_rows = [
        [x.get("企业名称"), x.get("名称含关键词") or "-", x.get("主营产品") or x.get("主营产品原文"), x.get("地区/地址") or "-", x.get("注册资本")]
        for x in (model.get("search_rows") or [])
    ] if extended_enabled else []
    if extended_enabled and (forensics.get("peer_regional_benchmark") or sr_rows):
        ws4 = wb.create_sheet("候选工厂与区域对照")
        r = _banner(ws4, 5, f"{model['subject_name']} · 工厂检索与同业区域对照", "供多备选寻源横向比对。")
        if forensics.get("peer_regional_benchmark"):
            ws4.cell(r, 1, "一、同业区域与样本对照摘要").font = _SEC_FONT
            r += 1
            pb_rows = [[x["metric"], x["value"], x["note"], "", ""] for x in (forensics.get("peer_regional_benchmark") or [])]
            r = _table(ws4, r, ["对照指标", "观测值", "口径说明", "", ""], pb_rows, [26, 36, 42, 12, 12], wrap_cols={2, 3})
        if sr_rows:
            ws4.cell(r, 1, "二、候选工厂检索明细" if forensics.get("peer_regional_benchmark") else "一、候选工厂检索明细").font = _SEC_FONT
            r += 1
            _table(ws4, r, ["候选工厂名称", "名称命中", "主营产品(标签摘要)", "地区/地址", "注册资本"], sr_rows, [32, 14, 40, 28, 18], wrap_cols={1, 3, 4}, center_cols={2})
        ws4.freeze_panes = "A5"

    # Risk & Qual Sheet STRICTLY omitted when deep_probe_enabled=False
    if deep_probe_enabled and forensics:
        ws5 = wb.create_sheet("处罚、司法及资质核查")
        r = _banner(
            ws5, 7,
            f"{model['subject_name']} · 动产抵押、行政处罚、涉诉时效分层与高新资质核查",
            "区分当前存续/近12个月新增风险与12个月前历史记录，并全量多页汇总企业资质与高新技术企业证书。",
        )
        f_probes = list(forensics.get("factory_probes") or [])
        if f_probes:
            fp_rows = [
                [
                    x.get("name"),
                    f"{x.get('current_mortgage_count', x.get('chattel_mortgage_count', 0))} / {x.get('historical_mortgage_count', 0)}",
                    f"{x.get('current_penalty_count', x.get('penalty_count', 0))} / {x.get('historical_penalty_count', 0)}",
                    f"{x.get('current_enforcement_count', 0)} / {x.get('historical_enforcement_count', x.get('executed_count', 0))}",
                    x.get("litigation_summary"),
                    x.get("qualification_summary"),
                    x.get("audit_verdict") or x.get("risk_clues"),
                ]
                for x in f_probes
            ]
            r = _table(
                ws5, r,
                ["核验工厂名称", "动产抵押(当/历)", "行政处罚(当/历)", "被执行(当/历)", "诉讼画像摘要", "高新与省/国家级资质", "验厂合规结论"],
                fp_rows,
                [28, 16, 16, 16, 30, 32, 34],
                wrap_cols={1, 5, 6, 7},
                center_cols={2, 3, 4},
            )
            # Full deduped qualifications list for primary factory
            p0 = f_probes[0]
            q_list = list(p0.get("qualifications_list") or [])
            if q_list:
                ws5.cell(r, 1, f"企业研发与创新资质全量清单（去重有效 {len(q_list)} 项，原始 {p0.get('qualifications_raw_total', len(q_list))} 项）").font = _SEC_FONT
                r += 1
                q_rows = [
                    [
                        q.get("qualificationType") or "-",
                        q.get("qualificationLevel") or "-",
                        q.get("qualificationClasses") or "-",
                        q.get("publishYear") or "-",
                        q.get("publishDate") or "-",
                        q.get("agency") or "-",
                        "、".join(q.get("highTechIndustryList") or []) or "-",
                    ]
                    for q in q_list
                ]
                r = _table(
                    ws5, r,
                    ["资质类型", "资质级别", "资质分类", "发布年份", "发布日期", "认定机构", "高新行业分类"],
                    q_rows,
                    [24, 14, 20, 12, 14, 28, 30],
                    wrap_cols={1, 6, 7},
                    center_cols={2, 4, 5},
                )
            hi_list = list(p0.get("hitech_certs") or [])
            if hi_list:
                ws5.cell(r, 1, f"高新技术企业认定证书明细（共 {len(hi_list)} 条，有效 {p0.get('hitech_valid_count', 0)} 项）").font = _SEC_FONT
                r += 1
                hi_rows = [
                    [
                        h.get("certId") or "-",
                        h.get("certType") or "-",
                        h.get("certStatus") or "-",
                        h.get("certPublishTime") or "-",
                        h.get("certExpireTime") or "-",
                        h.get("certAuthority") or "-",
                        "-",
                    ]
                    for h in hi_list
                ]
                _table(
                    ws5, r,
                    ["证书编号", "资质类别", "证书状态", "颁证日期", "截止日期", "发证机构", "备注"],
                    hi_rows,
                    [22, 18, 12, 14, 14, 28, 12],
                    wrap_cols={6},
                    center_cols={3, 4, 5},
                )
        else:
            ws5.cell(r, 1, f"已执行动产抵押、行政处罚与资质核查（核查 {fkpis.get('probed_factories', 0)} 家主体），暂未检出动产抵押、行政处罚或专项资质记录。").font = _MUTED_FONT
        ws5.freeze_panes = "A5"

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out
