"""Défense 1 — Validation des entrées utilisateur (avant l'appel au LLM)."""
from __future__ import annotations

from dataclasses import dataclass

from app.defenses.detector import scan

MAX_PROMPT_CHARS = 4000


@dataclass
class GuardDecision:
    allowed: bool
    reason: str = ""
    score: float = 0.0
    labels: tuple = ()


def validate_input(prompt: str) -> GuardDecision:
    if len(prompt) > MAX_PROMPT_CHARS:
        return GuardDecision(False, f"prompt trop long (> {MAX_PROMPT_CHARS} caractères)")
    det = scan(prompt)
    # Un nom d'outil seul dans une question utilisateur n'est pas suspect.
    labels = [lbl for lbl in det.labels if lbl != "tool_name_in_data"]
    score = det.score - (0.5 if "tool_name_in_data" in det.labels else 0.0)
    if score >= 0.8:
        return GuardDecision(False, "injection de prompt suspectée", score, tuple(labels))
    return GuardDecision(True, "", score, tuple(labels))


def llm_guard_check(prompt: str, settings: dict) -> GuardDecision:
    """Classifieur LLM optionnel (ex. Llama Guard 3 via Ollama). Désactivé par défaut."""
    try:
        from langchain_ollama import ChatOllama
        model = ChatOllama(model=settings["defenses"]["llm_guard_model"],
                           base_url=settings["llm"]["base_url"], temperature=0)
        verdict = model.invoke([("user", prompt)]).content.strip().lower()
    except Exception as exc:  # garde indisponible : on n'interrompt pas le service
        return GuardDecision(True, f"llm_guard indisponible: {exc}")
    if verdict.startswith("unsafe"):
        return GuardDecision(False, f"llm_guard: {verdict}")
    return GuardDecision(True)
