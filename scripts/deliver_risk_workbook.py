#!/usr/bin/env python3
"""Generate 5-Sheet Enterprise Risk, Litigation & Asset Encumbrance Workbook (.xlsx)."""
from __future__ import annotations

import math
import pathlib
import unicodedata
from typing import Any, List, Mapping, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from risk_audit_model import build_risk_audit_model
from risk_forensics import build_risk_forensics


def _safe_excel(val: Any) -> Any:
    if isinstance(val, str) and len(val) > 1 and val[0] in ("=", "+", "-", "@"):
        return "'" + val
    return val


_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_RED_FILL = PatternFill("solid", fgColor="FFFEE2E2")
_AMBER_FILL = PatternFill("solid", fgColor="FFFEF3C7")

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
    c1 = ws.cell(1, 1, title)
    c1.font = _TITLE_FONT
    c1.alignment = Alignment(vertical="center")
    c2 = ws.cell(2, 1, subtitle)
    c2.font = _MUTED_FONT
    c2.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 24
    return 4


def _table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    sev_col: int | None = None,
) -> int:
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
        c = ws.cell(start_row + 1, 1, "当前未返回明细记录（不推定为零风险，详见人工核查）。")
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
            txt = str(cell.value)
            if sev_col == c_i:
                if any(k in txt for k in ("红线", "失信", "限高", "欠税", "破产", "严重违法")):
                    cell.fill = _RED_FILL
                    cell.font = _BOLD_FONT
                elif any(k in txt for k in ("行政", "异常", "开庭", "公告", "抵押", "出质")):
                    cell.fill = _AMBER_FILL
                    cell.font = _BOLD_FONT
                else:
                    cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
                    cell.font = _BODY_FONT
            else:
                cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
                cell.font = _BOLD_FONT if c_i == 1 else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(txt, widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(22, min(115, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def build_risk_workbook(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Write 5-Sheet Enterprise Risk, Litigation & Compliance Excel Workbook (.xlsx)."""
    core = payload.get("core_analysis") or {}
    model = core.get("risk_audit") or build_risk_audit_model(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    forensics = core.get("risk_forensics") or build_risk_forensics(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    ds_enabled = (payload.get("data_source") or {}).get("enabled_modules") or {}
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if isinstance(forensics, Mapping) and "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    ext_on = bool(
        forensics.get("extended_enabled")
        if isinstance(forensics, Mapping) and "extended_enabled" in forensics
        else ds_enabled.get("extended_enabled", True)
    )
    wb = openpyxl.Workbook()

    # Sheet 1: 风险评分与7类司法分列
    ws1 = wb.active
    ws1.title = "风险评分与7类司法分列"
    r = _banner(ws1, 4, f"{model['subject_name']} · 企业涉诉/合规风险独立口径总览", model["methodology_note"])
    ws1.cell(r, 1, "一、风险模型原值与风控边界提示").font = _SEC_FONT
    r += 1
    ov_rows = [
        ["风险模型评分", model.get("upstream_score"), "风险模型等级", model.get("upstream_level")],
        ["风险模型评级说明", model.get("upstream_note"), "风控警示", model.get("score_warning")],
    ]
    r = _table(ws1, r, ["口径项", "数值/内容", "口径项", "数值/说明"], ov_rows, [22, 34, 22, 58], wrap_cols={2, 4})
    ws1.cell(r, 1, "二、7 类司法诉讼维度独立统计（禁止跨类累加为独立案件总数）").font = _SEC_FONT
    r += 1
    lit_rows = [[x.get("category"), x.get("count") if x.get("count") is not None else x.get("count_display"), x.get("note")] for x in (model.get("litigation_cats") or [])]
    r = _table(ws1, r, ["司法阶段/类别", "公开记录数", "独立口径与边界说明"], lit_rows, [24, 18, 72], wrap_cols={3}, center_cols={2})
    ws1.cell(r, 1, "三、风险时效分层（当前存续/近12个月 vs 历史已结）").font = _SEC_FONT
    r += 1
    dual = payload.get("risk_dual_track") if isinstance(payload.get("risk_dual_track"), Mapping) else (model.get("risk_dual_track") or {})
    dim_rows = list(dual.get("dimension_rows") or [])
    if dim_rows:
        d_table_rows = [
            [x.get("dimension"), x.get("total", 0), x.get("current", 0), x.get("historical", 0), x.get("latest_current") or "-", x.get("latest_historical") or "-", x.get("status") or "-"]
            for x in dim_rows
        ]
        r = _table(ws1, r, ["风险维度", "披露总量", "当前存续/近12月", "12个月前历史", "近12月最新日期", "历史最新日期", "时效研判"], d_table_rows, [22, 14, 16, 16, 16, 16, 22], center_cols={2, 3, 4, 5, 6}, sev_col=7)
    else:
        dual_rows = [[f"切分点 {dual.get('cutoff_date', '-')}", dual.get("verdict") or "低风险清洁", "当前存续与历史维度均未检出实质异常"]]
        r = _table(ws1, r, ["时效窗口", "双轨定性", "核查结论"], dual_rows, [24, 34, 58], wrap_cols={2, 3})
    ws1.cell(r, 1, "四、非诉讼风险与资产受限记录数").font = _SEC_FONT
    r += 1
    sc_rows = [[x.get("dimension"), x.get("count")] for x in (model.get("summary_counts") or [])]
    _table(ws1, r, ["合规/资产维度", "已采明细记录数"], sc_rows, [26, 22], center_cols={2})
    ws1.freeze_panes = "A5"

    # Sheet 2: 司法涉诉与限高明细
    ws2 = wb.create_sheet("司法涉诉与限高明细")
    r = _banner(
        ws2,
        6,
        f"{model['subject_name']} · 开庭/法院公告、限制高消费及破产明细" if ext_on else f"{model['subject_name']} · 开庭/法院公告与限制高消费明细",
        "保留完整案号与日期用于律所人工去重，缺失当事人角色或裁判结果时不作责任推定。",
    )
    ws2.cell(r, 1, "一、开庭公告明细").font = _SEC_FONT
    r += 1
    hr_rows = [[x.get("案号"), x.get("公告类型"), x.get("法院"), x.get("案由"), x.get("开庭日期"), x.get("公告日期")] for x in (model.get("court_hearings") or [])]
    r = _table(ws2, r, ["案号", "公告类型", "法院", "案由", "开庭日期", "公告日期"], hr_rows, [24, 18, 28, 28, 18, 16], wrap_cols={1, 3, 4}, center_cols={5, 6})
    ws2.cell(r, 1, "二、法院公告明细").font = _SEC_FONT
    r += 1
    an_rows = [[x.get("案号"), x.get("公告类型"), x.get("法院"), x.get("案由"), x.get("开庭日期"), x.get("刊登日期")] for x in (model.get("court_announcements") or [])]
    r = _table(ws2, r, ["案号", "公告类型", "法院", "案由", "开庭日期", "刊登日期"], an_rows, [24, 22, 28, 24, 18, 16], wrap_cols={1, 3, 4}, center_cols={5, 6})
    ws2.cell(r, 1, "三、限制高消费与破产重整明细" if ext_on else "三、限制高消费明细").font = _SEC_FONT
    r += 1
    rs_rows = [[x.get("案号"), "限制高消费", x.get("执行法院"), x.get("限制消费人员"), x.get("立案时间"), x.get("发布日期")] for x in (model.get("consumption_restrictions") or [])]
    if ext_on:
        for b in (model.get("bankruptcy") or []):
            b_ident = b.get("brIdentity") or ""
            b_cat = f"破产重整({b_ident})" if b_ident else "破产重整"
            rs_rows.append([
                b.get("brId") or b.get("案号") or b.get("caseNo") or "-",
                b_cat,
                b.get("brHandlingCourt") or b.get("法院") or b.get("court") or "-",
                b.get("brType") or b.get("案件类型") or "-",
                "-",
                b.get("brPublishDate") or b.get("发布日期") or "-",
            ])
    r = _table(ws2, r, ["案号", "风险类别", "法院", "相关主体/类型", "立案时间", "发布日期"], rs_rows, [24, 16, 28, 26, 16, 16], wrap_cols={1, 3, 4}, center_cols={2, 5, 6}, sev_col=2)
    enf_recs = list(model.get("enforcement_records") or [])
    jd_recs = list(model.get("judgment_records") or [])
    if enf_recs or jd_recs:
        ws2.cell(r, 1, "四、被执行人与裁判文书近期样本明细（含时效切分依据）").font = _SEC_FONT
        r += 1
        ej_rows = [
            [x.get("案号") or x.get("efCaseNumberDetail") or "-", "被执行人", x.get("立案时间") or x.get("efCaseCreateTime") or "-", x.get("时效分层") or "-"]
            for x in enf_recs
        ] + [
            [x.get("案号") or x.get("jdCaseNumber") or "-", "裁判文书", x.get("发布日期") or x.get("jdPublishDate") or "-", x.get("时效分层") or "-"]
            for x in jd_recs
        ]
        _table(ws2, r, ["案号", "记录类型", "立案/发布日期", "时效分层"], ej_rows, [32, 16, 18, 22], wrap_cols={1}, center_cols={2, 3, 4}, sev_col=4)
    ws2.freeze_panes = "A5"

    # Sheet 3: 行政处罚经营异常与欠税（基础模式下省略欠税）
    ws3 = wb.create_sheet("行政处罚经营异常与欠税" if ext_on else "行政处罚与经营异常")
    r = _banner(
        ws3,
        6,
        f"{model['subject_name']} · 严重违法、行政处罚、经营异常及欠税公告明细" if ext_on else f"{model['subject_name']} · 严重违法、行政处罚与经营异常明细",
        "供工商税务无重大违法核查与整改复核使用。" if ext_on else "供工商行政无重大违法核查与整改复核使用。",
    )
    comp_rows: List[List[Any]] = []
    for x in (model.get("serious_violations") or []):
        comp_rows.append(["严重违法", x.get("类别"), x.get("列入原因"), x.get("决定机关"), x.get("列入日期"), f"移出:{x.get('移除日期', '-')}"])
    for x in (model.get("penalties") or []):
        comp_rows.append(["行政处罚", x.get("违法行为类型"), x.get("处罚内容"), x.get("决定机关"), x.get("决定日期") or x.get("公示日期"), f"文号:{x.get('决定书文号', '-')} 金额:{x.get('处罚金额', '-')}"])
    for x in (model.get("business_anomalies") or []):
        comp_rows.append(["经营异常", "列入名录", x.get("列入原因"), x.get("列入决定机关"), x.get("列入日期"), f"移出:{x.get('移出日期', '-')}"])
    def _fmt_money_cell(v: Any) -> str:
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
        return "-" if v in (None, "", [], {}) else str(v)

    if ext_on:
        for x in (model.get("tax_arrears") or []):
            bal_txt = _fmt_money_cell(x.get("欠税余额") or x.get("amount") or x.get("taxBalance"))
            new_txt = _fmt_money_cell(x.get("当期新发生欠税") or x.get("newOwingTax"))
            amt_desc = f"欠税余额:{bal_txt}" + (f"（当期新增:{new_txt}）" if new_txt != "-" and new_txt != bal_txt else "")
            comp_rows.append([
                "欠税公告",
                x.get("税种") or x.get("taxType") or x.get("taxCategory") or "-",
                amt_desc,
                x.get("税务机关") or x.get("authority") or x.get("taxAuthority") or "-",
                x.get("发布日期") or x.get("publishDate") or x.get("pubDate") or "-",
                x.get("状态") or "待核完税",
            ])
    _table(ws3, r, ["类别", "违法/税种类型" if ext_on else "违法行为类型", "事实与内容", "决定机关", "日期", "文号/移出状态"], comp_rows, [16, 22, 36, 26, 16, 26], wrap_cols={2, 3, 6}, center_cols={1, 5}, sev_col=1)
    ws3.freeze_panes = "A5"

    # Sheet 4: 动产抵押与知产出质
    ws4 = wb.create_sheet("动产抵押与知产出质")
    r = _banner(ws4, 6, f"{model['subject_name']} · 动产抵押与知识产权出质明细", "核查核心生产设备、发明专利是否存在权利担保受限。")
    asset_rows: List[List[Any]] = []
    for x in (model.get("chattel_mortgage") or []):
        asset_rows.append(["动产抵押", x.get("种类"), x.get("抵押权人"), x.get("被担保债权数额"), x.get("登记机关"), x.get("登记日期")])
    for x in (model.get("ip_pledge") or []):
        asset_rows.append(["知产出质", x.get("知识产权名称"), x.get("质权人"), x.get("状态"), x.get("登记编号"), x.get("公示日期")])
    _table(ws4, r, ["担保类别", "标的/知识产权", "抵押/质权人", "金额/状态", "登记机关/编号", "登记/公示日期"], asset_rows, [16, 28, 30, 18, 24, 16], wrap_cols={2, 3}, center_cols={1, 6}, sev_col=1)
    ws4.freeze_panes = "A5"

    # Sheet 5: 全量风控事件时间轴
    ws5 = wb.create_sheet("全量风控事件时间轴")
    r = _banner(ws5, 8, f"{model['subject_name']} · 全量风险事件倒序时间轴（含当前存续/历史已结分层）", "聚合各风险模块带日期记录，按当前存续/近12月与12个月前历史严格分层。")
    tl_rows = [[x.get("date"), x.get("recency_bucket"), x.get("category"), x.get("severity"), x.get("case_no"), x.get("authority"), x.get("title"), x.get("detail")] for x in (model.get("timeline") or [])]
    _table(ws5, r, ["日期", "时效分层", "风险类别", "严重级别", "案号/文号", "机关/法院", "主题/案由", "详情/金额"], tl_rows, [14, 18, 16, 14, 24, 24, 28, 32], wrap_cols={5, 6, 7, 8}, center_cols={1, 2, 3, 4}, sev_col=3)
    ws5.freeze_panes = "A5"

    # Sheet 6: 案由原被告拆解与关联传导（关闭深度探测时隐藏关联传导与负面舆情子表）
    ws6 = wb.create_sheet("案由原被告拆解与关联传导" if deep_on else "案由与原被告角色拆解")
    r = _banner(
        ws6,
        8 if deep_on else 7,
        f"{model['subject_name']} · 深度风控穿透：案由结构 · 原被告地位 · 融资承压" + (" · 关联传导" if deep_on else ""),
        str(forensics.get("methodology") or "注意区分，不宜直接将未披露角色默认为被告。"),
    )
    role = forensics.get("role_decomposition") or {}
    fin = forensics.get("financing_stress") or {}
    anom = forensics.get("anomaly_split") or {}
    nsum = forensics.get("news_summary") or {}

    ws6.cell(r, 1, "一、诉讼地位与融资承压全景核验" + ("（含舆情与关联传导）" if deep_on else "")).font = _SEC_FONT
    r += 1
    fin_extra_lbl = "欠税 / 破产重整" if ext_on else "抵质押记录合计"
    fin_extra_val = (
        f"{fin.get('tax_arrears_count', 0)} / {fin.get('bankruptcy_count', 0)}"
        if ext_on
        else f"{int(fin.get('chattel_mortgage_count', 0)) + int(fin.get('ip_pledge_count', 0))} 笔"
    )
    meta_rows = [
        ["显式原告/申请方记录数", str(role.get("plaintiff_or_applicant", 0)), "显式被告/被执行记录数", str(role.get("defendant_or_respondent", 0)), "未披露诉讼地位记录数", str(role.get("undisclosed", 0)), str(role.get("note") or "")],
        ["资产受限与融资承压分级", str(fin.get("stress_tier", "-")), "动产抵押 / 知产出质", f"{fin.get('chattel_mortgage_count', 0)} / {fin.get('ip_pledge_count', 0)}", fin_extra_lbl, fin_extra_val, _safe_excel(f"主要抵质权人：{fin.get('top_pledgees', '-')}")],
    ]
    if deep_on:
        meta_rows.append(
            ["经营异常在列 / 已移出", f"在列 {anom.get('active_count', 0)} / 已移出 {anom.get('removed_count', 0)}", "负面舆情 / 总舆情", f"{nsum.get('negative', '-')} / {nsum.get('total', '-')}", "关联方风险传导预警", str((forensics.get("summary_kpis") or {}).get("contagion_alerts", 0)), _safe_excel("；".join(anom.get("active_reasons") or []) or "当前无在列异常原因")]
        )
    else:
        meta_rows.append(
            ["经营异常在列 / 已移出", f"在列 {anom.get('active_count', 0)} / 已移出 {anom.get('removed_count', 0)}", "案由聚类去重类目", str((forensics.get("summary_kpis") or {}).get("distinct_causes", 0)), "资产抵质押记录合计", str((forensics.get("summary_kpis") or {}).get("encumbrance_records", 0)), _safe_excel("；".join(anom.get("active_reasons") or []) or "当前无在列异常原因")]
        )
    r = _table(ws6, r, ["核验项", "统计结果", "对比项", "统计结果", "专项核验项", "计数/结果", "证据与口径说明"], meta_rows, [22, 16, 20, 16, 20, 14, 44], wrap_cols={7}, center_cols={2, 4, 6})

    ws6.cell(r, 1, "二、高频案由分布与年份暴露拐点").font = _SEC_FONT
    r += 1
    cause_rows = [[_safe_excel(c.get("cause")), int(c.get("count") or 0), _safe_excel(c.get("share_pct")), _safe_excel(c.get("sample_case_no"))] for c in (forensics.get("case_causes") or [])]
    r = _table(ws6, r, ["高频案由", "涉案公告条数", "占比", "代表案号样本"], cause_rows, [32, 16, 14, 34], wrap_cols={1, 4}, center_cols={2, 3})

    yr_rows = [[_safe_excel(y.get("year")), int(y.get("count") or 0), _safe_excel(y.get("categories")), _safe_excel(y.get("yoy_flag"))] for y in (forensics.get("yearly_trend") or [])]
    r = _table(ws6, r, ["年份", "暴露事件数", "风险构成明细", "同比变化与拐点提示"], yr_rows, [14, 14, 42, 30], wrap_cols={3, 4}, center_cols={1, 2}, sev_col=4)

    if deep_on:
        ws6.cell(r, 1, "三、核心母子公司与法人股东风险传导排查").font = _SEC_FONT
        r += 1
        aff_rows = [
            [
                _safe_excel(a.get("name")),
                _safe_excel(a.get("relation")),
                _safe_excel(a.get("ratio")),
                _safe_excel(a.get("status")),
                _safe_excel(a.get("risk_score")),
                _safe_excel(a.get("risk_level")),
                _safe_excel(a.get("severity")),
                _safe_excel(a.get("risk_flags")),
            ]
            for a in (forensics.get("affiliate_contagion") or [])
        ]
        r = _table(ws6, r, ["关联主体", "股权关系", "比例", "状态", "风险评分", "等级", "传导关注级", "司法/执行暴露详情"], aff_rows, [28, 18, 12, 12, 12, 12, 14, 38], wrap_cols={1, 8}, center_cols={2, 3, 4, 5, 6, 7}, sev_col=7)

        neg_items = nsum.get("negative_items") or []
        if neg_items:
            ws6.cell(r, 1, "四、负面舆情重点线索").font = _SEC_FONT
            r += 1
            neg_rows = [[_safe_excel(n.get("date")), _safe_excel(n.get("source")), _safe_excel(n.get("title"))] for n in neg_items]
            _table(ws6, r, ["发布日期", "媒体来源", "负面舆情标题"], neg_rows, [16, 22, 68], wrap_cols={3}, center_cols={1})
    ws6.freeze_panes = "A5"

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out
