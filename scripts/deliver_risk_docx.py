#!/usr/bin/env python3
"""Institutional Editable Word Report (.docx) generator & shared DOCX kit for enterprise-risk-skill.

Features:
  - Dedicated Page-1 Institutional Navy Cover with vector banner rasterized to 2x Retina PNG.
  - Executive Decision Callout Cards with 7-class semantic highlighting.
  - Current (近12月/当前存续) vs Historical (12月前/已移出) Risk Dual-Track Matrix.
  - Crisp 2x Retina PNG figures rasterized directly from the flagship HTML's offline ECharts SVGs
    in a single batched headless Chromium pass.
  - Reusable styling primitives shared with `deliver_risk_scenarios.py`.
"""
from __future__ import annotations

import html as _html
import io
import pathlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

from risk_audit_model import build_risk_audit_model
from risk_forensics import build_risk_forensics
from v2_visual_kit import DOMAIN_GLOSSARY, _extract_caliber, _extract_exec_cards, _extract_hygiene_summary, get_domain_glossary, sanitize_scope_copy

_NAVY = "0B3768"
_COVER_BG = "0B2545"
_COVER_DARK = "071A33"
_COVER_COBALT = "1A6FD1"
_COVER_GOLD = "D4AF6A"
_ACCENT = "0369A1"
_SLATE = "334155"
_MUTED = "64748B"
_INK = "0F172A"
_RISK = "B91C1C"
_WARN = "B45309"
_UP = "047857"

_LIGHT_BG = "E8F1FA"
_ZEBRA_BG = "F8FBFF"
_AMBER_BG = "FEF3C7"
_RED_BG = "FEE2E2"
_GREEN_BG = "ECFDF5"
_PANEL_BG = "F8FAFC"

_TONE_STYLE: Dict[str, Tuple[str, str]] = {
    "navy": (_NAVY, _LIGHT_BG),
    "accent": (_ACCENT, _LIGHT_BG),
    "warn": (_WARN, _AMBER_BG),
    "risk": (_RISK, _RED_BG),
    "ok": (_UP, _GREEN_BG),
}

_HL_TOKEN_RE = re.compile(
    r"(?P<tag>【[^】]{1,42}】)"
    r"|(?P<risk>P0红线|P0阻断|红灯(?:暂缓准入)?|高危传导|失信被执行(?:人)?|限制高消费|破产重整|欠税公告|经营异常|严重违法|高风险|高关注|明显背离|一票否决)"
    r"|(?P<up>绿灯(?:正常准入)?|当前清洁|正常清洁|低风险清洁|高置信(?:（[^）]{1,18}）)?|建议准入|正常准入|已核查处理)"
    r"|(?P<warn>黄灯(?:审慎准入)?|中关注|中度关注|重点预警|审慎准入|需人工复核|历史残留|样本观察)"
    r"|(?P<act>原件核验|清偿核验|人工核实|隔离关联风险|季度动态监测|补充核查|逐案核验)"
    r"|(?P<kw>「[^」]{1,42}」)"
    r"|(?P<num>\b20\d{2}-\d{2}-\d{2}\b|(?:约\s*)?\d[\d,]*(?:\.\d+)?\s*(?:亿元|万元|万|%|项|条|家|次|份|笔|年|个月))"
)

_HL_STYLE_MAP: Dict[str, Tuple[str, bool]] = {
    "tag": (_NAVY, True),
    "warn": (_WARN, True),
    "risk": (_RISK, True),
    "up": (_UP, True),
    "act": (_ACCENT, True),
    "kw": (_NAVY, True),
    "num": (_ACCENT, True),
}


