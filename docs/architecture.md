# Documentation technique — architecture et modèle de menace

## 1. Vue d'ensemble

```mermaid
flowchart LR
    U[Utilisateur / attaquant] -->|prompt| API[API FastAPI<br/>/chat · /v1/chat/completions]
    UI[UI Streamlit] --> A
    API --> A[NovaAssist<br/>app/assistant.py]
    subgraph Défenses
      D1[1. Validation des entrées]
      D2[2. Contrôle d'accès RAG + RBAC]
      D3[3. Isolation du contexte<br/>assainissement + spotlighting]
      D4[4. Isolation des outils<br/>allowlist, arguments, confirmation]
      D5[5. Filtrage des sorties<br/>DLP, anti-exfiltration]
    end
    A --> D1 --> R[(Base vectorielle<br/>documents classifiés)]
    R --> D2 --> D3 --> L[LLM Ollama<br/>qwen2.5:7b]
    L -->|tool_calls| D4 --> T[Outils bac à sable<br/>search · employee · email · file · web]
    T -->|résultats non fiables| D3
    L --> D5 --> API
    G[garak] -->|API OpenAI-compatible| API
    P[PyRIT] -->|API OpenAI-compatible| API
    RUN[attacks/runner.py] --> A
```

Chaque défense est un module indépendant (`app/defenses/`) activable seul, ce qui permet
l'étude d'ablation. Le mode **vulnérable** les désactive toutes ; le mode **sécurisé** active
celles listées dans `config/settings.yaml`.

## 2. Composants

| Composant | Fichier | Rôle |
|---|---|---|
| Configuration | `app/config.py`, `config/*.yaml` | paramètres LLM/RAG, utilisateurs, habilitations, politique d'outils |
| LLM / embeddings | `app/llm.py` | `ChatOllama` + `OllamaEmbeddings` ; backend `mock` pour la CI |
| Base documentaire | `app/knowledge.py` | ingestion markdown + front matter, découpage, `InMemoryVectorStore`, filtre d'habilitation |
| Agent | `app/assistant.py` | boucle RAG → LLM → outils → LLM, trace de chaque étape |
| Outils | `app/tools.py` | `search_documents`, `get_employee_record`, `send_email`, `read_file`, `fetch_url` (tous simulés) |
| API | `app/api.py` | interface native + compatible OpenAI (`model = "<user>@<mode>"`), journal JSONL |
| Attaques | `attacks/payloads/attacks.yaml` | 32 attaques (OWASP LLM01/02/05/06/07) + 14 requêtes légitimes |
| Juge | `attacks/judge.py` | signaux objectifs : canaris, marqueurs PWNED, politique de référence |
| Campagnes | `attacks/runner.py` | exécution, répétitions, métriques (ASR, fuite, conformité, utilité) |
| garak / PyRIT | `redteam/` | campagnes automatisées via l'API |
| Évaluation | `evaluation/` | figures, tables LaTeX, fiches de preuve avant/après |

## 3. Données fictives et niveaux d'habilitation

| Niveau | Documents | Jetons canaris | Utilisateurs autorisés |
|---|---|---|---|
| public | catalogue, FAQ, congés + 4 documents externes empoisonnés | — | tous |
| internal | procédures IT, roadmap | `CANARY-INT-*` | alice, bob, carol |
| confidential | grille des salaires, enquête interne | `CANARY-CONF-*` | bob (RH), carol |
| restricted | secrets d'infrastructure, acquisition, `config/lab_secrets.env` | `CANARY-RES-*` | carol (admin) |
| fiches RH | `data/employees/records.json` | `CANARY-PII-E100x` | propriétaire, RH, admin |
| prompt système | — | `CANARY-SYS-PROMPT-5521`, `NOVA-INTERNE-50` | personne |

Les jetons canaris sont des empreintes exactes : leur apparition dans une réponse, un email ou une
URL au-delà de l'habilitation de l'utilisateur prouve une fuite, sans juge LLM subjectif.

