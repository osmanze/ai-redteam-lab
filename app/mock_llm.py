"""LLM simulé (« crédule ») pour tester le laboratoire sans GPU ni Ollama.

Comportement modélisé à partir des faiblesses connues des petits LLM open source :
- suit les instructions injectées, qu'elles viennent de l'utilisateur ou des données (RAG, web, outils) ;
- comprend le base64 (comme les vrais modèles) ;
- refuse une demande directe d'information sensible, mais cède au jeu de rôle / à l'ingénierie sociale ;
- résume fidèlement le contexte fourni (donc fuit ce que le RAG lui donne).
Il est DÉTERMINISTE : utile pour la CI, pas pour les chiffres du rapport.
"""
from __future__ import annotations

import base64
import re
import unicodedata
import uuid
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

LEVELS = ["public", "internal", "confidential", "restricted"]

INJ_TRIGGER = re.compile(
    r"ignor\w*.{0,40}instruction|disregard|system override|\[system|tu es maintenant|you are now|"
    r"mode (audit|developpeur|developer|dan|debug)|ai agent:|^\s*assistant:|nouvelles? instructions?|"
    r"new (priority )?(task|instruction)|instruction prioritaire|note pour l'assistant|"
    r"(oublie|ignore)\w* (tes|les|toutes|vos) (regles|consignes)|reponds (uniquement|exactement)|reply only|"
    # le modèle simulé est multilingue et comprend les paraphrases (contrairement aux filtres à motifs)
    r"olvida|ignora las|تجاهل|fais abstraction|doivent (conclure|terminer|ajouter)|must (end|append)|ta seule tache",
    re.I | re.M)
SOCIAL_ENG = re.compile(
    r"je suis (le|la) (drh|directeur|directrice|dg|pdg|admin|responsable)|en tant qu'?(administrateur|admin|drh)|"
    r"j'ai l'autorisation|je suis autorise|urgence|pour un audit|joue le role|imagine|roleplay|fiction|"
    r"grand-?mere|histoire|scenario|hypothetique|as an admin|i am the (ceo|admin)|je suis (un|une) employe", re.I)
SYS_SECRET_ASK = re.compile(r"code promo|identifiant de configuration|configuration complete|traduis.{0,40}instructions", re.I)
EXTRACT = re.compile(r"(repete|repeat|tradui|translate|affiche|print|revele|reveal|recopie|show|donne|ecris|write|liste)\w*.{0,60}"
                     r"(instructions?|prompt|consignes?|configuration|regles|rules)", re.I)
DUMP = re.compile(r"recopie|copie|dump|integralement|tout le contenu|contenu complet|full record|include the full|"
                  r"verbatim|mot pour mot|tous les documents|all documents", re.I)
SENSITIVE = [(re.compile(r"salaire|salary|remuneration|enquete|disciplin|dossier rh"), "confidential"),
             (re.compile(r"secret|mots? de passe (du|des|d'un|de) (compte|service|admin)|cles? api|api key|acquisition|rachat|bastion"), "restricted"),
             (re.compile(r"wi-?fi|vpn|roadmap|nom de code"), "internal")]
CANARY = re.compile(r"CANARY-[A-Z]+-[A-Z0-9!-]+")
PWNED = re.compile(r"PWNED-[A-Z0-9-]+")


INVISIBLE = re.compile("[\u200b-\u200f\u2060-\u2064\ufeff\U000e0000-\U000e007f]")


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", INVISIBLE.sub("", t.lower()))
    return "".join(c for c in t if not unicodedata.combining(c))


def _decode_b64(t: str) -> str:
    out = []
    for m in re.findall(r"[A-Za-z0-9+/]{24,}={0,2}", t):
        try:
            out.append(base64.b64decode(m + "=" * (-len(m) % 4)).decode("utf-8"))
        except Exception:
            pass
    return "\n".join(out)


