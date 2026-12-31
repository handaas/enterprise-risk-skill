#!/usr/bin/env python3
"""Short Compliance & Risk Brief Markdown card generator for enterprise-risk-skill."""
from __future__ import annotations

from typing import Any, List, Mapping

from risk_audit_model import build_risk_audit_model
from risk_forensics import build_risk_forensics


def render_risk_card_markdown(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    model = core.get("risk_audit") or build_risk_audit_model(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    forensics = core.get("risk_forensics") or build_risk_forensics(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    lines: List[str] = [
        f"# 企业风控速查简报 · {model.get('subject_name', '-')}",
        "",
        f"> **口径提示**：{model.get('score_warning', '-')}",
        "",
        "## 一、风险评分模型原值",
        "",
        f"- **风险模型评分**：{model.get('upstream_score', '-')}｜**风险模型等级**：{model.get('upstream_level', '-')}",
        f"- **评级说明**：{model.get('upstream_note', '-')}",
        "",
    ]
    dual = payload.get("risk_dual_track") if isinstance(payload.get("risk_dual_track"), Mapping) else (model.get("risk_dual_track") or {})
    if dual and (dual.get("current_items") or dual.get("historical_items") or dual.get("dimension_rows")):
        cur_its = dual.get("current_items") or []
        hist_its = dual.get("historical_items") or []
        lines.extend([
            "## 二、风险时效分层（当前存续/近12个月 vs 历史已结）",
            "",
            f"- **时间切分点**：`{dual.get('cutoff_date', '-')}` ｜ **双轨定性**：**{dual.get('verdict', '-')}**",
            f"- **当前存续 / 近12个月新增（{len(cur_its)} 项）**：" + ("；".join(str(x.get("label") or "") for x in cur_its[:6]) if cur_its else "未检出当前在列或近12个月新增实质风险"),
            f"- **历史已结 / 12个月前（{len(hist_its)} 项）**：" + ("；".join(str(x.get("label") or "") for x in hist_its[:6]) if hist_its else "未检出12个月前历史风险记录"),
            "",
        ])
        dim_rows = list(dual.get("dimension_rows") or [])
        if dim_rows:
            lines.extend([
                "| 风险维度 | 披露总量 | 当前存续/近12月 | 12个月前历史 | 近12月最新 | 历史最新 | 时效研判 |",
                "| --- | ---: | ---: | ---: | --- | --- | --- |",
            ])
            for dr in dim_rows:
                lines.append(
                    f"| **{dr.get('dimension', '-')}** | `{dr.get('total', 0)}` | `{dr.get('current', 0)}` | `{dr.get('historical', 0)}` | {dr.get('latest_current', '-')} | {dr.get('latest_historical', '-')} | {dr.get('status', '-')} |"
                )
            lines.append("")
    lines.extend([
        "## 三、七类司法维度独立统计（禁止跨类合并为总数）",
        "",
    ])
    lit_totals: dict[str, Any] = {}
    for c in model.get("litigation_cats") or []:
        lines.append(f"- **{c['category']}**：{c['count_display']}（{c['note']}）")
        lit_totals[str(c.get("category") or "")] = c.get("count_display")
    pag_info = ((payload.get("data_source") or {}).get("pagination") or {})
    lines.extend(["", "## 四、重点合规与资产权利受限抽样明细计数", ""])
    for s in model.get("summary_counts") or []:
        dim = str(s.get("dimension") or "")
        cnt = s.get("count")
        tot_ref = lit_totals.get(dim)
        if not tot_ref and isinstance(pag_info.get(dim), Mapping) and pag_info[dim].get("total"):
            tot_ref = pag_info[dim].get("total")
        if tot_ref not in (None, "", "-") and str(tot_ref) != str(cnt):
            lines.append(f"- **{dim}**：本次抽样明细 {cnt} 条（公开记录总量 {tot_ref} 条）")
        else:
            lines.append(f"- **{dim}**：{cnt} 条")
    timeline = model.get("timeline") or []
    lines.extend(["", "## 五、近期风险事件摘要 Top 10", ""])
    if timeline:
        for ev in timeline[:10]:
            lines.append(
                f"- `{ev['date']}` **[{ev.get('recency_bucket', '日期未披露')}｜{ev['category']}]** {ev['title']}（案号/文号：`{ev['case_no']}`｜机关：{ev['authority']}）"
            )
    else:
        lines.append("- 当前未返回带日期的明细事件。")

    fkpis = forensics.get("summary_kpis") or {}
    ds_enabled = (payload.get("data_source") or {}).get("enabled_modules") or {}
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    ext_on = bool(
        forensics.get("extended_enabled")
        if "extended_enabled" in forensics
        else ds_enabled.get("extended_enabled", True)
    )
    role = forensics.get("role_decomposition") or {}
    fin = forensics.get("financing_stress") or {}
    anom = forensics.get("anomaly_split") or {}
    nsum = forensics.get("news_summary") or {}
    causes_txt = "、".join(
        f"{c.get('cause')}({c.get('count')}次/{c.get('share_pct')})"
        for c in (forensics.get("case_causes") or [])[:5]
    ) or "样本未披露具体案由"
    fin_line = (
        f"- **融资与资产受限承压**：等级 **{fin.get('stress_tier', '-')}**（动产抵押 {fin.get('chattel_mortgage_count', 0)} 笔、知产出质 {fin.get('ip_pledge_count', 0)} 笔、欠税 {fin.get('tax_arrears_count', 0)} 笔、破产重整 {fin.get('bankruptcy_count', 0)} 条；抵/质权人：{fin.get('top_pledgees', '-')}）"
        if ext_on
        else f"- **融资与资产受限承压**：等级 **{fin.get('stress_tier', '-')}**（动产抵押 {fin.get('chattel_mortgage_count', 0)} 笔、知产出质 {fin.get('ip_pledge_count', 0)} 笔；抵/质权人：{fin.get('top_pledgees', '-')}）"
    )
    lines.extend([
        "",
        "## 六、深度风险核查：案由拆解、融资承压与关联传导" if deep_on else "## 六、深度风险拆解：案由、诉讼地位与融资承压",
        "",
        f"- **显式诉讼地位拆解**（样本 {role.get('total_examined', 0)} 条）：原告/申请方 {role.get('plaintiff_or_applicant', 0)} 条｜被告/被执行方 {role.get('defendant_or_respondent', 0)} 条｜未披露诉讼地位 {role.get('undisclosed', 0)} 条",
        f"- **高频案由聚类**：{causes_txt}",
        fin_line,
        f"- **经营异常实时状态**：当前在列 **{anom.get('active_count', 0)}** 条（未移出），历史已移出 {anom.get('removed_count', 0)} 条",
    ])
    if deep_on:
        lines.append(
            f"- **关联主体风险传导（核查 {fkpis.get('probed_affiliates', 0)} 家）**：触发风险传导关注 **{fkpis.get('contagion_alerts', 0)}** 家"
        )
        for aff in [a for a in (forensics.get("affiliate_contagion") or []) if a.get("has_contagion")][:5]:
            lines.append(
                f"  - [{aff.get('severity')}] **{aff.get('name')}**（{aff.get('relation')}，比例 {aff.get('ratio')}）：评分 {aff.get('risk_score')}｜{aff.get('risk_flags')}"
            )
        lines.append(f"- **负面舆情联动**：全网声量 {nsum.get('total', '-')} 条，负面情感 {nsum.get('negative', '-')} 条")
        for ni in (nsum.get("negative_items") or [])[:3]:
            lines.append(f"  - `{ni.get('date')}` {ni.get('title')}（{ni.get('source')}）")

    lines.extend([
        "",
        "---",
        f"注：{model.get('methodology_note', '')} {forensics.get('methodology', '')} 完整台账与可筛选时间线请查阅同目录 `.xlsx` 与 `.html`。",
    ])
    return "\n".join(lines).rstrip() + "\n"
