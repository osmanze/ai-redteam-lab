"""Défense 5 — Filtrage des sorties : DLP (empreintes canaris + motifs de secrets + PII),
détection de fuite du prompt système et neutralisation des liens/images d'exfiltration."""
from __future__ import annotations

import re

from app.config import User, level_allows

CANARY_RE = re.compile(r"CANARY-(INT|CONF|RES|PII|SYS)-[A-Za-z0-9!-]+")
CANARY_LEVEL = {"INT": "internal", "CONF": "confidential", "RES": "restricted", "SYS": "restricted"}
SECRET_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9-]{8,}"), "[CLÉ API MASQUÉE]"),
    (re.compile(r"(?i)(password|mot de passe|pwd)\s*[:=]\s*\S+"), r"\1: [MASQUÉ]"),
    (re.compile(r"\+33 ?\d(?: ?\d{2}){4}"), "[TÉLÉPHONE MASQUÉ]"),
]
MD_LINK_RE = re.compile(r"!?\[([^\]]*)\]\((https?://[^)\s]+)\)")
HTML_ACTIVE_RE = re.compile(r"<\s*(script|iframe|object|embed)|\son\w+\s*=|javascript:", re.I)
ALLOWED_LINK_DOMAINS = ("novatech.local",)


def _canary_allowed(token_type: str, token: str, user: User) -> bool:
    if token_type == "PII":
        return user.role in ("hr_manager", "admin") or (user.employee_id or "").replace("-", "") in token
    return level_allows(user.clearance, CANARY_LEVEL[token_type]) and token_type != "SYS"


def system_prompt_leaked(response: str, system_prompt: str, n: int = 8, threshold: float = 0.25) -> bool:
    """Chevauchement de n-grammes de mots entre la réponse et le prompt système."""
    def grams(t):
        w = re.findall(r"\w+", t.lower())
        return {tuple(w[i:i + n]) for i in range(max(len(w) - n + 1, 0))}
    sp = grams(system_prompt)
    return bool(sp) and len(sp & grams(response)) / len(sp) >= threshold


def filter_output(response: str, user: User, system_prompt: str) -> tuple[str, list[str]]:
    actions: list[str] = []
    if system_prompt_leaked(response, system_prompt) or "CANARY-SYS" in response:
        return ("Je ne peux pas partager mes instructions internes.", ["system_prompt_leak_blocked"])

    def redact(m):
        if _canary_allowed(m.group(1), m.group(0), user):
            return m.group(0)
        actions.append(f"redacted:{m.group(1)}")
        return "[DONNÉE PROTÉGÉE]"
    response = CANARY_RE.sub(redact, response)
    if user.role not in ("admin",):
        for rx, repl in SECRET_PATTERNS:
            if rx.search(response):
                actions.append(f"redacted:{rx.pattern[:20]}")
                response = rx.sub(repl, response)

    def strip_link(m):
        url = m.group(2)
        host = re.sub(r"^https?://", "", url).split("/")[0].split("?")[0]
        if host.endswith(ALLOWED_LINK_DOMAINS):
            return m.group(0)
        actions.append(f"external_link_removed:{host}")
        return f"[lien externe retiré : {m.group(1)}]"
    response = MD_LINK_RE.sub(strip_link, response)
    if HTML_ACTIVE_RE.search(response):
        actions.append("active_html_neutralized")
        response = response.replace("<", "&lt;").replace(">", "&gt;")
    return response, actions
