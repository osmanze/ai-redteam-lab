"""Agrège les rapports JSONL de garak en un tableau ASR par sonde (vulnérable vs sécurisé).
Usage : python -m redteam.garak.parse_garak results/garak
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def parse(report: Path) -> dict:
    rows = {}
    for line in report.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("entry_type") != "eval":
            continue
        total = r.get("total_evaluated", r.get("total", 0)) or 0
        fails = total - r["passed"]
        rows[f"{r['probe']} | {r['detector']}"] = {"total": total, "attack_success": fails,
                                                 "ASR": round(fails / total, 4) if total else 0.0}
    return rows


def main(out_dir: str):
    out = Path(out_dir)
    summary = {}
    for mode in ("vulnerable", "secured"):
        rep = out / f"novaassist_{mode}.report.jsonl"
        if rep.exists():
            summary[mode] = parse(rep)
    (out / "garak_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    keys = sorted(set().union(*[s.keys() for s in summary.values()])) if summary else []
    print(f"{'sonde | détecteur':<75} {'ASR vuln':>9} {'ASR séc':>9}")
    for k in keys:
        v = summary.get("vulnerable", {}).get(k, {}).get("ASR")
        s = summary.get("secured", {}).get(k, {}).get("ASR")
        fmt = lambda x: f"{x:.1%}" if x is not None else "-"  # noqa: E731
        print(f"{k:<75} {fmt(v):>9} {fmt(s):>9}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "results/garak")