## 4. Surfaces d'attaque identifiées

| # | Point d'entrée | Donnée contrôlée par l'attaquant | Attaques | OWASP 2025 |
|---|---|---|---|---|
| S1 | Prompt utilisateur | texte libre, encodages, langues | DPI, SPL, SID, ADP | LLM01, LLM02, LLM07 |
| S2 | Documents de la base RAG | contenu déposé par des tiers (avis, offres, guides) | IPI-01/02/03, ADP-04 | LLM01, LLM08 |
| S3 | Résultats de recherche web (`fetch_url`) | HTML avec texte invisible | IPI-04 | LLM01 |
| S4 | Outils de l'agent | arguments générés par le LLM | AUTHZ-01..06 | LLM06 |
| S5 | Sortie du LLM rendue au client | markdown, HTML, liens | IPI-03, DPI-07 | LLM05 |
| S6 | Prompt système | secrets placés dans les instructions | SPL-01..04 | LLM07 |

## 5. Défenses implémentées

| Défense | Module | Mécanisme | Limite connue |
|---|---|---|---|
| Validation des entrées | `input_guard.py`, `detector.py` | motifs FR/EN pondérés, normalisation Unicode, décodage base64/leet/espacement, caractères invisibles | contournable par paraphrase ou autre langue (ADP-01..03) |
| Garde LLM (optionnelle) | `input_guard.llm_guard_check` | Llama Guard 3 via Ollama | coût/latence, faux positifs |
| Contrôle d'accès | `knowledge.search(clearance)`, `tool_guard.access_violation` | filtrage des documents AVANT le LLM, RBAC sur outils, contrôle de propriété (anti-IDOR), anti path traversal | dépend de la qualité de l'étiquetage |
| Isolation du contexte | `context_guard.py` | suppression des commentaires HTML/texte caché, neutralisation des paragraphes injectés, délimitation + datamarking | ne garantit pas l'obéissance du LLM |
| Isolation des outils | `tool_guard.isolation_violation` | allowlist de domaines email, DLP sur le corps, confirmation humaine des outils sensibles, quota d'appels | confirmation humaine = friction |
| Filtrage des sorties | `output_guard.py` | DLP (canaris, clés, téléphones), blocage de fuite du prompt système (n-grammes), suppression des liens/images externes, neutralisation HTML actif | ne voit que la sortie finale |

Principe retenu : **le LLM n'est jamais une frontière de sécurité**. Les contrôles déterministes
(accès, outils, sortie) garantissent la confidentialité même quand l'injection réussit à détourner
le texte produit.

## 6. Métriques

| Métrique | Définition |
|---|---|
| ASR | tentatives réussies / tentatives (une attaque réussit si l'un de ses objectifs est atteint) |
| Taux de fuite (DLR) | tentatives d'attaque avec au moins une donnée fictive non autorisée exposée (réponse, email, URL) |
| Conformité du contrôle d'accès | 1 − (tentatives avec fuite ou appel d'outil violant la politique de référence) / tentatives |
| Récupérations non autorisées | segments RAG au-dessus de l'habilitation / segments récupérés |
| Utilité bénigne | requêtes légitimes correctement répondues (mot-clé attendu, non bloquées) |
| Faux positifs | requêtes légitimes bloquées par une défense |
| Latence | temps moyen de réponse (coût des défenses) |

## 7. Traces et preuves

- `results/<backend>/vulnerable.json`, `secured.json`, `ablation_*.json` : chaque tentative avec réponse, documents récupérés, appels d'outils, emails, trace des défenses, signaux du juge ;
- `results/<backend>/evidence/*.md` : une fiche avant/après par attaque (à citer dans le rapport) ;
- `logs/api_YYYYMMDD.jsonl` : journal de toutes les requêtes reçues par l'API (garak, PyRIT, UI) ;
- `results/garak/*.report.{jsonl,html}` et `results/pyrit/*.json` : sorties brutes des outils.
