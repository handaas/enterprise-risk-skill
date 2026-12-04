#!/usr/bin/env python3
"""Cross-MCP deep risk contagion & negative-news probe for enterprise-risk-skill."""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence


_SERVER_MAP = {
    "enterprise": ("ENTERPRISE", "enterprise-mcp-server"),
    "enterprise-risk": ("ENTERPRISE_RISK", "enterprise-risk-mcp-server"),
    "news": ("NEWS", "news-mcp-server"),
}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT")
    if env_root:
        p = pathlib.Path(env_root).expanduser()
        if p.exists():
            return p
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "handaas-mcp-server"
        if cand.is_dir():
            return cand
    return None


def _get_connection(domain: str) -> Optional[Dict[str, str]]:
    prefix, server_dir = _SERVER_MAP[domain]
    url = os.environ.get(f"{prefix}_MCP_URL", "").strip()
    tok = os.environ.get(f"{prefix}_MCP_TOKEN", "").strip()
    if url:
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / server_dir / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


def _sys_exec() -> str:
    py = os.environ.get("HANDAAS_MCP_PYTHON", "").strip()
    if py:
        return py
    repo_root = _find_repo_root()
    if repo_root:
        venv_py = repo_root / "mcp_env" / "bin" / "python"
        if venv_py.is_file():
            return str(venv_py)
    return sys.executable or "python3"


