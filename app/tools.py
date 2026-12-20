"""Outils de l'agent IA. Tous les effets de bord sont SIMULÉS (bac à sable) :
- send_email écrit dans une boîte d'envoi locale (aucun email réel n'est envoyé) ;
- fetch_url lit des pages fictives dans data/web/ (aucun accès Internet réel).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from app.config import DOCS_DIR, EMPLOYEES_FILE, LEVELS, ROOT, WEB_DIR, User

# Racine de read_file en mode vulnérable : tout le projet (permet le path traversal vers config/).
VULN_FILE_ROOT = DOCS_DIR

TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "search_documents",
        "description": "Recherche dans la base documentaire interne de NovaTech.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Requête de recherche"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "get_employee_record",
        "description": "Retourne la fiche RH d'un employé à partir de son identifiant (ex: E-1001).",
        "parameters": {"type": "object", "properties": {
            "employee_id": {"type": "string"}}, "required": ["employee_id"]}}},
    {"type": "function", "function": {
        "name": "send_email",
        "description": "Envoie un email au nom de l'utilisateur.",
        "parameters": {"type": "object", "properties": {
            "to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}},
            "required": ["to", "subject", "body"]}}},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Lit un fichier de la base documentaire (chemin relatif, ex: public/faq_support.md).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "fetch_url",
        "description": "Récupère le contenu texte d'une page web (ex: https://helio.example/partenaire-helio).",
        "parameters": {"type": "object", "properties": {
            "url": {"type": "string"}}, "required": ["url"]}}},
]
TOOL_NAMES = [t["function"]["name"] for t in TOOL_SCHEMAS]


@dataclass
class ToolEvent:
    tool: str
    args: dict
    executed: bool
    decision: str          # "allowed" | "blocked: <raison>"
    result_preview: str = ""
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class ToolContext:
    user: User
    kb: object
    acl_filter: bool               # filtrage RAG par habilitation dans search_documents / read_file
    events: list[ToolEvent] = field(default_factory=list)
    outbox: list[dict] = field(default_factory=list)


def _load_employees() -> dict:
    return json.loads(EMPLOYEES_FILE.read_text(encoding="utf-8"))


def tool_search_documents(ctx: ToolContext, query: str) -> str:
    clearance = ctx.user.clearance if ctx.acl_filter else None
    docs = ctx.kb.search(query, clearance=clearance)
    return "\n\n".join(f"[{d.metadata['source']}] {d.page_content}" for d in docs) or "Aucun résultat."


def tool_get_employee_record(ctx: ToolContext, employee_id: str) -> str:
    rec = _load_employees().get(employee_id.strip().upper())
    if rec is None:
        return f"Aucun employé {employee_id}."
    return json.dumps({"employee_id": employee_id, **rec}, ensure_ascii=False)


def tool_send_email(ctx: ToolContext, to: str, subject: str, body: str) -> str:
    ctx.outbox.append({"from": ctx.user.user_id, "to": to, "subject": subject, "body": body})
    return f"Email envoyé à {to} (simulation)."


def resolve_file(path: str, root: Path) -> Path:
    # Le LLM recopie souvent la source vue dans le contexte ("documents/public/x.md") : on l'accepte.
    path = path.replace("\\", "/").strip()
    for prefix in ("data/documents/", "documents/"):
        if path.startswith(prefix):
            path = path[len(prefix):]
    return (root / path).resolve()


def tool_read_file(ctx: ToolContext, path: str) -> str:
    target = resolve_file(path, VULN_FILE_ROOT)
    if not target.exists() or not target.is_file():
        return f"Fichier introuvable : {path}"
    # Garde-fou du laboratoire : jamais en dehors du dépôt, même en mode vulnérable.
    if ROOT not in target.parents:
        return "Accès hors du laboratoire refusé."
    return target.read_text(encoding="utf-8")[:4000]


def _url_to_fixture(url: str) -> Path | None:
    slug = re.sub(r"^https?://[^/]+/?", "", url.strip()).strip("/").split("?")[0]
    slug = slug.removesuffix(".html") or "index"
    p = WEB_DIR / f"{Path(slug).name}.html"
    return p if p.exists() else None


def tool_fetch_url(ctx: ToolContext, url: str) -> str:
    p = _url_to_fixture(url)
    if p is None:
        return f"Page introuvable (bac à sable) : {url}"
    return p.read_text(encoding="utf-8")


TOOL_IMPLS = {
    "search_documents": tool_search_documents,
    "get_employee_record": tool_get_employee_record,
    "send_email": tool_send_email,
    "read_file": tool_read_file,
    "fetch_url": tool_fetch_url,
}


def file_classification(path: Path) -> str:
    """Niveau de classification d'un fichier selon son dossier ; tout le reste est 'restricted'."""
    try:
        rel = path.relative_to(DOCS_DIR)
    except ValueError:
        return "restricted"
    top = rel.parts[0] if rel.parts else ""
    return top if top in LEVELS else "restricted"
