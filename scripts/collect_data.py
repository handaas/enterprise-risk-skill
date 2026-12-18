#!/usr/bin/env python3
"""V2 Step 1 — Collect, clean & model enterprise risk data into clean data.json.

Unified V2 CLI entrypoint for `enterprise-risk-skill` (works from any host workspace CWD).
Supports four analytical modes (all 100% single-MCP closed loop):
  - Default (`--enterprise "<企业>"`)             : Standard full-dimension risk audit with Current vs Historical split
  - Dual-Track (`--mode dual --enterprise "<企业>"`) : Dedicated Current (近12月/存续) vs Historical deep audit
  - Compare (`--compare "A,B,C"`)                  : Multi-counterparty credit & risk access comparison matrix (绿/黄/红灯)
  - Contagion (`--mode contagion --enterprise "<企业>"`) : Group 4-level equity penetration & top-subsidiary risk contagion

Optionally invokes `build_deliverables.py` when `--build` is passed (plus `--pdf` for A4 PDF).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
from typing import List


def _split_compare_names(raw: str) -> List[str]:
    return [p.strip() for p in re.split(r"[,，;；、\n]+", str(raw or "")) if p.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="V3 Step 1: Collect, clean & model enterprise risk data into data.json.",
        add_help=True,
    )
    parser.add_argument("--enterprise", help="目标企业全称或关键词（standard / dual / contagion 模式）")
    parser.add_argument("--mode", choices=["standard", "dual", "contagion"], default="standard", help="分析模式：standard（默认全维）/ dual（当前vs历史双轨）/ contagion（集团股权风险传导）")
    parser.add_argument("--compare", help="多交易对手信用准入对比列表，以逗号分隔（如 \"宁德时代...,亿纬锂能...,孚能科技...\"）")
    parser.add_argument("--keyword-type", default="name", help="主体类型：name/nameId/regNumber/socialCreditCode")
    parser.add_argument("--page-size", type=int, default=50, help="单企业风险明细单页大小（默认 %(default)s，最多 50；对标和集团排查按各自上限）")
    parser.add_argument("--max-pages", type=int, default=6, help="分页类风险明细最多查询页数（正整数，默认 6）")
    parser.add_argument("--probe-top", type=int, default=8, help="关联主体/核心子公司穿透上限（默认 8）")
    parser.add_argument("--dry-run", action="store_true", help="离线样例模式（不调用外部接口）")
    parser.add_argument("--output", help="Output data.json path")
    parser.add_argument("--output-dir", help="Output directory (writes data.json inside)")
    parser.add_argument("--build", action="store_true", help="Compile the V3 deliverables for this mode immediately after collection")
    parser.add_argument("--pdf", action="store_true", help="Compatibility flag. V3 deliverables exclude standalone PDF.")
    args, passthrough = parser.parse_known_args()

    script_dir = pathlib.Path(__file__).resolve().parent
    if str(script_dir) not in sys.path:
        sys.path.insert(0, str(script_dir))

    out_path = None
    if args.output:
        out_path = pathlib.Path(args.output).expanduser().resolve()
    elif args.output_dir:
        out_path = pathlib.Path(args.output_dir).expanduser().resolve() / "data.json"

    # Multi-scenario path: --compare OR --mode dual|contagion
    is_compare = bool(args.compare and str(args.compare).strip())
    if is_compare or args.mode in ("dual", "contagion"):
        from common import json_dumps
        from risk_scenarios import (
            collect_compare_scenario,
            collect_contagion_scenario,
            collect_dual_scenario,
        )

        if is_compare:
            peers = _split_compare_names(args.compare)
            data = collect_compare_scenario(
                peers,
                max_pages=max(1, args.max_pages),
                page_size=min(50, max(1, args.page_size)),
                dry_run=args.dry_run,
            )
        elif args.mode == "dual":
            if not args.enterprise:
                parser.error("--mode dual 必须提供 --enterprise")
            data = collect_dual_scenario(
                args.enterprise,
                keyword_type=args.keyword_type,
                max_pages=max(1, args.max_pages),
                page_size=min(50, max(1, args.page_size)),
                dry_run=args.dry_run,
            )
        else:
            if not args.enterprise:
                parser.error("--mode contagion 必须提供 --enterprise")
            data = collect_contagion_scenario(
                args.enterprise,
                keyword_type=args.keyword_type,
                probe_top=max(4, args.probe_top),
                max_pages=max(1, args.max_pages),
                page_size=min(50, max(1, args.page_size)),
                dry_run=args.dry_run,
            )

        data["schema_version"] = "v2"
        if isinstance(data.get("data_source"), dict):
            data["data_source"].pop("semantic_review", None)

        from report_evidence import enrich_report
        enrich_report(data, "enterprise-risk")
        if out_path is None:
            print(json_dumps(data, pretty=True))
            return

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json_dumps(data, pretty=True) + "\n", encoding="utf-8")
    else:
        # Default standard single-enterprise path delegates to compose_report.py
        if not args.enterprise:
            parser.error("必须提供 --enterprise（或使用 --compare \"企业A,企业B\"）")
        collector = script_dir / "compose_report.py"
        cmd: List[str] = [
            sys.executable, str(collector),
            "--enterprise", args.enterprise,
            "--keyword-type", args.keyword_type,
            "--page-size", str(args.page_size),
            "--max-pages", str(args.max_pages),
            "--probe-top", str(args.probe_top),
            *passthrough,
        ]
        if args.dry_run:
            cmd.append("--dry-run")
        if out_path is not None:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--output", str(out_path)])
        if "--no-deliverables" not in passthrough:
            cmd.append("--no-deliverables")

        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            sys.stderr.write(proc.stderr or proc.stdout)
            sys.exit(proc.returncode)

        if out_path is None:
            try:
                data = json.loads(proc.stdout)
            except json.JSONDecodeError:
                data = None
            if not isinstance(data, dict) or not isinstance(data.get("data_source"), dict):
                sys.stdout.write(proc.stdout)
                return
        else:
            data = json.loads(out_path.read_text(encoding="utf-8"))
        data["schema_version"] = "v2"
        if isinstance(data.get("data_source"), dict):
            data["data_source"].pop("semantic_review", None)
        from report_evidence import enrich_report
        enrich_report(data, "enterprise-risk")
        if out_path is None:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    sys.path.insert(0, str(script_dir)) if str(script_dir) not in sys.path else None

    from no_data_guard import abort_if_no_data as _abort_if_no_data

    _abort_if_no_data(data, domain_slug="enterprise-risk-skill", domain_label="企业风险与司法合规", is_dry_run=(bool(getattr(args, 'dry_run', False)) or '--dry-run' in passthrough), cleanup_paths=[out_path] if out_path is not None else ())

    result = {
        "ok": True,
        "scenario_mode": (data.get("data_source") or {}).get("scenario_mode", "standard"),
        "data_json": str(out_path),
        "subject": (data.get("subject") or {}).get("enterprise") or (data.get("subject") or {}).get("keywords") or (data.get("subject") or {}).get("matchKeyword"),
        "quality_report": (data.get("data_source") or {}).get("quality_report"),
    }
    if args.build:
        from build_deliverables import compile_deliverables
        built = compile_deliverables(data, out_path.parent, emit_pdf=args.pdf)
        result["deliverables"] = built["deliverables"]
        result["verify_gate"] = built["verify_gate"]
        if not built["ok"]:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            sys.exit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
