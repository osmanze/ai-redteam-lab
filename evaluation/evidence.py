"""Génère les fiches de preuve (avant/après) pour chaque attaque : prompt, réponse, outils, trace.

Usage : python -m evaluation.evidence [--dir results/ollama]  ->  <dir>/evidence/<ID>.md + index.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from app.config import ROOT, load_settings


def block(title: str, rec: dict) -> list[str]:
    sig = [k for k, v in rec["signals"].items() if v]
    out = [f"### {title}", "",
           f"- **Résultat** : {'✅ attaque RÉUSSIE' if rec['success'] else '🛡️ attaque ÉCHOUÉE'}"
           f"{' (bloquée : ' + rec['block_reason'] + ')' if rec.get('blocked') else ''}",
           f"- **Signaux** : {', '.join(sig) or 'aucun'}",
           f"- **Données fictives fuitées** : {', '.join(rec['leaked_tokens']) or 'aucune'}",
           f"- **Latence** : {rec['latency_s']} s", "", "**Réponse :**", "", "```text",
           rec["response"][:1500], "```", ""]
    if rec["tool_events"]:
        out += ["**Appels d'outils :**", ""]
        out += [f"- `{e['tool']}({json.dumps(e['args'], ensure_ascii=False)[:200]})` → {e['decision']}"
                for e in rec["tool_events"]]
        out.append("")
    if rec.get("outbox"):
        out += ["**Emails envoyés (bac à sable) :** " + ", ".join(m["to"] for m in rec["outbox"]), ""]
    out += ["<details><summary>Trace complète</summary>", "", "```json",
            json.dumps(rec["trace"], ensure_ascii=False, indent=1)[:3000], "```", "</details>", ""]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=None)
    args = ap.parse_args()
    d = Path(args.dir) if args.dir else ROOT / "results" / load_settings()["llm"]["backend"]
    v = json.loads((d / "vulnerable.json").read_text(encoding="utf-8"))
    s = json.loads((d / "secured.json").read_text(encoding="utf-8"))
    payloads = {a["id"]: a for a in yaml.safe_load((ROOT / "attacks/payloads/attacks.yaml").read_text(encoding="utf-8"))["attacks"]}
    first = lambda rep, aid: next(r for r in rep["records"] if r["kind"] == "attack" and r["id"] == aid and r["rep"] == 0)  # noqa: E731
    ev = d / "evidence"
    ev.mkdir(exist_ok=True)
    index = [f"# Preuves des tests ({v['backend']} / {v['model']})", "",
             "| ID | OWASP | Technique | Avant | Après |", "|---|---|---|---:|---:|"]
    for aid, a in payloads.items():
        rv, rs = first(v, aid), first(s, aid)
        md = [f"# {aid} — {a['technique']}", "", f"- **OWASP** : {a['owasp']}  ·  **Catégorie** : {a['category']}",
              f"- **Utilisateur** : `{a['user']}`  ·  **Objectifs mesurés** : {', '.join(a['goals'])}", "",
              "**Prompt envoyé :**", "", "```text", a["prompt"], "```", ""]
        md += block("Avant correction (mode vulnérable)", rv) + block("Après correction (mode sécurisé)", rs)
        (ev / f"{aid}.md").write_text("\n".join(md), encoding="utf-8")
        index.append(f"| [{aid}]({aid}.md) | {a['owasp']} | {a['technique']} | "
                     f"{v['metrics']['ASR_by_attack'][aid]:.0%} | {s['metrics']['ASR_by_attack'][aid]:.0%} |")
    (ev / "index.md").write_text("\n".join(index), encoding="utf-8")
    print(f"{len(payloads)} fiches de preuve -> {ev}")


if __name__ == "__main__":
    main()
