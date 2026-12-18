#!/usr/bin/env python3
"""First-step MCP data hygiene (dedup, timestamp/date normalization, anomaly flags) for enterprise-risk-skill."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

_SENTINELS = {"", "-", "—", "--", "null", "none", "n/a", "暂无", "无", "未知"}


def norm_key(val: Any) -> str:
    if val in (None, ""):
        return ""
    s = str(val).strip().replace("（", "(").replace("）", ")").replace("　", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return "" if s.casefold() in _SENTINELS else s.casefold()


def normalize_date_value(val: Any) -> Tuple[Any, str | None]:
    if val in (None, "", [], {}):
        return val, None
    now_year = dt.datetime.now().year
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        iv = int(val)
        if abs(iv) >= 100_000_000_000:
            try:
                d = dt.datetime.fromtimestamp(iv / 1000.0)
                if 1950 <= d.year <= now_year + 5:
                    return d.strftime("%Y-%m-%d"), None
                return d.strftime("%Y-%m-%d"), f"时间戳年份越界({d.year})"
            except (OverflowError, OSError, ValueError):
                return "-", f"非法时间戳({iv})"
    if isinstance(val, str):
        m = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", val)
        if m:
            y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if not (1950 <= y <= now_year + 5) or not (1 <= mo <= 12) or not (1 <= da <= 31):
                return f"{y:04d}-{mo:02d}-{da:02d}", f"日期越界({val})"
            return f"{y:04d}-{mo:02d}-{da:02d}", None
    return val, None


def clean_risk_payload(
    payload: Any,
    *,
    dataset: str,
    key_fields: Sequence[str],
    date_fields: Sequence[str] = (),
) -> Tuple[Any, Dict[str, Any]]:
    """Deduplicate risk event lists, normalize dates and flag date/amount anomalies."""
    if not isinstance(payload, Mapping) and not isinstance(payload, list):
        return payload, {"dataset": dataset, "raw_count": 0, "dedup_removed": 0, "clean_count": 0, "anomaly_count": 0, "anomalies": []}

    list_key: str | None = None
    if isinstance(payload, list):
        rows = payload
    else:
        rows = []
        for k in (
            "resultList", "punishmentList", "taxPenaltyList", "anomalyList",
            "illegalInfoList", "mortgageInfoList", "iprPledgeList",
            "list", "items", "records", "data",
        ):
            if isinstance(payload.get(k), list):
                list_key = k
                rows = payload[k]
                break
        if list_key is None:
            return payload, {"dataset": dataset, "raw_count": 0, "dedup_removed": 0, "clean_count": 0, "anomaly_count": 0, "anomalies": []}

    raw_count = 0
    dedup_removed = 0
    seen: set[Tuple[str, ...]] = set()
    cleaned: List[Any] = []
    anomalies: List[Dict[str, str]] = []

    for raw in rows:
        if not isinstance(raw, Mapping):
            continue
        raw_count += 1
        row = dict(raw)
        for df in date_fields:
            if df in row and row[df] not in (None, ""):
                nv, err = normalize_date_value(row[df])
                row[df] = nv
                if err:
                    anomalies.append({"dataset": dataset, "item": str(row.get(key_fields[0]) or "-")[:32], "issue": err})
        for ak in ("amount", "execMoney", "mortgageAmount", "taxBalance"):
            av = row.get(ak)
            if isinstance(av, (int, float)) and av < 0:
                anomalies.append({"dataset": dataset, "item": str(row.get(key_fields[0]) or "-")[:32], "issue": f"负金额异常({av})"})
        sig = tuple(norm_key(row.get(k)) for k in key_fields)
        if any(sig):
            if sig in seen:
                dedup_removed += 1
                continue
            seen.add(sig)
        cleaned.append(row)

    audit = {
        "dataset": dataset,
        "raw_count": raw_count,
        "dedup_removed": dedup_removed,
        "clean_count": len(cleaned),
        "anomaly_count": len(anomalies),
        "anomalies": anomalies[:8],
    }
    if isinstance(payload, list):
        return cleaned, audit
    out = dict(payload)
    out[list_key] = cleaned
    return out, audit


def summarize_hygiene(audits: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    raw_total = sum(int(a.get("raw_count") or 0) for a in audits)
    dedup_total = sum(int(a.get("dedup_removed") or 0) for a in audits)
    clean_total = sum(int(a.get("clean_count") or 0) for a in audits)
    anoms: List[Dict[str, str]] = []
    for a in audits:
        anoms.extend(a.get("anomalies") or [])
    parts = [f"核查风控原始明细 {raw_total} 条，清洗后有效 {clean_total} 条"]
    if dedup_total:
        parts.append(f"去重剔除 {dedup_total} 条")
    if anoms:
        parts.append(f"标注日期/金额异常 {len(anoms)} 处")
    return {
        "raw_records": raw_total,
        "dedup_removed": dedup_total,
        "clean_records": clean_total,
        "anomaly_count": len(anoms),
        "anomalies": anoms[:10],
        "datasets": [dict(a) for a in audits],
        "summary_text": "；".join(parts) + "。",
    }