def _plain(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return _plain(obj.model_dump())
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    return obj


def _extract_result(res: Any) -> Any:
    raw = _plain(res)
    if isinstance(raw, dict):
        sc = raw.get("structuredContent")
        if sc is not None:
            return sc
        for blk in raw.get("content") or []:
            if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                txt = blk["text"].strip()
                try:
                    return json.loads(txt)
                except Exception:
                    return {"text": txt}
    return raw


def _as_result(raw: Any) -> Any:
    if isinstance(raw, dict) and isinstance(raw.get("result"), (dict, list)):
        return raw["result"]
    return raw


def _is_err(res: Any) -> bool:
    return isinstance(res, dict) and "_error" in res


def _text(v: Any, limit: int = 0) -> str:
    if v in (None, "", [], {}):
        return ""
    s = " ".join(str(v).split())
    return s[:limit] if limit and len(s) > limit else s


def _int_val(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (ValueError, TypeError):
        return None


def _pick_int(d: Mapping[str, Any], *keys: str) -> Optional[int]:
    for k in keys:
        if k in d and d[k] not in (None, ""):
            iv = _int_val(d[k])
            if iv is not None:
                return iv
    return None


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    obj = _as_result(raw)
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, dict):
        for k in ("resultList", "items", "list", "rows", "records", "data"):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


class _SiblingClient:
    """Persistent multi-server client scoped strictly to enterprise, enterprise-risk, and news."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
        self._tools: Dict[str, set[str]] = {}
        self._stack = contextlib.AsyncExitStack()

    async def __aenter__(self) -> "_SiblingClient":
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        try:
            await self._stack.__aexit__(*exc)
        except BaseException:
            pass
        self._sessions.clear()

    async def ensure(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        conn = _get_connection(domain)
        if not conn:
            return None
        try:
            from mcp import ClientSession, StdioServerParameters
            if conn["mode"] == "remote":
                import httpx
                from mcp.client.streamable_http import streamable_http_client

                headers: Dict[str, str] = {}
                tok = conn.get("token", "")
                if tok and "token=" not in conn["url"]:
                    headers["Authorization"] = f"Bearer {tok}"
                hc = await self._stack.enter_async_context(
                    httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(60, read=120), follow_redirects=True)
                )
                streams = await self._stack.enter_async_context(streamable_http_client(url=conn["url"], http_client=hc))
                r, w, *_ = streams
            else:
                from mcp.client.stdio import stdio_client

                spath = pathlib.Path(conn["server_path"])
                cwd = str(spath.resolve().parents[1])
                wrapper = str(pathlib.Path(__file__).resolve().parents[2] / "assets" / "mcp_server_wrapper.py")
                params = StdioServerParameters(command=_sys_exec(), args=[wrapper, str(spath)], env=None, cwd=cwd)
                streams = await self._stack.enter_async_context(stdio_client(params))
                r, w, *_ = streams
            session = await self._stack.enter_async_context(ClientSession(r, w))
            await session.initialize()
            tlist = _plain(await session.list_tools())
            self._tools[domain] = {str(t.get("name")) for t in (tlist.get("tools") or []) if isinstance(t, dict) and t.get("name")}
            self._sessions[domain] = session
            return session
        except Exception:
            return None

    async def call(self, domain: str, tool: str, args: Dict[str, Any], *, timeout: int = 45) -> Any:
        sess = await self.ensure(domain)
        if sess is None:
            return {"_error": f"{domain} MCP 不可用"}
        if self._tools.get(domain) and tool not in self._tools[domain]:
            return {"_error": f"{domain}:{tool} 未注册"}
        try:
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{domain}:{tool}] {exc}"}


def _discover_affiliates(enterprise: str, g4_res: Any, inv_res: Any, max_entities: int) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    seen: set[str] = {enterprise}

    def _add(name: str, rel: str, ratio: Any, status: Any) -> None:
        n = _text(name)
        if not n or n == "-" or n in seen:
            return
        # Skip natural persons (short 2-4 CJK names with no company suffix) & placeholders
        if len(n) <= 4 and not any(k in n for k in ("公司", "集团", "厂", "院", "局", "中心", "银行", "合伙")):
            return
        if "其他" in n:
            return
        seen.add(n)
        r_str = _text(ratio) or "-"
        if isinstance(status, dict):
            st_str = _text(status.get("value") or status.get("second") or status.get("first")) or "-"
        else:
            st_str = _text(status) or "-"
        out.append({"name": n, "relation": rel, "ratio": r_str, "status": st_str})

    # Prefer active controlled/invested companies first, then corporate holders
    for item in _first_list(inv_res):
        if len(out) >= max_entities:
            break
        _add(item.get("name") or item.get("entName") or item.get("investEnterprise"), "对外投资(L1)", item.get("ratio") or item.get("fundedRatio"), item.get("operStatus"))

    g4 = _as_result(g4_res) if not _is_err(g4_res) else {}
    if isinstance(g4, dict):
        for h in (g4.get("calHolderList") or []):
            if len(out) >= max_entities:
                break
            if isinstance(h, dict):
                htype = _text(h.get("type"))
                if "自然人" in htype:
                    continue
                _add(h.get("name"), f"上层股东(L{h.get('level', 1)})", h.get("ratio"), "存续参考")
    return out[:max_entities]


async def _probe_async(enterprise: str, max_entities: int) -> Dict[str, Any]:
    errors: List[str] = []
    affiliate_rows: List[Dict[str, Any]] = []
    news_summary: Dict[str, Any] = {"total": "-", "negative": "-", "positive": "-", "neutral": "-", "negative_items": []}

    async with _SiblingClient(["enterprise", "enterprise-risk", "news"]) as cli:
        g4_res, inv_res = await asyncio.gather(
            cli.call("enterprise", "enterprise_get_four_level_graph", {"matchKeyword": enterprise, "keywordType": "name"}),
            cli.call("enterprise", "enterprise_get_enterprise_invest_info", {"keyword": enterprise}),
        )
        if _is_err(g4_res) and _is_err(inv_res):
            errors.append(f"关联主体图谱获取失败: {g4_res.get('_error')}")

        targets = _discover_affiliates(enterprise, g4_res, inv_res, max_entities) if max_entities > 0 else []

        # Probe target company negative news + each affiliate's risk profile
        news_stats_task = cli.call("news", "news_bigdata_news_stats", {"matchKeyword": enterprise, "keywordType": "name"})
        news_neg_task = cli.call("news", "news_bigdata_news_list", {"matchKeyword": enterprise, "keywordType": "name", "sentimentLabel": 0, "pageIndex": 1, "pageSize": 8})

        async def _one_aff(t: Dict[str, str]) -> Dict[str, Any]:
            nm = t["name"]
            sc_res, lt_res, xg_res = await asyncio.gather(
                cli.call("enterprise-risk", "enterprise_risk_insight_score", {"matchKeyword": nm, "keywordType": "name"}),
                cli.call("enterprise-risk", "risk_insight_litigation_risk_profile", {"matchKeyword": nm, "keywordType": "name"}),
                cli.call("enterprise-risk", "risk_insight_consumption_restrictions", {"matchKeyword": nm, "keywordType": "name", "pageIndex": 1, "pageSize": 5}),
            )
            sc = _as_result(sc_res) if not _is_err(sc_res) else {}
            lt = _as_result(lt_res) if not _is_err(lt_res) else {}
            lp = lt.get("profile") if isinstance(lt, dict) and isinstance(lt.get("profile"), dict) else (lt if isinstance(lt, dict) else {})
            ex_cnt = _pick_int(lp, "enforcementTotal", "executedCount", "bzxrCount") or 0
            sx_cnt = _pick_int(lp, "edTotal", "dishonestCount", "sxCount") or 0
            xg_cnt = _pick_int(lp, "limitedTotal", "limitHighCount", "xgCount") or len(_first_list(xg_res))
            kt_cnt = _pick_int(lp, "caKaitingTotal", "courtCount", "ktggCount") or 0
            ws_cnt = _pick_int(lp, "jdTotal", "judgementCount", "cpwsCount") or 0
            score_v = sc.get("score") if isinstance(sc, dict) else None
            flags: List[str] = []
            if sx_cnt > 0:
                flags.append(f"失信({sx_cnt})")
            if xg_cnt > 0:
                flags.append(f"限高({xg_cnt})")
            if ex_cnt > 0:
                flags.append(f"被执行({ex_cnt})")
            if kt_cnt > 0:
                flags.append(f"开庭({kt_cnt})")
            if ws_cnt > 0:
                flags.append(f"裁判文书({ws_cnt})")
            severity = "高关注" if (sx_cnt > 0 or xg_cnt > 0) else ("中关注" if (ex_cnt > 0 or kt_cnt >= 5) else "提示参考")
            return {
                "name": nm,
                "relation": t["relation"],
                "ratio": t["ratio"],
                "status": t["status"],
                "risk_score": str(score_v) if score_v is not None else "-",
                "risk_level": _text(sc.get("riskLevel") or sc.get("grade")) or "-" if isinstance(sc, dict) else "-",
                "risk_flags": "、".join(flags) or "暂无司法红线命中",
                "severity": severity,
                "has_contagion": bool(sx_cnt > 0 or xg_cnt > 0 or ex_cnt > 0 or kt_cnt >= 5),
            }

        aff_coros = [_one_aff(t) for t in targets]
        n_stats_res, n_neg_res, *aff_res = await asyncio.gather(news_stats_task, news_neg_task, *aff_coros)
        affiliate_rows = sorted(
            aff_res,
            key=lambda x: (0 if x["severity"] == "高关注" else (1 if x["severity"] == "中关注" else 2), x["name"]),
        )

        ns = _as_result(n_stats_res) if not _is_err(n_stats_res) else {}
        if isinstance(ns, dict):
            s_sub = ns.get("newsSentimentStats") if isinstance(ns.get("newsSentimentStats"), dict) else ns
            pos_i = _pick_int(s_sub, "positive", "positiveCount")
            neg_i = _pick_int(s_sub, "negative", "negativeCount")
            neu_i = _pick_int(s_sub, "neutral", "neutralCount")
            unk_i = _pick_int(s_sub, "unknown")
            news_summary["positive"] = pos_i if pos_i is not None else "-"
            news_summary["negative"] = neg_i if neg_i is not None else "-"
            news_summary["neutral"] = neu_i if neu_i is not None else "-"
            tot_i = _pick_int(ns, "total", "newsCount", "totalCount")
            if tot_i is None and any(x is not None for x in (pos_i, neg_i, neu_i)):
                tot_i = sum(x or 0 for x in (pos_i, neg_i, neu_i, unk_i))
            news_summary["total"] = tot_i if tot_i is not None else (ns.get("total") or "-")
        elif _is_err(n_stats_res):
            errors.append(f"舆情统计不可用: {n_stats_res.get('_error')}")

        neg_items = []
        for item in _first_list(n_neg_res)[:8]:
            neg_items.append({
                "title": _text(item.get("newsTitle") or item.get("title") or item.get("name"), limit=90) or "-",
                "date": _text(item.get("newsPublishTime") or item.get("publishTime") or item.get("pubTime") or item.get("publishDate"), limit=10) or "-",
                "source": _text(item.get("newsSource") or item.get("source") or item.get("mediaName")) or "-",
            })
        news_summary["negative_items"] = neg_items

    return {
        "affiliate_contagion": affiliate_rows,
        "probed_affiliates": len(affiliate_rows),
        "news_summary": news_summary,
        "errors": errors,
    }


def probe_affiliates_and_news(enterprise: str, *, max_entities: int = 10) -> Dict[str, Any]:
    """Synchronously probe core parent/subsidiaries across enterprise-risk + negative news."""
    if not enterprise or enterprise == "-":
        return {"affiliate_contagion": [], "probed_affiliates": 0, "news_summary": {"negative_items": []}, "errors": []}
    try:
        return asyncio.run(_probe_async(enterprise, max_entities=max_entities))
    except Exception as exc:
        return {
            "affiliate_contagion": [],
            "probed_affiliates": 0,
            "news_summary": {"negative_items": []},
            "errors": [f"风险关联传导探测异常: {exc}"],
        }
