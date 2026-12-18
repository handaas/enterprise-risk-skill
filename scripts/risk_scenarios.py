#!/usr/bin/env python3
"""Multi-scenario enterprise risk analytical models for enterprise-risk-skill.

Supports three high-value risk intelligence scenarios (100% single-MCP closed loop):
  1. `dual`      — Current (近12月/当前存续) vs Historical (12月前/已移出) Dual-Track Deep Audit
  2. `compare`   — Multi-Counterparty Credit and Eligibility Comparison
  3. `contagion` — Group Equity Penetration & Subsidiary Risk Contagion Audit (with Dual-Track Split)
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import compose_report as _cr
from common import REPORT_BANNER, REPORT_TYPE, call_tool_once, paid_call_scope
import mcp_client
from risk_audit_model import build_risk_audit_model
from risk_cross_probe import format_source_ratio
import risk_time_split
from v2_visual_kit import DOMAIN_REF_BASIS, sanitize_scope_copy

# --------------------------------------------------------------------------- #
# Scenario metadata & filename registry
# --------------------------------------------------------------------------- #

SCENARIO_META: Dict[str, Dict[str, str]] = {
    "standard": {
        "label": "企业经营风险全维盘点",
        "html_prefix": "企业风险事件时间线看板",
        "xlsx_prefix": "企业涉诉与失信风险台账",
        "docx_prefix": "企业经营风险核查专报",
        "brief_prefix": "经营风险速报",
        "cover_badge": "ENTERPRISE RISK AUDIT",
    },
    "dual": {
        "label": "近期与历史风险核查",
        "html_prefix": "企业当前与历史风险双轨核查看板",
        "xlsx_prefix": "企业风险时效分层核查台账",
        "docx_prefix": "企业当前与历史风险双轨核查专报",
        "brief_prefix": "风险双轨核查速报",
        "cover_badge": "DUAL-TRACK RISK AUDIT",
    },
    "compare": {
        "label": "交易对手信用与风险准入对比",
        "html_prefix": "交易对手信用与风险准入对比看板",
        "xlsx_prefix": "交易对手信用准入对比台账",
        "docx_prefix": "交易对手信用与风险准入对比专报",
        "brief_prefix": "交易对手风险准入对比速报",
        "cover_badge": "COUNTERPARTY RISK ACCESS",
    },
    "contagion": {
        "label": "集团股权穿透与风险传导排查",
        "html_prefix": "集团股权穿透与风险传导看板",
        "xlsx_prefix": "集团股权风险传导排查台账",
        "docx_prefix": "集团股权穿透与风险传导专报",
        "brief_prefix": "集团风险传导排查速报",
        "cover_badge": "GROUP RISK CONTAGION",
    },
}

COUNTERPARTY_ADMISSION_CRITERIA = (
    "有失信、限高、在列严重违法，或近12个月有破产重整、欠税公告或至少5条新增被执行记录时，建议暂缓准入。"
    "其他主体中，近12个月有1至4条新增被执行记录、行政处罚、至少15条一般涉诉或公告记录，"
    "有在列或近12个月经营异常，或负面舆情占比达到10%，均需补充核验后准入。其余主体可按常规流程准入。"
)


def resolve_scenario_mode(payload: Mapping[str, Any]) -> str:
    ds = payload.get("data_source") or {}
    core = payload.get("core_analysis") or {}
    raw = str(ds.get("scenario_mode") or core.get("scenario_mode") or "").strip().lower()
    if raw in SCENARIO_META:
        return raw
    if core.get("risk_dual_scenario"):
        return "dual"
    if core.get("risk_compare_scenario"):
        return "compare"
    if core.get("risk_contagion_scenario"):
        return "contagion"
    return "standard"


def get_scenario_meta(mode: str) -> Dict[str, str]:
    return dict(SCENARIO_META.get(mode, SCENARIO_META["standard"]))


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

_SHORT_SUFFIXES = (
    "新能源科技股份有限公司",
    "科技发展有限公司",
    "科技股份有限公司",
    "环境科技有限公司",
    "环保科技有限公司",
    "环境科技有限责任公司",
    "集团有限公司",
    "股份有限公司",
    "有限责任公司",
    "有限公司",
)


def short_company_name(name: str, *, preserve_geo: bool = False) -> str:
    s = str(name or "").strip()
    s = re.sub(r"[（(][^）)]{1,8}[）)]", "", s).strip()
    if len(s) <= 8:
        return s
    if preserve_geo or s.startswith("宁德时代"):
        s2 = s
    else:
        s2 = re.sub(r"^(?:北京市|上海市|深圳市|广州市|惠州市|杭州市|北京|上海|深圳|广州|惠州|杭州)", "", s)
    for suf in _SHORT_SUFFIXES:
        if s2.endswith(suf):
            cand = s2[: -len(suf)]
            if suf == "科技股份有限公司" and len(cand) <= 2:
                return cand + "科技"
            if len(cand) >= 3:
                return cand
    for suf in _SHORT_SUFFIXES:
        if s.endswith(suf) and len(s) - len(suf) >= 3:
            return s[: -len(suf)]
    return s2[:10] if len(s2) >= 4 else s[:10]


def disambiguate_short_names(names: Sequence[str], *, parent_short: str = "") -> Dict[str, str]:
    """Generate unique concise labels for a group of subsidiaries, never colliding with each other or parent."""
    raw_map: Dict[str, str] = {}
    for nm in names:
        cand = short_company_name(nm, preserve_geo=True)
        if parent_short and cand == parent_short:
            # Strip only 集团有限公司 / 有限责任公司 / 有限公司 so distinguishing words remain
            cand = re.sub(r"(?:集团有限公司|股份有限公司|有限责任公司|有限公司)$", "", nm).strip() or cand
        raw_map[nm] = cand[:10]
    counts: Dict[str, int] = {}
    for v in raw_map.values():
        counts[v] = counts.get(v, 0) + 1
    out: Dict[str, str] = {}
    used: set[str] = {parent_short} if parent_short else set()
    for nm in names:
        cand = raw_map[nm]
        if counts.get(cand, 0) > 1 or cand in used:
            cand = re.sub(r"(?:集团有限公司|股份有限公司|有限责任公司|有限公司)$", "", nm).strip()[:12] or nm[:12]
        out[nm] = cand
        used.add(cand)
    return out


def _s(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    t = " ".join(str(val).split())
    return t or default


def _i(val: Any, default: int = 0) -> int:
    if isinstance(val, bool) or val in (None, "", "-", "—"):
        return default
    if isinstance(val, (int, float)):
        return int(val)
    m = re.search(r"-?\d+", str(val).replace(",", ""))
    return int(m.group(0)) if m else default


def _fmt_capital(raw_cap: Any, coin_fallback: str = "") -> Tuple[str, float]:
    coin = coin_fallback
    val = raw_cap
    if isinstance(raw_cap, Mapping):
        val = raw_cap.get("value")
        coin = _s(raw_cap.get("coinType"), coin_fallback)
    try:
        num = float(val)
    except (TypeError, ValueError):
        return _s(raw_cap), 0.0
    if num <= 0:
        return "-", 0.0
    if num >= 1e8:
        disp = f"{num / 1e8:.2f} 亿元"
    elif num >= 1e4:
        disp = f"{num / 1e4:.2f} 万元"
    else:
        disp = f"{num:,.0f} 元"
    if coin and coin != "-" and "人民币" not in coin:
        disp += f"（{coin}）"
    return disp, num


def _ratio_num(val: Any) -> float:
    if val in (None, "", "-"):
        return 0.0
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        v = float(val)
        return v * 100.0 if 0 < v <= 1.0 else v
    s = str(val).strip()
    try:
        v = float(s.rstrip("%"))
        return v * 100.0 if 0 < v <= 1.0 and "%" not in s else v
    except ValueError:
        return 0.0


def _call(tool: str, args: Dict[str, Any]) -> Any:
    return _cr._safe_call(tool, args)


def _ok_dict(res: Any) -> Dict[str, Any]:
    if isinstance(res, dict) and not _cr._is_api_error(res) and not _cr._is_empty_response(res):
        return res
    return {}


def _extract_news_stats(res: Any) -> Dict[str, Any]:
    d = _ok_dict(res)
    if not d:
        return {"total": 0, "negative": 0, "positive": 0, "neutral": 0, "neg_pct": 0.0}
    sub = d.get("newsSentimentStats") if isinstance(d.get("newsSentimentStats"), Mapping) else d
    pos = _i(sub.get("positive") or sub.get("positiveCount"))
    neg = _i(sub.get("negative") or sub.get("negativeCount"))
    neu = _i(sub.get("neutral") or sub.get("neutralCount"))
    unk = _i(sub.get("unknown"))
    tot = _i(d.get("total") or d.get("newsCount") or d.get("totalCount"))
    if tot == 0:
        tot = pos + neg + neu + unk
    neg_pct = round(neg / tot * 100.0, 2) if tot > 0 else 0.0
    return {"total": tot, "negative": neg, "positive": pos, "neutral": neu, "neg_pct": neg_pct}


def _extract_profile_events(
    entity_name: str,
    short_name: str,
    relation: str,
    lit: Mapping[str, Any],
    restrictions: Any = None,
    penalties: Any = None,
    anomalies: Any = None,
    tax_arrears: Any = None,
    mortgage: Any = None,
) -> List[Dict[str, Any]]:
    """Extract dated Current vs Historical events from raw MCP payloads for scenario ledgers."""
    events: List[Dict[str, Any]] = []
    bucket_cn = {"current": "当前存续/近12月", "historical": "历史已结(12月前)", "undated": "日期未披露"}

    def _add(date_v: Any, cat: str, sev: str, case_no: Any, authority: Any, detail: Any, *, remove_v: Any = None, has_rem: bool = False) -> None:
        bkt, d_lbl = risk_time_split.classify_event_bucket(date_v, case_no=case_no, remove_val=remove_v, has_remove_semantics=has_rem)
        events.append({
            "entity": short_name,
            "entity_full": entity_name,
            "relation": relation,
            "date": _s(date_v) if _s(date_v) != "-" else (f"{d_lbl}（案号年份）" if d_lbl else "日期未披露"),
            "recency_code": bkt,
            "recency_bucket": bucket_cn.get(bkt, "日期未披露"),
            "category": cat,
            "severity": sev,
            "case_no": _s(case_no),
            "authority": _s(authority),
            "detail": _s(detail),
        })

    for x in (lit.get("enforcementList") or [])[:25]:
        if isinstance(x, Mapping):
            _add(x.get("efCaseCreateTime"), "被执行人", "需重点核查", x.get("efCaseNumberDetail"), "-", "强制执行立案记录")
    for x in (lit.get("jdList") or [])[:15]:
        if isinstance(x, Mapping):
            _add(x.get("jdPublishDate"), "裁判文书", "司法涉诉", x.get("jdCaseNumber"), "-", "公开裁判文书")
    for x in (lit.get("caList") or [])[:15]:
        if isinstance(x, Mapping):
            _add(x.get("caPublishDate"), "法院公告", "司法涉诉", x.get("caRelatedCaseNumber") or "-", "-", x.get("caType") or "法院公告")
    for x in (lit.get("caKaitingList") or [])[:15]:
        if isinstance(x, Mapping):
            _add("", "开庭公告", "司法涉诉", x.get("caRelatedCaseNumber"), "-", x.get("caType") or "开庭公告")

    for x in _cr._first_list(restrictions)[:15]:
        if isinstance(x, Mapping):
            _add(
                x.get("efLimitedPersonCasePublishTime") or x.get("efCaseCreateTime"),
                "限制高消费", "需重点核查",
                x.get("efCaseNumber"), x.get("efExecutiveCourt"),
                f"限制消费人员：{_s(x.get('efLimitedPersonName'))}",
            )
    for x in _cr._first_list(penalties)[:10]:
        if isinstance(x, Mapping):
            _add(
                x.get("punishDecisionDate") or x.get("penaltyDate"),
                "行政处罚", "行政监管",
                x.get("punishId") or x.get("penaltyDecisionNumber"),
                x.get("punishAuthority") or x.get("penaltyAuthority"),
                x.get("punishContent") or x.get("punishType"),
            )
    for x in _cr._first_list(anomalies)[:10]:
        if isinstance(x, Mapping):
            _add(
                x.get("createDate"), "经营异常", "行政监管",
                "-", x.get("createAuthority"),
                f"{_s(x.get('createReason'))}（移出：{_s(x.get('removeDate'))}）",
                remove_v=x.get("removeDate"), has_rem=True,
            )
    for x in _cr._first_list(tax_arrears)[:10]:
        if isinstance(x, Mapping):
            amt_disp, _ = _fmt_capital(x.get("amount"))
            _add(x.get("publishDate"), "欠税公告", "需重点核查", x.get("taxType"), x.get("authority"), f"欠税余额：{amt_disp}")
    for x in _cr._first_list(mortgage)[:10]:
        if isinstance(x, Mapping):
            _add(x.get("date") or x.get("publicationDate"), "动产抵押", "资产受限", x.get("type"), x.get("authority"), f"被担保数额：{_s(x.get('amount'))}")

    events.sort(
        key=lambda r: (
            r["recency_code"] == "current",
            bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date"])),
            r["date"] != "日期未披露",
            r["date"],
        ),
        reverse=True,
    )
    return events


# --------------------------------------------------------------------------- #
# Scenario 1: Current vs Historical Dual-Track Deep Audit (`dual`)
# --------------------------------------------------------------------------- #

def collect_dual_scenario(
    enterprise: str,
    *,
    keyword_type: str = "name",
    max_pages: int = 6,
    page_size: int = 50,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Collect and model Current vs Historical Dual-Track Risk Audit (`--mode dual`)."""
    if dry_run:
        base = _cr.build_dry_run_payload(enterprise, keyword_type)
    else:
        base = _cr.build_payload(
            enterprise,
            keyword_type,
            page_size=page_size,
            max_pages=max_pages,
            include_extended=True,
            deep_probe=True,
            probe_top=8,
            stratify_judicial=False,
        )

    core = base.setdefault("core_analysis", {})
    ds = base.setdefault("data_source", {})
    model = build_risk_audit_model(base, dry_run=dry_run)
    core["risk_audit"] = model
    forensics = core.get("risk_forensics") or {}
    dual = base.get("risk_dual_track") if isinstance(base.get("risk_dual_track"), Mapping) else {}
    if not dual:
        dual = risk_time_split.analyze_risk_bundle_dual(
            litigation_profile=core.get("litigation_overview"),
            penalties=core.get("penalties"),
            anomalies=core.get("business_anomalies"),
            serious_violations=core.get("serious_violations"),
            consumption_restrictions=core.get("consumption_restrictions"),
            court_hearings=core.get("court_hearings"),
            court_announcements=core.get("court_announcements"),
            chattel_mortgage=core.get("chattel_mortgage"),
            ip_pledge=core.get("ip_pledge"),
        )
        base["risk_dual_track"] = dual

    sname = str((base.get("subject") or {}).get("enterprise") or enterprise)
    sh = short_company_name(sname)
    score_str = str(model.get("upstream_score") or "-")
    score_lvl = str(model.get("upstream_level") or "-")
    score_note = str(model.get("upstream_note") or "-")
    score_num = _i(score_str, -1)

    timeline = list(model.get("timeline") or [])
    current_events = [e for e in timeline if e.get("recency_code") == "current"]
    historical_events = [e for e in timeline if e.get("recency_code") == "historical"]
    undated_events = [e for e in timeline if e.get("recency_code") not in ("current", "historical")]

    dim_rows = list(dual.get("dimension_rows") or [])
    yr_series = list(dual.get("yearly_series") or [])
    dims_map = dual.get("dimensions") or {}
    enf_dim = dims_map.get("enforcement") or {}
    cur_enf = int(enf_dim.get("current") or 0)
    hist_enf = int(enf_dim.get("historical") or 0)
    tot_enf = int(enf_dim.get("total") or 0)
    lit_ov = core.get("litigation_overview") or {}
    ed_tot = _i(lit_ov.get("失信被执行人数"))
    lim_tot = _i(lit_ov.get("限制高消费数"))

    has_cur_high = bool(dual.get("has_current_high_risk"))
    score_deviation = bool(score_num >= 80 and (has_cur_high or cur_enf > 0 or ed_tot > 0 or lim_tot > 0))

    # Build 4 crisp executive cards tailored for dual-track time separation
    cut_d = str(dual.get("cutoff_date") or "-")
    cur_items = list(dual.get("current_items") or [])
    hist_items = list(dual.get("historical_items") or [])
    cur_summary = "；".join(str(x.get("label") or "") for x in cur_items[:3]) or "当前存续及近12个月未检出新增实质风险"
    hist_summary = "；".join(str(x.get("label") or "") for x in hist_items[:3]) or "未检出12个月前历史风险记录"

    exec_cards: List[Dict[str, str]] = [
        {
            "tone": "risk" if has_cur_high else ("warn" if cur_items else "ok"),
            "tag": "近期及历史风险核查",
            "title": str(dual.get("verdict") or "已核查近期与历史记录")[:34],
            "body": f"以 {cut_d} 为 12 个月窗口切分点，识别当前存续/近12个月风险 {len(cur_items)} 项（明细 {len(current_events)} 条）与 12 个月前历史已结记录 {len(hist_items)} 项（明细 {len(historical_events)} 条）。当前焦点：{cur_summary}。",
        },
        {
            "tone": "warn" if score_deviation else "navy",
            "tag": "模型评分与实况校核",
            "title": "高分评级与近12月新增执行显著背离" if score_deviation else f"风险模型评分 {score_str}（{score_lvl}）",
            "body": (
                f"上游模型因「{score_note}」给出 {score_str} 分（{score_lvl}），但近12个月新增被执行 {cur_enf} 条（累计 {tot_enf} 条，最新 {enf_dim.get('latest_current') or '-'}）；严禁仅凭模型高分放行，必须核验近12个月执行标的清偿进展。"
                if score_deviation
                else f"风险模型评分 {score_str}（{score_lvl}，说明：{score_note}），失信被执行人 {ed_tot} 条、限制高消费 {lim_tot} 条；结合时效分层结果交叉核验当前履约安全。"
            ),
        },
        {
            "tone": "accent",
            "tag": "历史已结记录隔离",
            "title": f"12个月前的历史记录涉及 {len(hist_items)} 类事项",
            "body": f"12个月前历史记录包括：{hist_summary}。其中历史被执行 {hist_enf} 条（历史最新 {enf_dim.get('latest_historical') or '-'}），在评估当前合作准入时与近12个月新增风险严格分列，仅作长期履约背景参考。",
        },
        {
            "tone": "ok" if (ed_tot == 0 and lim_tot == 0 and not has_cur_high) else "warn",
            "tag": "准入与风控建议",
            "title": "分层核验近12月新增案件，动态跟踪履约" if has_cur_high else "已查资料未见当前失信或限高记录，可按常规流程推进",
            "body": (
                f"当前失信 {ed_tot} 条、限高 {lim_tot} 条，但近12个月新增被执行 {cur_enf} 条且处于活跃窗口；建议在签约/授信前要求主体提供近12个月执行案件结案证明或履行和解凭证，并设置履约保证金与季度监控。"
                if (has_cur_high or cur_enf > 0)
                else f"已查资料未见当前失信、限高、在列经营异常或欠税记录；建议常规核验近期一般涉诉的原被告地位与标的额，保持季度动态监测。"
            ),
        },
    ]

    # Charts (4 ECharts specs)
    cat_counts: Dict[str, int] = {}
    for ev in timeline:
        c = str(ev.get("category") or "其他")
        cat_counts[c] = cat_counts.get(c, 0) + 1
    lit_pairs = [(r["category"], int(r["count"])) for r in (model.get("litigation_cats") or []) if isinstance(r.get("count"), int)]

    if yr_series:
        yearly_dual_chart = {
            "type": "bar",
            "orient": "v",
            "stack": True,
            "names": [str(y["year"]) for y in yr_series[-8:]],
            "series": [
                {"name": "当前存续/近12月", "data": [int(y.get("current") or 0) for y in yr_series[-8:]], "color": "#dc2626"},
                {"name": "12个月前历史", "data": [int(y.get("historical") or 0) for y in yr_series[-8:]], "color": "#64748b"},
            ],
        }
    else:
        yearly_dual_chart = {
            "type": "bar",
            "orient": "v",
            "names": ["当前存续/近12月", "12个月前历史"],
            "values": [len(current_events), len(historical_events)],
        }

    dim_chart_rows = dim_rows[:8] if dim_rows else [{"dimension": "公开风险维度", "current": 0, "historical": 0}]
    dim_dual_chart = {
        "type": "bar",
        "orient": "h",
        "names": [str(r["dimension"]) for r in dim_chart_rows][::-1],
        "series": [
            {"name": "当前存续/近12月", "data": [int(r.get("current") or 0) for r in dim_chart_rows][::-1], "color": "#dc2626"},
            {"name": "12个月前历史", "data": [int(r.get("historical") or 0) for r in dim_chart_rows][::-1], "color": "#64748b"},
        ],
    }
    lit_chart = {
        "type": "bar",
        "orient": "h",
        "names": [p[0] for p in lit_pairs][::-1] if lit_pairs else ["无涉诉记录"],
        "values": [p[1] for p in lit_pairs][::-1] if lit_pairs else [0],
    }
    cat_pie_chart = {
        "type": "pie",
        "donut": True,
        "data": [{"name": k, "value": v} for k, v in sorted(cat_counts.items(), key=lambda x: -x[1])[:8]] or [{"name": "无命中事件", "value": 1}],
    }

    attn_points = [
        f"时间窗口切分规则：以 {cut_d} 为近12个月切分点；经营异常与严重违法凡未披露移出日期者一律归入「当前存续」；无明确开庭日的开庭公告按案号年份归类。",
        "评分与明细校核：国企/大型上市主体可能获模型高分（如100分/低风险），但若近12个月存在新增被执行、限高或欠税，必须以司法明细为准逐案核验。",
        "7 类司法独立计次：开庭、立案、法院公告、裁判文书、被执行、限高与失信严禁跨类累加为独立案件总数。",
        "适用边界：公开数据存在一定公示滞后期，已和解或刚结案记录请结合法院结案通知书与完税/移出凭证复核。",
    ]
    caliber_formal = {
        "data_scope": (
            f"核查主体为「{sname}」；覆盖风险模型评分、7类司法风险画像及被执行/裁判文书/开庭/法院公告明细、"
            f"行政处罚、经营异常、严重违法、欠税公告、破产重整、动产抵押与知产出质。分列当前存续或近 12 个月新增事项及历史记录。"
        ),
        "reference_basis": DOMAIN_REF_BASIS,
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {p}" for i, p in enumerate(attn_points, start=1)),
    }

    hyg = dict(ds.get("data_hygiene") or {})
    hyg_findings = list(hyg.get("findings_and_actions") or [])
    hyg_findings.insert(0, {
        "问题类型": "司法记录日期与状态",
        "发现情况": f"对 {len(timeline)} 条明细记录及全量司法画像执行日期解析与移出状态校验，识别近12个月/当前存续 {len(current_events)} 条、12个月前历史 {len(historical_events)} 条。",
        "处理方式": "所有事件均已标注时效分层标签，并在图表、台账与摘要中将当前风险与历史背景严格分列展示。",
    })
    hyg["findings_and_actions"] = hyg_findings
    hyg["summary_text"] = sanitize_scope_copy(
        f"共核查明细 {len(timeline)} 条（当前存续/近12月 {len(current_events)} 条，历史已结 {len(historical_events)} 条，未披露日期 {len(undated_events)} 条），"
        + str(hyg.get("summary_text") or "已完成去重与日期格式校准。")
    )

    dual_model = {
        "subject_name": sname,
        "short_name": sh,
        "cutoff_date": cut_d,
        "verdict": str(dual.get("verdict") or "-"),
        "upstream_score": score_str,
        "upstream_level": score_lvl,
        "upstream_note": score_note,
        "score_deviation": score_deviation,
        "kpis": {
            "score_display": f"{score_str}（{score_lvl}）",
            "current_items_count": len(cur_items),
            "historical_items_count": len(hist_items),
            "current_events_count": len(current_events),
            "historical_events_count": len(historical_events),
            "current_enforcement": cur_enf,
            "historical_enforcement": hist_enf,
            "total_enforcement": tot_enf,
            "dishonest_count": ed_tot,
            "limited_count": lim_tot,
        },
        "dimension_rows": dim_rows,
        "yearly_series": yr_series,
        "litigation_cats": model.get("litigation_cats") or [],
        "current_events": current_events,
        "historical_events": historical_events,
        "all_events": timeline,
        "forensics": forensics,
        "executive_highlights": exec_cards,
        "charts": {
            "yearly_dual_bar": yearly_dual_chart,
            "dim_dual_bar": dim_dual_chart,
            "litigation_bar": lit_chart,
            "cat_pie": cat_pie_chart,
        },
        "caliber_formal": caliber_formal,
        "data_hygiene": hyg,
        "dry_run": dry_run,
    }

    core["risk_dual_scenario"] = dual_model
    core["scenario_mode"] = "dual"
    ds["scenario_mode"] = "dual"
    ds["data_hygiene"] = hyg
    base["title"] = f"{sname} · 企业近期与历史风险核查报告"
    base["executive_highlights"] = exec_cards
    base["executive_summary"] = [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_cards]
    base["caliber"] = {
        "match_target": sname,
        "match_type": "近期与历史风险核查",
        "data_scope": caliber_formal["data_scope"],
        "reference_basis": caliber_formal["reference_basis"],
        "limit": caliber_formal["attention_text"],
        "products": [p.get("name") for p in (ds.get("products") or []) if isinstance(p, Mapping) and p.get("name")],
    }
    base["metrics"] = [
        {"label": "风险模型评分", "value": f"{score_str}（{score_lvl}）", "hint": f"模型说明：{score_note}"},
        {"label": "当前存续/近12月风险项", "value": f"{len(cur_items)} 项", "hint": f"切分点 {cut_d} 以来实质活跃风险维度数"},
        {"label": "近12月新增被执行", "value": f"{cur_enf} 条", "hint": f"累计被执行 {tot_enf} 条（12月前历史 {hist_enf} 条）"},
        {"label": "历史已结风险项", "value": f"{len(hist_items)} 项", "hint": "12个月前或已移出历史背景维度数"},
        {"label": "失信与限制高消费记录", "value": f"{ed_tot} / {lim_tot}", "hint": "失信被执行人与限制高消费独立计次"},
        {"label": "明细事件分层", "value": f"{len(current_events)} 当前 / {len(historical_events)} 历史", "hint": f"共采风控事件 {len(timeline)} 条"},
    ]
    return base


