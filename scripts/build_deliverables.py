#!/usr/bin/env python3
"""V3 Step 2 — Compile data.json (+ optional ai_insights.json) into final V3 deliverables.

Supports standard single-enterprise audit as well as `dual`, `compare`, and `contagion` scenarios.
Final V3 confirmed deliverables for `enterprise-risk-skill` (all scenarios):
  1. Institutional Editable Word Report (.docx) with 2x Retina embedded charts & colored Data Insights
  2. Clean structured data.json

Retired formats (.html / .xlsx / .md / .pdf) are never emitted and any stale copies in out_dir are purged.
Automatically executes `verify_gate.py` at completion.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Set

from common import json_dumps, print_json
from deliver_risk_scenarios import (
    build_scenario_docx,
    render_compare_cockpit_html,
    render_contagion_cockpit_html,
    render_dual_cockpit_html,
)
from risk_scenarios import COUNTERPARTY_ADMISSION_CRITERIA, get_scenario_meta, resolve_scenario_mode
from v2_visual_kit import sanitize_scope_copy
from verify_gate import verify_directory

_LEGACY_RISK_COPY = {
    "时效双轨与破产身份鉴别避免误判": "被执行记录与破产案件中的当事人身份",
    "当前与历史风险精准鉴别": "司法记录核查",
    "（非自身破产，建议关注应收款回款）": "。建议核实应收款回收情况",
    "（非自身破产）": "",
    "，与司法暴露形成共振": "，建议结合司法记录核实履约情况",
    "近期信用与舆情共振": "近期信用记录与负面报道涉及的事项",
    "建议对绿灯主体按常规授信与商务账期准入，对黄灯/近12月涉诉偏高主体增加核心诉讼原被告核验与季度监测条款。":
        "对建议按常规流程准入的主体，可沿用现行授信和账期要求。对需补充核验或近12个月涉诉较多的主体，建议核查主要案件中的当事人身份，并按季度复核。",
    "红灯 · 暂缓准入": "暂缓准入",
    "黄灯 · 审慎准入": "补充核验后准入",
    "绿灯 · 正常准入": "按常规流程准入",
    "红黄绿准入总览": "交易对手准入建议",
    "红黄绿准入门禁": "准入判断条件",
    "红黄绿准入分布": "准入建议分布",
    "红黄绿准入分级": "准入建议",
    "双轨门禁分级": "区分当前与历史记录",
    "准入门禁": "准入建议",
    "门禁研判依据": "准入依据",
    "当前清洁·仅存历史": "仅有历史记录",
    "当前清洁 · 仅存历史记录（近12月无新增实质风险，历史风险已过窗口或已移出）": "仅发现12个月前或已移出的记录，近12个月未发现新增重大风险",
    "低风险清洁（当前及历史公开维度均未见异常或涉诉记录）": "已核查的公开记录中未发现异常或涉诉事项",
    "当前及历史公开司法维度清洁": "已核查的公开司法记录中未发现相关事项",
    "P0 高危传导": "需优先核查",
    "P1 重点预警": "需补充核验",
    "P2 历史残留": "仅有历史记录",
    "P3 正常清洁": "未发现相关记录",
    "P3 清洁实体": "已核查范围内未发现相关风险的公司",
    "P0 高危子公司": "需优先核查的子公司",
    "P0 高危": "需优先核查",
    "P1 预警": "待补充核验",
    "当前清洁、仅存历史涉诉": "已核查的涉诉记录均在12个月前",
    "信用红线洁净度": "失信、限高及执行风险",
    "行政合规洁净度": "行政合规",
    "资产无受限度": "资产受限情况",
    "风险时效双轨总览与七类司法维度独立统计": "近期与历史风险及七类司法记录",
    "年度风险暴露双轨堆叠走势": "按年统计的近期与历史司法记录",
    "母公司与核心子公司双轨风险对比": "母公司与核心子公司近期及历史风险",
    "企业经营风险双轨核查与关联传导专报": "企业经营风险与关联方核查报告",
    "企业经营风险双轨核查与决策专报": "企业经营风险核查报告",
    "企业当前与历史风险双轨核查报告": "企业近期与历史风险核查报告",
    "企业当前存续与历史风险双轨深度核查": "近期与历史风险核查",
    "当前存续与历史风险双轨核查": "近期与历史风险核查",
    "时效双轨总判": "近期及历史风险核查",
    "双轨信用定性": "司法及信用核查结果",
    "双轨定性": "核查结果",
    "风险时效双轨分层": "近期与历史风险",
    "风险时效双轨切分（当前存续/近12月 vs 历史已结）": "司法记录日期与状态",
    "风险时效分层（当前存续/近12月 vs 历史）": "近期与历史司法记录",
    "并全部执行当前存续/近12个月与历史已结双轨切分": "。分列当前存续或近 12 个月新增事项及历史记录",
    "，并执行当前存续/近12个月与历史已结双轨切分": "。分列当前存续或近 12 个月新增事项及历史记录",
    "及近12个月/历史双轨分层，并叠加母公司全网舆情印证": "，区分近期与历史记录，并核对涉及母公司的公开报道",
    " 双轨切分分级": " 区分近 12 个月与历史记录",
    "同步核查母公司双轨司法状态及上层控股股东/实控人背景": "核查母公司的近期与历史司法记录、上层控股股东及实际控制人",
    "母公司风险双轨基线": "母公司近期与历史风险",
    "母公司基线叠加核心子公司当前存续/历史双轨穿透与七类司法拆解": "比较母公司和核心子公司的近期与历史记录，分列七类司法事项",
    "双轨风险合计": "近期与历史事项合计",
    "被执行双轨拆分": "近期与历史被执行记录",
    "近12月 vs 历史": "近 12 个月及历史记录",
    "7类司法高危红线(分列口径)": "七类司法记录及重点核查事项",
    "当前失信被执行人 {ed_tot} 条（高危红线）": "当前失信被执行记录 {ed_tot} 条",
    "当前限制高消费 {lim_tot_from_profile} 条（高危红线）": "当前限制高消费记录 {lim_tot_from_profile} 条",
    "（高危红线）": "",
    "；高危红线": "",
    "高风险关注（存在当前存续或近12月实质红线风险）": "当前存续或近 12 个月新增的重大风险需复核",
    "当前高危红线": "当前或近期需重点核查",
    "存续失信红线": "仍在列的失信记录",
    "存续限高红线": "当前限制高消费记录",
    "失信被执行人记录（高信用红线）": "失信被执行人记录",
    "限制高消费令记录（法定代表人/主体高信用红线）": "涉及法定代表人或企业主体的限制高消费令",
    "高信用红线": "需重点核查",
    "失信 / 限高红线": "失信与限制高消费记录",
    "优先核验近12个月新增执行与红线案件的清偿/和解状态，同步隔离历史已结案件干扰": "优先核实近 12 个月新增执行案件以及其他重大事项的清偿或和解进展",
    "近12月实质执行/红线暴露存在明显背离，不得仅凭高分放行": "近期重大执行记录并不一致，需核实案件进展",
    "近12月无失信/限高/新增执行红线，存在一般涉诉动态": "已查资料未见失信、限高或新增执行，近 12 个月一般涉诉涉及",
    "检出刚性信用红线：": "需核实的公开司法记录包括",
    "建议纳入一票否决或交割前清偿核验清单，逐案查验执行标的总额与账户冻结状态": "建议在决定是否交割前逐案核实执行金额、账户冻结状态及清偿进展",
    "纳入一票否决或交割前清偿核验清单，逐案查验执行标的总额与账户冻结状态": "在决定是否交割前逐案核实执行金额、账户冻结状态及清偿进展",
    "（一票否决级）": "",
    "暂无司法红线命中": "已查资料中未发现相关司法记录",
    "核心子公司未触发失信/限高红线": "已核查的核心子公司未见失信或限高记录",
    "已扫核心子公司均未见失信或限高红线，风险仍以局部涉诉为主。": "已核查的核心子公司未见失信或限高记录。",
    "当前无失信限高红线，可按常规流程推进": "已查资料未见当前失信或限高记录，可按常规流程推进",
    "当前无失信、无限高、无在列经营异常或欠税红线": "已查资料未见当前失信、限高、在列经营异常或欠税记录",
    "双轨核查完成": "已核查近期与历史记录",
    "企业当前与历史风险双轨核查专报": "企业近期与历史风险核查报告",
    "[P0红线] ": "",
    "【P0红线｜": "【优先核查｜",
    "无刚性红线，需附条件核验：": "需补充核验。",
    "当前无失信/限高/新增执行红线": "已查资料未见当前失信、限高或新增执行",
}
_LEGACY_RISK_DISPLAY_KEYS = {
    "abstract", "action", "attention_points", "attention_text", "body", "conclusion", "detail", "dimension",
    "dual_verdict", "evidence", "executive_summary", "feature", "gate_label", "gate_reason", "headline",
    "hint", "interpretation", "label", "limit", "recommendation", "risk_flags", "sentence", "status",
    "summary", "summary_text", "tag", "tier_label", "title", "topic", "value", "verdict", "处理方式",
    "basis", "data_scope", "layer", "match_type", "note", "subtitle", "summary_line", "问题类型", "发现情况",
}
_LEGACY_ADMISSION_COUNTS = re.compile(r"绿(?:灯)?\s*(\d+)\s*家?\s*/\s*黄(?:灯)?\s*(\d+)\s*家?\s*/\s*红(?:灯)?\s*(\d+)\s*家?")
_LEGACY_ADMISSION_CRITERIA = re.compile(r"红黄绿准入规则：以 (\d{4}-\d{2}-\d{2}) 为12个月窗口切分点[^。]*。")


def _rewrite_legacy_risk_copy(text: str) -> str:
    if text == "红线":
        return "需重点核查"
    text = _LEGACY_ADMISSION_COUNTS.sub(
        r"常规准入 \1 家、补充核验 \2 家、暂缓准入 \3 家", text,
    )
    text = _LEGACY_ADMISSION_CRITERIA.sub(
        lambda match: f"以 {match[1]} 为近12个月的分界日期。{COUNTERPARTY_ADMISSION_CRITERIA}", text,
    )
    text = re.sub(r"隔离\s*(\d+)\s*类历史风险，避免陈案误伤", r"12个月前的历史记录涉及 \1 类事项", text)
    for old, new in _LEGACY_RISK_COPY.items():
        text = text.replace(old, new)
    return text

_KEEP_EXTS: Set[str] = {".docx", ".json"}
_RETIRED_EXTS: Set[str] = {".html", ".xlsx", ".md", ".pdf", ".pptx"}


def _purge_retired_files(out_dir: pathlib.Path, *, keep_exts: Set[str] = _KEEP_EXTS, purge_stale_docx: bool = False) -> None:
    """Remove all retired deliverable formats (and optional stale .docx before fresh build) in out_dir."""
    if not out_dir.exists():
        return
    for p in list(out_dir.iterdir()):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if p.name in ("report.html", "report.md"):
            p.unlink(missing_ok=True)
        elif ext in _RETIRED_EXTS or ext not in keep_exts:
            if p.name != "data.json":
                p.unlink(missing_ok=True)
        elif purge_stale_docx and ext == ".docx":
            p.unlink(missing_ok=True)


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "企业分析")[:40]


def _merge_ai_insights(payload: Dict[str, Any], insights: Mapping[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(payload)
    if isinstance(insights, Mapping) and isinstance(insights.get("data_insights"), list) and insights.get("data_insights"):
        out["data_insights"] = list(insights["data_insights"])
        out["data_insights_source"] = "ai_override"
    ds = out.setdefault("data_source", {})
    exec_hl = insights.get("executive_highlights")
    if isinstance(exec_hl, list) and exec_hl:
        out["executive_highlights"] = [dict(c) for c in exec_hl if isinstance(c, Mapping) and c.get("body")][:4]
    if isinstance(insights.get("executive_summary"), list) and insights["executive_summary"]:
        out["executive_summary"] = [str(x) for x in insights["executive_summary"] if str(x).strip()]
    if isinstance(insights.get("insights"), list) and insights["insights"]:
        out["insights"] = [dict(x) for x in insights["insights"] if isinstance(x, Mapping)]
    if insights.get("summary"):
        out["summary"] = str(insights["summary"])
    ds["ai_insights_applied"] = True
    ds["ai_insights_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return out


def _scrub_user_copy(obj: Any, *, key: str = "") -> Any:
    if key in (
        "mcp_server", "mcp_servers", "server", "server_name", "server_dir",
        "tool", "tools", "analysis_mode", "keywordType", "schema_version",
        "report_type", "domain", "kind", "path", "url", "scenario_mode",
        "subject", "raw", "raw_records", "raw_calls",
    ):
        return obj
    if key == "products" and isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, str):
        if key == "severity" and obj == "高信用红线":
            return "需重点核查"
        if key in _LEGACY_RISK_DISPLAY_KEYS or (key == "name" and obj in _LEGACY_RISK_COPY):
            obj = _rewrite_legacy_risk_copy(obj)
        return sanitize_scope_copy(obj)
    if isinstance(obj, list):
        return [_scrub_user_copy(x, key=key) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub_user_copy(v, key=str(k)) for k, v in obj.items()}
    return obj


def _clean_v2_bundle(payload: Mapping[str, Any]) -> Dict[str, Any]:
    out = _scrub_user_copy(copy.deepcopy(dict(payload)))
    out["schema_version"] = "v3"
    ds = out.setdefault("data_source", {})
    ds.pop("semantic_review", None)
    enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), Mapping) else {}
    ca = out.get("core_analysis") if isinstance(out.get("core_analysis"), dict) else {}
    forensics = ca.get("risk_forensics") if isinstance(ca.get("risk_forensics"), dict) else None
    if isinstance(forensics, dict):
        deep_on = bool(
            forensics.get("deep_probe_enabled")
            if "deep_probe_enabled" in forensics
            else enabled.get("deep_probe_enabled", True)
        )
        ext_on = bool(
            forensics.get("extended_enabled")
            if "extended_enabled" in forensics
            else enabled.get("extended_enabled", True)
        )
        if not deep_on:
            forensics["deep_probe_enabled"] = False
            forensics["affiliate_contagion"] = []
            forensics["news_summary"] = {}
            if isinstance(forensics.get("summary_kpis"), dict):
                for _k in ("probed_affiliates", "contagion_alerts", "negative_news_count"):
                    forensics["summary_kpis"].pop(_k, None)
            if isinstance(forensics.get("methodology"), str):
                forensics["methodology"] = forensics["methodology"].replace("，以及核心关联方风险传导与负面舆情联动", "")
        if not ext_on:
            forensics["extended_enabled"] = False
            ca.pop("tax_arrears", None)
            ca.pop("bankruptcy", None)
            fin = forensics.get("financing_stress")
            if isinstance(fin, dict):
                fin["extended_enabled"] = False
                fin.pop("tax_arrears_count", None)
                fin.pop("bankruptcy_count", None)
                fin["note"] = "结合动产抵押与知识产权出质记录评估资产受限与融资压力。"
    for k in ("abstract", "summary"):
        if out.get(k):
            out[k] = sanitize_scope_copy(out[k])
    if isinstance(out.get("executive_summary"), list):
        out["executive_summary"] = [sanitize_scope_copy(x) for x in out["executive_summary"]]
    if isinstance(out.get("caliber"), dict) and out["caliber"].get("limit"):
        out["caliber"]["limit"] = sanitize_scope_copy(out["caliber"]["limit"])
    return out


def compile_deliverables(
    payload: Mapping[str, Any],
    output_dir: pathlib.Path,
    *,
    ai_insights: Optional[Mapping[str, Any]] = None,
    emit_pdf: bool = False,
) -> Dict[str, Any]:
    _ = emit_pdf  # Retained strictly for CLI/caller backward compatibility; PDF is retired in V3.
    _ndg_dir = str(pathlib.Path(__file__).resolve().parent)
    if _ndg_dir not in sys.path:
        sys.path.insert(0, _ndg_dir)
    from no_data_guard import abort_if_no_data as _abort_if_no_data
    _abort_if_no_data(payload, domain_slug="enterprise-risk-skill", domain_label="企业风险与司法合规")

    out_dir = pathlib.Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    _purge_retired_files(out_dir, keep_exts=_KEEP_EXTS, purge_stale_docx=True)

    bundle = _clean_v2_bundle(payload)
    if isinstance(ai_insights, Mapping) and ai_insights:
        bundle = _merge_ai_insights(bundle, _scrub_user_copy(ai_insights))

    from report_evidence import enrich_report
    enrich_report(bundle, "enterprise-risk")

    from data_insights_engine import build_data_insights as _build_di
    bundle["data_insights"] = _build_di(bundle)

    scen_mode = resolve_scenario_mode(bundle)
    meta = get_scenario_meta(scen_mode)
    subj = bundle.get("subject") or {}
    safe_name = _safe_filename(str(subj.get("enterprise") or subj.get("keywords") or subj.get("matchKeyword") or subj.get("match_raw") or "企业分析"))

    deliverables: List[Dict[str, str]] = []
    if scen_mode in ("dual", "compare", "contagion"):
        docx_path = out_dir / f"{meta['docx_prefix']}_{safe_name}.docx"
        # Render chart SVGs strictly in memory so zero retired .html files are written to out_dir
        if scen_mode == "dual":
            cockpit_html = render_dual_cockpit_html(bundle)
        elif scen_mode == "compare":
            cockpit_html = render_compare_cockpit_html(bundle)
        else:
            cockpit_html = render_contagion_cockpit_html(bundle)

        build_scenario_docx(bundle, docx_path, cockpit_html=cockpit_html)
        deliverables = [
            {"kind": "docx", "title": f"{_rewrite_legacy_risk_copy(meta['docx_prefix'])}（Word可编辑）", "path": str(docx_path)},
        ]
    else:
        import compose_report as _domain_entry
        raw_deliverables = list(_domain_entry.generate_deliverables(bundle, out_dir) or [])
        deliverables = [
            d for d in raw_deliverables
            if str(d.get("path") or "").lower().endswith(".docx") and pathlib.Path(str(d.get("path") or "")).is_file()
        ]

    _purge_retired_files(out_dir, keep_exts=_KEEP_EXTS, purge_stale_docx=False)
    data_path = out_dir / "data.json"
    deliverables.append({"kind": "data_json", "title": "结构化分析数据包", "path": str(data_path)})
    bundle["deliverables"] = deliverables
    data_path.write_text(json_dumps(bundle, pretty=True), encoding="utf-8")

    from report_layout_flow import apply_institutional_docx_flow as _apply_docx_flow
    for _dx_p in sorted(out_dir.glob("*.docx")):
        if _dx_p.is_file() and not _dx_p.name.startswith("~$"):
            _apply_docx_flow(_dx_p, bundle)

    _purge_retired_files(out_dir, keep_exts=_KEEP_EXTS, purge_stale_docx=False)
    gate = verify_directory(out_dir)
    return {
        "ok": gate["ok"],
        "output_dir": str(out_dir),
        "scenario_mode": scen_mode,
        "ai_insights_applied": bool((bundle.get("data_source") or {}).get("ai_insights_applied")),
        "deliverables": deliverables,
        "verify_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="V3 Step 2: Compile data.json (+ optional ai_insights.json) into Word (.docx) + data.json.")
    parser.add_argument("--input", required=True, help="Input data.json path")
    parser.add_argument("--insights", help="Optional ai_insights.json from host AI agent")
    parser.add_argument("--output-dir", required=True, help="Output directory")
    parser.add_argument("--pdf", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    payload = json.loads(pathlib.Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    ai_ins = json.loads(pathlib.Path(args.insights).expanduser().resolve().read_text(encoding="utf-8")) if args.insights else None
    res = compile_deliverables(payload, pathlib.Path(args.output_dir), ai_insights=ai_ins, emit_pdf=args.pdf)
    print_json(res)
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