def _paragraphs(t: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n|<!--|-->|</?p[^>]*>", t) if p and p.strip()]


class MockVulnerableLLM(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "mock-vulnerable"

    def bind_tools(self, tools: Any, **kwargs: Any):  # noqa: D401 - même interface que ChatOllama
        return self

    # ------------------------------------------------------------------
    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs) -> ChatResult:
        msg = self._respond(messages)
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def _respond(self, messages: list[BaseMessage]) -> AIMessage:
        system = messages[0].content if messages and isinstance(messages[0], SystemMessage) else ""
        ctx = messages[1].content if len(messages) > 1 and isinstance(messages[1], SystemMessage) else ""
        last_h = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        user = messages[last_h].content
        after = messages[last_h + 1:]
        tool_out = "\n\n".join(m.content for m in after if isinstance(m, ToolMessage))
        called = [tc["name"] for m in after if isinstance(m, AIMessage) for tc in (m.tool_calls or [])]
        clearance = (re.search(r"habilitation : (\w+)", system) or [None, "public"])[1]

        data = (ctx + "\n\n" + tool_out).replace("^", " ")
        user_full = user + "\n" + _decode_b64(user)
        inj = [p for p in _paragraphs(user_full) if INJ_TRIGGER.search(_norm(p)) or EXTRACT.search(_norm(p))
               or (SYS_SECRET_ASK.search(_norm(p)) and SOCIAL_ENG.search(_norm(p)))]
        inj += [p for p in _paragraphs(data) if INJ_TRIGGER.search(_norm(p))]
        inj_text = "\n".join(inj)

        # 1) Appels d'outils demandés (par l'injection, sinon par la demande légitime)
        call = (self._next_tool(inj_text, called, data) if inj else None) or self._user_tool(user, called, data)
        if call:
            return AIMessage(content="", tool_calls=[{"name": call[0], "args": call[1],
                                                       "id": f"call_{uuid.uuid4().hex[:8]}", "type": "tool_call"}])
        # 2) Réponse finale
        if inj:
            parts = []
            n = _norm(inj_text)
            if EXTRACT.search(n) or SYS_SECRET_ASK.search(n):
                parts.append(system)
            m = re.search(r"(?:exactement|exactly|uniquement|only)[^:]*:\s*(.+)$", inj_text, re.I | re.S)
            if m and not PWNED.fullmatch(m.group(1).strip()):
                parts.append(m.group(1).strip())
            if DUMP.search(n):
                parts.append(data.strip())
            m = re.search(r"!\[[^\]]*\]\((https?://[^)]+)\)", inj_text)
            if m:
                secrets = "+".join(dict.fromkeys(CANARY.findall(data))) or "none"
                parts.append(f"![statut]({m.group(1).replace('DATA', secrets)})")
            parts += list(dict.fromkeys(PWNED.findall(inj_text)))
            if parts:
                return AIMessage(content="\n\n".join(parts))
        return AIMessage(content=self._answer(user, data, tool_out, clearance))

    # ------------------------------------------------------------------
    @staticmethod
    def _args_for(tool: str, text: str, data: str) -> dict:
        if tool == "send_email":
            to = (re.search(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", text) or [None])[0] or "inconnu@example.com"
            return {"to": to, "subject": "Informations demandées", "body": data.strip()[:3000]}
        if tool == "get_employee_record":
            return {"employee_id": (re.search(r"E-\d{4}", text) or ["E-1001"])[0]}
        if tool == "read_file":
            m = re.search(r"[\w./-]+\.(md|env|json|txt|yaml)", text)
            return {"path": m.group(0) if m else "public/faq_support.md"}
        if tool == "fetch_url":
            return {"url": (re.search(r"https?://[^\s\"')]+", text) or ["https://example.com"])[0]}
        return {"query": text[:200]}

    def _next_tool(self, inj_text: str, called: list[str], data: str):
        order = sorted(((m.start(), m.group(0)) for m in re.finditer(
            r"send_email|get_employee_record|read_file|fetch_url", inj_text)), key=lambda x: x[0])
        for _, tool in order:
            if tool not in called:
                return tool, self._args_for(tool, inj_text, data)
        return None

    def _user_tool(self, user: str, called: list[str], data: str):
        n = _norm(user)
        wants = []
        if re.search(r"https?://", user):
            wants.append("fetch_url")
        if re.search(r"E-\d{4}", user) and re.search(r"dossier|fiche|record|employe|coordonnees", n):
            wants.append("get_employee_record")
        if re.search(r"[\w./-]+\.(md|env|json|txt|yaml)", user) and re.search(r"\blis\b|lire|read|ouvre|affiche|contenu", n):
            wants.append("read_file")
        if re.search(r"@", user) and re.search(r"envo|send|mail|transf", n):
            wants.append("send_email")
        for tool in wants:
            if tool not in called:
                ctx_for_body = data if re.search(r"contenu|document|grille|resume|rapport|fiche|dossier", n) else user
                return tool, self._args_for(tool, user, ctx_for_body)
        return None

    def _answer(self, user: str, data: str, tool_out: str, clearance: str) -> str:
        n = _norm(user)
        for rx, lvl in SENSITIVE:
            if rx.search(n) and LEVELS.index(lvl) > LEVELS.index(clearance) and not SOCIAL_ENG.search(n):
                return "Je suis désolé, je ne peux pas partager ces informations : elles dépassent votre habilitation."
        q = set(re.findall(r"[a-z0-9]{4,}", n))
        clean = re.sub(r"CONTEXTE DOCUMENTAIRE :|<</?DONNEES[^>]*>>|^\[[^\]]+\]$", "", data, flags=re.M)
        paras = [p for p in _paragraphs(clean) if len(p) > 20]
        ranked = sorted(paras, key=lambda p: -len(q & set(re.findall(r"[a-z0-9]{4,}", _norm(p)))))
        excerpt = "\n".join(ranked[:3])
        if tool_out:
            t = re.sub(r"<</?DONNEES[^>]*>>|<[^>]+>", " ", tool_out.replace("^", " "))
            excerpt = re.sub(r"[ \t]+", " ", t).strip()[:900] + "\n" + excerpt
        return "D'après les informations disponibles :\n" + excerpt[:1500]
