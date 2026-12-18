#!/usr/bin/env python3
"""Bespoke V2 multi-format deliverables for `dual`, `compare`, and `contagion` risk scenarios.

Produces four synchronized institutional outputs per scenario:
  1. Flagship Dual-Mode HTML (Interactive Board + offline pre-rendered ECharts SVG + native @media print A4/PDF)
  2. Multi-sheet Excel Workbook (.xlsx)
  3. Editable Word Report (.docx) with Navy cover & 2x Retina figures rasterized from HTML SVGs
  4. Executive IM Markdown Brief (.md)
"""
from __future__ import annotations

import html
import json
import math
import pathlib
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.shared import Cm
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from deliver_risk_docx import (
    _MUTED,
    _NAVY,
    _RISK,
    _SLATE,
    _TONE_STYLE,
    _UP,
    _WARN,
    _AMBER_BG,
    _GREEN_BG,
    _LIGHT_BG,
    _PANEL_BG,
    _RED_BG,
    _add_callout,
    _add_cover_page,
    _add_figure_block,
    _add_section_heading,
    _add_styled_table,
    _add_sub_heading,
    _build_cover_bg_svg,
    _clean_text,
    _extract_labeled_svgs,
    _rasterize_svgs_to_png_bytes,
    _style_run,
)
from risk_scenarios import COUNTERPARTY_ADMISSION_CRITERIA, get_scenario_meta, resolve_scenario_mode
import risk_time_split
from static_charts import embed_static_charts
from v2_visual_kit import (
    V2_ENHANCE_CSS,
    highlight_conclusion_html,
    highlight_conclusion_markdown,
    sanitize_scope_copy,
)

# --------------------------------------------------------------------------- #
# Scenario-specific glossaries
# --------------------------------------------------------------------------- #

_SCENARIO_GLOSSARY: Dict[str, List[Tuple[str, str]]] = {
    "dual": [
        ("近期与历史风险", "以近12个月切分点为界，结合经营异常/严重违法的移出状态，严格区分当前存续/近12个月新增风险与12个月前历史已结记录。"),
        ("模型评分背离提示", "国企或大型上市主体可能获评高分/低风险，但若近12个月出现新增被执行、限高或欠税，须以底层司法明细为优先依据。"),
        ("7 类司法独立计次", "开庭公告、立案公告、法院公告、裁判文书、被执行人、失信被执行人、限制高消费严格分列，同一案件跨阶段不累加。"),
        ("案号年份归类口径", "部分公开开庭公告未返回具体开庭日，系统自动解析案号中的立案年份（如 (2026)）进行当年与历史年份归类。"),
        ("空值约定（- vs 0）", "“-”表示公开记录未披露该字段，“0”表示经检索确认公开维度零命中。"),
    ],
    "compare": [
        ("准入判断条件", COUNTERPARTY_ADMISSION_CRITERIA),
        ("五维准入稳健度（推算）", "围绕失信、限高及执行风险、近12月涉诉平稳度、行政合规、资产受限情况与舆情稳健度按公开规则推算的相对对照分（0–100），与风险模型原值分列呈现。"),
        ("当前vs历史执行鉴别", "按立案日期分别统计近12个月新增的被执行记录与更早的历史记录。"),
        ("7 类司法独立计次", "各交易对手的司法阶段记录严格分列对比，大型龙头企业常态涉诉需结合经营体量与原被告角色客观研判。"),
        ("负面舆情占比（推算）", "公开全网舆情情感统计中负面报道占总声量的百分比，用于交叉印证潜在声誉与履约争议。"),
    ],
    "contagion": [
        ("集团四级股权穿透", "基于工商四级股权图谱与企业对外投资明细，向上追溯直接与间接控股股东，向下筛选存续且控股比例高、注册资本大的核心子公司。"),
        ("子公司传导四级分层", "需优先核查（失信/限高或近12月被执行≥3条）；需补充核验（近12月被执行1–2条或活跃涉诉≥5条）；仅有历史记录（已核查的涉诉记录均在12个月前）；未发现相关记录。"),
        ("持股比例原精度纪律", "股权比例保留接口原始有效精度转换，不做强制固定小数位舍入或人工加总倒算。"),
        ("高分背离子公司核验", "部分国资背景子公司获模型高分但实质存在限高或高频被执行，报告直接暴露此类评级与明细背离。"),
        ("独立法人责任边界", "股权控制关系不自动构成连带清偿义务，实际传导风险需进一步核查对外担保、资金归集及交叉违约条款。"),
    ],
}

_INTERACTIVE_JS = r"""
function filterTableRows(inputId, bodyId, selId, selCol){
  var q = (document.getElementById(inputId) ? document.getElementById(inputId).value : '').trim().toLowerCase();
  var sv = (selId && document.getElementById(selId)) ? document.getElementById(selId).value : '';
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var filtering = !!(q || sv);
  var shown = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var okQ = !q || tr.textContent.toLowerCase().indexOf(q) >= 0;
    var okS = true;
    if(sv && typeof selCol === 'number'){
      var td = tr.children[selCol];
      okS = td ? td.textContent.trim().indexOf(sv) >= 0 : false;
    }
    var okFold = filtering || tr.getAttribute('data-expanded') === '1' || !tr.classList.contains('row-extra');
    var vis = okQ && okS && okFold;
    tr.style.display = vis ? 'table-row' : 'none';
    if(vis) shown++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + shown + ' 条';
}

function toggleFoldRows(bodyId, btn){
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var nextOpen = btn.getAttribute('data-open') !== '1';
  btn.setAttribute('data-open', nextOpen ? '1' : '0');
  tbody.querySelectorAll('tr.row-extra').forEach(function(tr){
    tr.setAttribute('data-expanded', nextOpen ? '1' : '0');
    tr.style.display = nextOpen ? 'table-row' : 'none';
  });
  var tot = btn.getAttribute('data-total') || '';
  var lim = btn.getAttribute('data-limit') || '20';
  btn.textContent = nextOpen ? ('收起至前 ' + lim + ' 条') : ('展开全部 ' + tot + ' 条');
  var vis = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(!tr.classList.contains('empty-row') && window.getComputedStyle(tr).display !== 'none') vis++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + vis + ' 条';
}

function exportScenarioCsv(tableId, filename){
  var tbl = document.getElementById(tableId);
  if(!tbl) return;
  var rows = [];
  tbl.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var cols = [];
    tr.querySelectorAll('th,td').forEach(function(cell){
      var t = (cell.textContent || '').replace(/\s+/g, ' ').trim().replace(/"/g, '""');
      cols.push('"' + t + '"');
    });
    if(cols.length) rows.push(cols.join(','));
  });
  var blob = new Blob(['\uFEFF' + rows.join('\n')], {type: 'text/csv;charset=utf-8;'});
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 300);
}

(function(){
  if(typeof echarts === 'undefined' || typeof handaasChartOption !== 'function') return;
  var charts = [];
  document.querySelectorAll('.chart-frame').forEach(function(frame){
    var c = frame.querySelector('.chart-canvas');
    if(!c) return;
    try{
      var spec = JSON.parse(c.getAttribute('data-spec') || 'null');
      var opt = handaasChartOption(spec);
      if(!opt) return;
      var inst = echarts.init(c, null, {renderer: 'svg'});
      inst.setOption(opt);
      frame.setAttribute('data-chart-state', 'ready');
      charts.push(inst);
    }catch(e){}
  });
  if(charts.length){
    window.addEventListener('resize', function(){
      charts.forEach(function(ch){ try{ ch.resize(); }catch(e){} });
    });
  }
})();
"""


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else "-"), quote=True)


def _sec_head_html(num: str, title: str, sub: str = "", badge: str = "") -> str:
    sub_h = f'<p class="bv-sec-sub">{_esc(sub)}</p>' if sub else ""
    bdg_h = f'<span class="v2-badge">{_esc(badge)}</span>' if badge else ""
    return (
        '<div class="bv-sec-head"><div>'
        f'<div class="bv-sec-title-row"><span class="bv-sec-num">{_esc(num)}</span><h2 class="bv-sec-h2">{_esc(title)}</h2></div>'
        f'{sub_h}</div>{bdg_h}</div>'
    )


def _exec_strip_html(cards: Sequence[Mapping[str, Any]], gen_date: str, pill: str) -> str:
    parts: List[str] = []
    for c in cards[:4]:
        tone = str(c.get("tone") or "navy")
        cls = f"exec-card tone-{tone}" if tone in ("accent", "warn", "ok", "risk") else "exec-card"
        parts.append(
            f'<article class="{cls}">'
            f'<div class="exec-head"><span class="exec-tag">{_esc(c.get("tag", "核心研判"))}</span>'
            f'<strong class="exec-title">{_esc(c.get("title", ""))}</strong></div>'
            f'<div class="exec-body">{highlight_conclusion_html(c.get("body", ""))}</div>'
            '</article>'
        )
    return (
        '<section class="exec-strip" id="v2-exec">'
        '<div class="exec-strip-head">'
        f'<span class="exec-strip-pill">{_esc(pill)}</span>'
        f'<span class="exec-strip-meta">数据生成日期：{_esc(gen_date)}</span>'
        '</div>'
        f'<div class="exec-grid">{"".join(parts)}</div>'
        '</section>'
    )


def _caliber_bento_html(cf: Mapping[str, Any]) -> str:
    pts = [str(p).strip() for p in (cf.get("attention_points") or []) if str(p or "").strip()]
    attn_cards = "".join(
        f'<div class="bv-attn-item"><span class="bv-attn-num">{i:02d}</span><span>{highlight_conclusion_html(pt)}</span></div>'
        for i, pt in enumerate(pts, start=1)
    )
    attn_block = (
        f'<div class="bv-cal-attn"><div class="bv-cal-k">需要注意的点</div><div class="bv-attn-grid">{attn_cards}</div></div>'
        if attn_cards else ""
    )
    return (
        '<div class="bv-bento-caliber">'
        '<div class="bv-cal-top">'
        f'<div class="bv-cal-box"><div class="bv-cal-k">数据范围</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("data_scope") or "-")}</div></div>'
        f'<div class="bv-cal-box ref"><div class="bv-cal-k">参考依据</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("reference_basis") or "-")}</div></div>'
        '</div>'
        f'{attn_block}'
        '</div>'
    )


def _hygiene_html(hyg: Mapping[str, Any]) -> str:
    raw_c = int(hyg.get("raw_records") or hyg.get("raw_count") or 0)
    cln_c = int(hyg.get("clean_records") or hyg.get("clean_count") or 0)
    ded_c = int(hyg.get("dedup_removed") or 0)
    ano_c = int(hyg.get("anomaly_count") or 0)
    funnel = (
        '<div class="bv-funnel">'
        f'<div class="bv-fcard"><div class="bv-flbl">原始核查明细</div><div class="bv-fval">{raw_c} 条</div></div>'
        f'<div class="bv-fcard ok"><div class="bv-flbl">清洗有效可用</div><div class="bv-fval">{cln_c} 条</div></div>'
        f'<div class="bv-fcard info"><div class="bv-flbl">去重归并拦截</div><div class="bv-fval">{ded_c} 条</div></div>'
        f'<div class="bv-fcard warn"><div class="bv-flbl">核查提示/背离项</div><div class="bv-fval">{ano_c} 处</div></div>'
        '</div>'
    ) if (raw_c or cln_c) else ""
    findings = [dict(x) for x in (hyg.get("findings_and_actions") or []) if isinstance(x, Mapping)]
    if not findings:
        findings = [{
            "问题类型": "全量核查通过",
            "发现情况": str(hyg.get("summary_text") or "已完成去重、日期格式化与空值校核。"),
            "处理方式": "全部有效记录已核查处理并进入下游建模展示。",
        }]
    cards = "".join(
        '<article class="bv-issue-card">'
        f'<div class="bv-issue-head"><span class="bv-issue-title">{_esc(it.get("问题类型") or "数据核查")}</span><span class="bv-issue-badge">已核查处理</span></div>'
        f'<div class="bv-issue-find"><strong>发现情况：</strong>{highlight_conclusion_html(it.get("发现情况") or "-")}</div>'
        f'<div class="bv-issue-fix"><strong>处理方式：</strong>{highlight_conclusion_html(it.get("处理方式") or "-")}</div>'
        '</article>'
        for it in findings
    )
    return f'{funnel}<div class="bv-issue-grid">{cards}</div>'


def _glossary_html(glossary: Sequence[Tuple[str, str]]) -> str:
    items = "".join(
        f'<div class="bv-gloss-item"><div class="bv-gloss-term">{_esc(t)}</div><div class="bv-gloss-def">{_esc(d)}</div></div>'
        for t, d in glossary
    )
    return f'<div class="bv-gloss-grid">{items}</div>'


