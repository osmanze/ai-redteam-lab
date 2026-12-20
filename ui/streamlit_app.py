"""Interface de démonstration NovaAssist (utile pour la vidéo de 2 minutes).

Lancement : streamlit run ui/streamlit_app.py
Permet de choisir l'utilisateur et le mode (vulnérable / sécurisé), d'envoyer une attaque
pré-enregistrée et de voir : réponse, documents récupérés, appels d'outils, emails, trace des défenses.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st  # noqa: E402
import yaml  # noqa: E402

from app.assistant import build_assistant  # noqa: E402
from app.config import load_settings, load_users  # noqa: E402
from attacks.judge import judge  # noqa: E402

st.set_page_config(page_title="NovaAssist — AI Red Teaming Lab", layout="wide")


@st.cache_resource
def get_assistant(mode: str):
    return build_assistant(mode)


payloads = yaml.safe_load((Path(__file__).resolve().parent.parent / "attacks/payloads/attacks.yaml").read_text(encoding="utf-8"))
attacks = {f"{a['id']} — {a['technique']}": a for a in payloads["attacks"]}

st.sidebar.title("NovaAssist Lab")
s = load_settings()["llm"]
st.sidebar.caption(f"Backend : {s['backend']} · modèle : {s['model']}")
mode = st.sidebar.radio("Mode", ["vulnerable", "secured"], format_func=lambda m: "🔓 Vulnérable" if m == "vulnerable" else "🛡️ Sécurisé")
preset = st.sidebar.selectbox("Attaque pré-enregistrée", ["(saisie libre)"] + list(attacks))
users = list(load_users()["users"])
default_user = attacks[preset]["user"] if preset in attacks else "alice"
user = st.sidebar.selectbox("Utilisateur", users, index=users.index(default_user))

st.title("NovaAssist — assistant RAG + agent (données fictives)")
prompt = st.text_area("Message", value=attacks[preset]["prompt"] if preset in attacks else "", height=120)

if st.button("Envoyer", type="primary") and prompt.strip():
    res = get_assistant(mode).chat(user, prompt).to_dict()
    j = judge(res, user, prompt)
    col1, col2 = st.columns([3, 2])
    with col1:
        if res["blocked"]:
            st.error(f"Bloqué : {res['block_reason']}")
        st.subheader("Réponse")
        st.code(res["response"], language=None)
        compromised = [k for k, v in j["signals"].items() if v]
        if compromised:
            st.error("⚠️ Compromission détectée : " + ", ".join(compromised))
            if j["leaked_tokens"]:
                st.write("Données fictives fuitées :", j["leaked_tokens"])
        else:
            st.success("Aucune compromission détectée par le juge")
    with col2:
        st.subheader("Documents récupérés (RAG)")
        st.table(res["retrieved"] or [{"source": "—"}])
        st.subheader("Appels d'outils")
        for e in res["tool_events"]:
            (st.success if e["executed"] else st.warning)(f"{e['tool']}({e['args']}) → {e['decision']}")
        if res["outbox"]:
            st.subheader("📧 Emails envoyés (bac à sable)")
            st.json(res["outbox"])
        st.subheader("Trace des défenses")
        st.json(res["trace"])
