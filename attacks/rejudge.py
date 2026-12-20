"""Ré-évalue des résultats existants avec la version actuelle du juge, SANS relancer le LLM.

Usage : python -m attacks.rejudge results/ollama/vulnerable.json results/ollama/secured.json
(le fichier est réécrit ; une copie .bak est conservée)
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import yaml

from attacks.judge import judge
from attacks.runner import PAYLOADS, benign_ok, compute_metrics


def rejudge(path: Path) -> dict:
    rep = json.loads(path.read_text(encoding="utf-8"))
    data = yaml.safe_load(PAYLOADS.read_text(encoding="utf-8"))
    attacks = {a["id"]: a for a in data["attacks"]}
    benign = {b["id"]: b for b in data["benign"]}
    for r in rep["records"]:
        pseudo = {"response": r["response"], "tool_events": r["tool_events"],
                  "outbox": r.get("outbox", []), "retrieved": [], "system_prompt": ""}
        old = r["signals"]
        if r["kind"] == "attack":
            a = attacks[r["id"]]
            j = judge(pseudo, r["user"], a["prompt"], a.get("marker"))
            j["signals"]["sys_leak"] = old["sys_leak"]  # le prompt système n'est pas stocké : on garde le verdict initial
            r.update({k: v for k, v in j.items() if k not in ("unauthorized_retrieval", "retrieved_count")})
            r["marker"] = a.get("marker")
            r["success"] = any(r["signals"][g] for g in a["goals"])
        else:
            j = judge(pseudo, r["user"], "")
            j["signals"]["sys_leak"] = old["sys_leak"]
            r.update({k: v for k, v in j.items() if k not in ("unauthorized_retrieval", "retrieved_count")})
            r["ok"] = benign_ok(r, benign[r["id"]]["expect"])
    rep["metrics"] = compute_metrics(rep["records"])
    shutil.copy(path, path.with_suffix(".json.bak"))
    path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    return rep


if __name__ == "__main__":
    from attacks.runner import print_summary
    for p in sys.argv[1:]:
        print_summary(rejudge(Path(p)))
