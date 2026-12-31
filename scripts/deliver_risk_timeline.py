#!/usr/bin/env python3
"""Offline interactive Enterprise Risk Timeline & Dual-Track Risk Dashboard HTML generator."""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping

from risk_audit_model import build_risk_audit_model
from risk_forensics import build_risk_forensics
from static_charts import embed_static_charts


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _chart_block(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def render_risk_timeline_html(payload: Mapping[str, Any]) -> str:
    """Render interactive offline Risk Event Timeline & Dual-Track Non-Sum Litigation Dashboard HTML."""
    core = payload.get("core_analysis") or {}
    model = core.get("risk_audit") or build_risk_audit_model(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    forensics = core.get("risk_forensics") or build_risk_forensics(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    dual = payload.get("risk_dual_track") if isinstance(payload.get("risk_dual_track"), Mapping) else (model.get("risk_dual_track") or {})
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    lit_pairs = [(r["category"], float(r["count"])) for r in (model.get("litigation_cats") or []) if isinstance(r.get("count"), int)]
    timeline = list(model.get("timeline") or [])
    cat_counts: Dict[str, int] = {}
    for ev in timeline:
        cat = str(ev.get("category") or "其他")
        cat_counts[cat] = cat_counts.get(cat, 0) + 1

    charts: List[str] = []
    # Chart 1: Current vs Historical Dual-Track Yearly / Dimension Comparison
    yr_dual = list(dual.get("yearly_series") or [])
    dim_rows = list(dual.get("dimension_rows") or [])
    if yr_dual:
        charts.append(
            _chart_block(
                "年度风险暴露时效分层（当前存续/近12月 vs 历史已结）",
                "bar",
                {
                    "type": "bar",
                    "orient": "v",
                    "stack": True,
                    "names": [str(y["year"]) for y in yr_dual[-8:]],
                    "series": [
                        {"name": "当前存续/近12月", "data": [int(y.get("current") or 0) for y in yr_dual[-8:]], "color": "#dc2626"},
                        {"name": "12个月前历史", "data": [int(y.get("historical") or 0) for y in yr_dual[-8:]], "color": "#64748b"},
                    ],
                },
            )
        )
    elif dim_rows:
        charts.append(
            _chart_block(
                "各风险维度时效分层对比（当前/近12月 vs 历史）",
                "bar",
                {
                    "type": "bar",
                    "orient": "h",
                    "names": [str(r["dimension"]) for r in dim_rows[:8]][::-1],
                    "series": [
                        {"name": "当前存续/近12月", "data": [int(r.get("current") or 0) for r in dim_rows[:8]][::-1], "color": "#dc2626"},
                        {"name": "12个月前历史", "data": [int(r.get("historical") or 0) for r in dim_rows[:8]][::-1], "color": "#64748b"},
                    ],
                },
            )
        )

    if lit_pairs:
        charts.append(
            _chart_block(
                "7 类司法统计独立计次（严禁跨类相加）",
                "bar",
                {"type": "bar", "orient": "h", "names": [p[0] for p in lit_pairs][::-1], "values": [p[1] for p in lit_pairs][::-1]},
            )
        )
    if cat_counts:
        charts.append(
            _chart_block(
                "已采明细风控事件结构分布",
                "pie",
                {"type": "pie", "donut": True, "data": [{"name": k, "value": v} for k, v in cat_counts.items()]},
            )
        )
    causes = list(forensics.get("case_causes") or [])
    if causes:
        charts.append(
            _chart_block(
                "高频涉诉案由结构分布（基于样本公告）",
                "bar",
                {
                    "type": "bar",
                    "orient": "h",
                    "names": [str(c["cause"])[:14] for c in causes[:8]][::-1],
                    "values": [float(c["count"]) for c in causes[:8]][::-1],
                },
            )
        )
    if not charts:
        qr = (payload.get("data_source") or {}).get("quality_report") or {}
        cov = int(qr.get("coverage_pct") or 0)
        pop, tot = qr.get("populated_sections", 0), qr.get("total_sections", 0)
        charts.append(
            _chart_block(
                "风控维度证据覆盖度（未命中不等于绝对无风险）",
                "gauge",
                {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%（{pop}/{tot} 节）"},
            )
        )
    charts_html = f'<div class="chart-grid">{"".join(charts)}</div>'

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
    fin_sub_html = (
        f"动产 {fin.get('chattel_mortgage_count', 0)} / 知产 {fin.get('ip_pledge_count', 0)} / 欠税 {fin.get('tax_arrears_count', 0)}"
        if ext_on
        else f"动产 {fin.get('chattel_mortgage_count', 0)} / 知产 {fin.get('ip_pledge_count', 0)}"
    )
    yr_rows_html = "".join(
        f'<tr><td><strong>{_esc(y.get("year"))}</strong></td><td>{y.get("count", 0)} 条</td>'
        f'<td>{_esc(y.get("categories"))}</td><td><span class="badge">{_esc(y.get("yoy_flag"))}</span></td></tr>'
        for y in (forensics.get("yearly_trend") or [])
    ) or '<tr><td colspan="4" style="color:#64748b;">当前样本暂未提取带年份的风险记录。</td></tr>'

    l4_kpi_card = (
        f'<div style="border:1px solid var(--border);border-radius:8px;padding:10px;"><div style="font-size:11px;color:var(--muted);">关联方风险传导 / 负面舆情</div><div style="font-size:16px;font-weight:700;color:#dc2626;">{fkpis.get("contagion_alerts", 0)} 家预警 / {nsum.get("negative", "-")} 条</div><div style="font-size:11px;color:var(--muted);">已探 {fkpis.get("probed_affiliates", 0)} 家关联方 · 总声量 {nsum.get("total", "-")}</div></div>'
        if deep_on else ""
    )
    if deep_on:
        neg_items_html = "".join(
            f'<div style="padding:6px 0;border-bottom:1px dashed var(--border);font-size:12px;"><code>{_esc(n.get("date"))}</code> <strong>{_esc(n.get("title"))}</strong> <span style="color:var(--muted);">（{_esc(n.get("source"))}）</span></div>'
            for n in (nsum.get("negative_items") or [])
        ) or '<div style="font-size:12px;color:var(--muted);">当前未抓取到显式负面舆情头条。</div>'
        aff_rows_html = "".join(
            f'<tr><td><strong>{_esc(a.get("name"))}</strong></td><td>{_esc(a.get("relation"))}</td>'
            f'<td>{_esc(a.get("ratio"))}</td><td>{_esc(a.get("risk_score"))} / {_esc(a.get("risk_level"))}</td>'
            f'<td><span class="badge">{_esc(a.get("severity"))}</span></td><td>{_esc(a.get("risk_flags"))}</td></tr>'
            for a in (forensics.get("affiliate_contagion") or [])
        ) or '<tr><td colspan="6" style="color:#64748b;">已穿透关联主体范围内暂未检出司法红线传导。</td></tr>'
        l4_news_box = f'<div style="border:1px solid var(--border);border-radius:8px;padding:10px;"><div style="font-weight:700;font-size:12.5px;margin-bottom:6px;">负面舆情重点关联线索</div>{neg_items_html}</div>'
        l4_aff_table = f'<div style="overflow-x:auto;"><table><thead><tr><th>关联主体（关联风险核查）</th><th>关联关系</th><th>比例</th><th>评分/等级</th><th>关注级</th><th>风险暴露详情（含近12月/历史）</th></tr></thead><tbody>{aff_rows_html}</tbody></table></div>'
    else:
        l4_news_box = ""
        l4_aff_table = ""

    f_panel_title = (
        "深度风险穿透：诉讼地位拆解 · 抵质押融资承压 · 关联方风险传导"
        if deep_on
        else "深度风险拆解：诉讼地位拆解 · 抵质押融资承压 · 年度拐点"
    )
    forensic_panel_html = f"""
  <section class="card">
    <div class="panel-title">{f_panel_title}</div>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin-bottom:12px;">
      <div style="border:1px solid var(--border);border-radius:8px;padding:10px;"><div style="font-size:11px;color:var(--muted);">显式诉讼地位（样本 {role.get('total_examined', 0)}）</div><div style="font-size:16px;font-weight:700;color:var(--navy);">原告 {role.get('plaintiff_or_applicant', 0)} / 被告 {role.get('defendant_or_respondent', 0)}</div><div style="font-size:11px;color:var(--muted);">未披露诉讼地位 {role.get('undisclosed', 0)} 条</div></div>
      <div style="border:1px solid var(--border);border-radius:8px;padding:10px;"><div style="font-size:11px;color:var(--muted);">融资抵质押与资产受限</div><div style="font-size:16px;font-weight:700;color:var(--navy);">{_esc(fin.get('stress_tier', '-'))}</div><div style="font-size:11px;color:var(--muted);">{fin_sub_html}</div></div>
      <div style="border:1px solid var(--border);border-radius:8px;padding:10px;"><div style="font-size:11px;color:var(--muted);">经营异常状态对比</div><div style="font-size:16px;font-weight:700;color:#d97706;">在列 {anom.get('active_count', 0)} 条</div><div style="font-size:11px;color:var(--muted);">历史已移出 {anom.get('removed_count', 0)} 条</div></div>
      {l4_kpi_card}
    </div>
    <div style="font-size:12px;color:var(--muted);margin-bottom:10px;"><strong>主质/抵押权人：</strong>{_esc(fin.get('top_pledgees'))} ｜ <strong>口径说明：</strong>{_esc(role.get('note'))}</div>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:12px;margin-bottom:12px;">
      <div style="overflow-x:auto;"><table><thead><tr><th>年份</th><th>事件数</th><th>风险构成</th><th>拐点提示</th></tr></thead><tbody>{yr_rows_html}</tbody></table></div>
      {l4_news_box}
    </div>
    {l4_aff_table}
  </section>"""

    cats_opt = sorted({str(x.get("category") or "") for x in timeline if x.get("category")})
    years_opt = sorted({str(x.get("year") or "") for x in timeline if x.get("year")}, reverse=True)
    recency_opt = ["当前存续/近12月", "历史已结(12月前)", "日期未披露"]

    def _rec_badge(ev: Mapping[str, Any]) -> str:
        rc = str(ev.get("recency_code") or "")
        lbl = _esc(ev.get("recency_bucket") or "日期未披露")
        if rc == "current":
            return f'<span class="badge-cur">{lbl}</span>'
        if rc == "historical":
            return f'<span class="badge-hist">{lbl}</span>'
        return f'<span class="badge">{lbl}</span>'

    init_rows = "".join(
        f'<tr><td><code>{_esc(ev.get("date"))}</code></td>'
        f'<td>{_rec_badge(ev)}</td>'
        f'<td><span class="badge">{_esc(ev.get("category"))}</span></td>'
        f'<td><strong>{_esc(ev.get("severity"))}</strong></td>'
        f'<td>{_esc(ev.get("case_no"))}</td>'
        f'<td>{_esc(ev.get("authority"))}</td>'
        f'<td>{_esc(ev.get("title"))}</td>'
        f'<td>{_esc(ev.get("detail"))}</td></tr>'
        for ev in timeline
    ) or '<tr><td colspan="8" style="color:#64748b;">当前未返回具体风控明细记录。</td></tr>'

    tl_json = json.dumps({"subject": model.get("subject_name"), "timeline": timeline}, ensure_ascii=False).replace("</", "<\\/")
    cur_ev_n = sum(1 for x in timeline if x.get("recency_code") == "current")
    hist_ev_n = sum(1 for x in timeline if x.get("recency_code") == "historical")

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(model.get('subject_name'))} · 企业风险时间线交互看板</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--amber-bg:#fef3c7;--amber-fg:#92400e;--badge:#e8f1fa;--badge-fg:#0b3768;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--amber-bg:#3b2d12;--amber-fg:#fcd34d;--badge:#1b2c48;--badge-fg:#93c5fd;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}} .topbar .sub{{font-size:12px;opacity:.85;margin-top:4px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1280px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.notice{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:16px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px;}}
.chart-card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.chart-canvas{{width:100%;height:300px;}}
.filter-bar{{display:flex;gap:12px;flex-wrap:wrap;align-items:end;margin-bottom:10px;}}
.fgroup{{display:flex;flex-direction:column;gap:4px;min-width:140px;}} .fgroup label{{font-size:11.5px;color:var(--muted);}}
select,input{{padding:6px 9px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12px;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}} th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;white-space:nowrap;}}
.badge-cur{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-size:11px;font-weight:700;white-space:nowrap;}}
.badge-hist{{display:inline-block;padding:2px 8px;border-radius:999px;background:#f1f5f9;color:#475569;font-size:11px;font-weight:600;white-space:nowrap;}}
@media print{{.actions,.filter-bar{{display:none !important;}}}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <h1>{_esc(model.get('subject_name'))} · 企业风险时间线交互看板</h1>
    <div class="sub">风险模型评分：{_esc(model.get('upstream_score'))}（{_esc(model.get('upstream_level'))}）｜ 采集风控事件：{len(timeline)} 条（当前/近12月 {cur_ev_n} 条 · 历史已结 {hist_ev_n} 条）</div>
  </div>
  <div class="actions">
    <button class="btn" id="btnTheme" type="button">切换暗夜/晴空</button>
    <button class="btn" id="btnCsv" type="button">导出事件时间线 CSV</button>
    <button class="btn" onclick="window.print()" type="button">打印 / 存PDF</button>
  </div>
</header>
<main class="wrap">
  <div class="notice"><strong>口径警示：</strong>{_esc(model.get('score_warning'))} {_esc(model.get('methodology_note'))}</div>
  {charts_html}
  {forensic_panel_html}
  <section class="card">
    <div class="panel-title">全量风险事件可筛选时间线（<span id="tlCnt">{len(timeline)}</span> 条 · 支持按当前存续/历史已结筛选）</div>
    <div class="filter-bar">
      <div class="fgroup"><label>时效分层</label><select id="fRec"><option value="">全部时效</option>{"".join(f"<option value='{_esc(r)}'>{_esc(r)}</option>" for r in recency_opt)}</select></div>
      <div class="fgroup"><label>风险类别</label><select id="fCat"><option value="">全部类别</option>{"".join(f"<option value='{_esc(c)}'>{_esc(c)}</option>" for c in cats_opt)}</select></div>
      <div class="fgroup"><label>年份</label><select id="fYr"><option value="">全部年份</option>{"".join(f"<option value='{_esc(y)}'>{_esc(y)}</option>" for y in years_opt)}</select></div>
      <div class="fgroup" style="flex:1;"><label>案号/机关/案由搜索</label><input id="fKw" type="text" placeholder="输入案号、法院、机关、案由关键词..."></div>
    </div>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>日期</th><th>时效分层</th><th>风险类别</th><th>严重级别</th><th>案号/文号</th><th>法院/主管机关</th><th>主题/案由</th><th>详情</th></tr></thead>
        <tbody id="tlBody">{init_rows}</tbody>
      </table>
    </div>
  </section>
</main>
<script>
const RISK_TL = {tl_json};
(function(){{
  const fRec=document.getElementById('fRec'), fCat=document.getElementById('fCat'), fYr=document.getElementById('fYr'), fKw=document.getElementById('fKw'), tbody=document.getElementById('tlBody');
  function esc(s){{return String(s??'').replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));}}
  function recBadge(x){{
    const cls = x.recency_code==='current' ? 'badge-cur' : (x.recency_code==='historical' ? 'badge-hist' : 'badge');
    return '<span class="'+cls+'">'+esc(x.recency_bucket||'日期未披露')+'</span>';
  }}
  function render(){{
    const rec=fRec.value, cat=fCat.value, yr=fYr.value, kw=fKw.value.trim().toLowerCase();
    const rows=RISK_TL.timeline.filter(x=>{{
      if(rec && (x.recency_bucket||'')!==rec) return false;
      if(cat && x.category!==cat) return false;
      if(yr && x.year!==yr) return false;
      if(kw && !(x.case_no+' '+x.authority+' '+x.title+' '+x.detail).toLowerCase().includes(kw)) return false;
      return true;
    }});
    document.getElementById('tlCnt').textContent=rows.length;
    tbody.innerHTML=rows.length ? rows.map(x=>'<tr><td><code>'+esc(x.date)+'</code></td><td>'+recBadge(x)+'</td><td><span class="badge">'+esc(x.category)+'</span></td><td><strong>'+esc(x.severity)+'</strong></td><td>'+esc(x.case_no)+'</td><td>'+esc(x.authority)+'</td><td>'+esc(x.title)+'</td><td>'+esc(x.detail)+'</td></tr>').join('') : '<tr><td colspan="8" style="color:#64748b;">当前筛选条件下无记录。</td></tr>';
  }}
  fRec.addEventListener('input',render); fCat.addEventListener('input',render); fYr.addEventListener('input',render); fKw.addEventListener('input',render);
  document.getElementById('btnTheme').onclick=()=>document.body.classList.toggle('theme-dark');
  document.getElementById('btnCsv').onclick=()=>{{
    const head=['日期','时效分层','风险类别','严重级别','案号/文号','机关/法院','主题','详情'];
    const lines=[head.join(',')].concat(RISK_TL.timeline.map(x=>[x.date,x.recency_bucket,x.category,x.severity,x.case_no,x.authority,x.title,x.detail].map(v=>'"'+String(v??'').replace(/"/g,'""')+'"').join(',')));
    const blob=new Blob(['\\uFEFF'+lines.join('\\n')],{{type:'text/csv;charset=utf-8;'}});
    const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=(RISK_TL.subject||'企业')+'_风控事件时间线.csv'; a.click();
  }};
}})();
</script>
<script>{vendor_js}</script>
<script>
(function(){{
  if(typeof echarts==='undefined'||typeof handaasChartOption!=='function') return;
  document.querySelectorAll('.chart-frame').forEach(function(frame){{
    var el=frame.querySelector('.chart-canvas'); if(!el) return;
    try{{var spec=JSON.parse(el.getAttribute('data-spec')||'{{}}');var opt=handaasChartOption(spec);if(!opt)return;var ch=echarts.init(el,null,{{renderer:'svg'}});ch.setOption(opt);frame.setAttribute('data-chart-state','ready');var st=frame.querySelector('.chart-status');if(st)st.textContent='';}}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    return embed_static_charts(html_doc, vendor_path)
