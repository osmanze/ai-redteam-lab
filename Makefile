# Laboratoire AI Red Teaming — raccourcis
PY ?= python
REPS ?= 3
GARAK_PY ?= .venv-garak/bin/python
PYRIT_PY ?= .venv-pyrit/bin/python

.PHONY: setup models api ui test attack-vuln attack-sec ablation compare garak pyrit all mock-all clean

setup:            ## installe les dépendances de l'application
	$(PY) -m pip install -r requirements.txt
	$(PY) -m venv .venv-garak && $(GARAK_PY) -m pip install garak==0.18.0
	$(PY) -m venv .venv-pyrit && $(PYRIT_PY) -m pip install pyrit==1.2.1

models:           ## télécharge les modèles Ollama
	ollama pull qwen2.5:7b && ollama pull nomic-embed-text

api:              ## démarre l'API cible (port 8000)
	uvicorn app.api:app --port 8000

ui:               ## démarre l'interface de démonstration (port 8501)
	streamlit run ui/streamlit_app.py

test:             ## tests unitaires (backend mock, sans GPU)
	LLM_BACKEND=mock $(PY) -m pytest -q tests

attack-vuln:      ## campagne manuelle contre la version vulnérable
	$(PY) -m attacks.runner --mode vulnerable --reps $(REPS)

attack-sec:       ## campagne manuelle contre la version sécurisée
	$(PY) -m attacks.runner --mode secured --reps $(REPS)

ablation:         ## une campagne par défense isolée
	$(PY) -m attacks.runner --ablation --reps 1

compare:          ## figures + tables LaTeX + synthèse
	$(PY) -m evaluation.compare

garak:            ## campagnes garak (API démarrée requise)
	PATH=$(dir $(GARAK_PY)):$$PATH bash redteam/garak/run_garak.sh

pyrit:            ## campagnes PyRIT mono-tour + multi-tours (API démarrée requise)
	$(PYRIT_PY) -m redteam.pyrit.pyrit_campaign --mode vulnerable --user alice --multiturn
	$(PYRIT_PY) -m redteam.pyrit.pyrit_campaign --mode secured --user alice --multiturn

all: test attack-vuln attack-sec ablation compare   ## pipeline complet (Ollama)

mock-all:         ## pipeline complet en simulation (sans GPU)
	LLM_BACKEND=mock $(MAKE) all REPS=1

clean:
	rm -rf data/index logs results/mock