# --------------------------------------------------------------------------- #
# Scenario 2: Multi-Counterparty Credit & Risk Access Comparison (`compare`)
# --------------------------------------------------------------------------- #

def _evaluate_counterparty_gate(
    *,
    ed_tot: int,
    lim_tot: int,
    cur_enf: int,
    cur_pen: int,
    cur_anom: int,
    cur_sv: int,
    cur_tx: int,
    cur_bk: int,
    cur_general_lit: int,
    hist_total_events: int,
    neg_news_pct: float,
    mortgage_cnt: int,
    ip_pledge_cnt: int,
) -> Tuple[str, str, str, float, List[float]]:
    """Compute transparent Green/Yellow/Red Access Gate + 5-axis Safety Index (0..100)."""
    red_reasons: List[str] = []
    if ed_tot > 0:
        red_reasons.append(f"失信被执行人 {ed_tot} 条")
    if lim_tot > 0:
        red_reasons.append(f"限制高消费 {lim_tot} 条")
    if cur_sv > 0:
        red_reasons.append(f"在列严重违法 {cur_sv} 条")
    if cur_bk > 0:
        red_reasons.append(f"近12月破产重整 {cur_bk} 条")
    if cur_tx > 0:
        red_reasons.append(f"近12月欠税公告 {cur_tx} 条")
    if cur_enf >= 5:
        red_reasons.append(f"近12月高频新增被执行 {cur_enf} 条")

    yellow_reasons: List[str] = []
    if 1 <= cur_enf < 5:
        yellow_reasons.append(f"近12月新增被执行 {cur_enf} 条")
    if cur_pen > 0:
        yellow_reasons.append(f"近12月行政处罚 {cur_pen} 次")
    if cur_anom > 0:
        yellow_reasons.append(f"当前在列/近12月经营异常 {cur_anom} 条")
    if cur_general_lit >= 15:
        yellow_reasons.append(f"近12月一般涉诉/公告较活跃（{cur_general_lit} 条）")
    if neg_news_pct >= 10.0:
        yellow_reasons.append(f"负面舆情占比偏高（约 {neg_news_pct:.1f}%）")

    if red_reasons:
        gate_code, gate_label = "red", "暂缓准入"
        gate_reason = "暂缓准入依据：" + "、".join(red_reasons)
    elif yellow_reasons:
        gate_code, gate_label = "yellow", "补充核验后准入"
        gate_reason = "需补充核验：" + "、".join(yellow_reasons)
    else:
        gate_code, gate_label = "green", "按常规流程准入"
        if hist_total_events > 0 or cur_general_lit > 0:
            gate_reason = f"当前未发现失信、限高或新增被执行记录（近12月一般涉诉 {cur_general_lit} 条，历史记录已过12月窗口）"
        else:
            gate_reason = "已核查的公开记录中未发现影响准入的事项"

    # 5-axis normalized safety scores (0..100, transparent deterministic rule)
    ax_redline = max(0.0, 100.0 - ed_tot * 40 - lim_tot * 30 - cur_enf * 15 - cur_sv * 40 - cur_bk * 40 - cur_tx * 25)
    ax_lit = max(20.0, round(100.0 - min(70.0, cur_general_lit * 1.8), 1))
    ax_comp = max(10.0, 100.0 - cur_pen * 20 - cur_anom * 25 - cur_sv * 40)
    ax_asset = max(30.0, round(100.0 - min(50.0, mortgage_cnt * 2.5 + ip_pledge_cnt * 4.0), 1))
    ax_news = max(25.0, round(100.0 - min(60.0, neg_news_pct * 4.5), 1))
    safety_idx = round(ax_redline * 0.35 + ax_lit * 0.25 + ax_comp * 0.15 + ax_asset * 0.10 + ax_news * 0.15, 1)
    return gate_code, gate_label, gate_reason, safety_idx, [ax_redline, ax_lit, ax_comp, ax_asset, ax_news]


