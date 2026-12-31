#!/usr/bin/env python3
"""L3 capacity/resource sanity check, OEM/ODM breakdown & peer regional benchmark + L4 factory probe for factory-insight-skill."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    return " ".join(str(v).split()) or default


def _first_num(v: Any) -> Optional[float]:
    if v in (None, "", "-", "—") or isinstance(v, bool):
        return None
    m = re.search(r"\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group(0)) if m else None


def _build_dry_run_forensics(
    subject_name: str,
    *,
    extended_enabled: bool,
    deep_probe_enabled: bool,
) -> Dict[str, Any]:
    f_probes = (
        [
            {
                "name": subject_name,
                "chattel_mortgage_count": 1,
                "current_mortgage_count": 1,
                "historical_mortgage_count": 0,
                "penalty_count": 0,
                "current_penalty_count": 0,
                "historical_penalty_count": 0,
                "executed_count": 0,
                "current_enforcement_count": 0,
                "historical_enforcement_count": 0,
                "dishonest_count": 0,
                "limited_count": 0,
                "kaiting_count": 2,
                "current_kaiting_count": 1,
                "historical_kaiting_count": 1,
                "judgment_count": 1,
                "current_judgment_count": 0,
                "historical_judgment_count": 1,
                "litigation_summary": "被执行 0（近12月 0 / 历史 0）｜失信 0｜限高 0｜开庭 2｜裁判 1",
                "qualifications_raw_total": 4,
                "qualifications_deduped_count": 4,
                "qualifications_dup_removed": 0,
                "national_qual_count": 1,
                "provincial_qual_count": 3,
                "qualifications_list": [
                    {"qualificationType": "企业技术中心", "qualificationLevel": "省级", "qualificationClasses": "科技研发与创新类", "publishYear": "2025", "publishDate": "2025-11-20", "agency": "广东省工业和信息化厅"},
                    {"qualificationType": "专精特新中小企业", "qualificationLevel": "省级", "qualificationClasses": "企业创新与成长类", "publishYear": "2024", "publishDate": "2024-08-15", "agency": "广东省工业和信息化厅"},
                ],
                "hitech_total": 2,
                "hitech_valid_count": 1,
                "hitech_expired_count": 1,
                "hitech_latest_expire": "2027-12-20",
                "hitech_certs": [
                    {"certId": "GR202444000001", "certType": "高新技术企业", "certStatus": "有效", "certPublishTime": "2024-12-20", "certExpireTime": "2027-12-20", "certAuthority": "广东省认定机构办公室"},
                ],
                "qualification_summary": "有效高新技术企业（有效期至2027-12-20）；企业资质4项（国家级1项/省级3项）",
                "risk_clues": "有效/近12月动产抵押(1条)；开庭累计(2条)",
                "risk_dual_verdict": "当前或近12个月的重大合规事项待核实",
                "current_risk_count": 2,
                "historical_risk_count": 1,
                "audit_verdict": "优先现场核实当前或近12个月的设备抵押、行政处罚及失信、限高记录",
                "has_alert": True,
            }
        ]
        if deep_probe_enabled
        else []
    )
    sanity_checks: List[Dict[str, str]] = [
        {
            "dimension": "厂房面积 / 产线 / 人员规模交叉核验",
            "observed_values": "厂房面积与产线/人数线索已并列，需现场复核实际开机线体数",
            "audit_status": "待实地复核",
            "note": "平台填报口径不可直接推算真实产能利用率或交付周期",
        },
    ]
    if extended_enabled:
        sanity_checks.append({
            "dimension": "主营产品总数 vs 类目统计覆盖度",
            "observed_values": "类目统计已归集核心主营大类，未出现单一“其他”类目失真",
            "audit_status": "结构可参考",
            "note": "若主营产品数与分类合计差距显著，须索要完整产品目录与BOM清单",
        })
    sanity_checks.append({
        "dimension": "账期风险标签口径边界",
        "observed_values": "按上游原始账期风险标签展示",
        "audit_status": "仅作上游提示",
        "note": "不将账期标签扩写为付款条款或回款履约事实",
    })
    equip_onsite = (
        "核对关键设备铭牌、折旧产权归属及是否存在融资租赁/动产抵押"
        if deep_probe_enabled
        else "核对关键设备铭牌、折旧年限与实际产权归属"
    )
    oem_odm_breakdown = [
        {"capability": "OEM / ODM 加工与打样能力", "clue": "平台披露支持定制打样与批量加工", "onsite_check": "核验近 6 个月真实大客户出货单、工装夹具与首件检验记录"},
        {"capability": "品质管控与检测体系", "clue": "披露 ISO9001 管理体系认证与专职品控人员", "onsite_check": "现场查验体系证书原件有效期、实验室计量检定证书与不良品追溯台账"},
        {"capability": "设备资产与产线自动化", "clue": "披露多条自动化/半自动产线", "onsite_check": equip_onsite},
    ]
    peer_regional_benchmark = (
        [
            {"metric": "同业候选地区分布", "value": "广东/浙江等制造集聚区", "note": "仅对上游显式返回地区字段的样本统计，不反填缺失地区"},
            {"metric": "候选样本资本与成立年限", "value": "候选样本 2 家", "note": "仅作多备选寻源对照，不替代现场审厂"},
        ]
        if extended_enabled
        else []
    )
    method_base = (
        "执行厂房/产线/人数/产品规模合理性交叉核验、OEM/ODM 验厂拆解与同业对照"
        if extended_enabled
        else "执行厂房/产线/人数规模合理性交叉核验与 OEM/ODM 验厂拆解"
    )
    methodology = method_base + (
        "，并同步核查动产抵押（核心设备质押）、环保/安监行政处罚、涉诉时效分层与高新/企业资质。"
        if deep_probe_enabled
        else "。"
    )
    return {
        "dry_run": True,
        "extended_enabled": bool(extended_enabled),
        "deep_probe_enabled": bool(deep_probe_enabled),
        "summary_kpis": {
            "sanity_check_count": len(sanity_checks),
            "oem_odm_items": len(oem_odm_breakdown),
            "peer_sample_count": 2 if extended_enabled else 0,
            "probed_factories": len(f_probes),
            "chattel_or_penalty_alerts": sum(1 for x in f_probes if x["has_alert"]),
        },
        "capacity_sanity_checks": sanity_checks,
        "oem_odm_breakdown": oem_odm_breakdown,
        "peer_regional_benchmark": peer_regional_benchmark,
        "factory_probes": f_probes,
        "probe_errors": [],
        "methodology": methodology,
    }


def build_factory_forensics(
    audit_model: Mapping[str, Any],
    *,
    probe_result: Optional[Mapping[str, Any]] = None,
    extended_enabled: bool = True,
    deep_probe_enabled: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Compute L3 capacity sanity cross-check, OEM/ODM breakdown & peer regional benchmark + L4 risk/qual probe."""
    subject_name = _s(audit_model.get("subject_name"), "目标工厂")
    if dry_run:
        return _build_dry_run_forensics(
            subject_name,
            extended_enabled=extended_enabled,
            deep_probe_enabled=deep_probe_enabled,
        )

    profile = audit_model.get("profile") if isinstance(audit_model.get("profile"), Mapping) else {}
    cap = audit_model.get("capabilities") if isinstance(audit_model.get("capabilities"), Mapping) else {}
    info_ext = (audit_model.get("info_ext") if isinstance(audit_model.get("info_ext"), Mapping) else {}) if extended_enabled else {}
    pstats = list(audit_model.get("product_stats") or []) if extended_enabled else []
    srows = list(audit_model.get("search_rows") or []) if extended_enabled else []
    certs = list(audit_model.get("certs") or [])

    # 1. Capacity & resource sanity cross-check (map actual factory_info_ext keys too)
    area = _s(profile.get("厂房面积") or cap.get("厂房面积") or info_ext.get("factoryAreaValue") or info_ext.get("factoryArea"))
    lines = _s(cap.get("生产线数") or profile.get("生产线数") or info_ext.get("productionLineNum"))
    staff = _s(profile.get("员工规模") or cap.get("员工人数") or cap.get("工人人数") or info_ext.get("enterpriseScaleAlgValueV2") or info_ext.get("staffScale"))
    monthly_val = _s(cap.get("月产值") or profile.get("月产值") or info_ext.get("monthlyOutput") or info_ext.get("annualTurnoverAlgValueV2"))
    f_scale = _s(profile.get("工厂规模") or info_ext.get("factoryScale"))
    main_prod_cnt = (
        _first_num(
            audit_model.get("main_product_count")
            or profile.get("主营产品数")
            or cap.get("主营产品数")
            or info_ext.get("mainProductCount")
        )
        if extended_enabled
        else None
    )
    cat_sum = sum(int(_first_num(r.get("数量")) or 0) for r in pstats if isinstance(r, Mapping))

    sanity_checks: List[Dict[str, str]] = []
    area_n, lines_n, staff_n = _first_num(area), _first_num(lines), _first_num(staff)
    if any(x != "-" for x in (area, lines, staff, monthly_val)):
        mismatch_note = "平台填报口径仅作审厂前底稿，须现场核查真实开机率与在岗人数"
        status = "待实地复核"
        if lines_n and staff_n and lines_n > 0 and staff_n / lines_n < 2:
            status = "配比异常提示"
            mismatch_note = f"披露人数({staff})与产线数({lines})配比偏低（均值<2人/线），需核实是否全自动产线或产线停机/虚报"
        elif area_n and lines_n and lines_n >= 10 and area_n < 500:
            status = "面积/产线冲突提示"
            mismatch_note = f"披露产线数({lines})较多而厂房面积({area})偏小，需核实面积单位或是否存在委外代工"
        elif area_n and area_n <= 500 and ((staff_n and staff_n >= 500) or f_scale == "大型"):
            status = "规模/面积背离提示"
            mismatch_note = f"企业规模({f_scale}/{staff})属大型制造主体，但平台登记厂房面积仅 {area}，高度疑似平台字段截断或仅录单个车间，须以实地园区勘察为准"
        obs_items = [
            f"{lbl}：{val}"
            for lbl, val in (
                ("工厂规模", f_scale),
                ("厂房面积", area),
                ("产线数", lines),
                ("人员规模", staff),
                ("产值/营收", monthly_val),
            )
            if val and val != "-"
        ]
        sanity_checks.append({
            "dimension": "厂房面积 / 产线 / 人员 / 营收规模交叉核验",
            "observed_values": " ｜ ".join(obs_items) if obs_items else "基础产能规模字段待实地核验",
            "audit_status": status,
            "note": mismatch_note,
        })
    # Extract granular product keywords from factory description when product_stats only returns fallback "其他"
    desc_text = _s(info_ext.get("description") or profile.get("企业简介"), "")
    extracted_prods: List[str] = []
    if desc_text and desc_text != "-":
        for kw in (
            "家用空调", "商用空调", "中央空调", "空调", "压缩机", "电机", "冰箱", "洗衣机", "小家电",
            "智能装备", "数控机床", "工业机器人", "模具", "注塑", "冲压", "压铸", "精密部件",
            "锂电池", "动力电池", "储能", "光伏", "逆变器", "新能源", "半导体", "芯片", "传感器",
            "PCB", "电子元器件", "医疗器械", "制药", "纺织", "服装", "包装材料", "化工", "汽车零部件",
        ):
            if kw in desc_text and kw not in extracted_prods:
                extracted_prods.append(kw)
    if extended_enabled and (pstats or main_prod_cnt is not None or extracted_prods):
        other_cnt = sum(int(_first_num(r.get("数量")) or 0) for r in pstats if isinstance(r, Mapping) and "其他" in str(r.get("产品类目") or ""))
        gap_status = "覆盖完整度待核验" if (main_prod_cnt and cat_sum and abs(main_prod_cnt - cat_sum) / max(main_prod_cnt, 1) > 0.3) else ("单一“其他”类目（已从简介补提细分品）" if (cat_sum > 0 and other_cnt == cat_sum and extracted_prods) else ("单一“其他”类目提示" if (cat_sum > 0 and other_cnt == cat_sum) else "结构可参考"))
        prod_obs_items: List[str] = []
        if main_prod_cnt is not None:
            prod_obs_items.append(f"主营产品数：{int(main_prod_cnt)} 项")
        prod_obs_items.append(f"已分类类目合计：{cat_sum}（{len(pstats)} 类）")
        if extracted_prods:
            prod_obs_items.append(f"简介补提产品线索：{'、'.join(extracted_prods[:6])}")
        sanity_checks.append({
            "dimension": "主营产品规模 vs 细分类目核验",
            "observed_values": " ｜ ".join(prod_obs_items),
            "audit_status": gap_status,
            "note": "平台类目落入「其他」兜底时，已基于工厂简介提取细分产品线索（仅供寻源初筛，须索要完整产品型录与 BOM 清单）",
        })
    ap_risk = _s(audit_model.get("account_period_risk"))
    if ap_risk != "-":
        sanity_checks.append({
            "dimension": "账期风险标签口径边界",
            "observed_values": f"上游账期风险标签：{ap_risk}",
            "audit_status": "仅作上游参考",
            "note": "不得将该标签扩写为付款条款、资金占用或履约事实",
        })

    # 2. OEM / ODM capability breakdown
    oem_items: List[Dict[str, str]] = []
    oem_clue = _s(cap.get("加工模式") or cap.get("代工能力") or profile.get("加工方式") or info_ext.get("processMode"))
    equip_clue = _s(cap.get("主要生产设备") or cap.get("设备清单") or cap.get("设备数量") or info_ext.get("equipment"))
    qc_clue = _s(cap.get("质检人数") or cap.get("品控能力") or cap.get("质量控制") or info_ext.get("qcControl"))
    oem_items.append({
        "capability": "OEM / ODM 加工与定制能力",
        "clue": oem_clue if oem_clue != "-" else "平台未显式拆解加工模式字段",
        "onsite_check": "核查近 6 个月打样周期、定制开模能力、真实客户出货单与最小起订量（MOQ）",
    })
    oem_items.append({
        "capability": "设备清单与产线保障",
        "clue": (
            equip_clue
            if equip_clue != "-"
            else (f"产线数：{lines}（具体设备型号未披露）" if lines and lines != "-" else "具体设备型号与产线数未披露")
        ),
        "onsite_check": (
            "现场核验核心设备铭牌、校准/检定标签及设备产权（交叉对照动产抵押记录）"
            if deep_probe_enabled
            else "现场核验核心设备铭牌、校准/检定标签与设备产权归属"
        ),
    })
    oem_items.append({
        "capability": "管理体系认证与品质管控",
        "clue": ("认证：" + "、".join(certs[:5]) if certs else "未披露管理体系认证") + (f" ｜ 质检：{qc_clue}" if qc_clue != "-" else ""),
        "onsite_check": "查验认证证书原件有效期及认证覆盖产品范围，核对来料/制程/出货检验记录",
    })

    # 3. Peer regional benchmark (strictly from explicit region fields in search_rows)
    peer_bench: List[Dict[str, str]] = []
    if srows:
        reg_counter: Counter[str] = Counter()
        unverified_reg = 0
        for r in srows:
            reg = _s(r.get("地区/地址") or r.get("address"), "")
            if not reg or reg == "-" or "未返回" in reg:
                unverified_reg += 1
            else:
                reg_counter[reg[:6]] += 1
        top_reg_str = "、".join(f"{k}({v})" for k, v in reg_counter.most_common(5)) if reg_counter else "上游未返回逐条可复核地区字段"
        peer_bench.append({
            "metric": "候选同业工厂地区分布",
            "value": f"可复核地区 {len(srows) - unverified_reg}/{len(srows)} 家（{top_reg_str}）",
            "note": "未返回地区字段不按检索条件反填",
        })
        peer_bench.append({
            "metric": "同业候选样本规模",
            "value": f"当前纳入对比 {len(srows)} 家候选工厂",
            "note": "仅供寻源初筛对照，需逐家核实主体归属与现场产能",
        })

    sub_agg = audit_model.get("subsidiary_aggregation") if isinstance(audit_model.get("subsidiary_aggregation"), Mapping) else {}
    sub_factories = [x for x in (audit_model.get("subsidiary_factories") or []) if isinstance(x, Mapping)]
    if sub_agg.get("triggered") and sub_factories:
        sub_desc = "；".join(
            f"「{x.get('entity', '-')}」（规模 {x.get('factory_scale', '-')} / 面积 {x.get('plant_area', '-')} / 产线 {x.get('production_lines', '-')} / 产品 {x.get('product_categories', '-')}）"
            for x in sub_factories[:2]
        )
        sanity_checks.insert(0, {
            "dimension": "核心制造子公司工厂档案补充",
            "observed_values": sub_desc,
            "audit_status": "分主体补充",
            "note": str(sub_agg.get("dedup_note") or "母公司与制造子公司工厂档案按独立主体分列，实地验厂须分别核对实际生产基地。"),
        })

    # 4. Factory risk & qualification probes (strictly empty when deep_probe_enabled is False)
    f_probes = list((probe_result or {}).get("factory_probes") or []) if deep_probe_enabled else []
    probe_errors = list((probe_result or {}).get("errors") or []) if deep_probe_enabled else []

    return {
        "dry_run": False,
        "extended_enabled": bool(extended_enabled),
        "deep_probe_enabled": bool(deep_probe_enabled),
        "summary_kpis": {
            "sanity_check_count": len(sanity_checks),
            "oem_odm_items": len(oem_items),
            "peer_sample_count": len(srows),
            "probed_factories": len(f_probes),
            "chattel_or_penalty_alerts": sum(1 for x in f_probes if x.get("has_alert")),
            "subsidiary_factories": len(sub_factories),
        },
        "capacity_sanity_checks": sanity_checks,
        "oem_odm_breakdown": oem_items,
        "peer_regional_benchmark": peer_bench,
        "subsidiary_factories": sub_factories,
        "factory_probes": f_probes,
        "probe_errors": probe_errors,
        "methodology": (
            "基于清洗后工厂档案与产能字段执行产线/面积/人员/产品交叉核验、OEM/ODM 现场审厂拆解与同业对照"
            if extended_enabled
            else "基于清洗后工厂档案与产能字段执行产线/面积/人员交叉核验与 OEM/ODM 现场审厂拆解"
        ) + ("，并同步核查动产抵押、环保/行政处罚、涉诉与高新/专项资质。" if deep_probe_enabled else "。"),
    }
