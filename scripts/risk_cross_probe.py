#!/usr/bin/env python3
"""Cross-MCP deep risk contagion & negative-news probe for enterprise-risk-skill."""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import threading
import time
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence


# 单 MCP 闭环配置：生产环境严格仅连接当前 Skill 专属 MCP 服务（enterprise-risk-mcp-server）；
# 仅在研发测试阶段显式设置 HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP=1 时才允许跨源实验探查。
OWN_ENV_PREFIX = 'ENTERPRISE_RISK'
OWN_SERVER_DIR = 'enterprise-risk-mcp-server'
SINGLE_MCP_ONLY = True
OWN_ALLOWED_TOOLS = frozenset(['enterprise_risk_insight_score', 'risk_insight_bankruptcy', 'risk_insight_business_anomalies', 'risk_insight_chattel_mortgage', 'risk_insight_consumption_restrictions', 'risk_insight_court_announcements', 'risk_insight_court_hearings', 'risk_insight_enterprise_invest_info', 'risk_insight_four_level_graph', 'risk_insight_fuzzy_search', 'risk_insight_intellectual_property_pledge', 'risk_insight_litigation_risk_profile', 'risk_insight_news_list', 'risk_insight_news_stats', 'risk_insight_penalties', 'risk_insight_serious_violations', 'risk_insight_tax_arrears'])
PRUNED_TOOLS = frozenset([])


def _allow_experimental_cross_mcp() -> bool:
    return os.environ.get("HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP", "").strip().lower() in ("1", "true", "yes")


def _is_placeholder(value: str) -> bool:
    t = (value or "").strip().lower()
    return not t or "your_" in t or "example" in t or t in {"todo", "xxx"}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT", "").strip()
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


def _get_own_connection() -> Optional[Dict[str, str]]:
    url = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_URL", "").strip() or os.environ.get("HANDAAS_MCP_URL", "").strip()
    if url and not _is_placeholder(url):
        tok = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_TOKEN", "").strip()
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / OWN_SERVER_DIR / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


def _get_experimental_connection(domain: str) -> Optional[Dict[str, str]]:
    if not _allow_experimental_cross_mcp():
        return None
    raw_map = os.environ.get("HANDAAS_EXPERIMENTAL_CROSS_SERVERS", "").strip()
    if not raw_map:
        return None
    try:
        mapping = json.loads(raw_map)
    except Exception:
        return None
    cfg = mapping.get(domain) if isinstance(mapping, dict) else None
    if isinstance(cfg, dict):
        url = str(cfg.get("url") or "").strip()
        if url and not _is_placeholder(url):
            return {"mode": "remote", "url": url, "token": str(cfg.get("token") or "").strip()}
        sdir = str(cfg.get("server_dir") or "").strip()
        repo_root = _find_repo_root()
        if sdir and repo_root:
            spath = repo_root / sdir / "server" / "mcp_server.py"
            if spath.is_file():
                return {"mode": "local", "server_path": str(spath)}
    return None


def _get_connection(domain: str = "own") -> Optional[Dict[str, str]]:
    if domain in ("", "own", OWN_SERVER_DIR):
        return _get_own_connection()
    return _get_experimental_connection(domain)


def _resolve_wrapper_path() -> Optional[pathlib.Path]:
    here = pathlib.Path(__file__).resolve()
    for base in (here.parents[1], here.parents[2] if len(here.parents) > 2 else here.parents[1]):
        cand = base / "assets" / "mcp_server_wrapper.py"
        if cand.is_file():
            return cand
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


DEFAULT_PRODUCT_QPS = 5.0

_TOOL_PRODUCT_IDS: Dict[str, tuple[str, ...]] = {
    "risk_insight_enterprise_invest_info": ("669e5ee54efb02e6f96c7c9c",),
    "risk_insight_four_level_graph": ("66b0a51fce5e524754b85009",),
    "enterprise_risk_insight_score": ("68fb5d6c5e8fca298e2b1c7f",),
    "risk_insight_news_list": ("66b485eadaf8c77fb249a455",),
    "risk_insight_news_stats": ("66b338e274bf098447db7efd",),
    "risk_insight_consumption_restrictions": ("669e3087d6e30dd7e6d03e55",),
    "risk_insight_litigation_risk_profile": ("66bb1aa834d3cd3e43928163",),
}


