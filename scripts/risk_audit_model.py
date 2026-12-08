#!/usr/bin/env python3
"""Enterprise Risk Audit & Chronological Timeline model for enterprise-risk-skill."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Mapping, Optional


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    t = " ".join(str(v).split())
    return t or default


def _i(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    m = re.search(r"-?\d+", str(v).replace(",", ""))
    return int(m.group()) if m else None


def _norm_date(v: Any) -> str:
    s = _s(v, "")
    m = re.search(r"(20\d{2}|19\d{2})[-/.年](\d{1,2})(?:[-/.月](\d{1,2}))?", s)
    if not m:
        return s[:10] if len(s) >= 10 else s
    y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3) or 1)
    return f"{y:04d}-{mo:02d}-{da:02d}"


def build_risk_audit_model(payload: Mapping[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Normalize risk dimensions, separate 7 litigation categories, and build chronological timeline."""
    subj = payload.get("subject") or {}
    core = payload.get("core_analysis") or {}
    canon = _s(subj.get("enterprise") or subj.get("match_raw"), "目标企业")
    requires_confirm = bool(subj.get("requires_confirmation"))

    score_ov = dict(core.get("score_overview") or {})
    lit_ov = dict(core.get("litigation_overview") or {})

    lit_specs = [
        ("开庭公告", ("开庭公告数",), "法院排期开庭记录，未给出原被告角色或裁判结果"),
        ("立案公告", ("立案公告数",), "受理立案登记记录，未给出裁判结果"),
        ("法院公告", ("法院公告数",), "送达/执行通知等法院公告，可能与开庭/文书对应同一案件"),
        ("裁判文书", ("裁判文书数",), "已公开裁判文书记录数"),
        ("被执行人", ("被执行人记录数",), "强制执行立案线索，须核验清偿完结状态"),
        ("失信被执行人", ("失信被执行人数",), "失信被执行人记录（高信用红线）"),
        ("限制高消费", ("限制高消费数",), "限制高消费令记录（法定代表人/主体高信用红线）"),
    ]
    litigation_cats: List[Dict[str, Any]] = []
    for label, keys, note in lit_specs:
        raw_v = next((lit_ov.get(k) for k in keys if lit_ov.get(k) not in (None, "")), None)
        cnt = _i(raw_v)
        litigation_cats.append({
            "category": label,
            "count": cnt,
            "count_display": str(cnt) if cnt is not None else "-",
            "note": note,
        })

    hearings = [dict(r) for r in (core.get("court_hearings") or []) if isinstance(r, Mapping)]
    announcements = [dict(r) for r in (core.get("court_announcements") or []) if isinstance(r, Mapping)]
    restrictions = [dict(r) for r in (core.get("consumption_restrictions") or []) if isinstance(r, Mapping)]
    serious = [dict(r) for r in (core.get("serious_violations") or []) if isinstance(r, Mapping)]
    penalties = [dict(r) for r in (core.get("penalties") or []) if isinstance(r, Mapping)]
    anomalies = [dict(r) for r in (core.get("business_anomalies") or []) if isinstance(r, Mapping)]
    mortgages = [dict(r) for r in (core.get("chattel_mortgage") or []) if isinstance(r, Mapping)]
    ip_pledges = [dict(r) for r in (core.get("ip_pledge") or []) if isinstance(r, Mapping)]
    tax_arrears = [dict(r) for r in (core.get("tax_arrears") or []) if isinstance(r, Mapping)]
    bankruptcy = [dict(r) for r in (core.get("bankruptcy") or []) if isinstance(r, Mapping)]

    timeline: List[Dict[str, str]] = []

    def _push(category: str, date_val: Any, case_no: Any, authority: Any, title: Any, detail: Any, severity: str) -> None:
        nd = _norm_date(date_val)
        timeline.append({
            "date": nd or "日期未披露",
            "year": nd[:4] if len(nd) >= 4 and nd[:4].isdigit() else "未知年份",
            "category": category,
            "severity": severity,
            "case_no": _s(case_no),
            "authority": _s(authority),
            "title": _s(title),
            "detail": _s(detail),
        })

    for r in hearings:
        _push("开庭公告", r.get("开庭日期") or r.get("公告日期"), r.get("案号"), r.get("法院"), r.get("案由"), r.get("公告类型"), "司法涉诉")
    for r in announcements:
        _push("法院公告", r.get("刊登日期") or r.get("开庭日期"), r.get("案号"), r.get("法院"), r.get("公告类型"), r.get("案由"), "司法涉诉")
    for r in restrictions:
        _push("限制高消费", r.get("发布日期") or r.get("立案时间"), r.get("案号"), r.get("执行法院"), f"限制人员：{_s(r.get('限制消费人员'))}", "-", "高信用红线")
    for r in serious:
        _push("严重违法", r.get("列入日期"), "-", r.get("决定机关"), r.get("类别"), r.get("列入原因"), "高信用红线")
    for r in penalties:
        _push("行政处罚", r.get("决定日期") or r.get("公示日期"), r.get("决定书文号"), r.get("决定机关"), r.get("违法行为类型"), r.get("处罚内容"), "行政监管")
    for r in anomalies:
        _push("经营异常", r.get("列入日期"), "-", r.get("列入决定机关"), r.get("列入原因"), f"移出日期：{_s(r.get('移出日期'))}", "行政监管")
    for r in mortgages:
        _push("动产抵押", r.get("登记日期") or r.get("公示日期"), r.get("种类"), r.get("登记机关"), f"抵押权人：{_s(r.get('抵押权人'))}", f"被担保数额：{_s(r.get('被担保债权数额'))}", "资产受限")
    for r in ip_pledges:
        _push("知产出质", r.get("公示日期"), r.get("登记编号"), "-", f"知产：{_s(r.get('知识产权名称'))}", f"质权人：{_s(r.get('质权人'))}｜状态：{_s(r.get('状态'))}", "资产受限")
    def _fmt_amt(v: Any) -> str:
        if isinstance(v, Mapping) and "value" in v:
            raw_v = v.get("value")
            if raw_v in (None, ""):
                return "-"
            unit = str(v.get("unit") or "").strip()
            coin = str(v.get("coinType") or "").strip()
            try:
                num = float(raw_v)
                num_txt = f"{int(num):,}" if num.is_integer() else f"{num:,.2f}".rstrip("0").rstrip(".")
            except (TypeError, ValueError):
                num_txt = str(raw_v).strip()
            return f"{num_txt}{' ' + unit if unit else ''}{f'（{coin}）' if coin else ''}".strip() or "-"
        return _s(v)

    for r in tax_arrears:
        bal = _fmt_amt(r.get("欠税余额") or r.get("amount") or r.get("taxBalance"))
        new_owing = _fmt_amt(r.get("当期新发生欠税") or r.get("newOwingTax"))
        det = f"欠税余额：{bal}" + (f"｜当期新增：{new_owing}" if new_owing != "-" and new_owing != bal else "")
        _push(
            "欠税公告",
            r.get("发布日期") or r.get("publishDate") or r.get("pubDate"),
            r.get("税种") or r.get("taxType") or r.get("taxCategory"),
            r.get("税务机关") or r.get("authority") or r.get("taxAuthority"),
            det,
            "-",
            "高信用红线",
        )
    for r in bankruptcy:
        _push("破产重整", r.get("发布日期") or r.get("createTime"), r.get("案号") or r.get("caseNo"), r.get("法院") or r.get("court"), r.get("案件类型") or r.get("caseType"), r.get("状态") or r.get("status"), "高信用红线")

    timeline.sort(key=lambda x: (x["date"] != "日期未披露", x["date"]), reverse=True)

    upstream_score = _s(score_ov.get("风险评分"))
    upstream_level = _s(score_ov.get("风险等级"))
    upstream_note = _s(score_ov.get("风险模型评级说明") or score_ov.get("上游评级说明") or score_ov.get("风险评级依据"))
    has_judicial = any((c["count"] or 0) > 0 for c in litigation_cats)

    score_warning = (
        f"风险模型评分 {upstream_score}（{upstream_level}），但存在非零司法暴露，不能据此认定总体低风险，必须结合明细逐案核验。"
        if has_judicial
        else f"风险模型评分 {upstream_score}（{upstream_level}）；仅作为单源模型参考，不替代合规原件查验。"
    )
    if requires_confirm:
        score_warning = "当前主体尚存多个模糊候选，未确认前不形成主体风险判断。"

    summary_counts = [
        {"dimension": "严重违法", "count": len(serious)},
        {"dimension": "限制高消费", "count": len(restrictions)},
        {"dimension": "行政处罚", "count": len(penalties)},
        {"dimension": "经营异常", "count": len(anomalies)},
        {"dimension": "动产抵押", "count": len(mortgages)},
        {"dimension": "知产出质", "count": len(ip_pledges)},
        {"dimension": "欠税公告", "count": len(tax_arrears)},
        {"dimension": "破产重整", "count": len(bankruptcy)},
    ]

    return {
        "subject_name": canon,
        "dry_run": dry_run,
        "requires_confirmation": requires_confirm,
        "generated_at": _s((payload.get("data_source") or {}).get("generated_at"), dt.datetime.now().strftime("%Y-%m-%d %H:%M")),
        "upstream_score": upstream_score,
        "upstream_level": upstream_level,
        "upstream_note": upstream_note,
        "score_warning": score_warning,
        "methodology_note": (
            "1) 诉讼7类计数分别来自披露字段，同一事件可跨阶段出现，严禁跨类累加为独立案件总数；"
            "2) 公开登记记录未披露当事人角色、裁判结果或履行状态时不得自行推断；"
            "3) 即使风险模型评分高或标签为'低风险'，存在司法/限高/执行/欠税记录时一律禁止认定低风险。"
        ),
        "litigation_cats": litigation_cats,
        "summary_counts": summary_counts,
        "court_hearings": hearings,
        "court_announcements": announcements,
        "consumption_restrictions": restrictions,
        "serious_violations": serious,
        "penalties": penalties,
        "business_anomalies": anomalies,
        "chattel_mortgage": mortgages,
        "ip_pledge": ip_pledges,
        "tax_arrears": tax_arrears,
        "bankruptcy": bankruptcy,
        "timeline": timeline,
    }
