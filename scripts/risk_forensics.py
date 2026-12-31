#!/usr/bin/env python3
"""L3 Judicial/Cause/Role/Financing Forensics + L4 Affiliate Contagion & Negative News for enterprise-risk-skill."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    return " ".join(str(v).split()) or default


def _extract_raw_list(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict):
        res = raw.get("result")
        if isinstance(res, list):
            return [x for x in res if isinstance(x, dict)]
        if isinstance(res, dict):
            raw = res
        for k in ("resultList", "items", "list", "rows", "records", "data"):
            v = raw.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def _dry_run_forensics(
    subject_name: str,
    *,
    deep_probe: bool = True,
    include_extended: bool = True,
) -> Dict[str, Any]:
    summary_kpis: Dict[str, Any] = {
        "distinct_causes": 2,
        "plaintiff_cases": 1,
        "defendant_cases": 1,
        "undisclosed_role_cases": 1,
        "active_anomalies": 1,
        "encumbrance_records": 2,
    }
    if deep_probe:
        summary_kpis.update({
            "probed_affiliates": 3,
            "contagion_alerts": 1,
            "negative_news_count": 2,
        })
    financing_stress: Dict[str, Any] = {
        "chattel_mortgage_count": 1,
        "ip_pledge_count": 1,
        "top_pledgees": "示例商业银行深圳分行（动产）、示例科技担保有限公司（知产）",
        "stress_tier": "中关注",
        "extended_enabled": bool(include_extended),
        "note": (
            "结合动产抵押、知识产权出质、欠税与破产重整记录评估资产受限与融资压力。"
            if include_extended
            else "结合动产抵押与知识产权出质记录评估资产受限与融资压力。"
        ),
    }
    if include_extended:
        financing_stress["tax_arrears_count"] = 0
        financing_stress["bankruptcy_count"] = 0
    affiliate_contagion = [
        {
            "name": f"{subject_name[:6]}制造子公司",
            "relation": "对外投资",
            "ratio": "100%",
            "status": "存续",
            "risk_score": "68",
            "risk_level": "中关注",
            "risk_flags": "被执行(1)、开庭(3)",
            "severity": "中关注",
            "has_contagion": True,
        },
        {
            "name": "示例华东研发有限公司",
            "relation": "对外投资",
            "ratio": "60%",
            "status": "存续",
            "risk_score": "92",
            "risk_level": "正常参考",
            "risk_flags": "已查资料中未发现相关司法记录",
            "severity": "提示参考",
            "has_contagion": False,
        },
    ] if deep_probe else []
    news_summary: Dict[str, Any] = (
        {
            "total": 18,
            "negative": 2,
            "positive": 11,
            "neutral": 5,
            "negative_items": [
                {"date": "2025-10-12", "title": "某供应链交付延迟引发合同争议传闻核查", "source": "示例财经媒体"},
            ],
        }
        if deep_probe
        else {}
    )
    return {
        "dry_run": True,
        "deep_probe_enabled": bool(deep_probe),
        "extended_enabled": bool(include_extended),
        "summary_kpis": summary_kpis,
        "case_causes": [
            {"cause": "买卖合同纠纷", "count": 2, "share_pct": "66.7%", "sample_case_no": "(2025)粤03民初1088号"},
            {"cause": "劳动争议", "count": 1, "share_pct": "33.3%", "sample_case_no": "(2024)粤03民终312号"},
        ],
        "role_decomposition": {
            "plaintiff_or_applicant": 1,
            "defendant_or_respondent": 1,
            "third_party_or_other": 0,
            "undisclosed": 1,
            "total_examined": 3,
            "note": "仅基于公开登记记录明确披露的诉讼地位字段归类；未返回当事方身份标签的记录一律计入『未披露诉讼地位』。",
        },
        "yearly_trend": [
            {"year": "2024", "count": 1, "categories": "开庭公告(1)", "yoy_flag": "基准年"},
            {"year": "2025", "count": 3, "categories": "开庭公告(2)、动产抵押(1)", "yoy_flag": "同比倍增关注"},
        ],
        "financing_stress": financing_stress,
        "anomaly_split": {
            "active_count": 1,
            "removed_count": 0,
            "active_reasons": ["未依照《企业信息公示暂行条例》第八条规定的期限公示年度报告"],
        },
        "affiliate_contagion": affiliate_contagion,
        "news_summary": news_summary,
        "probe_errors": [],
        "methodology": (
            "覆盖案由聚类、原被告角色拆解、年份飙升拐点、抵押出质融资压力、经营异常在列/历史区分"
            + ("，以及核心关联方风险传导与负面舆情联动。" if deep_probe else "。")
        ),
    }


def _classify_litigant_role(raw_item: Mapping[str, Any], target_name: str) -> str:
    """Strictly inspect raw hearing/announcement payload for explicit role labels; never guess."""
    short_target = re.sub(r"(?:股份有限公司|有限责任公司|有限公司)$", "", target_name or "").strip()
    probes = [target_name, short_target] if short_target and short_target != target_name else [target_name]
    probes = [p for p in probes if p and len(p) >= 2]

    # Direct dict lists / structured person fields
    for key in ("plaintiff", "plaintiffs", "appellant", "applicant"):
        v = _s(raw_item.get(key), "")
        if v and any(p in v for p in probes):
            return "plaintiff"
    for key in ("defendant", "defendants", "appellee", "respondent", "executed"):
        v = _s(raw_item.get(key), "")
        if v and any(p in v for p in probes):
            return "defendant"

    # Textual litigant blocks: "原告：...；被告：..."
    party_blob_parts: List[str] = []
    for k in ("parties", "party", "litigants", "litigant", "personList", "partyInfo", "content", "title"):
        val = raw_item.get(k)
        if val not in (None, "", [], {}):
            if isinstance(val, list):
                for entry in val:
                    if isinstance(entry, dict):
                        ename = _s(entry.get("name") or entry.get("partyName"), "")
                        erole = _s(entry.get("role") or entry.get("litigantRole") or entry.get("type"), "")
                        if ename or erole:
                            party_blob_parts.append(f"{erole}:{ename}")
                    else:
                        party_blob_parts.append(_s(entry, ""))
            else:
                party_blob_parts.append(_s(val, ""))
    blob = " | ".join(x for x in party_blob_parts if x)
    if not blob:
        return "undisclosed"

    for seg in re.split(r"[;\n；|]+", blob):
        if any(p in seg for p in probes):
            if any(k in seg for k in ("原告", "上诉人", "申请执行人", "申请人", "起诉人")):
                return "plaintiff"
            if any(k in seg for k in ("被告", "被上诉人", "被执行人", "被申请人")):
                return "defendant"
            if "第三人" in seg:
                return "third_party"
    # Fallback explicit role tag if single-role string provided directly
    rtag = _s(raw_item.get("role") or raw_item.get("litigationRole"), "")
    if any(k in rtag for k in ("原告", "上诉人", "申请人")):
        return "plaintiff"
    if any(k in rtag for k in ("被告", "被上诉人", "被执行人", "被申请人")):
        return "defendant"
    if "第三人" in rtag:
        return "third_party"
    return "undisclosed"


def build_risk_forensics(
    payload_or_model: Mapping[str, Any],
    *,
    raw_hearings: Any = None,
    raw_announcements: Any = None,
    probe_result: Optional[Mapping[str, Any]] = None,
    deep_probe: Optional[bool] = None,
    include_extended: Optional[bool] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Compute L3 judicial/cause/financing forensics + L4 affiliate contagion & negative news."""
    core = payload_or_model.get("core_analysis") if "core_analysis" in payload_or_model else payload_or_model
    core = core if isinstance(core, Mapping) else {}
    subj = payload_or_model.get("subject") if isinstance(payload_or_model.get("subject"), Mapping) else {}
    ds_enabled = ((payload_or_model.get("data_source") or {}).get("enabled_modules") or {}) if isinstance(payload_or_model.get("data_source"), Mapping) else {}
    deep_on = bool(ds_enabled.get("deep_probe_enabled", True)) if deep_probe is None else bool(deep_probe)
    ext_on = bool(ds_enabled.get("extended_enabled", True)) if include_extended is None else bool(include_extended)
    subject_name = _s(
        payload_or_model.get("subject_name") or subj.get("enterprise") or subj.get("match_raw"),
        "目标企业",
    )
    if dry_run:
        return _dry_run_forensics(subject_name, deep_probe=deep_on, include_extended=ext_on)

    hearings = [r for r in (core.get("court_hearings") or []) if isinstance(r, Mapping)]
    announcements = [r for r in (core.get("court_announcements") or []) if isinstance(r, Mapping)]
    mortgages = [r for r in (core.get("chattel_mortgage") or []) if isinstance(r, Mapping)]
    ip_pledges = [r for r in (core.get("ip_pledge") or []) if isinstance(r, Mapping)]
    anomalies = [r for r in (core.get("business_anomalies") or []) if isinstance(r, Mapping)]
    tax_arrears = [r for r in (core.get("tax_arrears") or []) if isinstance(r, Mapping)] if ext_on else []
    bankruptcy = [r for r in (core.get("bankruptcy") or []) if isinstance(r, Mapping)] if ext_on else []
    restrictions = [r for r in (core.get("consumption_restrictions") or []) if isinstance(r, Mapping)]

    # L3 Check 1: Case causes clustering
    cause_map: Dict[str, Dict[str, Any]] = {}
    total_cause_hits = 0
    for row in hearings + announcements:
        c = _s(row.get("案由"), "")
        if not c or c == "-":
            continue
        total_cause_hits += 1
        bucket = cause_map.setdefault(c, {"count": 0, "sample": _s(row.get("案号"))})
        bucket["count"] += 1
        if bucket["sample"] == "-" and _s(row.get("案号")) != "-":
            bucket["sample"] = _s(row.get("案号"))
    case_causes = [
        {
            "cause": cause,
            "count": info["count"],
            "share_pct": f"{(info['count'] / max(1, total_cause_hits)) * 100:.1f}%",
            "sample_case_no": info["sample"],
        }
        for cause, info in sorted(cause_map.items(), key=lambda kv: (-kv[1]["count"], kv[0]))[:12]
    ]

    # L3 Check 2: Plaintiff vs Defendant role decomposition (from raw items if present, else normalized rows)
    raw_h_list = _extract_raw_list(raw_hearings) or hearings
    raw_a_list = _extract_raw_list(raw_announcements) or announcements
    counts_role = {"plaintiff": 0, "defendant": 0, "third_party": 0, "undisclosed": 0}
    for r in raw_h_list + raw_a_list:
        cls = _classify_litigant_role(r, subject_name)
        counts_role[cls] = counts_role.get(cls, 0) + 1
    role_decomposition = {
        "plaintiff_or_applicant": counts_role["plaintiff"],
        "defendant_or_respondent": counts_role["defendant"],
        "third_party_or_other": counts_role["third_party"],
        "undisclosed": counts_role["undisclosed"],
        "total_examined": sum(counts_role.values()),
        "note": (
            "仅根据公开登记记录明确披露的当事人诉讼地位或角色字段统计；未显式披露诉讼地位的记录一律归为『未披露诉讼地位』，"
            "注意区分，不宜直接将开庭/公告总条数直接视为败诉或被告次数。"
        ),
    }

    # L3 Check 3: Chronological yearly trend & YoY surge inflection
    timeline = list(payload_or_model.get("timeline") or [])
    if not timeline:
        # fallback build from core lists (including enforcement/judgment/restrictions/tax + case-year)
        for row, cat in (
            [(x, "被执行人") for x in (core.get("enforcement_records") or []) if isinstance(x, Mapping)]
            + [(x, "裁判文书") for x in (core.get("judgment_records") or []) if isinstance(x, Mapping)]
            + [(x, "限制高消费") for x in restrictions]
            + [(x, "开庭公告") for x in hearings]
            + [(x, "法院公告") for x in announcements]
            + [(x, "行政处罚") for x in (core.get("penalties") or []) if isinstance(x, Mapping)]
            + [(x, "欠税公告") for x in tax_arrears]
            + [(x, "动产抵押") for x in mortgages]
            + [(x, "知产出质") for x in ip_pledges]
        ):
            dstr = _s(
                row.get("立案时间") or row.get("发布日期") or row.get("publishDate")
                or row.get("开庭日期") or row.get("刊登日期") or row.get("决定日期")
                or row.get("登记日期") or row.get("公示日期") or row.get("案号"),
                "",
            )
            m = re.search(r"(20\d{2}|19\d{2})", dstr)
            timeline.append({"year": m.group(1) if m else "未知年份", "category": cat})

    timing_counts = ((payload_or_model.get("data_source") or {}).get("judicial_timing_counts") or {})
    excluded_categories = {
        category for key, category in (
            ("court_hearings", "开庭公告"),
            ("court_announcements", "法院公告"),
            ("consumption_restrictions", "限制高消费"),
        ) if key in timing_counts
    }
    yr_buckets: Dict[str, Dict[str, int]] = {}
    for ev in timeline:
        yr = _s(ev.get("year"), "")
        if not re.fullmatch(r"\d{4}", yr):
            continue
        cat = _s(ev.get("category"), "其他")
        if cat in excluded_categories:
            continue
        yr_buckets.setdefault(yr, {})
        yr_buckets[yr][cat] = yr_buckets[yr].get(cat, 0) + 1

    yearly_trend: List[Dict[str, Any]] = []
    prev_total: Optional[int] = None
    for yr in sorted(yr_buckets.keys()):
        cats = yr_buckets[yr]
        tot = sum(cats.values())
        cat_desc = "、".join(f"{k}({v})" for k, v in sorted(cats.items(), key=lambda x: -x[1])[:4])
        if prev_total is None:
            flag = "基准观察年"
        elif prev_total > 0 and tot >= 3 and tot >= prev_total * 2:
            flag = f"同比激增（{prev_total}→{tot}）"
        elif tot >= 5:
            flag = "高频暴露年份"
        else:
            flag = "平稳波动"
        yearly_trend.append({"year": yr, "count": tot, "categories": cat_desc, "yoy_flag": flag})
        prev_total = tot

    # L3 Check 4: Financing & Asset Encumbrance Stress
    pledgee_names: Dict[str, int] = {}
    for m in mortgages:
        p = _s(m.get("抵押权人"), "")
        if p and p != "-":
            for part in re.split(r"[、,，]+", p):
                if part.strip():
                    pledgee_names[part.strip()] = pledgee_names.get(part.strip(), 0) + 1
    for p_row in ip_pledges:
        pn = _s(p_row.get("质权人"), "")
        if pn and pn != "-":
            pledgee_names[pn] = pledgee_names.get(pn, 0) + 1
    top_pledgees = "、".join(
        f"{k}({v}笔)" for k, v in sorted(pledgee_names.items(), key=lambda x: -x[1])[:5]
    ) or "暂无已披露抵/质权人"
    enc_total = len(mortgages) + len(ip_pledges)
    if (ext_on and (tax_arrears or bankruptcy)) or len(restrictions) > 0:
        stress_tier = "高关注"
    elif enc_total >= 4:
        stress_tier = "中关注"
    elif enc_total > 0:
        stress_tier = "提示参考"
    else:
        stress_tier = "正常参考"
    financing_stress: Dict[str, Any] = {
        "chattel_mortgage_count": len(mortgages),
        "ip_pledge_count": len(ip_pledges),
        "top_pledgees": top_pledgees,
        "stress_tier": stress_tier,
        "extended_enabled": ext_on,
        "note": (
            "综合动产抵押、知产出质、欠税及破产重整迹象评估融资抵押承压程度（仅基于已采集样本）。"
            if ext_on
            else "综合动产抵押与知产出质记录评估融资抵押承压程度（仅基于已采集样本）。"
        ),
    }
    if ext_on:
        financing_stress["tax_arrears_count"] = len(tax_arrears)
        financing_stress["bankruptcy_count"] = len(bankruptcy)

    # L3 Check 5: Business anomalies active vs removed
    active_reasons: List[str] = []
    removed_cnt = 0
    for a in anomalies:
        rem = _s(a.get("移出日期"), "")
        if rem in ("", "-", "未移出"):
            rsn = _s(a.get("列入原因"))
            if rsn not in active_reasons:
                active_reasons.append(rsn)
        else:
            removed_cnt += 1
    anomaly_split = {
        "active_count": sum(1 for a in anomalies if _s(a.get("移出日期"), "") in ("", "-", "未移出")),
        "removed_count": removed_cnt,
        "active_reasons": active_reasons[:6],
    }

    # L4 Cross-MCP results
    probe_result = (probe_result or {}) if deep_on else {}
    affiliate_contagion = list(probe_result.get("affiliate_contagion") or []) if deep_on else []
    contagion_alerts = sum(1 for x in affiliate_contagion if x.get("has_contagion"))
    news_summary = (
        dict(probe_result.get("news_summary") or {"total": "-", "negative": "-", "positive": "-", "neutral": "-", "negative_items": []})
        if deep_on
        else {}
    )
    neg_cnt = news_summary.get("negative")
    try:
        neg_i = int(neg_cnt) if neg_cnt not in (None, "", "-") else 0
    except (ValueError, TypeError):
        neg_i = 0

    summary_kpis: Dict[str, Any] = {
        "distinct_causes": len(cause_map),
        "plaintiff_cases": role_decomposition["plaintiff_or_applicant"],
        "defendant_cases": role_decomposition["defendant_or_respondent"],
        "undisclosed_role_cases": role_decomposition["undisclosed"],
        "active_anomalies": anomaly_split["active_count"],
        "encumbrance_records": enc_total,
    }
    if deep_on:
        summary_kpis.update({
            "probed_affiliates": int(probe_result.get("probed_affiliates") or len(affiliate_contagion)),
            "contagion_alerts": contagion_alerts,
            "negative_news_count": neg_i,
        })

    return {
        "dry_run": False,
        "deep_probe_enabled": deep_on,
        "extended_enabled": ext_on,
        "summary_kpis": summary_kpis,
        "case_causes": case_causes,
        "role_decomposition": role_decomposition,
        "yearly_trend": yearly_trend,
        "financing_stress": financing_stress,
        "anomaly_split": anomaly_split,
        "affiliate_contagion": affiliate_contagion,
        "news_summary": news_summary,
        "probe_errors": list(probe_result.get("errors") or []) if deep_on else [],
        "methodology": (
            (
                "结合案由聚类、原被告显式地位拆解、年份拐点与抵质押融资承压分析，以及关联企业与舆情维度的"
                "母子公司风险传导与负面舆情联动探测；严谨遵循『七类司法计数独立、不因高评分/无样本推定低风险』原则。"
            )
            if deep_on
            else "结合案由聚类、原被告显式地位拆解、年份拐点与抵质押融资承压分析；严谨遵循『七类司法计数独立、不因高评分/无样本推定低风险』原则。"
        ) + (
            " 分段抽取的司法明细只用于逐项核查及样本结构观察，年度对比已剔除这些司法维度。"
            if excluded_categories else ""
        ),
    }