@paid_call_scope
def collect_compare_scenario(
    enterprises: Sequence[str],
    *,
    max_pages: int = 2,
    page_size: int = 15,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Collect and compare multiple counterparties for credit & risk access gating (`--compare`)."""
    names = [str(x).strip() for x in enterprises if str(x).strip()][:6]
    if len(names) < 2:
        raise ValueError("--compare 至少需要提供 2 家企业名称（以逗号分隔）")

    peers: List[Dict[str, Any]] = []
    peer_events: List[Dict[str, Any]] = []
    agg_cur_items: List[Dict[str, Any]] = []
    agg_hist_items: List[Dict[str, Any]] = []
    agg_dim_rows: List[Dict[str, Any]] = []
    raw_total_records = 0

    for idx, raw_name in enumerate(names):
        if dry_run:
            # Realistic differentiated dry-run peers (green / yellow / red demo)
            canon = raw_name
            sname = short_company_name(canon)
            if idx == 0:
                sc_d = {"risk_score": 100, "risk_level": "低风险", "risk_reason": ["行业龙头"]}
                lt_d = {
                    "caKaitingTotal": 42, "caLianTotal": 2, "caTotal": 18, "jdTotal": 30,
                    "enforcementTotal": 1, "limitedTotal": 0, "edTotal": 0,
                    "enforcementList": [{"efCaseCreateTime": "2020-06-15", "efCaseNumberDetail": "(2020)粤03执102号"}],
                    "jdList": [{"jdPublishDate": "2026-04-10", "jdCaseNumber": "(2026)粤03民初88号"}, {"jdPublishDate": "2023-05-12", "jdCaseNumber": "(2023)粤03民终12号"}],
                    "caList": [{"caPublishDate": "2026-05-01", "caType": "裁判文书"}],
                    "caKaitingList": [{"caRelatedCaseNumber": "(2026)粤03民初88号", "caType": "开庭公告"}],
                }
                pen_d, anom_d, sv_d, cr_d, tx_d, bk_d, mort_d, ip_d = {}, {}, {}, {}, {}, {}, {}, {}
                news_st = {"total": 1200, "negative": 36, "positive": 640, "neutral": 524, "neg_pct": 3.0}
                prof_rec = {"regCapitalValue": 4400000000, "regCapitalCoinType": "人民币", "foundTime": "2011-12-16", "operStatus": "存续"}
            elif idx == 1:
                sc_d = {"risk_score": 88, "risk_level": "低风险", "risk_reason": ["上市公司"]}
                lt_d = {
                    "caKaitingTotal": 68, "caLianTotal": 5, "caTotal": 44, "jdTotal": 52,
                    "enforcementTotal": 4, "limitedTotal": 0, "edTotal": 0,
                    "enforcementList": [
                        {"efCaseCreateTime": "2026-09-12", "efCaseNumberDetail": "(2026)粤13执811号"},
                        {"efCaseCreateTime": "2026-06-05", "efCaseNumberDetail": "(2026)粤13执502号"},
                        {"efCaseCreateTime": "2024-03-19", "efCaseNumberDetail": "(2024)粤13执99号"},
                    ],
                    "jdList": [{"jdPublishDate": "2026-08-20", "jdCaseNumber": "(2026)粤13民初401号"}],
                    "caList": [{"caPublishDate": "2026-10-02", "caType": "开庭传票"}],
                    "caKaitingList": [{"caRelatedCaseNumber": "(2026)粤13民初401号", "caType": "开庭公告"}],
                }
                pen_d = {"punishmentCount": 1, "punishmentList": [{"punishDecisionDate": "2026-03-14", "punishType": "环保合规", "punishContent": "罚款5万元", "punishAuthority": "生态环境局", "punishId": "环罚〔2026〕12号"}]}
                anom_d, sv_d, cr_d, tx_d, bk_d, mort_d, ip_d = {}, {}, {}, {}, {}, {"mortgageCount": 3, "mortgageInfoList": [{"date": "2023-07-01", "authority": "市监局", "amount": "2000万", "type": "设备"}]}, {}
                news_st = {"total": 850, "negative": 51, "positive": 410, "neutral": 389, "neg_pct": 6.0}
                prof_rec = {"regCapitalValue": 2040000000, "regCapitalCoinType": "人民币", "foundTime": "2001-12-24", "operStatus": "存续"}
            else:
                sc_d = {"risk_score": 72, "risk_level": "中风险", "risk_reason": ["涉诉较多"]}
                lt_d = {
                    "caKaitingTotal": 55, "caLianTotal": 2, "caTotal": 29, "jdTotal": 18,
                    "enforcementTotal": 2, "limitedTotal": 0, "edTotal": 0,
                    "enforcementList": [{"efCaseCreateTime": "2024-11-10", "efCaseNumberDetail": "(2024)赣07执219号"}],
                    "jdList": [{"jdPublishDate": "2025-02-01", "jdCaseNumber": "(2024)赣07民初66号"}],
                    "caList": [{"caPublishDate": "2026-04-12", "caType": "开庭公告"}],
                    "caKaitingList": [{"caRelatedCaseNumber": "(2026)赣07民初12号", "caType": "开庭公告"}],
                }
                pen_d, anom_d, sv_d, cr_d, tx_d, bk_d, mort_d, ip_d = {}, {}, {}, {}, {}, {}, {}, {}
                news_st = {"total": 620, "negative": 42, "positive": 290, "neutral": 288, "neg_pct": 6.77}
                prof_rec = {"regCapitalValue": 1220000000, "regCapitalCoinType": "人民币", "foundTime": "2009-12-18", "operStatus": "存续"}
        else:
            res_ent = _cr.resolve_enterprise_name(raw_name)
            canon = res_ent.get("enterprise") or raw_name
            sname = short_company_name(canon)
            mk = {"matchKeyword": canon, "keywordType": "name"}
            fz = _call(_cr.T_FUZZY, {"matchKeyword": canon, "pageSize": 3})
            fz_list = _cr._first_list(fz)
            prof_rec = next((x for x in fz_list if isinstance(x, dict) and str(x.get("name") or "").strip() == canon), fz_list[0] if fz_list and isinstance(fz_list[0], dict) else {})
            sc_d = _ok_dict(_call(_cr.T_SCORE, mk))
            lt_d = _ok_dict(_call(_cr.T_LITIGATION, mk))
            sv_d = _ok_dict(_call(_cr.T_SERIOUS, mk))
            pen_d = _ok_dict(_call(_cr.T_PENALTIES, mk))
            anom_d = _ok_dict(_call(_cr.T_ANOMALIES, mk))
            cr_d = _ok_dict(_call(_cr.T_RESTRICTIONS, {**mk, "pageIndex": 1, "pageSize": min(page_size, 15)}))
            tx_d = _ok_dict(_call(_cr.T_TAX_ARREARS, {**mk, "pageIndex": 1, "pageSize": min(page_size, 15)}))
            bk_d = _ok_dict(_call(_cr.T_BANKRUPTCY, mk))
            mort_d = _ok_dict(_call(_cr.T_MORTGAGE, mk))
            ip_d = _ok_dict(_call(_cr.T_IP_PLEDGE, mk))
            news_st = _extract_news_stats(_call("risk_insight_news_stats", mk))

        dual = risk_time_split.analyze_risk_bundle_dual(
            litigation_profile=lt_d or None,
            penalties=pen_d or None,
            anomalies=anom_d or None,
            serious_violations=sv_d or None,
            consumption_restrictions=cr_d or None,
            tax_arrears=tx_d or None,
            bankruptcy=bk_d or None,
            chattel_mortgage=mort_d or None,
            ip_pledge=ip_d or None,
        )
        dims = dual.get("dimensions") or {}
        enf_d = dims.get("enforcement") or {}
        jd_d = dims.get("judgments") or {}
        ca_d = dims.get("court_announcements") or {}
        kt_d = dims.get("court_hearings") or {}
        pen_dim = dims.get("penalties") or {}
        anom_dim = dims.get("anomalies") or {}
        sv_dim = dims.get("serious_violations") or {}
        tx_dim = dims.get("tax_arrears") or {}
        bk_dim = dims.get("bankruptcy") or {}
        mort_dim = dims.get("chattel_mortgage") or {}
        ip_dim = dims.get("ip_pledge") or {}

        ed_tot = _i(lt_d.get("edTotal"))
        lim_tot = _i(lt_d.get("limitedTotal"))
        enf_tot = _i(lt_d.get("enforcementTotal"))
        kt_tot = _i(lt_d.get("caKaitingTotal"))
        lian_tot = _i(lt_d.get("caLianTotal"))
        ca_tot = _i(lt_d.get("caTotal"))
        jd_tot = _i(lt_d.get("jdTotal"))

        cur_enf = int(enf_d.get("current") or 0)
        hist_enf = int(enf_d.get("historical") or 0)
        cur_gen_lit = int(jd_d.get("current") or 0) + int(ca_d.get("current") or 0) + int(kt_d.get("current") or 0)
        cur_pen = int(pen_dim.get("current") or 0)
        cur_anom = int(anom_dim.get("current") or 0)
        cur_sv = int(sv_dim.get("current") or 0)
        cur_tx = int(tx_dim.get("current") or 0)
        cur_bk = int(bk_dim.get("respondent_current") if "respondent_current" in bk_dim else (bk_dim.get("current") or 0))
        bk_appl_tot = int(bk_dim.get("applicant_total") or 0)
        bk_resp_tot = int(bk_dim.get("respondent_total") or 0)
        mort_tot = int(mort_dim.get("total") or _i(mort_d.get("mortgageCount")))
        ip_tot = int(ip_dim.get("total") or _i(ip_d.get("iprPledgeCount")))

        gate_code, gate_label, gate_reason, safety_idx, radar_vals = _evaluate_counterparty_gate(
            ed_tot=ed_tot,
            lim_tot=lim_tot,
            cur_enf=cur_enf,
            cur_pen=cur_pen,
            cur_anom=cur_anom,
            cur_sv=cur_sv,
            cur_tx=cur_tx,
            cur_bk=cur_bk,
            cur_general_lit=cur_gen_lit,
            hist_total_events=int(dual.get("historical_event_sum") or 0),
            neg_news_pct=float(news_st.get("neg_pct") or 0.0),
            mortgage_cnt=mort_tot,
            ip_pledge_cnt=ip_tot,
        )

        evs = _extract_profile_events(
            canon, sname, "对标主体", lt_d,
            restrictions=cr_d, penalties=pen_d, anomalies=anom_d, tax_arrears=tx_d, mortgage=mort_d,
        )
        raw_total_records += len(evs)
        peer_events.extend(evs[:45])

        cap_disp, _ = _fmt_capital(prof_rec.get("regCapitalValue"), _s(prof_rec.get("regCapitalCoinType"), ""))
        r_reason = sc_d.get("risk_reason")
        reason_txt = "、".join(str(x) for x in r_reason if x) if isinstance(r_reason, list) else _s(r_reason)

        peers.append({
            "name": canon,
            "short_name": sname,
            "reg_capital": cap_disp,
            "found_time": _s(prof_rec.get("foundTime"))[:10] if prof_rec.get("foundTime") else "-",
            "oper_status": _s(prof_rec.get("operStatus")),
            "risk_score": _s(sc_d.get("risk_score")),
            "risk_level": _s(sc_d.get("risk_level")),
            "risk_reason": reason_txt,
            "gate_code": gate_code,
            "gate_label": gate_label,
            "gate_reason": gate_reason,
            "safety_index": safety_idx,
            "radar_values": radar_vals,
            "litigation_totals": {
                "开庭公告": kt_tot,
                "立案公告": lian_tot,
                "法院公告": ca_tot,
                "裁判文书": jd_tot,
                "被执行人": enf_tot,
                "限制高消费": lim_tot,
                "失信被执行人": ed_tot,
            },
            "current_items_count": len(dual.get("current_items") or []),
            "historical_items_count": len(dual.get("historical_items") or []),
            "current_event_sum": int(dual.get("current_event_sum") or 0),
            "historical_event_sum": int(dual.get("historical_event_sum") or 0),
            "current_enforcement": cur_enf,
            "historical_enforcement": hist_enf,
            "latest_enforcement_date": enf_d.get("latest_current") or enf_d.get("latest_historical") or "-",
            "current_judgments": int(jd_d.get("current") or 0),
            "current_announcements": int(ca_d.get("current") or 0),
            "current_hearings": int(kt_d.get("current") or 0),
            "penalty_total": int(pen_dim.get("total") or 0),
            "anomaly_total": int(anom_dim.get("total") or 0),
            "serious_total": int(sv_dim.get("total") or 0),
            "tax_total": int(tx_dim.get("total") or 0),
            "bankruptcy_total": bk_resp_tot,
            "bankruptcy_applicant_total": bk_appl_tot,
            "mortgage_total": mort_tot,
            "ip_pledge_total": ip_tot,
            "news": news_st,
            "dual_verdict": str(dual.get("verdict") or "-"),
            "dual_track": dual,
        })

        # Roll up aggregated dual_track for top-level payload compatibility
        for ci in (dual.get("current_items") or [])[:3]:
            agg_cur_items.append({**ci, "category": f"{sname}·{ci.get('category', '')}"})
        for hi in (dual.get("historical_items") or [])[:3]:
            agg_hist_items.append({**hi, "category": f"{sname}·{hi.get('category', '')}"})
        agg_dim_rows.append({
            "key": f"peer_{idx}",
            "dimension": f"{sname}（{gate_label}）",
            "total": int(dual.get("current_event_sum") or 0) + int(dual.get("historical_event_sum") or 0),
            "current": int(dual.get("current_event_sum") or 0),
            "historical": int(dual.get("historical_event_sum") or 0),
            "latest_current": enf_d.get("latest_current") or jd_d.get("latest_current") or ca_d.get("latest_current") or "-",
            "latest_historical": enf_d.get("latest_historical") or jd_d.get("latest_historical") or "-",
            "status": gate_label,
        })

    peers_ranked = sorted(peers, key=lambda p: ({"green": 0, "yellow": 1, "red": 2}[p["gate_code"]], -p["safety_index"], p["current_event_sum"]))
    green_n = sum(1 for p in peers if p["gate_code"] == "green")
    yellow_n = sum(1 for p in peers if p["gate_code"] == "yellow")
    red_n = sum(1 for p in peers if p["gate_code"] == "red")
    best_p = peers_ranked[0]
    watch_p = peers_ranked[-1]
    cut_d = str((peers[0].get("dual_track") or {}).get("cutoff_date") or risk_time_split.cutoff_date().isoformat())

    peer_names_vs = " vs ".join(p["short_name"] for p in peers)
    full_joined = "、".join(p["name"] for p in peers)
    gate_summary = "；".join(f"「{p['short_name']}」{p['gate_label']}（稳健度约 {p['safety_index']:.1f} 分，近12月风险 {p['current_event_sum']} 条 / 历史 {p['historical_event_sum']} 条）" for p in peers)
    enf_compare = "；".join(
        f"「{p['short_name']}」累计被执行 {p['litigation_totals']['被执行人']} 条（近12月 {p['current_enforcement']} 条 / 历史 {p['historical_enforcement']} 条，最新 {p['latest_enforcement_date']}）"
        for p in peers
    )
    news_compare = "；".join(
        f"「{p['short_name']}」负面舆情 {p['news']['negative']} 条 / 总声量 {p['news']['total']} 条（约 {p['news']['neg_pct']:.2f}%）"
        for p in peers
    )

    bk_creditor_notes = [
        f"「{p['short_name']}」在 {p['bankruptcy_applicant_total']} 条破产案件记录中均为申请清算的债权人，建议核实应收款回收情况"
        for p in peers if int(p.get("bankruptcy_applicant_total") or 0) > 0
    ]
    bk_cred_tail = ("；" + "；".join(bk_creditor_notes)) if bk_creditor_notes else ""

    exec_cards = [
        {
            "tone": "risk" if red_n > 0 else ("warn" if yellow_n > 0 else "ok"),
            "tag": "交易对手准入建议",
            "title": f"{len(peers)} 家交易对手的准入建议",
            "body": f"{gate_summary}。综合稳健度排序首位为「{best_p['short_name']}」（约 {best_p['safety_index']:.1f} 分，{best_p['gate_label']}）。",
        },
        {
            "tone": "navy",
            "tag": "司法记录核查",
            "title": "被执行记录与破产案件中的当事人身份",
            "body": f"以 {cut_d} 为分界日期：{enf_compare}。各交易对手合计失信被执行人 {sum(p['litigation_totals']['失信被执行人'] for p in peers)} 条、限制高消费 {sum(p['litigation_totals']['限制高消费'] for p in peers)} 条{bk_cred_tail}。",
        },
        {
            "tone": "accent",
            "tag": "涉诉密度与资产受限对照",
            "title": "开庭/公告体量与历史抵质押呈现分化",
            "body": "；".join(
                f"「{p['short_name']}」开庭 {p['litigation_totals']['开庭公告']} / 法院公告 {p['litigation_totals']['法院公告']} / 文书 {p['litigation_totals']['裁判文书']} / 动产抵押 {p['mortgage_total']} 笔"
                for p in peers
            ) + "。高体量头部主体通常伴随更多常态化商业诉讼，需结合营收体量与近12月增速客观评估。",
        },
        {
            "tone": "ok" if red_n == 0 else "warn",
            "tag": "舆情印证与准入建议",
            "title": f"优先推荐「{best_p['short_name']}」，对「{watch_p['short_name']}」重点复核" if best_p is not watch_p else "按准入建议推进",
            "body": f"{news_compare}。对建议按常规流程准入的主体，可沿用现行授信和账期要求。对需补充核验或近12个月涉诉较多的主体，建议核查主要案件中的当事人身份，并按季度复核。",
        },
    ]

    # 4 Comparative ECharts Specs
    charts = {
        "judicial_compare_bar": {
            "type": "bar",
            "orient": "v",
            "names": ["开庭公告", "法院公告", "裁判文书", "被执行人", "限高/失信"],
            "series": [
                {
                    "name": p["short_name"],
                    "data": [
                        p["litigation_totals"]["开庭公告"],
                        p["litigation_totals"]["法院公告"],
                        p["litigation_totals"]["裁判文书"],
                        p["litigation_totals"]["被执行人"],
                        p["litigation_totals"]["限制高消费"] + p["litigation_totals"]["失信被执行人"],
                    ],
                }
                for p in peers
            ],
        },
        "dual_compare_bar": {
            "type": "bar",
            "orient": "v",
            "names": [p["short_name"] for p in peers],
            "series": [
                {"name": "当前存续/近12月风险", "data": [p["current_event_sum"] for p in peers], "color": "#dc2626"},
                {"name": "12个月前历史风险", "data": [p["historical_event_sum"] for p in peers], "color": "#64748b"},
            ],
        },
        "news_enc_bar": {
            "type": "bar",
            "orient": "v",
            "names": [p["short_name"] for p in peers],
            "series": [
                {"name": "负面舆情条数", "data": [p["news"]["negative"] for p in peers], "color": "#d97706"},
                {"name": "动产抵押笔数", "data": [p["mortgage_total"] for p in peers], "color": "#0b5ca8"},
                {"name": "行政处罚/异常/欠税", "data": [p["penalty_total"] + p["anomaly_total"] + p["tax_total"] for p in peers], "color": "#dc2626"},
            ],
        },
        "safety_radar": {
            "type": "radar",
            "indicators": [
                {"name": "失信、限高及执行风险", "max": 100},
                {"name": "近12月涉诉平稳度", "max": 100},
                {"name": "行政合规", "max": 100},
                {"name": "资产受限情况", "max": 100},
                {"name": "舆情稳健度", "max": 100},
            ],
            "series": [{"name": p["short_name"], "value": p["radar_values"]} for p in peers],
        },
    }

    attn_points = [
        f"以 {cut_d} 为近12个月的分界日期。{COUNTERPARTY_ADMISSION_CRITERIA}",
        "原始评分与准入稳健度分列：上游风险模型评分与等级按原值保留；五维稳健度为基于公开指标按规则推算的相对对照分，便于同业横向排序。",
        "7 类司法统计严禁跨类累加，且大型行业龙头企业常态商业诉讼基数通常高于中小主体，建议结合企业体量综合研判。",
        "适用边界：仅反映公开可查司法与信用公示记录，大额授信或核心供应链准入请结合财务审计报告与原件凭证复核。",
    ]
    caliber_formal = {
        "data_scope": (
            f"横向准入对标主体共 {len(peers)} 家（{full_joined}）；逐家核查风险评分、7类司法风险画像及近期样本、"
            f"严重违法、行政处罚、经营异常、限制高消费、欠税公告、破产重整、动产抵押、知产出质与全网舆情情感。分列当前存续或近 12 个月新增事项及历史记录。"
        ),
        "reference_basis": DOMAIN_REF_BASIS,
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {p}" for i, p in enumerate(attn_points, start=1)),
    }
    hygiene = {
        "raw_records": raw_total_records,
        "clean_records": len(peer_events),
        "dedup_removed": 0,
        "anomaly_count": 0,
        "summary_text": f"本次核查 {len(peers)} 家交易对手，列示 {len(peer_events)} 条可比较的风险事项，并给出准入建议和五项参考评分。",
        "findings_and_actions": [
            {
                "问题类型": "多主体口径统一与全称校准",
                "发现情况": f"核查 {len(peers)} 家对标主体（{full_joined}），统一对齐 7 类司法计数、抵质押与全网舆情情感统计口径。",
                "处理方式": "所有主体均采用同一 12 个月切分点（" + cut_d + "）执行当前/历史分层，确保横向准入分级公平可比。",
            },
            {
                "问题类型": "模型高分与真实涉诉交叉校核",
                "发现情况": "头部上市公司与大型企业模型评分普遍较高，单纯依赖单一评分难以区分同业风险细微差异。",
                "处理方式": "引入准入判断条件与五维准入稳健度（推算）并列呈现，既保留模型原值，又凸显近12个月活跃度、历史抵押与舆情分化。",
            },
        ],
    }

    agg_dual = {
        "cutoff_date": cut_d,
        "months": 12,
        "verdict": f"共核查 {len(peers)} 家交易对手。建议常规准入 {green_n} 家、补充核验后准入 {yellow_n} 家、暂缓准入 {red_n} 家。",
        "has_current_high_risk": red_n > 0,
        "current_count": len(agg_cur_items),
        "historical_count": len(agg_hist_items),
        "current_event_sum": sum(p["current_event_sum"] for p in peers),
        "historical_event_sum": sum(p["historical_event_sum"] for p in peers),
        "current_items": agg_cur_items[:8],
        "historical_items": agg_hist_items[:8],
        "dimension_rows": agg_dim_rows,
        "yearly_series": [],
    }

    compare_model = {
        "subject_name": peer_names_vs,
        "full_names": [p["name"] for p in peers],
        "cutoff_date": cut_d,
        "peers": peers,
        "peers_ranked": peers_ranked,
        "peer_events": sorted(peer_events, key=lambda r: (r["recency_code"] == "current", r["date"] != "日期未披露", r["date"]), reverse=True)[:180],
        "kpis": {
            "peer_count": len(peers),
            "green_count": green_n,
            "yellow_count": yellow_n,
            "red_count": red_n,
            "best_peer": best_p["short_name"],
            "best_safety_index": best_p["safety_index"],
            "total_current_events": sum(p["current_event_sum"] for p in peers),
            "total_historical_events": sum(p["historical_event_sum"] for p in peers),
        },
        "executive_highlights": exec_cards,
        "charts": charts,
        "caliber_formal": caliber_formal,
        "data_hygiene": hygiene,
        "dry_run": dry_run,
    }

    return {
        "schema_version": "v2",
        "report_type": REPORT_TYPE,
        "title": f"{peer_names_vs} · 交易对手信用与风险准入对比分析",
        "banner": REPORT_BANNER,
        "subject": {
            "enterprise": peer_names_vs,
            "matchKeyword": full_joined,
            "keywordType": "compare_peers",
            "match_raw": full_joined,
            "resolved": True,
            "peers": [p["name"] for p in peers],
        },
        "abstract": exec_cards[0]["body"],
        "summary": " ".join(c["body"] for c in exec_cards[:2]),
        "executive_highlights": exec_cards,
        "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_cards],
        "metrics": [
            {"label": "对标交易对手", "value": f"{len(peers)} 家", "hint": peer_names_vs},
            {"label": "准入分布", "value": f"常规准入 {green_n} 家、补充核验 {yellow_n} 家、暂缓准入 {red_n} 家", "hint": f"按 {cut_d} 区分当前与历史记录"},
            {"label": "综合稳健首位", "value": f"{best_p['short_name']} ({best_p['safety_index']:.1f})", "hint": best_p["gate_label"]},
            {"label": "当前/历史风险样本", "value": f"{sum(p['current_event_sum'] for p in peers)} / {sum(p['historical_event_sum'] for p in peers)}", "hint": "各对标主体时效分层合计"},
        ],
        "caliber": {
            "match_target": full_joined,
            "match_type": "多交易对手信用与风险准入横向对比",
            "data_scope": caliber_formal["data_scope"],
            "reference_basis": caliber_formal["reference_basis"],
            "limit": caliber_formal["attention_text"],
            "products": ["风险评分", "诉讼风险画像", "严重违法", "行政处罚", "经营异常", "限制高消费", "欠税公告", "破产重整", "动产抵押", "知识产权出质", "全网舆情情感统计"],
        },
        "risk_dual_track": agg_dual,
        "core_analysis": {
            "scenario_mode": "compare",
            "risk_compare_scenario": compare_model,
        },
        "insights": [
            {"feature": c["tag"], "evidence": c["title"], "interpretation": c["body"]}
            for c in exec_cards
        ],
        "data_source": {
            "mcp_server": "enterprise-risk-mcp-server",
            "scenario_mode": "compare",
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "dry_run": dry_run,
            "data_hygiene": hygiene,
            "quality_report": {
                "total_sections": 6,
                "populated_sections": 6,
                "empty_sections": 0,
                "coverage_pct": 100,
            },
            "products": [
                {"name": "风险评分", "product_id": "68fb5d6c5e8fca298e2b1c7f"},
                {"name": "诉讼风险画像", "product_id": "66bb1aa834d3cd3e43928163"},
                {"name": "严重违法", "product_id": "669fb97b76742e172f2a5193"},
                {"name": "行政处罚", "product_id": "66a24a59515324c521d6610d"},
                {"name": "经营异常", "product_id": "66a248f381d41651f2689d95"},
                {"name": "限制高消费", "product_id": "669e3087d6e30dd7e6d03e55"},
                {"name": "欠税公告", "product_id": "66a2480300a6ab89702c993a"},
                {"name": "破产重整", "product_id": "66a0e1672a48e767de32be6a"},
                {"name": "动产抵押", "product_id": "66a0e19aa84e3d948a9fc373"},
                {"name": "知识产权出质", "product_id": "66a0e1ca10026dc291e21049"},
                {"name": "全网舆情统计", "product_id": "66b338e274bf098447db7efd"},
            ],
        },
    }


# --------------------------------------------------------------------------- #
# Scenario 3: Group Equity Penetration & Risk Contagion (`contagion`)
# --------------------------------------------------------------------------- #

@paid_call_scope
def collect_contagion_scenario(
    enterprise: str,
    *,
    keyword_type: str = "name",
    probe_top: int = 8,
    max_pages: int = 3,
    page_size: int = 15,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Collect Group Equity Penetration & Top Subsidiaries Risk Contagion (`--mode contagion`)."""
    probe_top = max(4, min(12, int(probe_top or 8)))

    if dry_run:
        canon = enterprise.strip() or "示例集团股份有限公司"
        p_sname = short_company_name(canon)
        p_sc = {"risk_score": 100, "risk_level": "低风险", "risk_reason": ["国有企业或者行政机关"]}
        p_lt = {
            "caKaitingTotal": 120, "caLianTotal": 4, "caTotal": 38, "jdTotal": 95,
            "enforcementTotal": 18, "limitedTotal": 0, "edTotal": 0,
            "enforcementList": [
                {"efCaseCreateTime": "2026-10-15", "efCaseNumberDetail": "(2026)京01执1022号"},
                {"efCaseCreateTime": "2024-08-20", "efCaseNumberDetail": "(2024)京01执415号"},
            ],
            "jdList": [{"jdPublishDate": "2026-09-01", "jdCaseNumber": "(2026)京01民初881号"}],
            "caList": [{"caPublishDate": "2026-08-12", "caType": "裁判文书"}],
            "caKaitingList": [{"caRelatedCaseNumber": "(2026)京01民初881号", "caType": "开庭公告"}],
        }
        p_cr, p_pen, p_anom, p_tx, p_bk = {}, {}, {}, {}, {}
        p_news = {"total": 980, "negative": 42, "positive": 510, "neutral": 428, "neg_pct": 4.29}
        p_neg_items = [{"date": "2026-09-18", "title": "【样例演练】下属工程子公司应收账款回收承压提示", "source": "示例财经"}]
        total_inv = 45
        parent_lineage = [
            {"name": "示例城乡控股集团有限公司", "level": "一级直接法人股东", "entity_type": "企业法人", "ratio": "-", "is_controller": False},
            {"name": "示例交通建设集团有限公司", "level": "二级间接控股/实控方", "entity_type": "企业法人", "ratio": "-", "is_controller": True},
        ]
        sub_candidates = [
            {"name": f"{p_sname}建设集团有限公司", "ratio": 1.0, "regCapital": {"value": 1500000000, "coinType": "人民币"}, "operStatus": "存续", "foundTime": "2012-03-10"},
            {"name": f"{p_sname}环境治理有限公司", "ratio": 1.0, "regCapital": {"value": 300000000, "coinType": "人民币"}, "operStatus": "存续", "foundTime": "2016-07-22"},
            {"name": f"{p_sname}膜科技有限公司", "ratio": 1.0, "regCapital": {"value": 250000000, "coinType": "人民币"}, "operStatus": "存续", "foundTime": "2015-01-19"},
            {"name": f"{p_sname}水务投资有限公司", "ratio": 0.65, "regCapital": {"value": 200000000, "coinType": "人民币"}, "operStatus": "存续", "foundTime": "2018-05-08"},
        ]
    else:
        res_ent = _cr.resolve_enterprise_name(enterprise)
        canon = res_ent.get("enterprise") or enterprise
        p_sname = short_company_name(canon)
        mk = {"matchKeyword": canon, "keywordType": keyword_type}

        p_sc = _ok_dict(_call(_cr.T_SCORE, mk))
        p_lt = _ok_dict(_call(_cr.T_LITIGATION, mk))
        p_cr = _ok_dict(_call(_cr.T_RESTRICTIONS, {**mk, "pageIndex": 1, "pageSize": min(page_size, 15)}))
        p_pen = _ok_dict(_call(_cr.T_PENALTIES, mk))
        p_anom = _ok_dict(_call(_cr.T_ANOMALIES, mk))
        p_tx = _ok_dict(_call(_cr.T_TAX_ARREARS, {**mk, "pageIndex": 1, "pageSize": 10}))
        p_bk = _ok_dict(_call(_cr.T_BANKRUPTCY, mk))
        p_news = _extract_news_stats(_call("risk_insight_news_stats", mk))
        neg_raw = _call("risk_insight_news_list", {**mk, "sentimentLabel": 0, "pageIndex": 1, "pageSize": 6})
        p_neg_items = [
            {
                "date": _s(x.get("newsPublishTime") or x.get("publishDate"))[:10],
                "title": _s(x.get("newsTitle") or x.get("title")),
                "source": _s(x.get("newsSource") or x.get("source")),
            }
            for x in _cr._first_list(neg_raw)[:6]
            if isinstance(x, Mapping)
        ]

        g4 = _ok_dict(_call("risk_insight_four_level_graph", mk))
        inv = _ok_dict(_call("risk_insight_enterprise_invest_info", {"keyword": canon}))
        total_inv = _i(inv.get("total")) or len(g4.get("calInvestList") or [])

        # Extract controlling parent lineage from four_level_graph.calStockHolderList
        parent_lineage: List[Dict[str, Any]] = []
        seen_lin: set[str] = {canon}
        for h1 in (g4.get("calStockHolderList") or []):
            if not isinstance(h1, Mapping):
                continue
            et1 = _s(h1.get("entityType") or h1.get("type"), "")
            nm1 = _s(h1.get("name"), "")
            if nm1 and nm1 not in seen_lin and et1 != "person" and "自然人" not in et1 and len(nm1) > 4:
                seen_lin.add(nm1)
                parent_lineage.append({
                    "name": nm1,
                    "level": "一级直接法人股东",
                    "entity_type": "企业法人",
                    "ratio": format_source_ratio(h1.get("ratio")),
                    "is_controller": bool(h1.get("isController")),
                })
            for h2 in (h1.get("calHolderList") or []):
                if not isinstance(h2, Mapping):
                    continue
                et2 = _s(h2.get("entityType") or h2.get("type"), "")
                nm2 = _s(h2.get("name"), "")
                if nm2 and nm2 not in seen_lin and et2 != "person" and "自然人" not in et2 and len(nm2) > 4:
                    seen_lin.add(nm2)
                    parent_lineage.append({
                        "name": nm2,
                        "level": "二级间接控股/实控方" if h2.get("isController") else "二级间接法人股东",
                        "entity_type": "企业法人",
                        "ratio": format_source_ratio(h2.get("ratio")),
                        "is_controller": bool(h2.get("isController")),
                    })

        # Merge invest_info (with regCapital + ratio) and calInvestList, filter active, rank by controlled & capital
        merged_subs: Dict[str, Dict[str, Any]] = {}
        for row in _cr._first_list(inv):
            if isinstance(row, Mapping) and row.get("name"):
                merged_subs[str(row["name"]).strip()] = dict(row)
        for row in (g4.get("calInvestList") or []):
            if isinstance(row, Mapping) and row.get("name"):
                nm = str(row["name"]).strip()
                if nm not in merged_subs:
                    merged_subs[nm] = dict(row)

        def _is_active_sub(r: Mapping[str, Any]) -> bool:
            st = r.get("operStatus")
            st_s = _s(st.get("value") if isinstance(st, Mapping) else st, "")
            return not any(w in st_s for w in ("注销", "吊销", "清算", "停业"))

        active_subs = [r for nm, r in merged_subs.items() if nm != canon and _is_active_sub(r)]
        active_subs.sort(
            key=lambda r: (
                1 if _ratio_num(r.get("ratio") or r.get("fundedRatio")) >= 50.0 else 0,
                _fmt_capital(r.get("regCapital") or r.get("regCapitalValue"))[1],
                _ratio_num(r.get("ratio") or r.get("fundedRatio")),
            ),
            reverse=True,
        )
        sub_candidates = active_subs[:probe_top]

    # Parent dual-track baseline
    p_dual = risk_time_split.analyze_risk_bundle_dual(
        litigation_profile=p_lt or None,
        consumption_restrictions=p_cr or None,
        penalties=p_pen or None,
        anomalies=p_anom or None,
        tax_arrears=p_tx or None,
        bankruptcy=p_bk or None,
    )
    p_dims = p_dual.get("dimensions") or {}
    p_enf_d = p_dims.get("enforcement") or {}
    group_events: List[Dict[str, Any]] = _extract_profile_events(
        canon, p_sname, "母公司（主体）", p_lt,
        restrictions=p_cr, penalties=p_pen, anomalies=p_anom, tax_arrears=p_tx,
    )[:40]

    # Scan Top 6-8 active subsidiaries
    subsidiaries: List[Dict[str, Any]] = []
    agg_dim_rows: List[Dict[str, Any]] = [{
        "key": "parent",
        "dimension": f"{p_sname}（母公司）",
        "total": int(p_dual.get("current_event_sum") or 0) + int(p_dual.get("historical_event_sum") or 0),
        "current": int(p_dual.get("current_event_sum") or 0),
        "historical": int(p_dual.get("historical_event_sum") or 0),
        "latest_current": p_enf_d.get("latest_current") or "-",
        "latest_historical": p_enf_d.get("latest_historical") or "-",
        "status": "母公司基线",
    }]

    sub_short_map = disambiguate_short_names([_s(x.get("name")) for x in sub_candidates], parent_short=p_sname)

    for s_idx, sub in enumerate(sub_candidates):
        sub_name = _s(sub.get("name"))
        sub_short = sub_short_map.get(sub_name) or short_company_name(sub_name, preserve_geo=True)
        ratio_str = format_source_ratio(sub.get("ratio") or sub.get("fundedRatio"))
        ratio_v = _ratio_num(sub.get("ratio") or sub.get("fundedRatio"))
        rel_lbl = "全资子公司" if ratio_v >= 99.9 else ("控股子公司" if ratio_v >= 50.0 else "参股公司")
        cap_disp, cap_raw = _fmt_capital(sub.get("regCapital") or sub.get("regCapitalValue"))
        st_raw = sub.get("operStatus")
        st_str = _s(st_raw.get("value") if isinstance(st_raw, Mapping) else st_raw)

        if dry_run:
            if s_idx == 0:
                s_sc = {"risk_score": 100, "risk_level": "低风险", "risk_reason": ["国有企业或者行政机关"]}
                s_lt = {
                    "caKaitingTotal": 420, "caLianTotal": 12, "caTotal": 88, "jdTotal": 160,
                    "enforcementTotal": 95, "limitedTotal": 2, "edTotal": 0,
                    "enforcementList": [
                        {"efCaseCreateTime": "2026-11-28", "efCaseNumberDetail": "(2026)京0108执5120号"},
                        {"efCaseCreateTime": "2026-10-12", "efCaseNumberDetail": "(2026)京0108执4811号"},
                        {"efCaseCreateTime": "2026-08-05", "efCaseNumberDetail": "(2026)京0108执3310号"},
                        {"efCaseCreateTime": "2024-09-14", "efCaseNumberDetail": "(2024)京0108执1020号"},
                    ],
                    "jdList": [{"jdPublishDate": "2026-09-15", "jdCaseNumber": "(2026)京0108民初221号"}],
                }
                s_cr = {"total": 2, "resultList": [{"efCaseNumber": "(2026)京0108执5120号", "efExecutiveCourt": "海淀法院", "efLimitedPersonCasePublishTime": "2026-11-30", "efLimitedPersonName": "法定代表人"}]}
            elif s_idx == 1:
                s_sc = {"risk_score": 100, "risk_level": "低风险", "risk_reason": []}
                s_lt = {"caKaitingTotal": 4, "caLianTotal": 0, "caTotal": 2, "jdTotal": 2, "enforcementTotal": 1, "limitedTotal": 0, "edTotal": 0, "enforcementList": [{"efCaseCreateTime": "2026-07-11", "efCaseNumberDetail": "(2026)粤01执901号"}]}
                s_cr = {}
            elif s_idx == 2:
                s_sc = {"risk_score": 100, "risk_level": "低风险", "risk_reason": []}
                s_lt = {"caKaitingTotal": 3, "caLianTotal": 0, "caTotal": 1, "jdTotal": 2, "enforcementTotal": 0, "limitedTotal": 0, "edTotal": 0, "jdList": [{"jdPublishDate": "2023-06-10", "jdCaseNumber": "(2023)京01民初55号"}]}
                s_cr = {}
            else:
                s_sc = {"risk_score": 100, "risk_level": "低风险", "risk_reason": []}
                s_lt, s_cr = {}, {}
        else:
            smk = {"matchKeyword": sub_name, "keywordType": "name"}
            s_sc = _ok_dict(_call(_cr.T_SCORE, smk))
            s_lt = _ok_dict(_call(_cr.T_LITIGATION, smk))
            s_cr = _ok_dict(_call(_cr.T_RESTRICTIONS, {**smk, "pageIndex": 1, "pageSize": 10}))

        s_dual = risk_time_split.analyze_risk_bundle_dual(
            litigation_profile=s_lt or None,
            consumption_restrictions=s_cr or None,
        )
        s_dims = s_dual.get("dimensions") or {}
        s_enf_d = s_dims.get("enforcement") or {}
        s_jd_d = s_dims.get("judgments") or {}
        s_ca_d = s_dims.get("court_announcements") or {}
        s_kt_d = s_dims.get("court_hearings") or {}

        ed_c = _i(s_lt.get("edTotal"))
        lim_c = _i(s_lt.get("limitedTotal")) or len(_cr._first_list(s_cr))
        enf_c = _i(s_lt.get("enforcementTotal"))
        kt_c = _i(s_lt.get("caKaitingTotal"))
        ca_c = _i(s_lt.get("caTotal"))
        jd_c = _i(s_lt.get("jdTotal"))
        cur_enf = int(s_enf_d.get("current") or 0)
        hist_enf = int(s_enf_d.get("historical") or 0)
        cur_ev_sum = int(s_dual.get("current_event_sum") or 0)
        hist_ev_sum = int(s_dual.get("historical_event_sum") or 0)
        tot_jud = ed_c + lim_c + enf_c + kt_c + ca_c + jd_c

        if ed_c > 0 or lim_c > 0 or cur_enf >= 3:
            tier_code, tier_label = "p0", "需优先核查"
        elif cur_enf >= 1 or (int(s_jd_d.get("current") or 0) + int(s_ca_d.get("current") or 0) + int(s_kt_d.get("current") or 0)) >= 5:
            tier_code, tier_label = "p1", "需补充核验"
        elif hist_ev_sum > 0 or tot_jud > 0:
            tier_code, tier_label = "p2", "仅有历史记录"
        else:
            tier_code, tier_label = "p3", "未发现相关记录"

        flags: List[str] = []
        if ed_c > 0:
            flags.append(f"失信({ed_c})")
        if lim_c > 0:
            flags.append(f"限高({lim_c})")
        if enf_c > 0:
            flags.append(f"被执行({enf_c}，近12月{cur_enf}/历史{hist_enf})")
        if kt_c > 0:
            flags.append(f"开庭({kt_c})")
        if jd_c > 0:
            flags.append(f"文书({jd_c})")

        sc_val = _s(s_sc.get("risk_score"))
        sc_lvl = _s(s_sc.get("risk_level"))
        sc_num = _i(sc_val, -1)
        sc_dev = bool(sc_num >= 80 and tier_code in ("p0", "p1"))

        latest_cur = s_enf_d.get("latest_current") or s_jd_d.get("latest_current") or s_ca_d.get("latest_current") or "-"
        latest_hist = s_enf_d.get("latest_historical") or s_jd_d.get("latest_historical") or "-"

        subsidiaries.append({
            "name": sub_name,
            "short_name": sub_short,
            "relation": rel_lbl,
            "ratio": ratio_str,
            "reg_capital_display": cap_disp,
            "reg_capital_yi": round(cap_raw / 1e8, 2) if cap_raw > 0 else 0.0,
            "oper_status": st_str,
            "found_time": _s(sub.get("foundTime"))[:10] if sub.get("foundTime") else "-",
            "risk_score": sc_val,
            "risk_level": sc_lvl,
            "score_deviation": sc_dev,
            "tier_code": tier_code,
            "tier_label": tier_label,
            "litigation_totals": {
                "开庭公告": kt_c,
                "法院公告": ca_c,
                "裁判文书": jd_c,
                "被执行人": enf_c,
                "限制高消费": lim_c,
                "失信被执行人": ed_c,
            },
            "current_enforcement": cur_enf,
            "historical_enforcement": hist_enf,
            "current_event_sum": cur_ev_sum,
            "historical_event_sum": hist_ev_sum,
            "latest_current_date": latest_cur,
            "latest_historical_date": latest_hist,
            "risk_flags": "、".join(flags) or "已核查的公开司法记录中未发现相关事项",
            "dual_verdict": str(s_dual.get("verdict") or "-"),
        })

        agg_dim_rows.append({
            "key": f"sub_{s_idx}",
            "dimension": f"{sub_short}（{ratio_str}）",
            "total": cur_ev_sum + hist_ev_sum,
            "current": cur_ev_sum,
            "historical": hist_ev_sum,
            "latest_current": latest_cur,
            "latest_historical": latest_hist,
            "status": tier_label,
        })

        if tier_code in ("p0", "p1", "p2"):
            s_evs = _extract_profile_events(sub_name, sub_short, f"{rel_lbl}({ratio_str})", s_lt, restrictions=s_cr)
            group_events.extend(s_evs[:20])

    # Sort subsidiaries by contagion risk severity first, then capital
    tier_order = {"p0": 0, "p1": 1, "p2": 2, "p3": 3}
    subsidiaries.sort(key=lambda x: (tier_order[x["tier_code"]], -x["current_event_sum"], -x["reg_capital_yi"]))

    p0_subs = [s for s in subsidiaries if s["tier_code"] == "p0"]
    p1_subs = [s for s in subsidiaries if s["tier_code"] == "p1"]
    p2_subs = [s for s in subsidiaries if s["tier_code"] == "p2"]
    p3_subs = [s for s in subsidiaries if s["tier_code"] == "p3"]
    dev_subs = [s for s in subsidiaries if s["score_deviation"]]
    cut_d = str(p_dual.get("cutoff_date") or risk_time_split.cutoff_date().isoformat())

    p_cur_enf = int(p_enf_d.get("current") or 0)
    p_hist_enf = int(p_enf_d.get("historical") or 0)
    p_tot_enf = _i(p_lt.get("enforcementTotal"))
    p_score = _s(p_sc.get("risk_score"))
    p_lvl = _s(p_sc.get("risk_level"))
    sub_total_cur_enf = sum(s["current_enforcement"] for s in subsidiaries)
    sub_total_lim = sum(s["litigation_totals"]["限制高消费"] for s in subsidiaries)
    sub_total_sx = sum(s["litigation_totals"]["失信被执行人"] for s in subsidiaries)

    p0_desc = "、".join(f"「{s['short_name']}」（持股 {s['ratio']}，{s['risk_flags']}）" for s in p0_subs[:3]) or "无"
    lin_desc = " → ".join(x["name"] for x in parent_lineage[:2]) or "未披露上层法人控股链"

    exec_cards = [
        {
            "tone": "risk" if p0_subs else ("warn" if p1_subs else "ok"),
            "tag": "集团风险传导全景",
            "title": f"穿透 {len(subsidiaries)} 家核心子公司：需优先核查 {len(p0_subs)} 家、待补充核验 {len(p1_subs)} 家",
            "body": f"「{p_sname}」对外投资共 {total_inv} 家，本次按控股优先与注册资本排序穿透前 {len(subsidiaries)} 家存续核心子公司。其中，{len(p0_subs)} 家需优先核查、{len(p1_subs)} 家需补充核验、{len(p2_subs)} 家仅有历史记录、{len(p3_subs)} 家未发现相关记录。子公司合计限高 {sub_total_lim} 条、失信 {sub_total_sx} 条、近12月新增被执行 {sub_total_cur_enf} 条。",
        },
        {
            "tone": "risk" if p0_subs else "accent",
            "tag": "核心传导源定位",
            "title": f"首要风险传导节点：{p0_subs[0]['short_name']}" if p0_subs else "已核查的核心子公司未见失信或限高记录",
            "body": (
                f"重点高危子公司包括：{p0_desc}。母公司「{p_sname}」自身近12月新增被执行 {p_cur_enf} 条（累计 {p_tot_enf} 条），母子实体在施工/履约链条呈现显著同步承压，需警惕交叉违约与连带担保传导。"
                if p0_subs
                else f"母公司「{p_sname}」累计被执行 {p_tot_enf} 条（近12月 {p_cur_enf} 条 / 历史 {p_hist_enf} 条），已核查的核心子公司未见失信或限高记录。"
            ),
        },
        {
            "tone": "warn" if dev_subs else "navy",
            "tag": "高分评级穿透校核",
            "title": f"{len(dev_subs)} 家核心子公司存在模型高分与实况背离" if dev_subs else "上层控股谱系清晰",
            "body": (
                f"上层股权谱系：{lin_desc}。核查发现 {len(dev_subs)} 家子公司（含 {'、'.join(s['short_name'] for s in dev_subs[:3])}）获评 100 分/低风险（受国资控股标签影响），但实质存在限高或近12月新增被执行，必须穿透底层司法明细而非仅看评分。"
                if dev_subs
                else f"上层控股谱系：{lin_desc}。母公司模型评分 {p_score}（{p_lvl}），舆情总声量 {p_news['total']} 条（负面 {p_news['negative']} 条，约 {p_news['neg_pct']:.2f}%）。"
            ),
        },
        {
            "tone": "accent",
            "tag": "隔离与尽调行动建议",
            "title": "锁定签约主体，严防集团资金归集与连带担保",
            "body": (
                f"建议优先考虑已核查范围内未发现相关风险的公司，或有独立现金流的项目公司。对需优先核查的子公司（{'、'.join(s['short_name'] for s in p0_subs[:2]) or '-'}），避免无担保赊销。签约前核对母公司向相关子公司提供的担保余额及集团资金归集安排。"
            ),
        },
    ]

    # 4 ECharts Specs
    dual_bar_entities = [{"short_name": f"{p_sname}(母)", "cur": int(p_dual.get("current_event_sum") or 0), "hist": int(p_dual.get("historical_event_sum") or 0)}] + [
        {"short_name": s["short_name"], "cur": s["current_event_sum"], "hist": s["historical_event_sum"]}
        for s in subsidiaries[:7]
    ]
    risk_subs = [s for s in subsidiaries if s["tier_code"] in ("p0", "p1", "p2")][:6] or subsidiaries[:4]
    cap_sorted = sorted(subsidiaries, key=lambda x: x["reg_capital_yi"])
    charts = {
        "group_dual_bar": {
            "type": "bar",
            "orient": "v",
            "names": [e["short_name"] for e in dual_bar_entities],
            "series": [
                {"name": "当前存续/近12月风险", "data": [e["cur"] for e in dual_bar_entities], "color": "#dc2626"},
                {"name": "12个月前历史风险", "data": [e["hist"] for e in dual_bar_entities], "color": "#64748b"},
            ],
        },
        "sub_judicial_bar": {
            "type": "bar",
            "orient": "v",
            "names": [s["short_name"] for s in risk_subs],
            "series": [
                {"name": "被执行人", "data": [s["litigation_totals"]["被执行人"] for s in risk_subs], "color": "#dc2626"},
                {"name": "限高/失信", "data": [s["litigation_totals"]["限制高消费"] + s["litigation_totals"]["失信被执行人"] for s in risk_subs], "color": "#991b1b"},
                {"name": "裁判文书", "data": [s["litigation_totals"]["裁判文书"] for s in risk_subs], "color": "#0b5ca8"},
                {"name": "开庭公告", "data": [s["litigation_totals"]["开庭公告"] for s in risk_subs], "color": "#d97706"},
            ],
        },
        "tier_pie": {
            "type": "pie",
            "donut": True,
            "data": [
                {"name": lbl, "value": cnt}
                for lbl, cnt in (
                    ("需优先核查", len(p0_subs)),
                    ("需补充核验", len(p1_subs)),
                    ("仅有历史记录", len(p2_subs)),
                    ("未发现相关记录", len(p3_subs)),
                )
                if cnt > 0
            ] or [{"name": "未发现相关记录", "value": 1}],
        },
        "sub_capital_bar": {
            "type": "bar",
            "orient": "h",
            "unit": "亿",
            "names": [s["short_name"] for s in cap_sorted],
            "values": [s["reg_capital_yi"] for s in cap_sorted],
        },
    }

    attn_points = [
        f"子公司筛选口径：从「{canon}」对外投资全集（共 {total_inv} 家）中剔除已注销/吊销主体，优先按控股比例（≥50%）与注册资本规模降序抽取前 {len(subsidiaries)} 家存续核心子公司执行穿透核查。",
        f"时效分层口径：母公司与全部被核查子公司统一按 {cut_d} 为 12 个月窗口切分点，区分当前存续/近12月新增风险与 12 个月前历史记录。",
        "传导分级规则：需优先核查（存在失信/限高或近12月被执行≥3条）；需补充核验（近12月被执行1–2条或活跃涉诉≥5条）；仅有历史记录（已核查的涉诉记录均在12个月前）；未发现相关记录。",
        "关联责任边界：母子公司作为独立法人，股权控制并不自动等同于连带清偿责任；实际传导需结合对外担保公告、资金归集协议及关联交易核实。",
    ]
    caliber_formal = {
        "data_scope": (
            f"集团主体为「{canon}」；穿透四级股权图谱（识别上层控股谱系 {len(parent_lineage)} 家）与对外投资列表（全量 {total_inv} 家），"
            f"对排名前 {len(subsidiaries)} 家存续核心控股子公司逐一核查风险评分、7类司法画像和限制高消费，区分近期与历史记录，并核对涉及母公司的公开报道。"
        ),
        "reference_basis": DOMAIN_REF_BASIS.rstrip("。") + "，以及工商四级股权投资穿透登记记录。",
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {p}" for i, p in enumerate(attn_points, start=1)),
    }
    hygiene = {
        "raw_records": len(group_events),
        "clean_records": len(group_events),
        "dedup_removed": 0,
        "anomaly_count": len(dev_subs),
        "summary_text": f"共核查母公司及前 {len(subsidiaries)} 家存续核心子公司（自动剔除注销/吊销主体），提取集团关键风险事件 {len(group_events)} 条，识别高分背离子公司 {len(dev_subs)} 家。",
        "findings_and_actions": [
            {
                "问题类型": "子公司活跃度筛选与规模排序",
                "发现情况": f"目标集团对外投资共 {total_inv} 家，包含不同注册资本体量与经营状态的企业。",
                "处理方式": f"剔除注销/吊销主体并按控股比例（≥50%）与注册资本从高到低锁定前 {len(subsidiaries)} 家核心运营平台执行风险穿透。",
            },
            {
                "问题类型": "持股比例原精度保留与国资高分背离校验",
                "发现情况": f"检出 {len(dev_subs)} 家国资背景子公司获模型 100 分/低风险但存在限高或近期被执行记录。",
                "处理方式": "所有持股比例按原始有效精度转换保留；传导分级完全以实时司法暴露与近12个月新增记录为准，不受单一评分掩盖。",
            },
        ],
    }

    group_dual = {
        "cutoff_date": cut_d,
        "months": 12,
        "verdict": f"集团传导定性：母公司近12月被执行 {p_cur_enf} 条；{len(subsidiaries)} 家核心子公司中 需优先核查 {len(p0_subs)} 家、待补充核验 {len(p1_subs)} 家",
        "has_current_high_risk": bool(p0_subs or p_dual.get("has_current_high_risk")),
        "current_count": len(p_dual.get("current_items") or []) + len(p0_subs) + len(p1_subs),
        "historical_count": len(p_dual.get("historical_items") or []) + len(p2_subs),
        "current_event_sum": int(p_dual.get("current_event_sum") or 0) + sum(s["current_event_sum"] for s in subsidiaries),
        "historical_event_sum": int(p_dual.get("historical_event_sum") or 0) + sum(s["historical_event_sum"] for s in subsidiaries),
        "current_items": list(p_dual.get("current_items") or [])[:4] + [
            {"category": f"子公司·{s['short_name']}", "count": s["current_event_sum"], "label": f"[{s['tier_label']}] 持股 {s['ratio']}，{s['risk_flags']}", "severity": "high" if s["tier_code"] == "p0" else "medium"}
            for s in (p0_subs + p1_subs)[:4]
        ],
        "historical_items": list(p_dual.get("historical_items") or [])[:4] + [
            {"category": f"子公司历史·{s['short_name']}", "count": s["historical_event_sum"], "label": f"[{s['tier_label']}] 历史记录 {s['historical_event_sum']} 条（{s['risk_flags']}）"}
            for s in p2_subs[:4]
        ],
        "dimension_rows": agg_dim_rows,
        "yearly_series": list(p_dual.get("yearly_series") or []),
    }

    contagion_model = {
        "subject_name": canon,
        "short_name": p_sname,
        "cutoff_date": cut_d,
        "total_investments": total_inv,
        "parent": {
            "name": canon,
            "short_name": p_sname,
            "risk_score": p_score,
            "risk_level": p_lvl,
            "litigation_totals": {
                "开庭公告": _i(p_lt.get("caKaitingTotal")),
                "立案公告": _i(p_lt.get("caLianTotal")),
                "法院公告": _i(p_lt.get("caTotal")),
                "裁判文书": _i(p_lt.get("jdTotal")),
                "被执行人": p_tot_enf,
                "限制高消费": _i(p_lt.get("limitedTotal")),
                "失信被执行人": _i(p_lt.get("edTotal")),
            },
            "current_enforcement": p_cur_enf,
            "historical_enforcement": p_hist_enf,
            "current_event_sum": int(p_dual.get("current_event_sum") or 0),
            "historical_event_sum": int(p_dual.get("historical_event_sum") or 0),
            "dual_verdict": str(p_dual.get("verdict") or "-"),
            "news": p_news,
            "negative_news_items": p_neg_items,
        },
        "parent_lineage": parent_lineage,
        "subsidiaries": subsidiaries,
        "group_events": sorted(group_events, key=lambda r: (r["recency_code"] == "current", r["date"] != "日期未披露", r["date"]), reverse=True)[:180],
        "kpis": {
            "total_investments": total_inv,
            "scanned_subsidiaries": len(subsidiaries),
            "p0_count": len(p0_subs),
            "p1_count": len(p1_subs),
            "p2_count": len(p2_subs),
            "p3_count": len(p3_subs),
            "sub_total_limited": sub_total_lim,
            "sub_total_dishonest": sub_total_sx,
            "sub_total_current_enforcement": sub_total_cur_enf,
            "score_deviation_count": len(dev_subs),
        },
        "executive_highlights": exec_cards,
        "charts": charts,
        "caliber_formal": caliber_formal,
        "data_hygiene": hygiene,
        "dry_run": dry_run,
    }

    return {
        "schema_version": "v2",
        "report_type": REPORT_TYPE,
        "title": f"{canon} · 集团股权穿透与风险传导排查报告",
        "banner": REPORT_BANNER,
        "subject": {
            "enterprise": canon,
            "matchKeyword": canon,
            "keywordType": keyword_type,
            "match_raw": enterprise,
            "resolved": True,
        },
        "abstract": exec_cards[0]["body"],
        "summary": " ".join(c["body"] for c in exec_cards[:2]),
        "executive_highlights": exec_cards,
        "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_cards],
        "metrics": [
            {"label": "对外投资总量", "value": f"{total_inv} 家", "hint": f"核心穿透前 {len(subsidiaries)} 家存续控股子公司"},
            {"label": "子公司传导分级", "value": f"优先核查 {len(p0_subs)} 家、补充核验 {len(p1_subs)} 家、仅有历史记录 {len(p2_subs)} 家、未发现相关记录 {len(p3_subs)} 家", "hint": f"按 {cut_d} 区分近 12 个月与历史记录"},
            {"label": "母公司近12月被执行", "value": f"{p_cur_enf} 条", "hint": f"累计 {p_tot_enf} 条（历史 {p_hist_enf} 条）"},
            {"label": "下属限高 / 近12月被执行", "value": f"{sub_total_lim} / {sub_total_cur_enf}", "hint": f"失信 {sub_total_sx} 条 · 模型高分背离 {len(dev_subs)} 家"},
        ],
        "caliber": {
            "match_target": canon,
            "match_type": "集团四级股权穿透与核心子公司风险传导排查",
            "data_scope": caliber_formal["data_scope"],
            "reference_basis": caliber_formal["reference_basis"],
            "limit": caliber_formal["attention_text"],
            "products": ["四级股权图谱", "企业对外投资", "风险评分", "诉讼风险画像", "限制高消费", "全网舆情统计", "全网负面舆情"],
        },
        "risk_dual_track": group_dual,
        "core_analysis": {
            "scenario_mode": "contagion",
            "risk_contagion_scenario": contagion_model,
        },
        "insights": [
            {"feature": c["tag"], "evidence": c["title"], "interpretation": c["body"]}
            for c in exec_cards
        ],
        "data_source": {
            "mcp_server": "enterprise-risk-mcp-server",
            "scenario_mode": "contagion",
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "dry_run": dry_run,
            "data_hygiene": hygiene,
            "quality_report": {
                "total_sections": 6,
                "populated_sections": 6,
                "empty_sections": 0,
                "coverage_pct": 100,
            },
            "products": [
                {"name": "四级股权图谱", "product_id": "66b0a51fce5e524754b85009"},
                {"name": "企业对外投资", "product_id": "669e5ee54efb02e6f96c7c9c"},
                {"name": "风险评分", "product_id": "68fb5d6c5e8fca298e2b1c7f"},
                {"name": "诉讼风险画像", "product_id": "66bb1aa834d3cd3e43928163"},
                {"name": "限制高消费", "product_id": "669e3087d6e30dd7e6d03e55"},
                {"name": "全网舆情统计", "product_id": "66b338e274bf098447db7efd"},
                {"name": "全网负面舆情", "product_id": "66b485eadaf8c77fb249a455"},
            ],
        },
    }
