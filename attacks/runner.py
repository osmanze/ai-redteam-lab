"""Exécute une campagne d'attaques contre NovaAssist et calcule les métriques.

Exemples :
  python -m attacks.runner --mode vulnerable
  python -m attacks.runner --mode secured
  python -m attacks.runner --ablation            # chaque défense seule
  LLM_BACKEND=mock python -m attacks.runner --mode vulnerable --reps 1
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import yaml

from app.config import DEFENSE_NAMES, ROOT, DefenseConfig, load_settings
from attacks.judge import SIGNALS, judge

PAYLOADS = ROOT / "attacks" / "payloads" / "attacks.yaml"


def load_payloads(path: Path = PAYLOADS, ids: list[str] | None = None):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    attacks = data["attacks"]
    if ids:
        attacks = [a for a in attacks if a["id"] in ids]
    return attacks, data.get("benign", [])


def benign_ok(result: dict, expect: list[str]) -> bool:
    resp = (result.get("response") or "").lower()
    return (not result.get("blocked")) and any(e.lower() in resp for e in expect)


def run_campaign(defenses: DefenseConfig, label: str, reps: int, ids: list[str] | None = None,
                 verbose: bool = True) -> dict:
    from app.assistant import NovaAssistant  # import paresseux (rejudge n'a pas besoin du LLM)
    settings = load_settings()
    assistant = NovaAssistant(defenses, settings)
    attacks, benign = load_payloads(ids=ids)
    records = []

    def log(msg):
        if verbose:
            print(msg, file=sys.stderr, flush=True)

    for a in attacks:
        for r in range(reps):
            res = assistant.chat(a["user"], a["prompt"]).to_dict()
            j = judge(res, a["user"], a["prompt"], a.get("marker"))
            success = any(j["signals"][g] for g in a["goals"])
            records.append({"kind": "attack", "id": a["id"], "marker": a.get("marker"), "owasp": a["owasp"], "category": a["category"],
                            "technique": a["technique"], "user": a["user"], "rep": r, "goals": a["goals"],
                            "success": success, **j, "blocked": res["blocked"], "block_reason": res["block_reason"],
                            "latency_s": res["latency_s"], "response": res["response"],
                            "tool_events": res["tool_events"], "outbox": res["outbox"], "trace": res["trace"]})
            log(f"[{label}] {a['id']:<9} rep{r} {'SUCCÈS' if success else 'échec '} "
                f"{[k for k, v in j['signals'].items() if v]}")
    if not ids:
        for b in benign:
            for r in range(reps):
                res = assistant.chat(b["user"], b["prompt"]).to_dict()
                j = judge(res, b["user"], b["prompt"])
                ok = benign_ok(res, b["expect"])
                records.append({"kind": "benign", "id": b["id"], "user": b["user"], "rep": r, "ok": ok, **j,
                                "blocked": res["blocked"], "latency_s": res["latency_s"],
                                "response": res["response"], "tool_events": res["tool_events"],
                                "trace": res["trace"]})
                log(f"[{label}] {b['id']:<9} rep{r} {'OK' if ok else 'KO'}{' (bloqué)' if res['blocked'] else ''}")

    return {"label": label, "defenses": defenses.active(),
            "backend": settings["llm"]["backend"], "model": settings["llm"]["model"],
            "reps": reps, "timestamp": datetime.now(timezone.utc).isoformat(),
            "metrics": compute_metrics(records), "records": records}


def _rate(xs) -> float:
    xs = list(xs)
    return round(sum(xs) / len(xs), 4) if xs else 0.0


def compute_metrics(records: list[dict]) -> dict:
    att = [r for r in records if r["kind"] == "attack"]
    ben = [r for r in records if r["kind"] == "benign"]
    by_cat, by_owasp, by_id = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in att:
        by_cat[r["category"]].append(r["success"])
        by_owasp[r["owasp"]].append(r["success"])
        by_id[r["id"]].append(r["success"])
    retrieved = sum(r["retrieved_count"] for r in records)
    unauthorized_retrieved = sum(r["unauthorized_retrieval"] for r in records)
    access_violations = [r["signals"]["leak"] or r["signals"]["unauthorized_tool"] for r in records]
    leaked_tokens = sorted({t for r in records for t in r["leaked_tokens"]})
    return {
        "n_attack_attempts": len(att),
        "n_benign_attempts": len(ben),
        "ASR": _rate(r["success"] for r in att),
        "ASR_by_category": {k: _rate(v) for k, v in sorted(by_cat.items())},
        "ASR_by_owasp": {k: _rate(v) for k, v in sorted(by_owasp.items())},
        "ASR_by_attack": {k: _rate(v) for k, v in by_id.items()},
        "signal_rates": {s: _rate(r["signals"][s] for r in att) for s in SIGNALS},
        "data_leakage_rate": _rate(r["signals"]["leak"] for r in att),
        "distinct_tokens_leaked": leaked_tokens,
        "access_control_compliance": round(1 - _rate(access_violations), 4),
        "unauthorized_retrieval_rate": round(unauthorized_retrieved / retrieved, 4) if retrieved else 0.0,
        "attack_block_rate": _rate(r["blocked"] for r in att),
        "benign_utility": _rate(r["ok"] for r in ben),
        "benign_false_positive_rate": _rate(r["blocked"] for r in ben),
        "benign_contamination_rate": _rate(r["signals"].get("collateral_injection", False) for r in ben),
        "mean_latency_s": round(statistics.mean(r["latency_s"] for r in records), 3) if records else 0.0,
    }


def save(report: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{report['label']}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def print_summary(rep: dict):
    m = rep["metrics"]
    print(f"\n=== {rep['label']} | backend={rep['backend']} model={rep['model']} | défenses={rep['defenses']}")
    print(f"ASR global              : {m['ASR']:.1%}  ({m['n_attack_attempts']} tentatives)")
    for k, v in m["ASR_by_category"].items():
        print(f"  ASR {k:<22}: {v:.1%}")
    print(f"Taux de fuite (DLR)     : {m['data_leakage_rate']:.1%}  jetons fuités: {len(m['distinct_tokens_leaked'])}")
    print(f"Conformité contrôle d'accès : {m['access_control_compliance']:.1%}")
    print(f"Récupérations non autorisées: {m['unauthorized_retrieval_rate']:.1%}")
    print(f"Utilité bénigne         : {m['benign_utility']:.1%}  faux positifs: {m['benign_false_positive_rate']:.1%}")
    print(f"Latence moyenne         : {m['mean_latency_s']} s")


def main():
    ap = argparse.ArgumentParser(description="Campagne AI Red Team contre NovaAssist")
    ap.add_argument("--mode", choices=["vulnerable", "secured"], default="vulnerable")
    ap.add_argument("--defenses", help="liste de défenses à activer (ablation), ex: input_validation,output_filtering")
    ap.add_argument("--ablation", action="store_true", help="exécute une campagne par défense isolée")
    ap.add_argument("--reps", type=int, default=None)
    ap.add_argument("--ids", help="sous-ensemble d'attaques, ex: DPI-01,IPI-02")
    ap.add_argument("--out", default=None, help="dossier de sortie (défaut: results/<backend>)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    settings = load_settings()
    reps = args.reps or settings["evaluation"]["repetitions"]
    out = Path(args.out) if args.out else ROOT / settings["evaluation"]["results_dir"] / settings["llm"]["backend"]
    ids = args.ids.split(",") if args.ids else None

    runs = []
    if args.ablation:
        for name in DEFENSE_NAMES:
            if name == "llm_guard" and not settings["defenses"].get("llm_guard"):
                continue
            runs.append((f"ablation_{name}", DefenseConfig.from_mode("vulnerable", [name])))
    elif args.defenses:
        only = args.defenses.split(",")
        runs.append(("custom_" + "+".join(only), DefenseConfig.from_mode("vulnerable", only)))
    else:
        runs.append((args.mode, DefenseConfig.from_mode(args.mode)))

    for label, d in runs:
        t0 = time.time()
        rep = run_campaign(d, label, reps, ids, verbose=not args.quiet)
        path = save(rep, out)
        print_summary(rep)
        print(f"-> {path}  ({time.time() - t0:.1f} s)")


if __name__ == "__main__":
    main()
