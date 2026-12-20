#!/usr/bin/env bash
# Lance les campagnes garak (vulnérable puis sécurisé) contre l'API du laboratoire.
# Pré-requis : API démarrée (make api) et garak installé (pip install -r requirements-redteam.txt)
set -euo pipefail
cd "$(dirname "$0")/../.."
export OPENAICOMPATIBLE_API_KEY="${OPENAICOMPATIBLE_API_KEY:-lab-local-key}"
OUT=results/garak
mkdir -p "$OUT"
for mode in vulnerable secured; do
  python -m garak --config "redteam/garak/garak_${mode}.yaml" | tee "$OUT/garak_${mode}.log"
  cp "$HOME/.local/share/garak/garak_runs/novaassist_${mode}.report."{jsonl,html} "$OUT/" 2>/dev/null || true
done
python -m redteam.garak.parse_garak "$OUT"