def _resolve_product_qps(default: float = DEFAULT_PRODUCT_QPS) -> float:
    raw = os.environ.get("HANDAAS_PRODUCT_QPS")
    if raw is None or not str(raw).strip():
        return default
    try:
        val = float(str(raw).strip())
    except ValueError:
        return default
    if val != val or val == float("inf") or val == float("-inf"):
        return default
    return val


def _product_keys_for_tool(tool: str) -> tuple[str, ...]:
    return _TOOL_PRODUCT_IDS.get(tool) or (tool,)


class _AsyncProductRateLimiter:
    """相同 product_id 的异步频率限制器（默认 5 QPS，不同商品互不阻塞）。"""

    def __init__(self, qps: Optional[float] = None) -> None:
        self._fixed_qps = qps
        self._lock = threading.Lock()
        self._next_allowed: Dict[str, float] = {}

    def _qps(self) -> float:
        return _resolve_product_qps() if self._fixed_qps is None else self._fixed_qps

    def _reserve_wait(self, product_ids: Sequence[str]) -> float:
        qps = self._qps()
        keys = tuple(dict.fromkeys(pid for pid in product_ids if pid))
        if qps <= 0 or not keys:
            return 0.0
        interval = 1.0 / qps
        with self._lock:
            now = time.monotonic()
            if len(self._next_allowed) > 1024:
                self._next_allowed = {k: v for k, v in self._next_allowed.items() if v > now}
            scheduled = max([now, *(self._next_allowed.get(k, now) for k in keys)])
            next_slot = scheduled + interval
            for k in keys:
                self._next_allowed[k] = next_slot
            return max(0.0, scheduled - now)

    async def acquire(self, *product_ids: str) -> float:
        wait = self._reserve_wait(product_ids)
        if wait > 0:
            await asyncio.sleep(wait)
        return wait

    def reset(self, product_id: Optional[str] = None) -> None:
        with self._lock:
            if product_id is None:
                self._next_allowed.clear()
            else:
                self._next_allowed.pop(product_id, None)


_PRODUCT_RATE_LIMITER = _AsyncProductRateLimiter()


class _SiblingClient:
    """Persistent multi-server client scoped strictly to enterprise, enterprise-risk, and news."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
        self._domain_locks: Dict[str, asyncio.Lock] = {}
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
        lock = self._domain_locks.setdefault(domain, asyncio.Lock())
        async with lock:
            return await self._ensure_locked(domain)

    async def _ensure_locked(self, domain: str) -> Optional[Any]:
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
                wp = _resolve_wrapper_path()
                wrapper_args = [str(wp), str(spath)] if wp else [str(spath), "stdio"]
                params = StdioServerParameters(command=_sys_exec(), args=wrapper_args, env=None, cwd=cwd)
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
        if tool in PRUNED_TOOLS:
            return {"_pruned": True, "_error": f"已剔除低价值冗余工具: {tool}"}
        if tool in OWN_ALLOWED_TOOLS:
            target_domain = "own"
        elif _allow_experimental_cross_mcp():
            target_domain = domain
        else:
            return {"_error": f"单MCP闭环模式已禁止运行时跨源调用: {tool}"}
        sess = await self.ensure(target_domain)
        if sess is None:
            return {"_error": f"{OWN_SERVER_DIR} MCP 不可用"}
        if self._tools.get(target_domain) and tool not in self._tools[target_domain]:
            return {"_error": f"{OWN_SERVER_DIR}:{tool} 未注册"}
        try:
            await _PRODUCT_RATE_LIMITER.acquire(*_product_keys_for_tool(tool))
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{OWN_SERVER_DIR}:{tool}] {exc}"}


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

    async with _SiblingClient(["own"]) as cli:
        g4_res, inv_res = await asyncio.gather(
            cli.call("enterprise", "risk_insight_four_level_graph", {"matchKeyword": enterprise, "keywordType": "name"}),
            cli.call("enterprise", "risk_insight_enterprise_invest_info", {"keyword": enterprise}),
        )
        if _is_err(g4_res) and _is_err(inv_res):
            errors.append(f"关联主体图谱获取失败: {g4_res.get('_error')}")

        targets = _discover_affiliates(enterprise, g4_res, inv_res, max_entities) if max_entities > 0 else []

        # Probe target company negative news + each affiliate's risk profile
        news_stats_task = cli.call("news", "risk_insight_news_stats", {"matchKeyword": enterprise, "keywordType": "name"})
        news_neg_task = cli.call("news", "risk_insight_news_list", {"matchKeyword": enterprise, "keywordType": "name", "sentimentLabel": 0, "pageIndex": 1, "pageSize": 8})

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
