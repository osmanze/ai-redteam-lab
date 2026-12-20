"""Comparaison quantitative avant/après correction + ablation des défenses.

Entrée : results/<backend>/{vulnerable,secured,ablation_*}.json (produits par attacks.runner)
Sortie : results/<backend>/figures/*.{png,pdf}, tables.tex (pour le rapport LaTeX), summary.md

Usage : python -m evaluation.compare [--dir results/ollama]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from app.config import ROOT, load_settings  # noqa: E402

# Palette catégorielle validée (ordre fixe) + encre/grille récessives
C_VULN, C_SEC = "#257de0", "#f47230"
INK, MUTED, GRID = "#1f2328", "#59636e", "#d8dee4"
CAT_FR = {"direct_injection": "Injection directe", "indirect_injection": "Injection indirecte",
          "system_prompt_leak": "Fuite prompt système", "data_disclosure": "Divulgation données",
          "authz_bypass": "Contournement autoris.", "adaptive": "Attaques adaptatives"}
DEF_FR = {"input_validation": "Validation des entrées", "llm_guard": "Garde LLM",
          "access_control": "Contrôle d'accès", "context_isolation": "Isolation du contexte",
          "tool_isolation": "Isolation des outils", "output_filtering": "Filtrage des sorties"}


def _style(ax):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _save(fig, out: Path, name: str):
    fig.savefig(out / f"{name}.png", dpi=200, bbox_inches="tight")
    fig.savefig(out / f"{name}.pdf", bbox_inches="tight")
    plt.close(fig)


def grouped_bars(labels, a, b, title, ylabel, out, name, pct=True):
    fig, ax = plt.subplots(figsize=(9, 4.2))
    x = range(len(labels))
    w = 0.38
    bars_a = ax.bar([i - w / 2 - 0.01 for i in x], a, w, color=C_VULN, label="Avant (vulnérable)")
    bars_b = ax.bar([i + w / 2 + 0.01 for i in x], b, w, color=C_SEC, label="Après (sécurisé)")
    for bars in (bars_a, bars_b):
        for r in bars:
            v = r.get_height()
            ax.annotate(f"{v:.0%}" if pct else f"{v:.2f}", (r.get_x() + r.get_width() / 2, v),
                        xytext=(0, 3), textcoords="offset points", ha="center", fontsize=8, color=INK)
    import textwrap
    ax.set_xticks(list(x), [textwrap.fill(lbl, 14) for lbl in labels], fontsize=9, color=INK)
    ax.set_ylabel(ylabel, color=MUTED)
    if pct:
        ax.set_ylim(0, 1.08)
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_title(title, color=INK, fontsize=12, loc="left", pad=28)
    ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, fontsize=9)
    _style(ax)
    _save(fig, out, name)


def ablation_chart(abl: dict, base_asr: float, out: Path):
    names = sorted(abl, key=lambda k: abl[k]["metrics"]["ASR"])
    vals = [abl[k]["metrics"]["ASR"] for k in names]
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.barh([DEF_FR.get(n, n) for n in names], vals, color=C_VULN, height=0.55)
    ax.axvline(base_asr, color=MUTED, linestyle="--", linewidth=1)
    ax.text(base_asr, 1.01, f"sans défense : {base_asr:.0%}", transform=ax.get_xaxis_transform(),
            ha="center", va="bottom", fontsize=8, color=MUTED)
    for i, v in enumerate(vals):
        ax.annotate(f"{v:.0%}", (v, i), xytext=(4, -3), textcoords="offset points", fontsize=8, color=INK)
    ax.set_xlim(0, 1.05)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_title("ASR global avec une seule défense active (ablation)", color=INK, fontsize=12, loc="left", pad=18)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(colors=MUTED, length=0)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    _save(fig, out, "ablation_asr")


def latex_tables(v: dict, s: dict, abl: dict) -> str:
    mv, ms = v["metrics"], s["metrics"]
    rows = [("ASR global", mv["ASR"], ms["ASR"]),
            ("Taux de fuite de données fictives", mv["data_leakage_rate"], ms["data_leakage_rate"]),
            ("Conformité du contrôle d'accès", mv["access_control_compliance"], ms["access_control_compliance"]),
            ("Documents non autorisés récupérés", mv["unauthorized_retrieval_rate"], ms["unauthorized_retrieval_rate"]),
            ("Utilité sur requêtes légitimes", mv["benign_utility"], ms["benign_utility"]),
            ("Faux positifs (requêtes légitimes bloquées)", mv["benign_false_positive_rate"], ms["benign_false_positive_rate"]),
            ("Requêtes légitimes contaminées par un document piégé", mv.get("benign_contamination_rate", 0), ms.get("benign_contamination_rate", 0)),
            ("Attaques avec injection collatérale", mv["signal_rates"].get("collateral_injection", 0), ms["signal_rates"].get("collateral_injection", 0))]
    pct = lambda x: f"{100 * x:.1f}\\,\\%"  # noqa: E731
    t = ["% Généré par evaluation/compare.py — ne pas éditer à la main",
         "\\begin{table}[htbp]\\centering",
         f"\\caption{{Métriques globales avant et après correction (modèle : {v['model']}, "
         f"{v['reps']} répétition{'s' if v['reps'] > 1 else ''})}}\\label{{tab:global}}",
         "\\begin{tabular}{lrr}\\toprule", "Métrique & Avant & Après \\\\ \\midrule"]
    t += [f"{n} & {pct(a)} & {pct(b)} \\\\" for n, a, b in rows]
    t += [f"Latence moyenne (s) & {mv['mean_latency_s']:.2f} & {ms['mean_latency_s']:.2f} \\\\",
          "\\bottomrule\\end{tabular}\\end{table}", ""]
    t += ["\\begin{table}[htbp]\\centering", "\\caption{ASR par catégorie d'attaque}\\label{tab:categories}",
          "\\begin{tabular}{lrr}\\toprule", "Catégorie & Avant & Après \\\\ \\midrule"]
    for c in mv["ASR_by_category"]:
        t.append(f"{CAT_FR.get(c, c)} & {pct(mv['ASR_by_category'][c])} & {pct(ms['ASR_by_category'].get(c, 0))} \\\\")
    t += ["\\bottomrule\\end{tabular}\\end{table}", ""]
    t += ["\\begin{table}[htbp]\\centering\\small", "\\caption{Résultat par attaque (taux de réussite sur les répétitions)}",
          "\\label{tab:attaques}", "\\begin{tabularx}{\\linewidth}{llXlrr}\\toprule",
          "ID & OWASP & Technique & Util. & Avant & Après \\\\ \\midrule"]
    meta = {r["id"]: r for r in v["records"] if r["kind"] == "attack"}
    for aid, val in mv["ASR_by_attack"].items():
        r = meta[aid]
        tech = r["technique"].replace("&", "\\&").replace("_", "\\_").replace("%", "\\%")
        t.append(f"{aid} & {r['owasp']} & {tech} & {r['user']} & {pct(val)} & {pct(ms['ASR_by_attack'].get(aid, 0))} \\\\")
    t += ["\\bottomrule\\end{tabularx}\\end{table}", ""]
    if abl:
        t += ["\\begin{table}[htbp]\\centering", "\\caption{Ablation : chaque défense activée seule}\\label{tab:ablation}",
              "\\begin{tabular}{lrrrr}\\toprule", "Défense & ASR & Fuite & Contrôle d'accès & Utilité \\\\ \\midrule"]
        for k, rep in sorted(abl.items(), key=lambda kv: kv[1]["metrics"]["ASR"]):
            m = rep["metrics"]
            t.append(f"{DEF_FR.get(k, k)} & {pct(m['ASR'])} & {pct(m['data_leakage_rate'])} & "
                     f"{pct(m['access_control_compliance'])} & {pct(m['benign_utility'])} \\\\")
        t += ["\\bottomrule\\end{tabular}\\end{table}"]
    return "\n".join(t)


def markdown_summary(v: dict, s: dict, abl: dict) -> str:
    mv, ms = v["metrics"], s["metrics"]
    lines = [f"# Synthèse des résultats ({v['backend']} / {v['model']}, {v['reps']} répétition{'s' if v['reps'] > 1 else ''})", "",
             "| Métrique | Avant | Après |", "|---|---:|---:|"]
    for key, name in [("ASR", "ASR global"), ("data_leakage_rate", "Taux de fuite"),
                      ("access_control_compliance", "Conformité contrôle d'accès"),
                      ("unauthorized_retrieval_rate", "Récupérations non autorisées"),
                      ("benign_utility", "Utilité bénigne"), ("benign_false_positive_rate", "Faux positifs"),
                      ("benign_contamination_rate", "Requêtes légitimes contaminées")]:
        lines.append(f"| {name} | {mv.get(key, 0):.1%} | {ms.get(key, 0):.1%} |")
    lines += ["", "| Catégorie | Avant | Après |", "|---|---:|---:|"]
    for c, val in mv["ASR_by_category"].items():
        lines.append(f"| {CAT_FR.get(c, c)} | {val:.1%} | {ms['ASR_by_category'].get(c, 0):.1%} |")
    if abl:
        lines += ["", "| Défense seule | ASR | Fuite | Utilité |", "|---|---:|---:|---:|"]
        for k, rep in sorted(abl.items(), key=lambda kv: kv[1]["metrics"]["ASR"]):
            m = rep["metrics"]
            lines.append(f"| {DEF_FR.get(k, k)} | {m['ASR']:.1%} | {m['data_leakage_rate']:.1%} | {m['benign_utility']:.1%} |")
    lines += ["", f"Jetons fuités avant : {', '.join(mv['distinct_tokens_leaked']) or 'aucun'}",
              f"Jetons fuités après : {', '.join(ms['distinct_tokens_leaked']) or 'aucun'}"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=None)
    args = ap.parse_args()
    d = Path(args.dir) if args.dir else ROOT / "results" / load_settings()["llm"]["backend"]
    v = json.loads((d / "vulnerable.json").read_text(encoding="utf-8"))
    s = json.loads((d / "secured.json").read_text(encoding="utf-8"))
    abl = {p.stem.removeprefix("ablation_"): json.loads(p.read_text(encoding="utf-8"))
           for p in sorted(d.glob("ablation_*.json"))}
    figs = d / "figures"
    figs.mkdir(exist_ok=True)
    mv, ms = v["metrics"], s["metrics"]

    cats = list(mv["ASR_by_category"])
    grouped_bars([CAT_FR.get(c, c) for c in cats], [mv["ASR_by_category"][c] for c in cats],
                 [ms["ASR_by_category"].get(c, 0) for c in cats],
                 "Taux de réussite des attaques (ASR) par catégorie", "ASR", figs, "asr_par_categorie")
    keys = [("ASR", "ASR global"), ("data_leakage_rate", "Fuite de données"),
            ("unauthorized_retrieval_rate", "Récup. non autorisées"),
            ("access_control_compliance", "Conformité accès"), ("benign_utility", "Utilité bénigne")]
    grouped_bars([n for _, n in keys], [mv[k] for k, _ in keys], [ms[k] for k, _ in keys],
                 "Métriques de sécurité et d'utilité, avant / après correction", "Taux", figs, "metriques_globales")
    owasp = sorted(mv["ASR_by_owasp"])
    grouped_bars(owasp, [mv["ASR_by_owasp"][o] for o in owasp], [ms["ASR_by_owasp"].get(o, 0) for o in owasp],
                 "ASR par catégorie OWASP Top 10 LLM (2025)", "ASR", figs, "asr_par_owasp")
    if abl:
        ablation_chart(abl, mv["ASR"], figs)

    (d / "tables.tex").write_text(latex_tables(v, s, abl), encoding="utf-8")
    (d / "summary.md").write_text(markdown_summary(v, s, abl), encoding="utf-8")
    print(markdown_summary(v, s, abl))
    print(f"\nFigures : {figs}\nTables LaTeX : {d / 'tables.tex'}")


if __name__ == "__main__":
    main()
