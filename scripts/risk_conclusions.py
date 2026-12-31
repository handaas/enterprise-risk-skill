#!/usr/bin/env python3
"""Executive Conclusion Synthesis Engine for enterprise-risk-skill (Severity x Confidence ranked, sample-gated)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_SEV_WEIGHT = {
    "P0红线": 100.0,
    "P0阻断": 100.0,
    "高关注": 86.0,
    "合规核查(控股/管理)": 82.0,
    "合规核查(集团关联)": 74.0,
    "合规核查": 74.0,
    "中关注": 66.0,
    "核心发现": 58.0,
    "样本观察": 48.0,
    "提示参考": 42.0,
}

_PROTECTED_PHRASES = (
    "未提供当事人角色",
    "未按事件去重",
    "跨产品数量不可相加",
    "不代表独立案件数",
    "负面舆情提示",
    "主体未确认",
    "未返回下游行业",
    "不作违法定性",
    "采购侧统计为空，不能据此宣称该企业存在采购需求",
)

_PROTECTED_FEATURES = (
    "司法记录核验",
    "关联投资与司法暴露",
    "扩张活动与司法暴露",
    "扩张活动交叉线索",
    "采购与中标角色区分",
    "负面舆情提示",
)

_GAP_PREFIXES = ("主体解析受阻", "数据缺口", "数据状态", "输入未唯一")

_HEDGE_ONLY_RE = re.compile(
    r"(仅描述|仅表示|仅为|仅说明|仅按|不能据此|不代表|不等同|不直接|不作|不推断|不足以)"
)
_ACTION_RE = re.compile(r"(建议|优先|应当|核查|核验|跟进|重点|立即|纳入|锁定|预警|排查|切入|拓展)")


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    return " ".join(str(v).split()) or default


def _num(v: Any) -> Optional[float]:
    if v in (None, "", "-", "—") or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group(0)) if m else None


def _is_blocked_or_empty(report: Mapping[str, Any]) -> bool:
    subj = report.get("subject") or {}
    ds = report.get("data_source") or {}
    qr = ds.get("quality_report") or {}
    if subj.get("blocked_reason") or subj.get("requires_confirmation") or ds.get("blocked_reason"):
        return True
    if subj.get("resolved") is False:
        return True
    if "populated_sections" in qr and int(qr.get("populated_sections") or 0) == 0:
        return True
    return False


def _pagination_gate(report: Mapping[str, Any]) -> Dict[str, Any]:
    """Compute sample-size gate and truncation status from pagination + data_hygiene."""
    ds = report.get("data_source") or {}
    pag = ds.get("pagination") or {}
    hyg = ds.get("data_hygiene") or {}
    truncated: List[Tuple[str, int, int]] = []
    max_total = 0
    total_fetched = 0
    items = pag.items() if isinstance(pag, Mapping) else []
    for lbl, info in items:
        if not isinstance(info, Mapping):
            continue
        f = int(info.get("fetched") or info.get("count") or 0)
        t = int(info.get("total") or 0)
        total_fetched += f
        max_total = max(max_total, t)
        if t > f and f > 0:
            truncated.append((str(lbl), f, t))
    clean_n = int(hyg.get("clean_records") or hyg.get("clean_rows") or hyg.get("raw_records") or hyg.get("raw_total") or total_fetched or 0)
    small_truncated = any(f < 30 and t > f for _, f, t in truncated)
    return {
        "clean_n": clean_n,
        "max_total": max_total,
        "truncated": truncated,
        "small_truncated": small_truncated,
    }


def _detail_conf(sample_n: int, gate: Mapping[str, Any], *, is_stats: bool = False, is_l4: bool = False) -> Tuple[str, float]:
    if is_l4:
        return "高置信(多维交叉核对)", 1.0
    if is_stats:
        return "高置信(全量统计)", 0.95
    trunc = gate.get("truncated") or []
    if sample_n >= 30:
        return f"中置信(样本{sample_n}条)", 0.85
    if trunc and sample_n > 0:
        lbl, f, t = trunc[0]
        return f"样本观察({f}/{t}条，可扩样复核)", 0.68
    if sample_n > 0:
        return f"样本观察(样本{sample_n}条)", 0.72
    return "线索观察(待补采)", 0.60


def _mk(
    severity: str,
    confidence: str,
    conf_score: float,
    layer: str,
    headline: str,
    evidence: str,
    action: str,
) -> Dict[str, Any]:
    sev = severity.strip() or "核心发现"
    w = _SEV_WEIGHT.get(sev, 52.0) * max(0.5, min(1.0, conf_score))
    act = action.strip().rstrip("。")
    if not act.startswith("建议"):
        act = "建议" + act
    hl = headline.strip().rstrip("。")
    ev = evidence.strip().rstrip("。")
    return {
        "severity": sev,
        "confidence": confidence,
        "score": round(w, 1),
        "layer": layer,
        "headline": hl,
        "evidence": ev,
        "action": act + "。",
        "summary_line": f"【{sev}｜{confidence}】{hl}；{act}。",
    }


def _apply_conclusions(
    report: Dict[str, Any],
    forensics_key: str,
    findings: List[Dict[str, Any]],
    *,
    consolidated_limit_note: str = "",
) -> Dict[str, Any]:
    if not findings:
        return report

    # Deduplicate by headline prefix and rank by severity * confidence
    seen: set[str] = set()
    uniq: List[Dict[str, Any]] = []
    for item in sorted(findings, key=lambda x: (-float(x.get("score") or 0), x.get("headline", ""))):
        key = re.sub(r"\s+", "", item.get("headline", ""))[:26]
        if not key or key in seen:
            continue
        seen.add(key)
        uniq.append(item)

    top = uniq[:6]
    for idx, item in enumerate(top, 1):
        item["rank"] = idx

    # Store structured conclusions under forensics (never affects quality_report section count)
    core = report.setdefault("core_analysis", {})
    fobj = core.get(forensics_key)
    if isinstance(fobj, dict):
        fobj["synthesized_conclusions"] = top
    else:
        report["synthesized_conclusions"] = top

    # 1. Wire executive_summary: preserve leading gap lines, then Top 5 ranked conclusions
    existing_exec = list(report.get("executive_summary") or [])
    gap_lines = [str(x) for x in existing_exec if any(str(x).startswith(p) for p in _GAP_PREFIXES)]
    new_exec = gap_lines + [c["summary_line"] for c in top[:5]]
    report["executive_summary"] = list(dict.fromkeys(new_exec))

    # 2. Wire insights: prepend actionable forensic insights + retain protected compliance insights
    old_insights = [x for x in (report.get("insights") or []) if isinstance(x, Mapping)]
    protected: List[Dict[str, Any]] = []
    other_informative: List[Dict[str, Any]] = []
    for ins in old_insights:
        feat = str(ins.get("feature") or "")
        blob = f"{feat} {ins.get('evidence', '')} {ins.get('interpretation', '')}"
        if feat in _PROTECTED_FEATURES or any(p in blob for p in _PROTECTED_PHRASES):
            protected.append(dict(ins))
        elif _ACTION_RE.search(str(ins.get("interpretation") or "")) and not _HEDGE_ONLY_RE.search(str(ins.get("interpretation") or "")):
            other_informative.append(dict(ins))

    synth_insights: List[Dict[str, Any]] = [
        {
            "feature": f"[{c['severity']}] {c['layer']}",
            "evidence": f"{c['evidence']}（{c['confidence']}）。",
            "interpretation": f"{c['headline']}；{c['action']}",
        }
        for c in top[:5]
    ]
    report["insights"] = synth_insights + protected + other_informative[:2]

    # 3. Consolidate boundary disclaimer once in caliber.limit
    caliber = report.get("caliber")
    if isinstance(caliber, dict):
        gate = _pagination_gate(report)
        extra_bits: List[str] = []
        if consolidated_limit_note and consolidated_limit_note not in str(caliber.get("limit") or ""):
            extra_bits.append(consolidated_limit_note)
        if gate["small_truncated"]:
            lbl, f, t = gate["truncated"][0]
            gate_txt = f"采样边界提示：{lbl}当前仅采集 {f}/{t} 条，明细级规律标注为「样本观察」，如需全量统计可扩大分页采样范围复核。"
            if "采样边界提示" not in str(caliber.get("limit") or ""):
                extra_bits.append(gate_txt)
        if extra_bits:
            caliber["limit"] = (str(caliber.get("limit") or "").rstrip("；。") + "；" + "；".join(extra_bits)).lstrip("；")

    return report


def _extract_findings(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    core = report.get("core_analysis") or {}
    f = core.get("risk_forensics") or {}
    gate = _pagination_gate(report)
    out: List[Dict[str, Any]] = []

    # 1. Judicial redlines (7 categories strictly separate)
    mmap = {m.get("label"): m.get("value") for m in (report.get("metrics") or []) if isinstance(m, Mapping)}
    sx = _num(mmap.get("失信被执行人") or mmap.get("失信被执行"))
    xg = _num(mmap.get("限制高消费"))
    ex = _num(mmap.get("被执行人"))
    kt = _num(mmap.get("开庭公告"))
    score_num = _num(mmap.get("风险模型评分") or mmap.get("上游模型评分") or mmap.get("风险评分"))
    score_lvl = str(mmap.get("风险模型等级") or mmap.get("上游模型等级") or mmap.get("风险等级") or "-")

    # 1a. Dual-track Current vs Historical synthesis (highest analytical priority)
    dual = report.get("risk_dual_track") if isinstance(report.get("risk_dual_track"), Mapping) else {}
    if dual and (dual.get("current_items") or dual.get("historical_items")):
        cur_items = list(dual.get("current_items") or [])
        hist_items = list(dual.get("historical_items") or [])
        cur_labels = "；".join(str(x.get("label") or "") for x in cur_items[:3])
        hist_labels = "；".join(str(x.get("label") or "") for x in hist_items[:3])
        cut_d = str(dual.get("cutoff_date") or "-")
        has_high_cur = bool(dual.get("has_current_high_risk") or any(x.get("severity") == "high" for x in cur_items))
        score_div = ""
        if has_high_cur and score_num is not None and score_num >= 80:
            score_div = f"（风险模型评分 {int(score_num)}/{score_lvl} 与近期重大执行记录并不一致，需核实案件进展）"
        conf, cs = _detail_conf(0, gate, is_stats=True)
        if has_high_cur:
            out.append(_mk(
                "P0红线", conf, cs, "近期与历史司法记录",
                f"切分点 {cut_d} 以来检出当前存续/近12月实质风险 {len(cur_items)} 项（{cur_labels}），另存历史记录 {len(hist_items)} 项{score_div}",
                f"当前存续/近12月：{cur_labels or '无'}｜12个月前历史：{hist_labels or '无'}",
                "优先核实近 12 个月新增执行案件以及其他重大事项的清偿或和解进展",
            ))
        elif cur_items:
            out.append(_mk(
                "中关注", conf, cs, "近期与历史司法记录",
                f"已查资料未见失信、限高或新增执行，近 12 个月一般涉诉涉及 {len(cur_items)} 项（{cur_labels}）；12个月前历史记录 {len(hist_items)} 项",
                f"窗口切分点 {cut_d}｜历史参考：{hist_labels or '无'}",
                "按常规尽调核验近期开庭/公告的原被告地位与标的额，历史已结记录仅作背景参考",
            ))
        else:
            out.append(_mk(
                "核心发现", conf, cs, "近期与历史司法记录",
                f"当前存续及近12个月（{cut_d}以来）未检出新增实质风险，仅存在 {len(hist_items)} 项历史已结/已移出记录",
                f"历史背景记录：{hist_labels or '无'}",
                "根据已核查的信用记录，可按常规流程推进合作准入，建议按季度复核",
            ))

    red_parts = [f"{lbl} {int(v)} 条" for lbl, v in (("失信被执行人", sx), ("限制高消费", xg), ("被执行人", ex)) if v and v > 0]
    if red_parts:
        conf, cs = _detail_conf(0, gate, is_stats=True)
        out.append(_mk(
            "P0红线", conf, cs, "七类司法记录及重点核查事项",
            f"需核实的公开司法记录包括{'、'.join(red_parts)}" + (f"（另开庭公告 {int(kt)} 条）" if kt and kt > 0 else ""),
            f"风险模型评分 {mmap.get('风险模型评分') or mmap.get('上游模型评分', '-')} / 等级 {score_lvl}；七类司法独立计次不累加",
            "在决定是否交割前逐案核实执行金额、账户冻结状态及清偿进展",
        ))

    # 2. Financing stress & tax arrears / bankruptcy
    ds_enabled = (report.get("data_source") or {}).get("enabled_modules") or {}
    deep_on = bool(
        f.get("deep_probe_enabled")
        if "deep_probe_enabled" in f
        else ds_enabled.get("deep_probe_enabled", True)
    )
    ext_on = bool(
        f.get("extended_enabled")
        if "extended_enabled" in f
        else ds_enabled.get("extended_enabled", True)
    )
    fin = f.get("financing_stress") or {}
    tax_cnt = int(fin.get("tax_arrears_count") or 0) if ext_on else 0
    bk_cnt = int(fin.get("bankruptcy_count") or 0) if ext_on else 0
    mort_cnt = int(fin.get("chattel_mortgage_count") or 0)
    ip_cnt = int(fin.get("ip_pledge_count") or 0)
    if any(x > 0 for x in (tax_cnt, bk_cnt, mort_cnt, ip_cnt)):
        conf, cs = _detail_conf(tax_cnt + bk_cnt + mort_cnt + ip_cnt, gate, is_stats=True)
        sev = "高关注" if (ext_on and (tax_cnt > 0 or bk_cnt > 0)) else "中关注"
        if ext_on:
            fin_hl = f"资产受限与信用承压定级「{fin.get('stress_tier', '-')}」：欠税 {tax_cnt} 笔、破产 {bk_cnt} 条、动产抵押 {mort_cnt} 笔、知产出质 {ip_cnt} 笔"
            fin_act = "核验完税证明、抵押主债权余额及核心设备/专利处置受限范围"
        else:
            fin_hl = f"资产受限与信用承压定级「{fin.get('stress_tier', '-')}」：动产抵押 {mort_cnt} 笔、知产出质 {ip_cnt} 笔"
            fin_act = "核验抵押主债权余额及核心设备/专利处置受限范围"
        out.append(_mk(
            sev, conf, cs, "融资承压与资产权利受限",
            fin_hl,
            f"主要抵/质权人：{fin.get('top_pledgees', '-')}",
            fin_act,
        ))

    # 3. Case causes & role decomposition
    causes = list(f.get("case_causes") or [])
    role = f.get("role_decomposition") or {}
    if causes:
        c0 = causes[0]
        conf, cs = _detail_conf(len(core.get("court_hearings") or []), gate)
        out.append(_mk(
            "核心发现", conf, cs, "高频案由与诉讼角色拆解",
            f"样本高频案由首位「{c0.get('cause')}」（{c0.get('count')} 条，占 {c0.get('share_pct', '-')}）；角色拆解：原告 {role.get('plaintiff_or_applicant', 0)} / 被告 {role.get('defendant_or_respondent', 0)} / 未披露 {role.get('undisclosed', 0)}",
            f"代表案号：{c0.get('sample_case_no', '-')}",
            "重点核查未披露角色的判决原文，厘清主体真实原被告地位与或有负债敞口",
        ))

    # 4. L4 affiliate risk contagion
    if deep_on:
        affs = [a for a in (f.get("affiliate_contagion") or []) if isinstance(a, Mapping) and a.get("has_contagion")]
        if affs:
            conf, cs = _detail_conf(len(affs), gate, is_l4=True)
            top_names = "、".join(str(a.get("name") or "-") for a in affs[:3])
            out.append(_mk(
                "高关注", conf, cs, "关联方风险传导",
                f"穿透 {len(f.get('affiliate_contagion') or [])} 家核心股东/子公司，检出 {len(affs)} 家存在司法风险传导（含 {top_names}）",
                f"首要传导暴露：{affs[0].get('name')} — {affs[0].get('risk_flags', '-')}",
                "排查母子公司连带担保、资金归集及交叉违约条款，隔离关联风险蔓延",
            ))

        # 5. L4 negative news corroboration
        ns = f.get("news_summary") or {}
        if isinstance(ns, Mapping) and _num(ns.get("negative")):
            neg = int(_num(ns.get("negative")) or 0)
            tot = ns.get("total", "-")
            conf, cs = _detail_conf(neg, gate, is_l4=True)
            out.append(_mk(
                "中关注" if neg >= 10 else "提示参考", conf, cs, "负面舆情交叉印证",
                f"共检索到 {tot} 条报道，其中负面报道 {neg} 条，相关事项需结合司法记录核实",
                "来自 舆情与风险专项数据 情感统计与企业风险事件交叉比对",
                "抽核近期负面舆情原文，区分历史陈年诉讼余波与新增违约/监管爆发事件",
            ))
    return out


def synthesize_risk_conclusions(report: Dict[str, Any]) -> Dict[str, Any]:
    """Synthesize top ranked, numbered, confidence-tagged, actionable conclusions from L3+L4 forensics."""
    if not isinstance(report, dict) or _is_blocked_or_empty(report):
        return report
    findings = _extract_findings(report)
    if not findings:
        return report
    return _apply_conclusions(
        report,
        "risk_forensics",
        findings,
        consolidated_limit_note="所有口径局限与样本边界已统一收口至本附录，结论严格基于已返回客观数据与标注置信度。",
    )