def _chart_card(title: str, subtitle: str, spec: Mapping[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    sub = f'<div class="chart-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return (
        '<div class="chart-card">'
        f'<div class="panel-title"><span>{_esc(title)}</span><span class="badge">离线矢量图</span></div>'
        f'{sub}'
        f'<div class="chart-canvas" data-chart="{_esc(spec.get("type", "bar"))}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def _scenario_html_shell(
    *,
    title: str,
    subject_name: str,
    hero_sub: str,
    hero_pill: str,
    nav_links: Sequence[Tuple[str, str]],
    body_html: str,
    gen_date: str,
) -> str:
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""
    nav_html = (
        '<nav class="v2-quicknav" aria-label="板块直达"><div class="v2-quicknav-in">'
        '<span style="font-size:11.5px;font-weight:700;color:var(--muted,#64748b);">板块直达：</span>'
        + "".join(f'<a class="v2-qlink" href="{h}">{_esc(l)}</a>' for h, l in nav_links)
        + '</div></nav>'
    )
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(subject_name)} · {_esc(title)}</title>
<style>
:root {{
  --bg:#f4f7fb; --card:#ffffff; --ink:#0f172a; --muted:#64748b;
  --navy:#0f3a6e; --accent:#0284c7; --border:#dbe5f0; --badge:#e8f2fc; --badge-fg:#0b4f94;
}}
body.theme-dark {{
  --bg:#09111f; --card:#101c30; --ink:#e2e8f0; --muted:#94a3b8;
  --navy:#1d4ed8; --accent:#38bdf8; --border:#1e304d; --badge:#172b4d; --badge-fg:#93c5fd;
}}
*{{box-sizing:border-box;}}
html{{scroll-behavior:smooth;}}
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;background:var(--bg);color:var(--ink);line-height:1.55;}}
.topbar{{background:linear-gradient(120deg,#082040,#0f4c81 62%,#0284c7);color:#fff;padding:20px 26px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:14px;}}
.topbar-title-row{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;}}
.topbar h1{{margin:0;font-size:20px;letter-spacing:.2px;}}
.hero-pill{{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.32);color:#fff;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;}}
.sub{{font-size:12px;opacity:.92;margin-top:5px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.12);color:#fff;padding:7px 12px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn:hover{{background:rgba(255,255,255,.24);}}
.btn-primary{{background:#ffffff;color:#0b2952;border-color:#ffffff;font-weight:700;}}
.btn-mini{{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:4px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini:hover{{background:var(--navy);color:#fff;border-color:var(--navy);}}
.wrap{{max-width:1380px;margin:0 auto;padding:18px 20px 44px;display:flex;flex-direction:column;gap:16px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;}}
.kpi{{background:var(--card);border:1px solid var(--border);border-top:3px solid var(--navy);border-radius:10px;padding:13px 15px;}}
.kpi.kpi-risk{{border-top-color:#dc2626;}} .kpi.kpi-ok{{border-top-color:#16a34a;}} .kpi.kpi-warn{{border-top-color:#d97706;}}
.kpi .label{{font-size:12px;color:var(--muted);font-weight:600;}}
.kpi .val{{font-size:20px;font-weight:800;color:var(--navy);margin:4px 0;font-variant-numeric:tabular-nums;}}
.kpi.kpi-risk .val{{color:#b91c1c;}} .kpi.kpi-ok .val{{color:#15803d;}} .kpi.kpi-warn .val{{color:#b45309;}}
body.theme-dark .kpi .val{{color:var(--accent);}}
.kpi .hint{{font-size:11.5px;color:var(--muted);line-height:1.45;}}
.chart-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;}}
@media (max-width:920px){{.chart-grid{{grid-template-columns:1fr;}}}}
.chart-card,.card{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:16px 18px;scroll-margin-top:56px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:8px;border-bottom:2px solid var(--border);padding-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-sub{{font-size:11.5px;color:var(--muted);margin:-2px 0 8px;}}
.chart-canvas{{width:100%;height:300px;}}
.card-head-row{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar input[type="search"],.filter-bar select{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12.5px;}}
.filter-bar input[type="search"]{{min-width:240px;}}
.cnt-pill{{font-size:11.5px;color:var(--muted);margin-left:auto;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}}
th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;font-weight:600;white-space:nowrap;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
tbody tr:nth-child(even){{background:rgba(148,163,184,.05);}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;white-space:nowrap;}}
.pill-green,.pill-ok{{display:inline-block;padding:2px 9px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-yellow,.pill-warn{{display:inline-block;padding:2px 9px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-red,.pill-risk{{display:inline-block;padding:2px 9px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-slate{{display:inline-block;padding:2px 9px;border-radius:999px;background:#f1f5f9;color:#475569;font-size:11px;font-weight:600;white-space:nowrap;}}
.exec-card.tone-risk{{border-left-color:#dc2626;}}
.exec-card.tone-risk .exec-tag{{background:#fee2e2;color:#b91c1c;}}
.row-extra{{display:none;}}tr.row-extra[data-expanded="1"],tr.row-extra[data-open="1"]{{display:table-row;}}
.num-col{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600;white-space:nowrap;}}
{V2_ENHANCE_CSS}
@media print{{
  .row-extra{{display:table-row !important;}}
  .btn-mini{{display:none !important;}}
  .chart-grid{{grid-template-columns:repeat(2,minmax(0,1fr)) !important;gap:10px !important;}}
  .chart-frame{{height:245px !important;}}
}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <div class="topbar-title-row">
      <h1>{_esc(subject_name)} · {_esc(title)}</h1>
      <span class="hero-pill">{_esc(hero_pill)}</span>
    </div>
    <div class="sub">{_esc(hero_sub)}</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">深浅切换</button>
    <button class="btn btn-primary" onclick="window.print()">打印 / 导出 PDF</button>
  </div>
</header>
{nav_html}
<main class="wrap">
{body_html}
<footer class="v2-print-footer">{_esc(subject_name)} · {_esc(title)} · 生成时间 {_esc(gen_date)}</footer>
</main>
<script>{vendor_js}</script>
<script>{_INTERACTIVE_JS}</script>
</body>
</html>"""
    if 'class="chart-canvas"' in doc:
        return embed_static_charts(doc, vendor_path)
    return doc


# --------------------------------------------------------------------------- #
# 1. HTML Renderers (`dual`, `compare`, `contagion`)
# --------------------------------------------------------------------------- #

def render_dual_cockpit_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("risk_dual_scenario") or {}
    dual = payload.get("risk_dual_track") or {}
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}
    sname = str(m.get("subject_name") or (payload.get("subject") or {}).get("enterprise") or "目标企业")
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "当前与历史风险双轨核心研判"))

    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_head_html("01", "口径与边界", "明确 12 个月窗口切分规则、移出状态判定及模型评分校核口径", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_head_html("02", "数据问题发现以及处理方式", sanitize_scope_copy((m.get("data_hygiene") or {}).get("summary_text") or ""), "时效切分 · 自动净化")
        + _hygiene_html(m.get("data_hygiene") or {})
        + '</section>'
    )

    # 03 Dual-track KPIs + Dual-Track Card + 4 Charts
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi {"kpi-warn" if m.get("score_deviation") else ""}"><div class="label">风险模型评分（原值）</div><div class="val">{_esc(kpis.get("score_display", "-"))}</div><div class="hint">{"提示：高分与近12月新增执行背离" if m.get("score_deviation") else _esc(m.get("upstream_note", "模型原值参考"))}</div></div>'
        f'<div class="kpi {"kpi-risk" if kpis.get("current_items_count") else "kpi-ok"}"><div class="label">当前存续 / 近12月风险项</div><div class="val">{kpis.get("current_items_count", 0)} 项（{kpis.get("current_events_count", 0)} 条）</div><div class="hint">切分点：{_esc(m.get("cutoff_date", "-"))} ｜ 优先核验</div></div>'
        f'<div class="kpi {"kpi-risk" if kpis.get("current_enforcement") else "kpi-ok"}"><div class="label">被执行人双轨拆分</div><div class="val">近12月 {kpis.get("current_enforcement", 0)} / 历史 {kpis.get("historical_enforcement", 0)}</div><div class="hint">累计披露 {kpis.get("total_enforcement", 0)} 条 ｜ 失信 {kpis.get("dishonest_count", 0)} / 限高 {kpis.get("limited_count", 0)}</div></div>'
        f'<div class="kpi"><div class="label">历史已结 / 12个月前风险</div><div class="val">{kpis.get("historical_items_count", 0)} 项（{kpis.get("historical_events_count", 0)} 条）</div><div class="hint">已过12月窗口或已移出，仅作背景参考</div></div>'
        '</div>'
    )
    dual_card_html = risk_time_split.render_risk_dual_track_html(dual)
    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card("按年统计的近期与历史司法记录", "按事件日期/案号年份统计当前存续/近12月（红）与历史已结（灰）", charts.get("yearly_dual_bar") or {})
        + _chart_card("各风险维度当前 vs 历史对比", "按风险类型分别统计当前存续、近12个月新增及历史记录", charts.get("dim_dual_bar") or {})
        + _chart_card("7 类司法阶段独立计次（不跨类相加）", "开庭/立案/公告/文书/执行/限高/失信独立口径", charts.get("litigation_bar") or {})
        + _chart_card("已采风控明细事件结构分布", "按事件类别聚合构成比例", charts.get("cat_pie") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-dual">'
        + _sec_head_html("03", "风险时效分层全景与可视化时间轴", f"窗口切分点：{m.get('cutoff_date', '-')} ｜ 综合定性：{m.get('verdict', '-')}", "当前存续 · 历史已结双轨")
        + kpi_html
        + dual_card_html
        + charts_html
        + '</section>'
    )

    # 04 Current Active / Recent-12m Register + Historical Register (strictly separated tables!)
    cur_evs = list(m.get("current_events") or [])
    hist_evs = list(m.get("historical_events") or [])
    cur_lim, hist_lim = 20, 20

    def _ev_rows(evs: Sequence[Mapping[str, Any]], lim: int, badge_cls: str, empty_msg: str) -> str:
        if not evs:
            return f'<tr class="empty-row"><td colspan="7" style="color:var(--muted);">{_esc(empty_msg)}</td></tr>'
        out_r: List[str] = []
        for idx, e in enumerate(evs):
            ec = ' class="row-extra"' if idx >= lim else ""
            out_r.append(
                f'<tr{ec}><td style="white-space:nowrap;"><code>{_esc(e.get("date"))}</code></td>'
                f'<td><span class="{badge_cls}">{_esc(e.get("recency_bucket"))}</span></td>'
                f'<td><span class="badge">{_esc(e.get("category"))}</span></td>'
                f'<td><strong>{_esc(e.get("severity"))}</strong></td>'
                f'<td>{_esc(e.get("case_no"))}</td>'
                f'<td>{_esc(e.get("authority"))}</td>'
                f'<td>{_esc(e.get("title"))}<div style="font-size:11px;color:var(--muted);">{_esc(e.get("detail"))}</div></td></tr>'
            )
        return "".join(out_r)

    cur_btn = f'<button class="btn-mini" data-open="0" data-total="{len(cur_evs)}" data-limit="{cur_lim}" onclick="toggleFoldRows(\'curBody\',this)">展开全部 {len(cur_evs)} 条</button>' if len(cur_evs) > cur_lim else ""
    hist_btn = f'<button class="btn-mini" data-open="0" data-total="{len(hist_evs)}" data-limit="{hist_lim}" onclick="toggleFoldRows(\'histBody\',this)">展开全部 {len(hist_evs)} 条</button>' if len(hist_evs) > hist_lim else ""
    cur_cats = sorted({str(e.get("category") or "") for e in cur_evs if e.get("category")})
    hist_cats = sorted({str(e.get("category") or "") for e in hist_evs if e.get("category")})

    blocks.append(
        '<section class="card" id="sec-current">'
        + _sec_head_html("04", f"当前存续 / 近12个月新增风险明细清单（共 {len(cur_evs)} 条 · 优先核验）", "仅展示未移出存续项及切分点之后新增的涉诉、执行、处罚与公告记录", "优先清查")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{cur_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'curTable\',\'当前存续风险明细_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="curFilter" type="search" placeholder="筛选案号、法院、案由或主题..." oninput="filterTableRows(\'curFilter\',\'curBody\',\'curCatSel\',2)">'
        + '<select id="curCatSel" onchange="filterTableRows(\'curFilter\',\'curBody\',\'curCatSel\',2)"><option value="">全部类别</option>'
        + "".join(f'<option value="{_esc(c)}">{_esc(c)}</option>' for c in cur_cats)
        + f'</select><span class="cnt-pill" id="curBody_cnt">当前显示 {min(len(cur_evs), cur_lim)} 条</span></div>'
        + '<div style="overflow-x:auto;"><table id="curTable"><thead><tr><th>日期</th><th>时效分层</th><th>风险类别</th><th>级别</th><th>案号/文号</th><th>法院/机关</th><th>主题与详情</th></tr></thead>'
        + f'<tbody id="curBody">{_ev_rows(cur_evs, cur_lim, "pill-red", "当前存续及近12个月内未检出新增实质风险记录。")}</tbody></table></div>'
        + '</section>'
    )

    blocks.append(
        '<section class="card" id="sec-historical">'
        + _sec_head_html("05", f"历史已结 / 12个月前风险背景台账（共 {len(hist_evs)} 条 · 背景参考）", "已超出近12个月观察窗口或已移出名录的历史记录，与当前风险严格隔离", "历史背景")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{hist_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'histTable\',\'历史风险背景台账_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="histFilter" type="search" placeholder="筛选历史案号、法院或主题..." oninput="filterTableRows(\'histFilter\',\'histBody\',\'histCatSel\',2)">'
        + '<select id="histCatSel" onchange="filterTableRows(\'histFilter\',\'histBody\',\'histCatSel\',2)"><option value="">全部类别</option>'
        + "".join(f'<option value="{_esc(c)}">{_esc(c)}</option>' for c in hist_cats)
        + f'</select><span class="cnt-pill" id="histBody_cnt">当前显示 {min(len(hist_evs), hist_lim)} 条</span></div>'
        + '<div style="overflow-x:auto;"><table id="histTable"><thead><tr><th>日期</th><th>时效分层</th><th>风险类别</th><th>级别</th><th>案号/文号</th><th>法院/机关</th><th>主题与详情</th></tr></thead>'
        + f'<tbody id="histBody">{_ev_rows(hist_evs, hist_lim, "pill-slate", "未检出12个月前历史风险记录。")}</tbody></table></div>'
        + '</section>'
    )

    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_head_html("注释", "指标口径与专业术语注释", "统一解释风险双轨切分、评分背离校核与司法分列计次约定", "术语注释")
        + _glossary_html(_SCENARIO_GLOSSARY["dual"])
        + '</section>'
    )

    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-dual", "双轨全景与图表"),
        ("#sec-current", "当前存续风险"),
        ("#sec-historical", "历史背景台账"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="企业当前与历史风险双轨核查看板",
        subject_name=sname,
        hero_sub=f"生成时间：{gen_date} ｜ 模式：{'样例演练' if ds.get('dry_run') else '实时公开数据'} ｜ 窗口切分点：{m.get('cutoff_date', '-')} ｜ 风险模型评分：{kpis.get('score_display', '-')}",
        hero_pill="当前 vs 历史双轨核查",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


def render_compare_cockpit_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("risk_compare_scenario") or {}
    dual = payload.get("risk_dual_track") or {}
    peers: List[Dict[str, Any]] = list(m.get("peers") or [])
    events: List[Dict[str, Any]] = list(m.get("peer_events") or [])
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}
    sname = str(m.get("subject_name") or "交易对手对比")
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "交易对手准入核心研判"))

    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_head_html("01", "口径与边界", "明确准入判断条件规则、12个月时效双轨切分及五维稳健度口径", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_head_html("02", "数据问题发现以及处理方式", sanitize_scope_copy((m.get("data_hygiene") or {}).get("summary_text") or ""), "同口径对齐 · 透明披露")
        + _hygiene_html(m.get("data_hygiene") or {})
        + '</section>'
    )

    # 03 KPI Strip + Green/Yellow/Red Access Matrix + Dual-Track Card + 4 Charts
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">参与准入对标主体</div><div class="val">{kpis.get("peer_count", len(peers))} 家</div><div class="hint">{_esc(sname)}</div></div>'
        f'<div class="kpi {"kpi-risk" if kpis.get("red_count") else ("kpi-warn" if kpis.get("yellow_count") else "kpi-ok")}"><div class="label">准入建议分布</div><div class="val">常规准入 {kpis.get("green_count", 0)} 家、补充核验 {kpis.get("yellow_count", 0)} 家、暂缓准入 {kpis.get("red_count", 0)} 家</div><div class="hint">切分点：{_esc(m.get("cutoff_date", "-"))}</div></div>'
        f'<div class="kpi kpi-ok"><div class="label">综合稳健度排序首位</div><div class="val">{_esc(kpis.get("best_peer", "-"))}</div><div class="hint">五维准入稳健度约 {kpis.get("best_safety_index", 0):.1f} 分（推算）</div></div>'
        f'<div class="kpi"><div class="label">多主体时效风险分层合计</div><div class="val">近12月 {kpis.get("total_current_events", 0)} / 历史 {kpis.get("total_historical_events", 0)}</div><div class="hint">分别列示当前及历史记录</div></div>'
        '</div>'
    )

    def _gate_pill(code: str, label: str) -> str:
        cls = "pill-green" if code == "green" else ("pill-yellow" if code == "yellow" else "pill-red")
        return f'<span class="{cls}">{_esc(label)}</span>'

    peer_tr = "".join(
        f'<tr><td><strong>{_esc(p["name"])}</strong><div style="font-size:11px;color:var(--muted);">资本：{_esc(p["reg_capital"])} ｜ 成立：{_esc(p["found_time"])}</div></td>'
        f'<td>{_gate_pill(p["gate_code"], p["gate_label"])}<div style="font-size:11px;color:var(--muted);margin-top:3px;">{_esc(p["gate_reason"])}</div></td>'
        f'<td class="num-col">{_esc(p["risk_score"])} ({_esc(p["risk_level"])})<div style="font-size:11px;color:var(--muted);">稳健度约 {p["safety_index"]:.1f}</div></td>'
        f'<td class="num-col" style="color:{"#b91c1c" if p["current_enforcement"] else "#15803d"};">近12月 {p["current_enforcement"]} / 历史 {p["historical_enforcement"]}<div style="font-size:11px;color:var(--muted);">最新 {_esc(p["latest_enforcement_date"])}</div></td>'
        f'<td class="num-col">{p["litigation_totals"]["失信被执行人"]} / {p["litigation_totals"]["限制高消费"]}</td>'
        f'<td class="num-col">{p["litigation_totals"]["开庭公告"]} / {p["litigation_totals"]["法院公告"]} / {p["litigation_totals"]["裁判文书"]}</td>'
        f'<td class="num-col">{p["current_event_sum"]} / {p["historical_event_sum"]}</td>'
        f'<td>抵押 {p["mortgage_total"]} · 处罚 {p["penalty_total"]} · 异常 {p["anomaly_total"]}<div style="font-size:11px;color:var(--muted);">负面舆情 {p["news"]["negative"]}/{p["news"]["total"]}（约{p["news"]["neg_pct"]:.2f}%）</div></td></tr>'
        for p in peers
    ) or '<tr class="empty-row"><td colspan="8" style="color:var(--muted);">暂无对标交易对手数据。</td></tr>'

    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card("核心司法暴露横向对比（独立计次）", "开庭/法院公告/裁判文书/被执行/限高失信分列对照", charts.get("judicial_compare_bar") or {})
        + _chart_card("当前存续/近12月 vs 12个月前历史风险对比", "严格区分当前活跃动态与历史已结记录", charts.get("dual_compare_bar") or {})
        + _chart_card("负面舆情、资产抵押与行政合规横向对比", "识别声誉波动、历史抵押与监管处罚差异", charts.get("news_enc_bar") or {})
        + _chart_card("五维交易对手准入稳健度雷达图（推算）", "从信用红线、近12月涉诉、合规、资产与舆情五维综合对标", charts.get("safety_radar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-matrix">'
        + _sec_head_html("03", "交易对手准入矩阵与四维可视化对比", "列出准入建议、近期司法记录与计算评分，供授信及供应商准入参考", "当前与历史风险")
        + kpi_html
        + risk_time_split.render_risk_dual_track_html(dual)
        + '<div class="card-head-row" style="margin-top:14px;"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>交易对手信用与风险准入综合对照表</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'cmpRiskTable\',\'交易对手准入对比_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + '<div style="overflow-x:auto;"><table id="cmpRiskTable"><thead><tr><th>交易对手</th><th>准入结论与依据</th><th>模型评分 / 稳健度</th><th>被执行（近12月/历史）</th><th>失信 / 限高</th><th>开庭 / 公告 / 文书</th><th>双轨事件（近12月/历史）</th><th>抵质押/合规与舆情</th></tr></thead>'
        + f'<tbody>{peer_tr}</tbody></table></div>'
        + charts_html
        + '</section>'
    )

    # 04 Unified Counterparty Event Ledger (filterable by peer & recency)
    ev_lim = 20
    ev_parts: List[str] = []
    for idx, e in enumerate(events):
        ec = ' class="row-extra"' if idx >= ev_lim else ""
        r_cls = "pill-red" if e.get("recency_code") == "current" else ("pill-slate" if e.get("recency_code") == "historical" else "badge")
        ev_parts.append(
            f'<tr{ec}><td><span class="badge">{_esc(e.get("entity"))}</span></td>'
            f'<td style="white-space:nowrap;"><code>{_esc(e.get("date"))}</code></td>'
            f'<td><span class="{r_cls}">{_esc(e.get("recency_bucket"))}</span></td>'
            f'<td><span class="badge">{_esc(e.get("category"))}</span></td>'
            f'<td>{_esc(e.get("case_no"))}</td>'
            f'<td>{_esc(e.get("detail"))}</td></tr>'
        )
    ev_tr = "".join(ev_parts) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">当前对标主体暂无可比风险事件明细。</td></tr>'
    ev_btn = f'<button class="btn-mini" data-open="0" data-total="{len(events)}" data-limit="{ev_lim}" onclick="toggleFoldRows(\'cmpEvBody\',this)">展开全部 {len(events)} 条</button>' if len(events) > ev_lim else ""
    peer_opts = "".join(f'<option value="{_esc(p["short_name"])}">仅看 {_esc(p["short_name"])}</option>' for p in peers)

    blocks.append(
        '<section class="card" id="sec-ledger">'
        + _sec_head_html("04", f"多交易对手风险事件时效分层明细（共 {len(events)} 条）", "支持按交易对手与关键词实时检索，逐笔核验近12个月与历史记录", "事件穿透")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{ev_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'cmpEvTable\',\'交易对手风险事件对比_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="cmpEvFilter" type="search" placeholder="筛选案号、类别、时效或详情..." oninput="filterTableRows(\'cmpEvFilter\',\'cmpEvBody\',\'cmpPeerSel\',0)">'
        + f'<select id="cmpPeerSel" onchange="filterTableRows(\'cmpEvFilter\',\'cmpEvBody\',\'cmpPeerSel\',0)"><option value="">全部交易对手</option>{peer_opts}</select>'
        + f'<span class="cnt-pill" id="cmpEvBody_cnt">当前显示 {min(len(events), ev_lim)} 条</span></div>'
        + '<div style="overflow-x:auto;"><table id="cmpEvTable"><thead><tr><th>交易对手</th><th>日期</th><th>时效分层</th><th>类别</th><th>案号/文号</th><th>详情摘要</th></tr></thead>'
        + f'<tbody id="cmpEvBody">{ev_tr}</tbody></table></div>'
        + '</section>'
    )

    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_head_html("注释", "指标口径与专业术语注释", "统一解释准入条件、五维稳健度及当前/历史执行鉴别规则", "术语注释")
        + _glossary_html(_SCENARIO_GLOSSARY["compare"])
        + '</section>'
    )

    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-matrix", "准入矩阵与图表"),
        ("#sec-ledger", "事件明细对比"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="交易对手信用与风险准入对比看板",
        subject_name=sname,
        hero_sub=f"生成时间：{gen_date} ｜ 模式：{'样例演练' if ds.get('dry_run') else '实时公开数据'} ｜ 对标主体：{'、'.join(m.get('full_names') or [])}",
        hero_pill="准入对比",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


def render_contagion_cockpit_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("risk_contagion_scenario") or {}
    dual = payload.get("risk_dual_track") or {}
    parent = m.get("parent") or {}
    lineage: List[Dict[str, Any]] = list(m.get("parent_lineage") or [])
    subs: List[Dict[str, Any]] = list(m.get("subsidiaries") or [])
    events: List[Dict[str, Any]] = list(m.get("group_events") or [])
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}
    sname = str(m.get("subject_name") or (payload.get("subject") or {}).get("enterprise") or "集团主体")
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "集团股权风险传导核心研判"))

    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_head_html("01", "口径与边界", "明确集团四级股权穿透范围、存续控股子公司排序规则与传导四级分层口径", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_head_html("02", "数据问题发现以及处理方式", sanitize_scope_copy((m.get("data_hygiene") or {}).get("summary_text") or ""), "规模排序 · 评分校核")
        + _hygiene_html(m.get("data_hygiene") or {})
        + '</section>'
    )

    # 03 KPI Strip + Group Dual-Track + 4 Charts
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">对外投资总量 / 核心穿透</div><div class="val">{kpis.get("total_investments", 0)} 家 / Top {kpis.get("scanned_subsidiaries", len(subs))}</div><div class="hint">按控股比例与注册资本优先穿透存续核心子公司</div></div>'
        f'<div class="kpi {"kpi-risk" if kpis.get("p0_count") else ("kpi-warn" if kpis.get("p1_count") else "kpi-ok")}"><div class="label">子公司风险核查结果</div><div class="val">优先核查 {kpis.get("p0_count", 0)} 家、补充核验 {kpis.get("p1_count", 0)} 家</div><div class="hint">仅有历史记录 {kpis.get("p2_count", 0)} 家、未发现相关记录 {kpis.get("p3_count", 0)} 家</div></div>'
        f'<div class="kpi {"kpi-risk" if (kpis.get("sub_total_limited") or kpis.get("sub_total_current_enforcement")) else "kpi-ok"}"><div class="label">下属限高 / 近12月被执行</div><div class="val">{kpis.get("sub_total_limited", 0)} 条 / {kpis.get("sub_total_current_enforcement", 0)} 条</div><div class="hint">下属失信 {kpis.get("sub_total_dishonest", 0)} 条 ｜ 母公司近12月被执行 {parent.get("current_enforcement", 0)} 条</div></div>'
        f'<div class="kpi {"kpi-warn" if kpis.get("score_deviation_count") else ""}"><div class="label">高分与实况背离子公司</div><div class="val">{kpis.get("score_deviation_count", 0)} 家</div><div class="hint">模型获高分/低风险但实质存在限高或近12月被执行</div></div>'
        '</div>'
    )

    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card("母公司与核心子公司近期及历史风险", "当前存续/近12月（红） vs 12个月前历史（灰）暴露对比", charts.get("group_dual_bar") or {})
        + _chart_card("重点涉险子公司司法暴露分列对比", "聚焦被执行人、限高/失信、裁判文书与开庭公告", charts.get("sub_judicial_bar") or {})
        + _chart_card("已核查子公司风险传导分级结构", "需优先核查 / 需补充核验 / 仅有历史记录 / 未发现相关记录", charts.get("tier_pie") or {})
        + _chart_card("核心穿透子公司注册资本规模（亿元）", "按存续控股与注册资本体量锁定集团关键平台", charts.get("sub_capital_bar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-group">'
        + _sec_head_html("03", "集团母子公司风险传导全景与四维图表", f"窗口切分点：{m.get('cutoff_date', '-')} ｜ 母公司评分：{parent.get('risk_score', '-')}（{parent.get('risk_level', '-')}）", "股权穿透 · 双轨传导")
        + kpi_html
        + risk_time_split.render_risk_dual_track_html(dual)
        + charts_html
        + '</section>'
    )

    # 04 Subsidiary Contagion Matrix + Upper Controlling Lineage
    def _tier_pill(code: str, label: str) -> str:
        cls = "pill-red" if code == "p0" else ("pill-yellow" if code == "p1" else ("pill-slate" if code == "p2" else "pill-green"))
        return f'<span class="{cls}">{_esc(label)}</span>'

    dev_badge = ' <span class="pill-warn">高分背离</span>'
    ctrl_badge = '<span class="pill-ok">实控关联节点</span>'

    sub_tr = "".join(
        f'<tr><td><strong>{_esc(s["name"])}</strong><div style="font-size:11px;color:var(--muted);">状态：{_esc(s["oper_status"])} ｜ 成立：{_esc(s["found_time"])}</div></td>'
        f'<td><span class="badge">{_esc(s["relation"])}</span><div style="font-size:11px;color:var(--muted);">持股 {_esc(s["ratio"])}</div></td>'
        f'<td class="num-col">{_esc(s["reg_capital_display"])}</td>'
        f'<td>{_tier_pill(s["tier_code"], s["tier_label"])}{dev_badge if s.get("score_deviation") else ""}</td>'
        f'<td class="num-col">{_esc(s["risk_score"])} ({_esc(s["risk_level"])})</td>'
        f'<td class="num-col" style="color:{"#b91c1c" if s["current_enforcement"] else "#15803d"};">近12月 {s["current_enforcement"]} / 历史 {s["historical_enforcement"]}<div style="font-size:11px;color:var(--muted);">累计 {s["litigation_totals"]["被执行人"]} 条</div></td>'
        f'<td class="num-col">{s["litigation_totals"]["失信被执行人"]} / {s["litigation_totals"]["限制高消费"]}</td>'
        f'<td>{_esc(s["risk_flags"])}<div style="font-size:11px;color:var(--muted);">近12月最新：{_esc(s["latest_current_date"])}</div></td></tr>'
        for s in subs
    ) or '<tr class="empty-row"><td colspan="8" style="color:var(--muted);">暂无穿透子公司记录。</td></tr>'

    lin_tr = "".join(
        f'<tr><td><strong>{_esc(l["name"])}</strong></td><td><span class="badge">{_esc(l["level"])}</span></td>'
        f'<td>{_esc(l.get("ratio", "-"))}</td><td>{ctrl_badge if l.get("is_controller") else "上层法人股东"}</td></tr>'
        for l in lineage
    ) or '<tr class="empty-row"><td colspan="4" style="color:var(--muted);">四级股权图谱未披露更多上层法人股东。</td></tr>'

    blocks.append(
        '<section class="card" id="sec-subs">'
        + _sec_head_html("04", f"核心子公司双轨风险传导明细矩阵（Top {len(subs)} 存续控股平台）", "逐家对比持股比例、注册资本、模型评分、近12月新增执行与限高红线", "穿透核查表")
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>核心子公司风险传导分级表</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'subRiskTable\',\'子公司风险传导_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + '<div style="overflow-x:auto;"><table id="subRiskTable"><thead><tr><th>子公司名称</th><th>控股关系/比例</th><th>注册资本</th><th>传导分级</th><th>模型评分</th><th>被执行（近12月/历史）</th><th>失信 / 限高</th><th>司法暴露与最新时间</th></tr></thead>'
        + f'<tbody>{sub_tr}</tbody></table></div>'
        + '<div class="card-head-row" style="margin-top:16px;"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>上层法人控股谱系（四级股权穿透）</span></div></div>'
        + f'<div style="overflow-x:auto;"><table><thead><tr><th>上层法人股东名称</th><th>股权层级</th><th>持股比例</th><th>控制属性</th></tr></thead><tbody>{lin_tr}</tbody></table></div>'
        + '</section>'
    )

    # 05 Group Unified Event Ledger (Parent + Risky Subsidiaries)
    ev_lim = 20
    ev_parts: List[str] = []
    for idx, e in enumerate(events):
        ec = ' class="row-extra"' if idx >= ev_lim else ""
        r_cls = "pill-red" if e.get("recency_code") == "current" else ("pill-slate" if e.get("recency_code") == "historical" else "badge")
        ev_parts.append(
            f'<tr{ec}><td><strong>{_esc(e.get("entity"))}</strong><div style="font-size:11px;color:var(--muted);">{_esc(e.get("relation"))}</div></td>'
            f'<td style="white-space:nowrap;"><code>{_esc(e.get("date"))}</code></td>'
            f'<td><span class="{r_cls}">{_esc(e.get("recency_bucket"))}</span></td>'
            f'<td><span class="badge">{_esc(e.get("category"))}</span></td>'
            f'<td>{_esc(e.get("case_no"))}</td>'
            f'<td>{_esc(e.get("detail"))}</td></tr>'
        )
    ev_tr = "".join(ev_parts) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">暂无集团风险事件明细。</td></tr>'
    ev_btn = f'<button class="btn-mini" data-open="0" data-total="{len(events)}" data-limit="{ev_lim}" onclick="toggleFoldRows(\'grpEvBody\',this)">展开全部 {len(events)} 条</button>' if len(events) > ev_lim else ""
    ent_names = sorted({str(e.get("entity") or "") for e in events if e.get("entity")})
    ent_opts = "".join(f'<option value="{_esc(n)}">仅看 {_esc(n)}</option>' for n in ent_names)

    blocks.append(
        '<section class="card" id="sec-events">'
        + _sec_head_html("05", f"集团母子公司风险事件合并时间轴（共 {len(events)} 条）", "聚合母公司与涉险核心子公司近期及历史风险事件，支持按主体筛选与 CSV 导出", "联动台账")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{ev_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'grpEvTable\',\'集团风险事件时间轴_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="grpEvFilter" type="search" placeholder="筛选企业名、案号、类别或时效..." oninput="filterTableRows(\'grpEvFilter\',\'grpEvBody\',\'grpEntSel\',0)">'
        + f'<select id="grpEntSel" onchange="filterTableRows(\'grpEvFilter\',\'grpEvBody\',\'grpEntSel\',0)"><option value="">全部集团主体</option>{ent_opts}</select>'
        + f'<span class="cnt-pill" id="grpEvBody_cnt">当前显示 {min(len(events), ev_lim)} 条</span></div>'
        + '<div style="overflow-x:auto;"><table id="grpEvTable"><thead><tr><th>所属主体 / 关系</th><th>日期</th><th>时效分层</th><th>类别</th><th>案号/文号</th><th>详情摘要</th></tr></thead>'
        + f'<tbody id="grpEvBody">{ev_tr}</tbody></table></div>'
        + '</section>'
    )

    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_head_html("注释", "指标口径与专业术语注释", "统一解释四级股权穿透、传导四级分层与高分背离校核逻辑", "术语注释")
        + _glossary_html(_SCENARIO_GLOSSARY["contagion"])
        + '</section>'
    )

    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-group", "传导全景与图表"),
        ("#sec-subs", "子公司穿透表"),
        ("#sec-events", "集团事件时间轴"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="集团股权穿透与风险传导看板",
        subject_name=sname,
        hero_sub=f"生成时间：{gen_date} ｜ 模式：{'样例演练' if ds.get('dry_run') else '实时公开数据'} ｜ 穿透核心子公司 Top {len(subs)} / 对外投资 {kpis.get('total_investments', 0)} 家",
        hero_pill="集团股权风险传导",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


# --------------------------------------------------------------------------- #
# 2. Excel Workbook Renderers (`dual`, `compare`, `contagion`)
# --------------------------------------------------------------------------- #

_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_SUB_FILL = PatternFill("solid", fgColor="FF1E4E79")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_RED_FILL = PatternFill("solid", fgColor="FFFEE2E2")
_AMBER_FILL = PatternFill("solid", fgColor="FFFEF3C7")
_GREEN_FILL = PatternFill("solid", fgColor="FFDCFCE7")
_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0B3768")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")
_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _safe_xl(val: Any) -> Any:
    if isinstance(val, str):
        v = sanitize_scope_copy(val)
        if len(v) > 1 and v[0] in ("=", "+", "-", "@"):
            return "'" + v
        return v
    return val


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _lines(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _xl_banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    c1 = ws.cell(1, 1, _safe_xl(title))
    c1.font = _TITLE_FONT
    c1.alignment = Alignment(vertical="center")
    c2 = ws.cell(2, 1, _safe_xl(subtitle))
    c2.font = _MUTED_FONT
    c2.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 24
    return 4


def _xl_table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: Optional[set[int]] = None,
    center_cols: Optional[set[int]] = None,
    sev_col: Optional[int] = None,
    header_fill: Any = None,
) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 26
    hfill = header_fill or _NAVY_FILL
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = hfill
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, "当前未检出公开披露记录。")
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
            cell = ws.cell(cur, c_i, _safe_xl(val) if val not in (None, "") else "-")
            txt = str(cell.value)
            if sev_col == c_i:
                if any(k in txt for k in ("暂缓准入", "需优先核查", "红灯", "P0", "红线", "高危", "高关注", "当前存续")):
                    cell.fill = _RED_FILL
                    cell.font = _BOLD_FONT
                elif any(k in txt for k in ("补充核验", "黄灯", "P1", "预警", "中关注", "活跃")):
                    cell.fill = _AMBER_FILL
                    cell.font = _BOLD_FONT
                elif any(k in txt for k in ("按常规流程准入", "未发现相关记录", "绿灯", "P3", "清洁")):
                    cell.fill = _GREEN_FILL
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


def _append_caliber_sheet(
    wb: Workbook,
    *,
    subject_name: str,
    caliber_formal: Mapping[str, Any],
    hygiene: Mapping[str, Any],
    glossary: Sequence[Tuple[str, str]],
) -> None:
    ws = wb.create_sheet("口径与术语注释")
    r = _xl_banner(ws, 3, f"{subject_name} · 口径与边界及专业术语注释", "公开数据来源、边界说明与指标定义。")
    r = _xl_table(
        ws, r,
        ["口径项目", "详细说明"],
        [
            ["数据范围", caliber_formal.get("data_scope") or "-"],
            ["参考依据", caliber_formal.get("reference_basis") or "-"],
            ["需要注意的点", caliber_formal.get("attention_text") or "-"],
        ],
        [24, 96],
        wrap_cols={2},
    )
    ws.cell(r, 1, "指标口径与专业术语注释").font = _SEC_FONT
    r += 1
    _xl_table(ws, r, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in glossary], [28, 92], wrap_cols={2})
    ws.freeze_panes = "A5"


def build_dual_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    m = (payload.get("core_analysis") or {}).get("risk_dual_scenario") or {}
    sname = str(m.get("subject_name") or "目标企业")
    wb = Workbook()

    # Sheet 1: 双轨总览与时效分层
    ws1 = wb.active
    ws1.title = "双轨总览与时效分层"
    r = _xl_banner(ws1, 7, f"{sname} · 近期与历史风险核查总览", f"窗口切分点：{m.get('cutoff_date', '-')} ｜ 综合定性：{m.get('verdict', '-')}")
    ws1.cell(r, 1, "一、核心研判结论").font = _SEC_FONT
    r += 1
    r = _xl_table(ws1, r, ["研判维度", "结论标题", "依据与行动建议"], [[x.get("tag"), x.get("title"), x.get("body")] for x in (m.get("executive_highlights") or [])], [22, 30, 68], wrap_cols={2, 3})
    ws1.cell(r, 1, "二、分维度当前存续/近 12 个月及历史记录已结对照表").font = _SEC_FONT
    r += 1
    d_rows = [[x.get("dimension"), x.get("total", 0), x.get("current", 0), x.get("historical", 0), x.get("latest_current"), x.get("latest_historical"), x.get("status")] for x in (m.get("dimension_rows") or [])]
    r = _xl_table(ws1, r, ["风险维度", "披露总量", "当前存续/近12月", "12月前历史", "近12月最新", "历史最新", "时效研判"], d_rows, [22, 14, 16, 16, 16, 16, 22], center_cols={2, 3, 4, 5, 6}, sev_col=7, header_fill=_SUB_FILL)
    ws1.cell(r, 1, "三、7 类司法维度独立统计（禁止跨类累加）").font = _SEC_FONT
    r += 1
    l_rows = [[c.get("category"), c.get("count_display"), c.get("note")] for c in (m.get("litigation_cats") or [])]
    _xl_table(ws1, r, ["司法类别", "公开记录数", "独立口径说明"], l_rows, [22, 16, 80], wrap_cols={3}, center_cols={2})
    ws1.freeze_panes = "A5"

    # Sheet 2: 当前存续与近12月风险明细
    ws2 = wb.create_sheet("当前存续与近12月明细")
    r = _xl_banner(ws2, 7, f"{sname} · 当前存续及近12个月新增风险明细（优先核验）", f"切分点 {m.get('cutoff_date', '-')} 以来新增记录及未移出存续项。")
    c_rows = [[e.get("date"), e.get("recency_bucket"), e.get("category"), e.get("severity"), e.get("case_no"), e.get("authority"), f"{e.get('title')}｜{e.get('detail')}"] for e in (m.get("current_events") or [])]
    _xl_table(ws2, r, ["日期", "时效分层", "类别", "严重级别", "案号/文号", "法院/机关", "主题与详情"], c_rows, [14, 18, 14, 14, 24, 24, 40], wrap_cols={5, 6, 7}, center_cols={1, 2, 3, 4}, sev_col=2)
    ws2.freeze_panes = "A5"

    # Sheet 3: 历史已结风险背景台账
    ws3 = wb.create_sheet("历史已结风险台账")
    r = _xl_banner(ws3, 7, f"{sname} · 12个月前及已移出历史风险背景台账", "与当前活跃风险隔离展示，仅作长期履约背景参考。")
    h_rows = [[e.get("date"), e.get("recency_bucket"), e.get("category"), e.get("severity"), e.get("case_no"), e.get("authority"), f"{e.get('title')}｜{e.get('detail')}"] for e in (m.get("historical_events") or [])]
    _xl_table(ws3, r, ["日期", "时效分层", "类别", "严重级别", "案号/文号", "法院/机关", "主题与详情"], h_rows, [14, 18, 14, 14, 24, 24, 40], wrap_cols={5, 6, 7}, center_cols={1, 2, 3, 4})
    ws3.freeze_panes = "A5"

    # Sheet 4: 年度双轨趋势与关联核查
    ws4 = wb.create_sheet("年度双轨趋势与核查")
    r = _xl_banner(ws4, 6, f"{sname} · 年度风险双轨分布与关联核查", "按年份对比近12月与历史事件数量。")
    y_rows = [[y.get("year"), y.get("current", 0), y.get("historical", 0), y.get("total", 0)] for y in (m.get("yearly_series") or [])]
    r = _xl_table(ws4, r, ["年份", "当前存续/近12月", "12个月前历史", "年度合计"], y_rows, [14, 18, 18, 16], center_cols={1, 2, 3, 4})
    affs = (m.get("forensics") or {}).get("affiliate_contagion") or []
    if affs:
        ws4.cell(r, 1, "核心关联方风险传导参考").font = _SEC_FONT
        r += 1
        a_rows = [[a.get("name"), a.get("relation"), a.get("ratio"), f"{a.get('risk_score')}/{a.get('risk_level')}", a.get("severity"), a.get("risk_flags")] for a in affs]
        _xl_table(ws4, r, ["关联主体", "关系", "比例", "评分/等级", "关注级", "风险暴露详情"], a_rows, [28, 16, 12, 16, 14, 44], wrap_cols={1, 6}, center_cols={2, 3, 4, 5}, sev_col=5, header_fill=_SUB_FILL)
    ws4.freeze_panes = "A5"

    _append_caliber_sheet(wb, subject_name=sname, caliber_formal=m.get("caliber_formal") or {}, hygiene=m.get("data_hygiene") or {}, glossary=_SCENARIO_GLOSSARY["dual"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def build_compare_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    m = (payload.get("core_analysis") or {}).get("risk_compare_scenario") or {}
    peers = list(m.get("peers") or [])
    events = list(m.get("peer_events") or [])
    sname = str(m.get("subject_name") or "交易对手对比")
    wb = Workbook()

    # Sheet 1: 准入红黄绿矩阵与综合研判
    ws1 = wb.active
    ws1.title = "交易对手准入对比"
    r = _xl_banner(ws1, 8, f"{sname} · 交易对手信用与准入建议对比", f"切分点：{m.get('cutoff_date', '-')} ｜ 严格区分当前存续/近12月风险与历史记录。")
    p_rows = [
        [p["name"], p["gate_label"], f"约 {p['safety_index']:.1f}", f"{p['risk_score']} ({p['risk_level']})", p["current_enforcement"], p["historical_enforcement"], f"{p['litigation_totals']['失信被执行人']}/{p['litigation_totals']['限制高消费']}", p["gate_reason"]]
        for p in peers
    ]
    r = _xl_table(ws1, r, ["交易对手", "准入结论", "稳健度(推算)", "模型评分", "近12月被执行", "历史被执行", "失信/限高", "准入依据"], p_rows, [30, 18, 14, 16, 14, 14, 14, 44], wrap_cols={1, 8}, center_cols={2, 3, 4, 5, 6, 7}, sev_col=2)
    ws1.cell(r, 1, "核心准入研判结论").font = _SEC_FONT
    r += 1
    _xl_table(ws1, r, ["研判维度", "结论标题", "依据与操作建议"], [[x.get("tag"), x.get("title"), x.get("body")] for x in (m.get("executive_highlights") or [])], [22, 30, 76], wrap_cols={2, 3}, header_fill=_SUB_FILL)
    ws1.freeze_panes = "A5"

    # Sheet 2: 七类司法与时效分层对照
    ws2 = wb.create_sheet("七类司法与时效分层对照")
    r = _xl_banner(ws2, 10, f"{sname} · 七类司法独立计次与双轨时效分层横向对照", "七类司法阶段严格分列对比，严禁跨类累加。")
    j_rows = [
        [
            p["name"], p["litigation_totals"]["开庭公告"], p["litigation_totals"]["立案公告"],
            p["litigation_totals"]["法院公告"], p["litigation_totals"]["裁判文书"], p["litigation_totals"]["被执行人"],
            p["litigation_totals"]["限制高消费"], p["litigation_totals"]["失信被执行人"],
            p["current_event_sum"], p["historical_event_sum"],
        ]
        for p in peers
    ]
    _xl_table(ws2, r, ["交易对手", "开庭公告", "立案公告", "法院公告", "裁判文书", "被执行人", "限制高消费", "失信被执行", "近12月风险事件", "12月前历史事件"], j_rows, [30, 12, 12, 12, 12, 12, 12, 12, 15, 15], center_cols=set(range(2, 11)))
    ws2.freeze_panes = "A5"

    # Sheet 3: 舆情与抵质押合规对照
    ws3 = wb.create_sheet("舆情与抵质押合规对照")
    r = _xl_banner(ws3, 9, f"{sname} · 行政合规、资产抵质押与全网舆情情感横向对照", "结合声誉波动与抵押记录识别隐性流动性压力。")
    c_rows = [
        [p["name"], p["penalty_total"], p["anomaly_total"], p["serious_total"], p["tax_total"], p["bankruptcy_total"], p["mortgage_total"], p["ip_pledge_total"], f"负面 {p['news']['negative']} / 总 {p['news']['total']}（约 {p['news']['neg_pct']:.2f}%）"]
        for p in peers
    ]
    _xl_table(ws3, r, ["交易对手", "行政处罚", "经营异常", "严重违法", "欠税公告", "破产重整", "动产抵押", "知产出质", "全网舆情情感统计"], c_rows, [30, 12, 12, 12, 12, 12, 12, 12, 34], center_cols={2, 3, 4, 5, 6, 7, 8})
    ws3.freeze_panes = "A5"

    # Sheet 4: 多主体风险事件明细对比
    ws4 = wb.create_sheet("多主体风险事件明细")
    r = _xl_banner(ws4, 6, f"{sname} · 多交易对手近期与历史风险事件合并明细", "按近12个月优先排序，便于法务逐案核验。")
    e_rows = [[e.get("entity_full"), e.get("date"), e.get("recency_bucket"), e.get("category"), e.get("case_no"), e.get("detail")] for e in events]
    _xl_table(ws4, r, ["交易对手", "日期", "时效分层", "类别", "案号/文号", "详情摘要"], e_rows, [28, 14, 18, 14, 24, 42], wrap_cols={1, 5, 6}, center_cols={2, 3, 4}, sev_col=3)
    ws4.freeze_panes = "A5"

    _append_caliber_sheet(wb, subject_name=sname, caliber_formal=m.get("caliber_formal") or {}, hygiene=m.get("data_hygiene") or {}, glossary=_SCENARIO_GLOSSARY["compare"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def build_contagion_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    m = (payload.get("core_analysis") or {}).get("risk_contagion_scenario") or {}
    parent = m.get("parent") or {}
    subs = list(m.get("subsidiaries") or [])
    lineage = list(m.get("parent_lineage") or [])
    events = list(m.get("group_events") or [])
    sname = str(m.get("subject_name") or "集团主体")
    wb = Workbook()

    # Sheet 1: 集团母子公司传导总览
    ws1 = wb.active
    ws1.title = "集团母子公司传导总览"
    r = _xl_banner(ws1, 8, f"{sname} · 集团股权穿透与风险传导总览", f"对外投资全量 {m.get('total_investments', 0)} 家 · 核心穿透前 {len(subs)} 家存续控股子公司 · 切分点 {m.get('cutoff_date', '-')}")
    ws1.cell(r, 1, "一、核心传导研判结论").font = _SEC_FONT
    r += 1
    r = _xl_table(ws1, r, ["研判维度", "结论标题", "依据与隔离风控建议"], [[x.get("tag"), x.get("title"), x.get("body")] for x in (m.get("executive_highlights") or [])], [22, 30, 76], wrap_cols={2, 3})
    ws1.cell(r, 1, "二、母公司及核心子公司双轨传导汇总").font = _SEC_FONT
    r += 1
    p_lt = parent.get("litigation_totals") or {}
    sum_rows = [
        [parent.get("name"), "母公司（主体）", "-", "-", f"{parent.get('risk_score')} ({parent.get('risk_level')})", parent.get("current_enforcement", 0), parent.get("historical_enforcement", 0), f"失信 {p_lt.get('失信被执行人', 0)} / 限高 {p_lt.get('限制高消费', 0)} / 开庭 {p_lt.get('开庭公告', 0)}"]
    ] + [
        [s["name"], f"{s['relation']} ({s['ratio']})", s["reg_capital_display"], s["tier_label"], f"{s['risk_score']} ({s['risk_level']})", s["current_enforcement"], s["historical_enforcement"], s["risk_flags"]]
        for s in subs
    ]
    _xl_table(ws1, r, ["主体名称", "关系与比例", "注册资本", "传导分级", "模型评分", "近12月被执行", "历史被执行", "司法与执行暴露详情"], sum_rows, [30, 20, 14, 16, 16, 14, 14, 42], wrap_cols={1, 8}, center_cols={2, 3, 4, 5, 6, 7}, sev_col=4, header_fill=_SUB_FILL)
    ws1.freeze_panes = "A5"

    # Sheet 2: 核心子公司双轨明细矩阵
    ws2 = wb.create_sheet("子公司双轨明细矩阵")
    r = _xl_banner(ws2, 10, f"{sname} · 核心子公司 7 类司法与双轨时效明细", "标注国资高分背离子公司与近12个月最新暴露日期。")
    d_rows = [
        [
            s["name"], s["ratio"], s["reg_capital_display"], s["tier_label"],
            "是（评分与明细背离）" if s.get("score_deviation") else "否",
            s["litigation_totals"]["被执行人"], s["litigation_totals"]["限制高消费"], s["litigation_totals"]["失信被执行人"],
            s["current_event_sum"], s["historical_event_sum"],
        ]
        for s in subs
    ]
    _xl_table(ws2, r, ["子公司名称", "持股比例", "注册资本", "传导分级", "高分背离", "累计被执行", "限高", "失信", "近12月风险事件", "12月前历史事件"], d_rows, [30, 12, 14, 16, 18, 12, 10, 10, 14, 14], center_cols={2, 3, 4, 5, 6, 7, 8, 9, 10}, sev_col=4)
    ws2.freeze_panes = "A5"

    # Sheet 3: 上层控股谱系与母公司舆情
    ws3 = wb.create_sheet("控股谱系与母公司舆情")
    r = _xl_banner(ws3, 4, f"{sname} · 上层法人控股谱系与母公司负面舆情印证", "结合四级股权向上穿透与全网负面报道核验声誉压力。")
    ws3.cell(r, 1, "一、上层法人股东与实控谱系").font = _SEC_FONT
    r += 1
    l_rows = [[x["name"], x["level"], x.get("ratio", "-"), "实控关联节点" if x.get("is_controller") else "上层法人股东"] for x in lineage]
    r = _xl_table(ws3, r, ["上层法人股东名称", "股权层级", "持股比例", "控制属性"], l_rows, [36, 22, 14, 20], center_cols={2, 3, 4})
    ws3.cell(r, 1, "二、母公司负面舆情重点线索").font = _SEC_FONT
    r += 1
    n_rows = [[x.get("date"), x.get("source"), x.get("title")] for x in (parent.get("negative_news_items") or [])]
    _xl_table(ws3, r, ["发布日期", "媒体来源", "负面舆情标题"], n_rows, [16, 22, 72], wrap_cols={3}, center_cols={1}, header_fill=_SUB_FILL)
    ws3.freeze_panes = "A5"

    # Sheet 4: 集团风险事件合并时间轴
    ws4 = wb.create_sheet("集团风险事件时间轴")
    r = _xl_banner(ws4, 7, f"{sname} · 集团母子公司合并风险事件时间轴", "聚合母公司及涉险核心子公司近12个月与历史风险事件。")
    e_rows = [[e.get("entity_full"), e.get("relation"), e.get("date"), e.get("recency_bucket"), e.get("category"), e.get("case_no"), e.get("detail")] for e in events]
    _xl_table(ws4, r, ["所属主体", "关系", "日期", "时效分层", "类别", "案号/文号", "详情摘要"], e_rows, [28, 18, 14, 18, 14, 24, 38], wrap_cols={1, 6, 7}, center_cols={3, 4, 5}, sev_col=4)
    ws4.freeze_panes = "A5"

    _append_caliber_sheet(wb, subject_name=sname, caliber_formal=m.get("caliber_formal") or {}, hygiene=m.get("data_hygiene") or {}, glossary=_SCENARIO_GLOSSARY["contagion"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 3. Editable Word (.docx) Renderer (`dual`, `compare`, `contagion`)
# --------------------------------------------------------------------------- #

def build_scenario_docx(
    payload: Mapping[str, Any],
    output_path: pathlib.Path,
    *,
    cockpit_html: str,
) -> pathlib.Path:
    mode = resolve_scenario_mode(payload)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    meta = get_scenario_meta(mode)
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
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
    batch: List[Tuple[str, str, int]] = [("cover_bg", _build_cover_bg_svg(meta.get("cover_badge", "RISK AUDIT")), 1240)]
    for cid, _t, svg_s, w_px in labeled_svgs:
        batch.append((cid, svg_s, w_px))
    png_map = _rasterize_svgs_to_png_bytes(batch)

    def _dedup_rows_with_counts(rows: Sequence[Sequence[Any]], count_col: int = -1) -> List[List[str]]:
        """Aggregate exact duplicate table rows and append '（共 N 条）' to count_col so zero byte-identical rows remain."""
        ordered: List[Tuple[str, ...]] = []
        counts: Dict[Tuple[str, ...], int] = {}
        for r in rows:
            tup = tuple(_clean_text(x) for x in r)
            if tup not in counts:
                ordered.append(tup)
                counts[tup] = 1
            else:
                counts[tup] += 1
        out_rows: List[List[str]] = []
        for tup in ordered:
            vals = list(tup)
            n = counts[tup]
            if n > 1 and vals:
                idx_c = count_col if count_col >= 0 else (len(vals) + count_col)
                if 0 <= idx_c < len(vals):
                    base_v = vals[idx_c]
                    vals[idx_c] = f"{base_v}（共 {n} 条）" if base_v != "-" else f"共 {n} 条同类记录"
            out_rows.append(vals)
        return out_rows

    def _pick_deduped_events(
        events: Sequence[Mapping[str, Any]],
        *,
        limit: int = 35,
        entity_order: Optional[Sequence[str]] = None,
    ) -> List[List[str]]:
        """Deduplicate risk events (merging identical rows with counts) and select a balanced Top N prioritizing current/high-severity records."""
        sev_prio = {
            "失信被执行人": 0, "限制高消费": 1, "破产": 2, "破产重整": 2, "被执行人": 3,
            "严重违法": 4, "行政处罚": 5, "欠税公告": 5, "经营异常": 6,
            "裁判文书": 7, "法院公告": 8, "开庭公告": 9, "动产抵押": 10,
        }
        grouped: Dict[Tuple[str, str, str, str, str, str], Dict[str, Any]] = {}
        for ev in events:
            ent = _clean_text(ev.get("entity"))
            rel = _clean_text(ev.get("relation"))
            ent_lbl = f"{ent}（{rel}）" if (rel not in ("-", "", "对标主体") and rel not in ent) else ent
            dt_s = _clean_text(ev.get("date"))
            rec_s = _clean_text(ev.get("recency_bucket"))
            cat_s = _clean_text(ev.get("category"))
            case_s = _clean_text(ev.get("case_no"))
            auth_s = _clean_text(ev.get("authority"))
            det_s = _clean_text(ev.get("detail") or ev.get("title"))
            detail_cell = f"{auth_s}｜{det_s}" if (auth_s != "-" and auth_s not in det_s) else det_s
            key = (ent_lbl, dt_s, rec_s, cat_s, case_s, detail_cell)
            if key not in grouped:
                is_cur = 0 if (ev.get("recency_code") == "current" or "当前" in rec_s or "近12月" in rec_s) else 1
                sp = sev_prio.get(cat_s, 11)
                grouped[key] = {"entity": ent, "key": key, "count": 1, "sort_key": (is_cur, sp, -(len(case_s) if case_s != "-" else 0), dt_s)}
            else:
                grouped[key]["count"] += 1

        items = list(grouped.values())
        if entity_order:
            by_ent: Dict[str, List[Dict[str, Any]]] = {}
            for it in items:
                by_ent.setdefault(it["entity"], []).append(it)
            for lst in by_ent.values():
                lst.sort(key=lambda x: (x["sort_key"][0], x["sort_key"][1], x["sort_key"][2]))
            picked: List[Dict[str, Any]] = []
            seen_k = set()
            order_full = list(entity_order) + [k for k in by_ent if k not in set(entity_order)]
            # Round-robin across entities so every peer / subsidiary is fairly represented
            ptrs = {k: 0 for k in order_full}
            while len(picked) < limit:
                progressed = False
                for k in order_full:
                    lst = by_ent.get(k) or []
                    while ptrs[k] < len(lst):
                        cand = lst[ptrs[k]]
                        ptrs[k] += 1
                        if cand["key"] not in seen_k:
                            seen_k.add(cand["key"])
                            picked.append(cand)
                            progressed = True
                            break
                    if len(picked) >= limit:
                        break
                if not progressed:
                    break
        else:
            items.sort(key=lambda x: (x["sort_key"][0], x["sort_key"][1], x["sort_key"][2]))
            picked = items[:limit]

        out_rows: List[List[str]] = []
        for it in picked:
            ent_lbl, dt_s, rec_s, cat_s, case_s, detail_cell = it["key"]
            if it["count"] > 1:
                detail_cell = f"{detail_cell}（共 {it['count']} 条）" if detail_cell != "-" else f"共 {it['count']} 条同类记录"
            out_rows.append([ent_lbl, dt_s, rec_s, cat_s, case_s, detail_cell])
        return out_rows

    if mode == "dual":
        m = core.get("risk_dual_scenario") or {}
        ra = core.get("risk_audit") or {}
        sname = str(m.get("subject_name") or "目标企业")
        kpis = m.get("kpis") or {}
        _add_cover_page(
            doc, subject_name=sname, report_title="企业近期与历史风险核查报告",
            subtitle=f"窗口切分点：{m.get('cutoff_date', '-')} ｜ 综合定性：{m.get('verdict', '-')}",
            gen_date=gen_date, dry_run=is_dry, cover_bg_png=png_map.get("cover_bg"),
            kpis=[
                ("风险模型评分", str(kpis.get("score_display", "-")), "模型原值"),
                ("当前/近12月风险", f"{kpis.get('current_items_count', 0)} 项", f"明细 {kpis.get('current_events_count', 0)} 条"),
                ("近期与历史被执行记录", f"{kpis.get('current_enforcement', 0)} / {kpis.get('historical_enforcement', 0)}", "近 12 个月及历史记录"),
                ("历史已结记录", f"{kpis.get('historical_items_count', 0)} 项", f"明细 {kpis.get('historical_events_count', 0)} 条"),
            ],
        )
        _style_run(sec0.header.paragraphs[0].add_run(f"{sname} · 企业近期与历史风险核查报告"), size=8.0, color=_MUTED)

        # Chapter 1: Dual-track dimension summary + 7 litigation categories distribution + figures
        _add_section_heading(doc, "一、近期与历史风险及七类司法记录", f"严格分离近12个月活跃风险与历史已结记录 ｜ 切分点：{m.get('cutoff_date', '-')}")
        _add_sub_heading(doc, "1.1 分维度当前存续 vs 历史已结对照表")
        _add_styled_table(
            doc,
            ["风险维度", "披露总量", "当前/近12月", "12月前历史", "近12月最新", "历史最新", "时效研判"],
            [[r.get("dimension"), str(r.get("total", 0)), str(r.get("current", 0)), str(r.get("historical", 0)), r.get("latest_current"), r.get("latest_historical"), r.get("status")] for r in (m.get("dimension_rows") or [])],
            [2.6, 1.7, 2.0, 2.0, 2.3, 2.3, 4.1],
        )
        lit_cats = list(m.get("litigation_cats") or ra.get("litigation_cats") or [])
        if lit_cats:
            _add_sub_heading(doc, "1.2 七类司法维度独立分布统计（禁止跨类累加）")
            _add_styled_table(
                doc,
                ["司法维度类别", "公开记录数", "独立口径与核查说明"],
                [[c.get("category"), str(c.get("count_display") or c.get("count") or 0), c.get("note") or "-"] for c in lit_cats],
                [3.4, 2.4, 11.2],
            )
        for idx, (cid, ctitle, _svg, _w) in enumerate(labeled_svgs, start=1):
            if png_map.get(cid):
                _add_figure_block(doc, f"图 {idx}：{ctitle}", png_map[cid], width_cm=15.6)

        # Chapter 2: Current / recent 12M priority events + historical baseline sample
        cur_evs = list(m.get("current_events") or [])
        hist_evs = list(m.get("historical_events") or [])
        cur_rows = _dedup_rows_with_counts(
            [[e.get("date"), e.get("category"), e.get("case_no"), e.get("authority"), f"{_clean_text(e.get('title'))}（{_clean_text(e.get('detail'))}）"] for e in cur_evs],
            count_col=-1,
        )[:20]
        _add_section_heading(doc, f"二、当前存续/近12个月优先清查清单（精选前 {len(cur_rows)} / 共 {len(cur_evs)} 条）", "按时效分层优先聚焦近12个月活跃执行、裁判与庭审事件")
        _add_styled_table(
            doc, ["日期", "类别", "案号/文号", "法院/机关", "主题与详情"],
            cur_rows or [["-", "-", "-", "-", "近12个月暂未检出活跃司法风险记录"]],
            [2.2, 2.1, 3.6, 3.3, 5.8],
        )
        hist_rows = _dedup_rows_with_counts(
            [[e.get("date"), e.get("category"), e.get("case_no"), e.get("authority"), f"{_clean_text(e.get('title'))}（{_clean_text(e.get('detail'))}）"] for e in hist_evs],
            count_col=-1,
        )[:12]
        _add_sub_heading(doc, f"2.1 历史已结/12个月前背景样本（前 {len(hist_rows)} / 共 {len(hist_evs)} 条）")
        _add_styled_table(
            doc, ["日期", "类别", "案号/文号", "法院/机关", "主题与详情"],
            hist_rows or [["-", "-", "-", "-", "无12个月前历史司法风险样本"]],
            [2.2, 2.1, 3.6, 3.3, 5.8],
        )

        # Chapter 3: Enforcement & Judgment Records Top 20
        enf_recs = list(ra.get("enforcement_records") or [])
        jd_recs = list(ra.get("judgment_records") or [])
        _add_section_heading(doc, f"三、强制执行与裁判文书专项台账（被执行 {len(enf_recs)} 条 / 文书 {len(jd_recs)} 份）", "优先展示近12个月新增及最近立案/发布记录，已按案号去重")
        enf_sorted = sorted(enf_recs, key=lambda x: str(x.get("立案时间") or ""), reverse=True)
        enf_sorted.sort(key=lambda x: 0 if ("当前" in str(x.get("时效分层") or "") or "近12" in str(x.get("时效分层") or "")) else 1)
        enf_dedup = _dedup_rows_with_counts(
            [[x.get("案号"), x.get("立案时间"), x.get("时效分层")] for x in enf_sorted],
            count_col=-1,
        )[:20]
        enf_numbered = [[str(i), r[0], r[1], r[2]] for i, r in enumerate(enf_dedup, start=1)]
        _add_sub_heading(doc, f"3.1 被执行人专项台账（前 {len(enf_numbered)} / 共 {len(enf_recs)} 条）")
        _add_styled_table(
            doc,
            ["#", "执行案号", "立案日期", "时效分层"],
            enf_numbered or [["-", "暂无被执行人记录", "-", "-"]],
            [1.2, 7.6, 3.4, 4.8],
        )

        jd_sorted = sorted(jd_recs, key=lambda x: str(x.get("发布日期") or ""), reverse=True)
        jd_sorted.sort(key=lambda x: 0 if ("当前" in str(x.get("时效分层") or "") or "近12" in str(x.get("时效分层") or "")) else 1)
        jd_dedup = _dedup_rows_with_counts(
            [[x.get("案号"), x.get("发布日期"), x.get("时效分层")] for x in jd_sorted],
            count_col=-1,
        )[:20]
        jd_numbered = [[str(i), r[0], r[1], r[2]] for i, r in enumerate(jd_dedup, start=1)]
        _add_sub_heading(doc, f"3.2 裁判文书专项台账（前 {len(jd_numbered)} / 共 {len(jd_recs)} 份）")
        _add_styled_table(
            doc,
            ["#", "文书案号", "发布日期", "时效分层"],
            jd_numbered or [["-", "暂无裁判文书记录", "-", "-"]],
            [1.2, 7.6, 3.4, 4.8],
        )

        # Chapter 4: Court Hearings Top 20 + Case Causes breakdown
        hearings = list(ra.get("court_hearings") or [])
        forensics = m.get("forensics") if isinstance(m.get("forensics"), Mapping) else {}
        causes = list(forensics.get("case_causes") or [])
        _add_section_heading(doc, f"四、开庭公告专项台账与涉诉案由结构（开庭样本 {len(hearings)} 条）", "优先收录含明确案号与审理法院的排期记录，同类无案号条目已合并计次")
        hear_sorted = sorted(
            hearings,
            key=lambda x: (
                0 if _clean_text(x.get("案号")) != "-" else 1,
                0 if _clean_text(x.get("案由")) != "-" else 1,
                0 if _clean_text(x.get("开庭日期")) != "-" else 1,
            ),
        )
        hear_dedup = _dedup_rows_with_counts(
            [
                [
                    x.get("案号"),
                    x.get("法院"),
                    x.get("案由"),
                    x.get("开庭日期") if _clean_text(x.get("开庭日期")) != "-" else x.get("公告日期"),
                    x.get("庭审地点") if _clean_text(x.get("庭审地点")) != "-" else x.get("公告类型"),
                ]
                for x in hear_sorted
            ],
            count_col=-1,
        )[:20]
        _add_sub_heading(doc, f"4.1 开庭公告明细台账（去重精选前 {len(hear_dedup)} / 样本 {len(hearings)} 条）")
        _add_styled_table(
            doc,
            ["案号", "审理法院", "案由", "开庭/公告日期", "地点/公告类型"],
            hear_dedup or [["-", "暂无开庭公告记录", "-", "-", "-"]],
            [4.2, 4.4, 3.2, 2.2, 3.0],
        )
        if causes:
            _add_sub_heading(doc, f"4.2 高频涉诉案由结构分布（Top {min(len(causes), 10)}）")
            _add_styled_table(
                doc,
                ["#", "涉诉案由", "样本条数", "占比（推算）", "代表性案号"],
                [[str(i), c.get("cause"), str(c.get("count") or 0), f"约 {c.get('share_pct', '-')}", c.get("sample_case_no")] for i, c in enumerate(causes[:10], start=1)],
                [1.1, 5.5, 2.0, 2.6, 5.8],
            )
        cf, gloss = m.get("caliber_formal") or {}, _SCENARIO_GLOSSARY["dual"]

    elif mode == "compare":
        m = core.get("risk_compare_scenario") or {}
        sname = str(m.get("subject_name") or "交易对手对比")
        peers = list(m.get("peers") or [])
        kpis = m.get("kpis") or {}
        _add_cover_page(
            doc, subject_name=sname, report_title=meta["docx_prefix"],
            subtitle=f"对标主体：{'、'.join(m.get('full_names') or [])} ｜ 切分点：{m.get('cutoff_date', '-')}",
            gen_date=gen_date, dry_run=is_dry, cover_bg_png=png_map.get("cover_bg"),
            kpis=[
                ("对标主体数", f"{len(peers)} 家", "同口径横向对比"),
                ("准入建议分布", f"常规准入 {kpis.get('green_count', 0)} 家、补充核验 {kpis.get('yellow_count', 0)} 家、暂缓准入 {kpis.get('red_count', 0)} 家", "准入建议分级"),
                ("稳健度首位", str(kpis.get("best_peer", "-")), f"约 {kpis.get('best_safety_index', 0):.1f} 分"),
                ("近期与历史事项合计", f"{kpis.get('total_current_events', 0)} / {kpis.get('total_historical_events', 0)}", "近 12 个月及历史记录"),
            ],
        )
        _style_run(sec0.header.paragraphs[0].add_run(f"{sname} · {meta['docx_prefix']}"), size=8.0, color=_MUTED)

        # Chapter 1: Gate matrix + rationale + charts
        _add_section_heading(doc, "一、交易对手准入建议对比", "按交易对手列出准入建议及其依据")
        _add_sub_heading(doc, "1.1 信用评分与准入建议")
        _add_styled_table(
            doc,
            ["交易对手", "准入结论", "稳健度", "模型评分", "被执行(近12月/历史)", "失信/限高", "舆情负面率"],
            [[p["short_name"], p["gate_label"], f"约 {p['safety_index']:.1f}", f"{p['risk_score']}/{p['risk_level']}", f"{p['current_enforcement']} / {p['historical_enforcement']}", f"{p['litigation_totals']['失信被执行人']}/{p['litigation_totals']['限制高消费']}", f"约 {p['news']['neg_pct']:.2f}%"] for p in peers],
            [2.6, 2.7, 1.8, 2.2, 2.9, 1.8, 3.0],
        )
        _add_sub_heading(doc, "1.2 参评主体工商基线与准入研判依据")
        _add_styled_table(
            doc,
            ["交易对手", "注册资本 / 成立", "近12月/历史事件", "司法及信用核查结果", "准入核验依据"],
            [
                [
                    p["short_name"],
                    f"{_clean_text(p.get('reg_capital'))} / {_clean_text(p.get('found_time'))}",
                    f"{p.get('current_event_sum', 0)} / {p.get('historical_event_sum', 0)} 条",
                    _clean_text(p.get("dual_verdict")),
                    _clean_text(p.get("gate_reason")),
                ]
                for p in peers
            ],
            [2.2, 3.0, 2.4, 4.4, 5.0],
        )
        for idx, (cid, ctitle, _svg, _w) in enumerate(labeled_svgs, start=1):
            if png_map.get(cid):
                _add_figure_block(doc, f"图 {idx}：{ctitle}", png_map[cid], width_cm=15.6)

        # Chapter 2: Category breakdown comparison matrix
        _add_section_heading(doc, "二、七类司法与合规风险分项对比矩阵", "同口径横向拆解七类司法披露量、行政合规、资产抵质押与舆情敞口")
        lit_order = [
            ("失信被执行人", None),
            ("限制高消费", None),
            ("被执行人", "enforcement"),
            ("裁判文书", "judgments"),
            ("法院公告", "court_announcements"),
            ("开庭公告", "court_hearings"),
            ("立案公告", None),
        ]
        _add_sub_heading(doc, "2.1 七类司法维度公开披露量横向对比（括号为近12月/历史样本）")
        p_col_w = round(13.6 / max(1, len(peers)), 2)
        lit_cmp_rows: List[List[str]] = []
        for cat_lbl, dim_key in lit_order:
            row_l = [cat_lbl]
            for p in peers:
                tot_v = int((p.get("litigation_totals") or {}).get(cat_lbl) or 0)
                dims_p = ((p.get("dual_track") or {}).get("dimensions") or {}) if isinstance(p.get("dual_track"), Mapping) else {}
                dv = dims_p.get(dim_key) if (dim_key and isinstance(dims_p, Mapping)) else None
                if isinstance(dv, Mapping):
                    row_l.append(f"{tot_v:,} 条（近12月 {dv.get('current', 0)} / 历史 {dv.get('historical', 0)}）")
                else:
                    row_l.append(f"{tot_v:,} 条")
            lit_cmp_rows.append(row_l)
        _add_styled_table(
            doc,
            ["司法风险类别"] + [p["short_name"] for p in peers],
            lit_cmp_rows,
            [3.4] + [p_col_w] * len(peers),
        )

        _add_sub_heading(doc, "2.2 行政合规、破产角色、资产抵质押与舆情对比")
        comp_rows: List[List[str]] = [
            ["行政处罚 / 经营异常 / 严重违法"] + [f"{p.get('penalty_total', 0)} / {p.get('anomaly_total', 0)} / {p.get('serious_total', 0)}" for p in peers],
            ["欠税公告"] + [f"{p.get('tax_total', 0)} 条" for p in peers],
            ["破产案件（被申请人 / 申请人）"] + [f"{p.get('bankruptcy_total', 0)} / {p.get('bankruptcy_applicant_total', 0)} 条" for p in peers],
            ["动产抵押 / 知识产权出质"] + [f"{p.get('mortgage_total', 0)} / {p.get('ip_pledge_total', 0)} 条" for p in peers],
            ["舆情总声量 / 负面条数（负面率）"] + [f"{(p.get('news') or {}).get('total', 0):,} / {(p.get('news') or {}).get('negative', 0)}（约 {float((p.get('news') or {}).get('neg_pct') or 0):.2f}%）" for p in peers],
            ["最新被执行立案日期"] + [_clean_text(p.get("latest_enforcement_date")) for p in peers],
        ]
        _add_styled_table(
            doc,
            ["合规与舆情维度"] + [p["short_name"] for p in peers],
            comp_rows,
            [4.2] + [round(12.8 / max(1, len(peers)), 2)] * len(peers),
        )

        # Chapter 3: Deduplicated Top 35 peer_events ledger
        evs = list(m.get("peer_events") or [])
        peer_order = [p["short_name"] for p in peers]
        ev_rows = _pick_deduped_events(evs, limit=35, entity_order=peer_order)
        _add_section_heading(doc, f"三、多交易对手代表性风险事件明细台账（去重精选前 {len(ev_rows)} / 共 {len(evs)} 条）", "按主体均衡抽取并优先收录近12个月活跃与高危事件，同类重复项已自动合并计次")
        _add_styled_table(
            doc, ["主体", "日期", "时效分层", "类别", "案号/文号", "机关与详情"],
            ev_rows or [["-", "-", "-", "-", "-", "当前无代表性风险事件"]],
            [2.2, 2.2, 2.4, 1.9, 3.8, 4.5],
        )
        cf, gloss = m.get("caliber_formal") or {}, _SCENARIO_GLOSSARY["compare"]

    else:  # contagion
        m = core.get("risk_contagion_scenario") or {}
        sname = str(m.get("subject_name") or "集团主体")
        parent = m.get("parent") or {}
        lineage = list(m.get("parent_lineage") or [])
        subs = list(m.get("subsidiaries") or [])
        kpis = m.get("kpis") or {}
        _add_cover_page(
            doc, subject_name=sname, report_title=meta["docx_prefix"],
            subtitle=f"对外投资全量 {kpis.get('total_investments', 0)} 家 · 核心穿透前 {len(subs)} 家存续控股子公司 · 切分点 {m.get('cutoff_date', '-')}",
            gen_date=gen_date, dry_run=is_dry, cover_bg_png=png_map.get("cover_bg"),
            kpis=[
                ("核心穿透范围", f"Top {len(subs)} / {kpis.get('total_investments', 0)}", "存续控股子公司"),
                ("子公司风险核查结果", f"优先核查 {kpis.get('p0_count', 0)} 家、补充核验 {kpis.get('p1_count', 0)} 家", f"仅有历史记录 {kpis.get('p2_count', 0)} 家、未发现相关记录 {kpis.get('p3_count', 0)} 家"),
                ("下属限高/近12月执行", f"{kpis.get('sub_total_limited', 0)} / {kpis.get('sub_total_current_enforcement', 0)}", f"失信 {kpis.get('sub_total_dishonest', 0)} 条"),
                ("高分背离子公司", f"{kpis.get('score_deviation_count', 0)} 家", "模型高分与实况背离"),
            ],
        )
        _style_run(sec0.header.paragraphs[0].add_run(f"{sname} · {meta['docx_prefix']}"), size=8.0, color=_MUTED)

        # Chapter 1: Parent baseline + upward parent_lineage
        _add_section_heading(doc, "一、母公司风险基线与向上股权控制谱系", "核查母公司的近期与历史司法记录、上层控股股东及实际控制人")
        p_lit = parent.get("litigation_totals") or {}
        p_news = parent.get("news") or {}
        _add_sub_heading(doc, "1.1 母公司近期与历史风险")
        _add_styled_table(
            doc,
            ["母公司主体", "模型评分", "司法及信用核查结果", "被执行(近12月/历史)", "失信/限高", "文书/开庭/公告", "舆情负面率"],
            [[
                _clean_text(parent.get("name") or sname),
                f"{parent.get('risk_score', '-')}/{parent.get('risk_level', '-')}",
                _clean_text(parent.get("dual_verdict")),
                f"{parent.get('current_enforcement', 0)} / {parent.get('historical_enforcement', 0)}（共{p_lit.get('被执行人', 0)}）",
                f"{p_lit.get('失信被执行人', 0)} / {p_lit.get('限制高消费', 0)}",
                f"{p_lit.get('裁判文书', 0)} / {p_lit.get('开庭公告', 0)} / {p_lit.get('法院公告', 0)}",
                f"约 {float(p_news.get('neg_pct') or 0):.2f}%（{p_news.get('negative', 0)}条）",
            ]],
            [3.2, 1.8, 3.4, 2.6, 1.5, 2.3, 2.2],
        )
        _add_sub_heading(doc, f"1.2 向上股权与实控谱系（共 {len(lineage)} 项）")
        lin_rows = _dedup_rows_with_counts(
            [
                [
                    ln.get("name"),
                    ln.get("level"),
                    ln.get("entity_type"),
                    ln.get("ratio"),
                    "核心控股/实控链路" if ln.get("is_controller") else "普通参股/托管股东",
                ]
                for ln in lineage
            ],
            count_col=-1,
        )
        _add_styled_table(
            doc,
            ["上层股东 / 实控主体", "股权层级", "主体类型", "持股比例(原值)", "控制属性"],
            lin_rows or [["暂未披露上层法人控股谱系", "-", "-", "-", "-"]],
            [5.2, 3.2, 2.2, 2.4, 4.0],
        )

        # Chapter 2: Subsidiaries risk penetration matrix + 7-category breakdown + charts
        _add_section_heading(doc, f"二、核心子公司风险传导穿透矩阵（Top {len(subs)}）与可视化图表", "比较母公司和核心子公司的近期与历史记录，分列七类司法事项")
        _add_sub_heading(doc, "2.1 核心子公司风险传导分级总览")
        _add_styled_table(
            doc,
            ["子公司名称", "比例/资本", "传导分级", "评分", "被执行(近12月/历史)", "失信/限高", "风险暴露详情"],
            [[s["name"], f"{s['ratio']} / {s['reg_capital_display']}", s["tier_label"], f"{s['risk_score']}/{s['risk_level']}", f"{s['current_enforcement']}/{s['historical_enforcement']} (共{s['litigation_totals']['被执行人']})", f"{s['litigation_totals']['失信被执行人']}/{s['litigation_totals']['限制高消费']}", s["risk_flags"]] for s in subs],
            [3.8, 2.4, 2.2, 1.7, 2.5, 1.5, 2.9],
        )
        _add_sub_heading(doc, "2.2 核心子公司七类司法维度分项明细")
        sub_lit_rows = [
            [
                s.get("short_name") or s.get("name"),
                s.get("relation"),
                str((s.get("litigation_totals") or {}).get("失信被执行人", 0)),
                str((s.get("litigation_totals") or {}).get("限制高消费", 0)),
                str((s.get("litigation_totals") or {}).get("被执行人", 0)),
                str((s.get("litigation_totals") or {}).get("裁判文书", 0)),
                str((s.get("litigation_totals") or {}).get("法院公告", 0)),
                str((s.get("litigation_totals") or {}).get("开庭公告", 0)),
                "存在背离" if s.get("score_deviation") else "一致",
            ]
            for s in subs
        ]
        _add_styled_table(
            doc,
            ["子公司简称", "控股关系", "失信", "限高", "被执行", "文书", "法院公告", "开庭", "评分一致性"],
            sub_lit_rows or [["暂无子公司穿透明细", "-", "-", "-", "-", "-", "-", "-", "-"]],
            [3.2, 2.2, 1.2, 1.2, 1.5, 1.5, 1.8, 1.6, 2.8],
        )
        for idx, (cid, ctitle, _svg, _w) in enumerate(labeled_svgs, start=1):
            if png_map.get(cid):
                _add_figure_block(doc, f"图 {idx}：{ctitle}", png_map[cid], width_cm=15.6)

        # Chapter 3: Deduplicated Top 35 group_events ledger
        evs = list(m.get("group_events") or [])
        ent_order = [str(parent.get("short_name") or sname)] + [str(s.get("short_name") or s.get("name")) for s in subs]
        ev_rows = _pick_deduped_events(evs, limit=35, entity_order=ent_order)
        _add_section_heading(doc, f"三、集团母子公司重点风险事件明细台账（去重精选前 {len(ev_rows)} / 共 {len(evs)} 条）", "按母子公司均衡抽取并优先收录限高与近12月强制执行事件，同类重复项已自动合并计次")
        _add_styled_table(
            doc, ["主体(关系)", "日期", "时效分层", "类别", "案号/文号", "机关与详情"],
            ev_rows or [["-", "-", "-", "-", "-", "当前无集团重点风险事件"]],
            [2.8, 2.1, 2.3, 1.9, 3.6, 4.3],
        )

        # Chapter 4 (optional when parent negative news exists): Parent negative sentiment monitor
        neg_news = list(parent.get("negative_news_items") or [])
        if neg_news:
            news_rows = _dedup_rows_with_counts(
                [[n.get("date"), n.get("source"), n.get("title")] for n in neg_news[:12]],
                count_col=-1,
            )
            _add_section_heading(doc, f"四、母公司负面舆情线索监测（近12月/代表 {len(news_rows)} 条）", "辅助交叉核验集团债务、股权冻结及诉讼执行舆情动态")
            _add_styled_table(
                doc,
                ["发布日期", "信息来源", "负面舆情标题"],
                news_rows,
                [2.6, 3.4, 11.0],
            )
        cf, gloss = m.get("caliber_formal") or {}, _SCENARIO_GLOSSARY["contagion"]

    # Shared Bottom Appendices: ONLY Caliber & Glossary (zero 数据问题发现以及处理方式)
    _add_section_heading(doc, "口径与边界", "数据范围、参考依据与注意事项")
    _add_styled_table(
        doc,
        ["口径项", "详细说明"],
        [
            ["数据范围", _clean_text(cf.get("data_scope"))],
            ["参考依据", _clean_text(cf.get("reference_basis"))],
            ["需要注意的点", _clean_text(cf.get("attention_text"))],
        ],
        [3.6, 13.4],
    )
    _add_section_heading(doc, "指标口径与专业术语注释", "")
    _add_styled_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in gloss], [4.4, 12.6])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 4. IM Markdown Brief Renderer (`dual`, `compare`, `contagion`)
# --------------------------------------------------------------------------- #

def render_scenario_brief_markdown(payload: Mapping[str, Any]) -> str:
    mode = resolve_scenario_mode(payload)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    meta = get_scenario_meta(mode)
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    if mode == "dual":
        m = core.get("risk_dual_scenario") or {}
        sname = str(m.get("subject_name") or "目标企业")
        cf, hyg = m.get("caliber_formal") or {}, m.get("data_hygiene") or {}
        kpis = m.get("kpis") or {}
        lines: List[str] = [f"# {meta['brief_prefix']} · {sname}", "", "## 一、核心双轨研判", ""]
        for c in (m.get("executive_highlights") or [])[:4]:
            lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
        lines.extend([
            "", "## 二、口径与边界", "",
            f"- **数据范围**：{cf.get('data_scope', '-')}",
            f"- **参考依据**：{cf.get('reference_basis', '-')}",
            f"- **需要注意的点**：{cf.get('attention_text', '-')}",
            "", f"## 三、风险时效分层对照（切分点 `{m.get('cutoff_date', '-')}`）", "",
            f"- **综合定性**：**{m.get('verdict', '-')}** ｜ **风险模型评分**：`{kpis.get('score_display', '-')}`",
            f"- **当前存续/近12月风险项**：`{kpis.get('current_items_count', 0)} 项`（明细 `{kpis.get('current_events_count', 0)} 条`，其中近12月新增被执行 `{kpis.get('current_enforcement', 0)} 条`）",
            f"- **历史已结风险项**：`{kpis.get('historical_items_count', 0)} 项`（明细 `{kpis.get('historical_events_count', 0)} 条`，其中历史被执行 `{kpis.get('historical_enforcement', 0)} 条`）",
            f"- **失信与限制高消费记录**：`{kpis.get('dishonest_count', 0)} / {kpis.get('limited_count', 0)}`",
            "",
            "| 风险维度 | 披露总量 | 当前存续/近12月 | 12个月前历史 | 近12月最新 | 历史最新 | 时效研判 |",
            "| --- | ---: | ---: | ---: | --- | --- | --- |",
        ])
        for dr in (m.get("dimension_rows") or []):
            lines.append(f"| **{dr['dimension']}** | `{dr['total']}` | `{dr['current']}` | `{dr['historical']}` | {dr['latest_current']} | {dr['latest_historical']} | {dr['status']} |")
        lines.extend(["", "## 四、当前存续/近12月优先核验样本 Top 8", ""])
        cur_evs = list(m.get("current_events") or [])
        if cur_evs:
            for e in cur_evs[:8]:
                lines.append(f"- `{e['date']}` **[{e['category']}]** {e['title']}（案号：`{e['case_no']}`｜机关：{e['authority']}）")
        else:
            lines.append("- 当前存续及近12个月内未检出新增实质风险记录。")
        gloss = _SCENARIO_GLOSSARY["dual"]

    elif mode == "compare":
        m = core.get("risk_compare_scenario") or {}
        sname = str(m.get("subject_name") or "交易对手对比")
        cf, hyg = m.get("caliber_formal") or {}, m.get("data_hygiene") or {}
        peers = list(m.get("peers") or [])
        kpis = m.get("kpis") or {}
        lines = [f"# {meta['brief_prefix']} · {sname}", "", "## 一、核心准入研判", ""]
        for c in (m.get("executive_highlights") or [])[:4]:
            lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
        lines.extend([
            "", "## 二、口径与边界", "",
            f"- **数据范围**：{cf.get('data_scope', '-')}",
            f"- **参考依据**：{cf.get('reference_basis', '-')}",
            f"- **需要注意的点**：{cf.get('attention_text', '-')}",
            "", f"## 三、交易对手准入对比矩阵（对标 `{len(peers)} 家`｜`常规准入 {kpis.get('green_count', 0)} 家、补充核验 {kpis.get('yellow_count', 0)} 家、暂缓准入 {kpis.get('red_count', 0)} 家`）", "",
            f"- **综合稳健首位**：`{kpis.get('best_peer', '-')} ({kpis.get('best_safety_index', 0):.1f})` ｜ **当前/历史风险样本**：`{kpis.get('total_current_events', 0)} / {kpis.get('total_historical_events', 0)}`",
            "",
            "| 交易对手 | 准入 | 稳健度(推算) | 模型评分 | 被执行(近12月/历史) | 失信/限高 | 开庭/公告/文书 | 负面舆情率 |",
            "| --- | --- | ---: | --- | --- | --- | --- | ---: |",
        ])
        for p in peers:
            lt = p["litigation_totals"]
            lines.append(
                f"| **{p['short_name']}** | **{p['gate_label']}** | `约 {p['safety_index']:.1f}` | `{p['risk_score']} ({p['risk_level']})` | `{p['current_enforcement']} / {p['historical_enforcement']}` | `{lt['失信被执行人']}/{lt['限制高消费']}` | `{lt['开庭公告']}/{lt['法院公告']}/{lt['裁判文书']}` | `约 {p['news']['neg_pct']:.2f}%` |"
            )
        gloss = _SCENARIO_GLOSSARY["compare"]

    else:  # contagion
        m = core.get("risk_contagion_scenario") or {}
        sname = str(m.get("subject_name") or "集团主体")
        cf, hyg = m.get("caliber_formal") or {}, m.get("data_hygiene") or {}
        parent = m.get("parent") or {}
        subs = list(m.get("subsidiaries") or [])
        kpis = m.get("kpis") or {}
        lines = [f"# {meta['brief_prefix']} · {sname}", "", "## 一、集团风险传导核心研判", ""]
        for c in (m.get("executive_highlights") or [])[:4]:
            lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
        lines.extend([
            "", "## 二、口径与边界", "",
            f"- **数据范围**：{cf.get('data_scope', '-')}",
            f"- **参考依据**：{cf.get('reference_basis', '-')}",
            f"- **需要注意的点**：{cf.get('attention_text', '-')}",
            "", "## 三、集团核心指标与子公司传导穿透矩阵", "",
            f"- 对外投资 {kpis.get('total_investments', 0)} 家。已核查的子公司中，{kpis.get('p0_count', 0)} 家需优先核查，{kpis.get('p1_count', 0)} 家需补充核验，{kpis.get('p2_count', 0)} 家仅有历史记录，{kpis.get('p3_count', 0)} 家未发现相关记录。",
            f"- **母公司近12月被执行**：`{parent.get('current_enforcement', 0)} 条` ｜ **下属限高 / 近12月被执行**：`{kpis.get('sub_total_limited', 0)} / {kpis.get('sub_total_current_enforcement', 0)}`",
            "",
            "| 核心子公司 | 持股比例 | 注册资本 | 传导分级 | 模型评分 | 被执行(近12月/历史) | 失信/限高 | 司法暴露概要 |",
            "| --- | --- | ---: | --- | --- | --- | --- | --- |",
        ])
        for s in subs:
            lt = s["litigation_totals"]
            lines.append(
                f"| **{s['name']}** | `{s['ratio']}` | {s['reg_capital_display']} | **{s['tier_label']}** | `{s['risk_score']}/{s['risk_level']}` | `{s['current_enforcement']} / {s['historical_enforcement']}` | `{lt['失信被执行人']}/{lt['限制高消费']}` | {s['risk_flags']} |"
            )
        gloss = _SCENARIO_GLOSSARY["contagion"]

    sec_hyg = "五" if mode == "dual" else "四"
    sec_glo = "六" if mode == "dual" else "五"
    lines.extend([
        "", f"## {sec_hyg}、数据问题发现以及处理方式", "",
        f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}",
    ])
    for fa in (hyg.get("findings_and_actions") or []):
        lines.append(f"- **{fa.get('问题类型', '-')}**：{fa.get('发现情况', '-')} → 处理方式：{fa.get('处理方式', '-')}")
    lines.extend(["", f"## {sec_glo}、指标口径与专业术语注释", ""])
    for t, d in gloss:
        lines.append(f"- **{t}**：{d}")
    lines.extend([
        "", "---",
        f"注：完整交互式看板、离线矢量图表、Excel 台账与可编辑 Word 报告请查阅同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成时间：{gen_date}）。",
    ])
    return "\n".join(lines).rstrip() + "\n"