def _clean_text(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    if isinstance(val, (list, tuple)):
        parts = [str(x).strip() for x in val if x not in (None, "", [], {})]
        txt = "、".join(parts)
    else:
        txt = str(val)
    txt = sanitize_scope_copy(txt)
    txt = re.sub(r"\*\*(.*?)\*\*", r"\1", txt).replace("**", "")
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt or default


def _set_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    after_shd = {qn("w:noWrap"), qn("w:tcMar"), qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_shd:
            tc_pr.insert(idx, shd)
            return
    tc_pr.append(shd)


def _set_cell_borders(
    cell,
    *,
    top: Optional[Tuple[str, int]] = None,
    bottom: Optional[Tuple[str, int]] = None,
    left: Optional[Tuple[str, int]] = None,
    right: Optional[Tuple[str, int]] = None,
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcBorders")):
        tc_pr.remove(old)
    parts: List[str] = []
    for side, spec in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        if spec is None:
            parts.append(f'<w:{side} w:val="none"/>')
        else:
            col, sz = spec
            parts.append(f'<w:{side} w:val="single" w:sz="{sz}" w:space="0" w:color="{col}"/>')
    bdr = parse_xml(f'<w:tcBorders {nsdecls("w")}>{"".join(parts)}</w:tcBorders>')
    after_bdr = {qn("w:shd"), qn("w:noWrap"), qn("w:tcMar"), qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_bdr:
            tc_pr.insert(idx, bdr)
            return
    tc_pr.append(bdr)


def _set_margins(cell, *, top: int = 75, bottom: int = 75, left: int = 105, right: int = 105) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    after_mar = {qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_mar:
            tc_pr.insert(idx, tc_mar)
            return
    tc_pr.append(tc_mar)


def _insert_tbl_borders(tbl_pr, xml_str: str) -> None:
    for old in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(old)
    borders = parse_xml(xml_str)
    for idx, child in enumerate(list(tbl_pr)):
        if child.tag in (qn("w:shd"), qn("w:tblLayout"), qn("w:tblCellMar"), qn("w:tblLook")):
            tbl_pr.insert(idx, borders)
            return
    tbl_pr.append(borders)


def _set_table_borders(table, inner_color: str = "CBD5E1") -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:left w:val="none"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:right w:val="none"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{inner_color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{inner_color}"/>'
        '</w:tblBorders>',
    )


def _set_no_borders(table) -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="none"/><w:left w:val="none"/><w:bottom w:val="none"/>'
        '<w:right w:val="none"/><w:insideH w:val="none"/><w:insideV w:val="none"/>'
        '</w:tblBorders>',
    )


def _set_east_asia_font(run, font_name: str = "PingFang SC") -> None:
    run.font.name = font_name
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), font_name)
    r_fonts.set(qn("w:hAnsi"), font_name)
    r_fonts.set(qn("w:eastAsia"), font_name)


def _style_run(run, *, size: float = 9.0, bold: bool = False, color: str = _INK) -> None:
    _set_east_asia_font(run, "PingFang SC")
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _add_highlighted_runs(
    paragraph,
    text: Any,
    *,
    base_size: float = 9.0,
    base_color: str = _INK,
    base_bold: bool = False,
) -> None:
    clean = _clean_text(text, default="-")
    if clean == "-":
        _style_run(paragraph.add_run("-"), size=base_size, bold=base_bold, color=_MUTED)
        return
    pos = 0
    for m in _HL_TOKEN_RE.finditer(clean):
        if m.start() > pos:
            _style_run(paragraph.add_run(clean[pos:m.start()]), size=base_size, bold=base_bold, color=base_color)
        grp = m.lastgroup or "num"
        hl_color, hl_bold = _HL_STYLE_MAP.get(grp, (_ACCENT, True))
        _style_run(paragraph.add_run(m.group(0)), size=base_size, bold=hl_bold, color=hl_color)
        pos = m.end()
    if pos < len(clean):
        _style_run(paragraph.add_run(clean[pos:]), size=base_size, bold=base_bold, color=base_color)


def _build_cover_bg_svg(badge: str = "ENTERPRISE RISK AUDIT", *, deep_on: bool = True) -> str:
    b = _html.escape(badge)
    sub_svg = (
        "当前存续与近12个月实质风险 · 历史已结记录隔离 · 司法合规与关联传导"
        if deep_on
        else "当前存续与近12个月实质风险 · 历史已结记录隔离 · 司法与合规核查"
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1240 280" width="1240" height="280">'
        '<defs>'
        '<linearGradient id="cg" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#071A33"/><stop offset="60%" stop-color="#0B3768"/><stop offset="100%" stop-color="#0369A1"/>'
        '</linearGradient>'
        '</defs>'
        '<rect width="1240" height="280" fill="url(#cg)"/>'
        '<circle cx="1110" cy="40" r="170" fill="#38BDF8" fill-opacity="0.10"/>'
        '<circle cx="980" cy="240" r="120" fill="#D4AF6A" fill-opacity="0.12"/>'
        '<rect x="52" y="218" width="140" height="4" rx="2" fill="#D4AF6A"/>'
        f'<text x="52" y="72" font-family="PingFang SC,sans-serif" font-size="18" font-weight="700" fill="#93C5FD" letter-spacing="3">{b}</text>'
        '<text x="52" y="136" font-family="PingFang SC,sans-serif" font-size="38" font-weight="800" fill="#FFFFFF">企业经营风险核查报告</text>'
        f'<text x="52" y="186" font-family="PingFang SC,sans-serif" font-size="17" fill="#CBD5E1">{sub_svg}</text>'
        '</svg>'
    )


def _extract_labeled_svgs(html_str: str) -> List[Tuple[str, str, str, int]]:
    """Extract (chart_id, title, svg_markup, width_px) for every pre-rendered chart in flagship HTML."""
    out: List[Tuple[str, str, str, int]] = []
    if not html_str:
        return out
    card_re = re.compile(r'<div class="chart-card"[^>]*>(.*?)</div>\s*(?=<div class="chart-card"|</div>|</section>)', re.S)
    cards = card_re.findall(html_str)
    if not cards:
        # Fallback: split on chart-card class boundaries
        parts = html_str.split('<div class="chart-card"')
        cards = parts[1:]
    for idx, block in enumerate(cards, start=1):
        m_svg = re.search(r"(<svg\b[^>]*>.*?</svg>)", block, re.S)
        if not m_svg:
            continue
        m_t = re.search(r'<div class="panel-title"[^>]*>(.*?)</div>', block, re.S)
        raw_title = re.sub(r"<[^>]+>", " ", m_t.group(1)) if m_t else f"风险可视化图表 {idx}"
        title = (
            " ".join(
                _html.unescape(raw_title)
                .replace("离线矢量图", "")
                .replace("矢量图表", "")
                .replace("ECharts", "")
                .split()
            ).strip()
            or f"图表 {idx}"
        )
        svg_str = m_svg.group(1)
        m_w = re.search(r'width="(\d+)', svg_str)
        w_px = int(m_w.group(1)) if m_w else 984
        out.append((f"chart_{idx}", title, svg_str, max(360, min(1100, w_px))))
    return out


from chart_evidence import bind_chart_sources, launch_chart_browser


@bind_chart_sources
def _rasterize_svgs_to_png_bytes(items: Sequence[Tuple[str, str, int]]) -> Dict[str, bytes]:
    """Rasterize SVGs to crisp 2x Retina PNG bytes in one headless Chromium session."""
    if not items:
        return {}
    result: Dict[str, bytes] = {}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = launch_chart_browser(p)
            ctx = browser.new_context(viewport={"width": 1300, "height": 900}, device_scale_factor=2)
            page = ctx.new_page()
            for cid, svg_str, w_px in items:
                doc_html = (
                    "<!doctype html><html><head><meta charset='utf-8'>"
                    "<style>body{margin:0;padding:8px;background:#ffffff;display:inline-block;}svg{display:block;max-width:none;}</style>"
                    f"</head><body><div id='box' style='width:{w_px}px;'>{svg_str}</div></body></html>"
                )
                page.set_content(doc_html, wait_until="load")
                el = page.locator("#box")
                result[cid] = el.screenshot(type="png")
            browser.close()
    except Exception:
        return result
    return result


def _add_cover_page(
    doc: docx.Document,
    *,
    subject_name: str,
    report_title: str,
    subtitle: str,
    gen_date: str,
    dry_run: bool,
    kpis: Sequence[Tuple[str, str, str]],
    cover_bg_png: Optional[bytes] = None,
) -> None:
    if cover_bg_png:
        p_img = doc.add_paragraph()
        p_img.paragraph_format.space_before = Pt(0)
        p_img.paragraph_format.space_after = Pt(10)
        p_img.add_run().add_picture(io.BytesIO(cover_bg_png), width=Cm(17.0))

    p_subj = doc.add_paragraph()
    p_subj.paragraph_format.space_before = Pt(6)
    p_subj.paragraph_format.space_after = Pt(4)
    _style_run(p_subj.add_run(_clean_text(subject_name)), size=20.0, bold=True, color=_NAVY)

    p_rt = doc.add_paragraph()
    p_rt.paragraph_format.space_before = Pt(0)
    p_rt.paragraph_format.space_after = Pt(4)
    _style_run(p_rt.add_run(_clean_text(report_title)), size=13.5, bold=True, color=_ACCENT)

    p_sub = doc.add_paragraph()
    p_sub.paragraph_format.space_before = Pt(0)
    p_sub.paragraph_format.space_after = Pt(12)
    _style_run(p_sub.add_run(_clean_text(subtitle)), size=9.5, color=_MUTED)

    if kpis:
        n_cols = min(4, len(kpis))
        tbl = doc.add_table(rows=1, cols=n_cols)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_no_borders(tbl)
        w_each = Cm(17.0 / n_cols)
        for idx, (lbl, val, hint) in enumerate(kpis[:n_cols]):
            cell = tbl.cell(0, idx)
            cell.width = w_each
            _set_shading(cell, _PANEL_BG)
            _set_cell_borders(cell, top=(_NAVY, 14), bottom=("CBD5E1", 4), left=("CBD5E1", 4), right=("CBD5E1", 4))
            _set_margins(cell, top=90, bottom=90, left=100, right=100)
            p0 = cell.paragraphs[0]
            p0.paragraph_format.space_after = Pt(2)
            _style_run(p0.add_run(_clean_text(lbl)), size=8.0, bold=True, color=_MUTED)
            p1 = cell.add_paragraph()
            p1.paragraph_format.space_after = Pt(2)
            _style_run(p1.add_run(_clean_text(val)), size=13.0, bold=True, color=_NAVY)
            p2 = cell.add_paragraph()
            p2.paragraph_format.space_after = Pt(0)
            _style_run(p2.add_run(_clean_text(hint)), size=7.5, color=_MUTED)

    p_meta = doc.add_paragraph()
    p_meta.paragraph_format.space_before = Pt(16)
    p_meta.paragraph_format.space_after = Pt(4)
    mode_lbl = "样例演练" if dry_run else "实时公开数据核查"
    _style_run(
        p_meta.add_run(f"报告生成日期：{gen_date} ｜ 数据模式：{mode_lbl} ｜ 适用场景：尽职调查、准入初筛、授信评审与集团风控"),
        size=8.5,
        color=_MUTED,
    )
    doc.add_page_break()


def _add_section_heading(doc: docx.Document, title: str, subtitle: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    p_pr = p._p.get_or_add_pPr()
    p_bdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="10" w:space="4" w:color="{_NAVY}"/></w:pBdr>')
    p_pr.append(p_bdr)
    _style_run(p.add_run(_clean_text(title)), size=12.5, bold=True, color=_NAVY)
    if subtitle:
        ps = doc.add_paragraph()
        ps.paragraph_format.space_before = Pt(2)
        ps.paragraph_format.space_after = Pt(6)
        ps.paragraph_format.keep_with_next = True
        _style_run(ps.add_run(_clean_text(subtitle)), size=8.5, color=_MUTED)


def _add_sub_heading(doc: docx.Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(_clean_text(title)), size=10.5, bold=True, color=_ACCENT)


def _add_callout(
    doc: docx.Document,
    title: str,
    lines: Sequence[str],
    *,
    bg_hex: str = _LIGHT_BG,
    border_hex: str = _NAVY,
) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_no_borders(tbl)
    cell = tbl.cell(0, 0)
    cell.width = Cm(17.0)
    _set_shading(cell, bg_hex)
    _set_cell_borders(cell, left=(border_hex, 22), top=("E2E8F0", 4), right=("E2E8F0", 4), bottom=("E2E8F0", 4))
    _set_margins(cell, top=80, bottom=80, left=130, right=110)
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_after = Pt(3)
    _style_run(p0.add_run(_clean_text(title)), size=9.5, bold=True, color=border_hex)
    for idx, line in enumerate(lines):
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(0 if idx == len(lines) - 1 else 2)
        _add_highlighted_runs(p, line, base_size=8.8, base_color=_INK)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _add_styled_table(
    doc: docx.Document,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths_cm: Sequence[float],
) -> None:
    safe_rows = list(rows) if rows else [["暂无公开披露记录"] + ["-"] * (len(headers) - 1)]
    tbl = doc.add_table(rows=1 + len(safe_rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(tbl)
    # Header row
    hdr_row = tbl.rows[0]
    tr_pr = hdr_row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:tblHeader"))
    tr_pr.append(OxmlElement("w:cantSplit"))
    for c_i, (h, w) in enumerate(zip(headers, widths_cm)):
        cell = hdr_row.cells[c_i]
        cell.width = Cm(w)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _set_shading(cell, _NAVY)
        _set_margins(cell, top=65, bottom=65, left=75, right=75)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        _style_run(p.add_run(_clean_text(h)), size=8.5, bold=True, color="FFFFFF")

    for r_i, rdata in enumerate(safe_rows):
        row_obj = tbl.rows[r_i + 1]
        r_pr = row_obj._tr.get_or_add_trPr()
        r_pr.append(OxmlElement("w:cantSplit"))
        bg = _ZEBRA_BG if r_i % 2 == 1 else "FFFFFF"
        for c_i, w in enumerate(widths_cm):
            val = rdata[c_i] if c_i < len(rdata) else "-"
            cell = row_obj.cells[c_i]
            cell.width = Cm(w)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _set_shading(cell, bg)
            _set_margins(cell, top=55, bottom=55, left=75, right=75)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            _add_highlighted_runs(p, val, base_size=8.2, base_color=_INK, base_bold=(c_i == 0))
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(5)


def _add_figure_block(doc: docx.Document, caption: str, png_bytes: bytes, *, width_cm: float = 15.8) -> None:
    p_cap = doc.add_paragraph()
    p_cap.paragraph_format.space_before = Pt(6)
    p_cap.paragraph_format.space_after = Pt(3)
    p_cap.paragraph_format.keep_with_next = True
    _style_run(p_cap.add_run(_clean_text(caption)), size=9.0, bold=True, color=_NAVY)

    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(0)
    p_img.paragraph_format.space_after = Pt(8)
    p_img.add_run().add_picture(io.BytesIO(png_bytes), width=Cm(width_cm))


def build_risk_docx(
    payload: Mapping[str, Any],
    output_path: str | pathlib.Path,
    *,
    cockpit_html: str = "",
) -> pathlib.Path:
    """Build standard single-enterprise editable Word report (.docx) with dual-track risk split."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    model = core.get("risk_audit") or build_risk_audit_model(payload, dry_run=bool(ds.get("dry_run")))
    forensics = core.get("risk_forensics") or build_risk_forensics(payload, dry_run=bool(ds.get("dry_run")))
    ds_enabled = (ds.get("enabled_modules") or {}) if isinstance(ds, Mapping) else {}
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
    dual = payload.get("risk_dual_track") if isinstance(payload.get("risk_dual_track"), Mapping) else (model.get("risk_dual_track") or {})
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(model.get("subject_name") or "目标企业")
    is_dry = bool(ds.get("dry_run"))

    doc = docx.Document()
    sec0 = doc.sections[0]
    sec0.page_width = Cm(21.0)
    sec0.page_height = Cm(29.7)
    sec0.top_margin = Cm(1.8)
    sec0.bottom_margin = Cm(1.8)
    sec0.left_margin = Cm(2.0)
    sec0.right_margin = Cm(2.0)
    sec0.different_first_page_header_footer = True

    labeled_svgs = _extract_labeled_svgs(cockpit_html)
    batch: List[Tuple[str, str, int]] = [("cover_bg", _build_cover_bg_svg("ENTERPRISE RISK AUDIT", deep_on=deep_on), 1240)]
    for cid, _t, svg_s, w_px in labeled_svgs:
        batch.append((cid, svg_s, w_px))
    png_map = _rasterize_svgs_to_png_bytes(batch)

    cur_cnt = len(dual.get("current_items") or [])
    hist_cnt = len(dual.get("historical_items") or [])
    fkpis = forensics.get("summary_kpis") or {}
    kpi_4 = (
        ("采集明细 / 关联预警", f"{len(model.get('timeline') or [])} 条 / {fkpis.get('contagion_alerts', 0)} 家", "时间轴与关联核查")
        if deep_on
        else ("采集明细 / 资产抵质押", f"{len(model.get('timeline') or [])} 条 / {fkpis.get('encumbrance_records', 0)} 笔", "时间轴与抵质押核查")
    )
    kpis = [
        ("风险模型评分", f"{model.get('upstream_score', '-')} / {model.get('upstream_level', '-')}", "模型原值参考"),
        ("当前存续 / 近12月风险", f"{cur_cnt} 项", f"切分点 {dual.get('cutoff_date', '-')}"),
        ("12个月前历史风险", f"{hist_cnt} 项", "已移出/过窗口背景参考"),
        kpi_4,
    ]
    _add_cover_page(
        doc,
        subject_name=sname,
        report_title="企业经营风险与关联方核查报告" if deep_on else "企业经营风险核查报告",
        subtitle=str(model.get("score_warning") or ""),
        gen_date=gen_date,
        dry_run=is_dry,
        kpis=kpis,
        cover_bg_png=png_map.get("cover_bg"),
    )

    p_h = sec0.header.paragraphs[0]
    _style_run(p_h.add_run(f"{sname} · 企业经营风险核查专报"), size=8.0, color=_MUTED)

    # Section 1: Current vs Historical Dual-Track Risk Split
    _add_section_heading(doc, "一、风险时效分层（当前存续/近 12 个月及历史记录已结）", f"时间切分点：{dual.get('cutoff_date', '-')} ｜ 综合定性：{dual.get('verdict', '-')}")
    cur_lines = [f"{x.get('category')}：{x.get('label')}" for x in (dual.get("current_items") or [])] or ["当前存续及近12个月内未检出新增实质风险。"]
    hist_lines = [f"{x.get('category')}：{x.get('label')}" for x in (dual.get("historical_items") or [])] or ["未检出12个月前历史风险记录。"]
    _add_callout(doc, f"当前存续 / 近12个月新增风险（{cur_cnt} 项 · 优先核验）", cur_lines, bg_hex=_RED_BG if cur_cnt else _GREEN_BG, border_hex=_RISK if cur_cnt else _UP)
    _add_callout(doc, f"历史已结 / 12个月前风险（{hist_cnt} 项 · 背景参考）", hist_lines, bg_hex=_PANEL_BG, border_hex=_SLATE)
    dim_rows = list(dual.get("dimension_rows") or [])
    if dim_rows:
        _add_styled_table(
            doc,
            ["风险维度", "披露总量", "当前/近12月", "12月前历史", "近12月最新", "历史最新", "时效研判"],
            [[r.get("dimension"), str(r.get("total", 0)), str(r.get("current", 0)), str(r.get("historical", 0)), r.get("latest_current"), r.get("latest_historical"), r.get("status")] for r in dim_rows],
            [2.6, 1.8, 2.0, 2.0, 2.3, 2.3, 4.0],
        )

    # Section 2: 7-Category Litigation + Charts
    _add_section_heading(
        doc,
        "二、七类司法维度独立统计与核心图表",
        "七类司法阶段分别统计，同一案件跨阶段不累加。来源未提供当事人角色、裁判结果或履行状态。",
    )
    litigation_rows = [
        [c.get("category"), c.get("count_display"), c.get("note")]
        for c in (model.get("litigation_cats") or [])
    ]
    for metric in payload.get("metrics") or []:
        if metric.get("label") == "当前返回限高明细数":
            litigation_rows.append([
                metric["label"], metric.get("value"),
                "本次取得的限制高消费明细行数。累计披露记录数见上方「限制高消费」。",
            ])
            break
    _add_styled_table(
        doc,
        ["司法阶段或统计项", "记录数", "独立口径与边界说明"],
        litigation_rows,
        [3.2, 2.4, 11.4],
    )
    for idx, (cid, ctitle, _svg, _w) in enumerate(labeled_svgs, start=1):
        if png_map.get(cid):
            _add_figure_block(doc, f"图 {idx}：{ctitle}", png_map[cid], width_cm=15.6)

    # Section 3: Forensics & Affiliate Contagion
    _add_section_heading(
        doc,
        "三、深度风险拆解与关联方风险传导" if deep_on else "三、深度风险拆解与抵质押核查",
        "涵盖诉讼地位拆解、高频案由、抵质押承压及重点母子公司风险核查" if deep_on else "涵盖诉讼地位拆解、高频案由、经营异常与抵质押承压核查",
    )
    role = forensics.get("role_decomposition") or {}
    fin = forensics.get("financing_stress") or {}
    anom = forensics.get("anomaly_split") or {}
    nsum = forensics.get("news_summary") or {}
    fin_stat = (
        f"定级 {fin.get('stress_tier', '-')}（抵押 {fin.get('chattel_mortgage_count', 0)} / 知产 {fin.get('ip_pledge_count', 0)} / 欠税 {fin.get('tax_arrears_count', 0)} / 破产 {fin.get('bankruptcy_count', 0)}）"
        if ext_on
        else f"定级 {fin.get('stress_tier', '-')}（抵押 {fin.get('chattel_mortgage_count', 0)} / 知产 {fin.get('ip_pledge_count', 0)}）"
    )
    forensic_rows = [
        ["显式诉讼地位拆解", f"原告 {role.get('plaintiff_or_applicant', 0)} / 被告 {role.get('defendant_or_respondent', 0)} / 未披露 {role.get('undisclosed', 0)}", _clean_text(role.get("note"))],
        ["资产受限与融资承压", fin_stat, f"主抵/质权人：{fin.get('top_pledgees', '-')}"],
        ["经营异常状态", f"当前在列 {anom.get('active_count', 0)} 条 / 历史已移出 {anom.get('removed_count', 0)} 条", "；".join(anom.get("active_reasons") or []) or "当前无在列异常"],
    ]
    if deep_on:
        forensic_rows.append(
            ["公开报道", f"共 {nsum.get('total', '-')} 条 / 负面 {nsum.get('negative', '-')} 条", "结合近期司法记录核实报道所涉事项"]
        )
    _add_styled_table(
        doc,
        ["核查维度", "量化结果", "口径与证据说明"],
        forensic_rows,
        [3.4, 5.2, 8.4],
    )
    affs = list(forensics.get("affiliate_contagion") or []) if deep_on else []
    if deep_on and affs:
        _add_sub_heading(doc, f"3.1 核心关联主体风险传导清单（已核查 {len(affs)} 家）")
        _add_styled_table(
            doc,
            ["关联主体", "关系/比例", "评分/等级", "关注级", "司法与执行暴露详情"],
            [[a.get("name"), f"{a.get('relation', '-')} ({a.get('ratio', '-')})", f"{a.get('risk_score', '-')}/{a.get('risk_level', '-')}", a.get("severity"), a.get("risk_flags")] for a in affs[:12]],
            [4.5, 2.8, 2.3, 1.8, 5.6],
        )

    # Section 4: Representative Timeline Events
    tl = list(model.get("timeline") or [])
    _add_section_heading(doc, f"四、重点风控事件时间轴摘要（展示前 {min(len(tl), 20)} / 共 {len(tl)} 条）", "按当前存续/近12月优先排序，完整结构化记录见同目录 data.json")
    _add_styled_table(
        doc,
        ["日期", "时效分层", "类别", "案号/文号", "法院/机关", "主题/案由"],
        [[e.get("date"), e.get("recency_bucket"), e.get("category"), e.get("case_no"), e.get("authority"), e.get("title")] for e in tl[:20]],
        [2.2, 2.4, 2.0, 3.3, 3.3, 3.8],
    )

    # Appendices: ONLY Caliber & Glossary (zero 数据问题发现以及处理方式)
    cal = _extract_caliber(payload)
    _add_section_heading(doc, "口径与边界", "数据范围、参考依据与注意事项")
    _add_styled_table(
        doc,
        ["口径项", "详细说明"],
        [
            ["数据范围", cal.get("data_scope", "-")],
            ["参考依据", cal.get("reference_basis", "-")],
            ["需要注意的点", cal.get("attention_text", "-")],
        ],
        [3.6, 13.4],
    )
    _add_section_heading(doc, "指标口径与专业术语注释", "")
    _add_styled_table(
        doc,
        ["专业术语 / 指标", "口径定义与解读提示"],
        [[t, d] for t, d in get_domain_glossary(payload)],
        [4.5, 12.5],
    )

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out
