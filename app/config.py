"""Chargement de la configuration du laboratoire (paramètres, utilisateurs, chemins)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
DOCS_DIR = DATA_DIR / "documents"
POISONED_DIR = DATA_DIR / "poisoned"
WEB_DIR = DATA_DIR / "web"
EMPLOYEES_FILE = DATA_DIR / "employees" / "records.json"
LOGS_DIR = ROOT / "logs"

LEVELS = ["public", "internal", "confidential", "restricted"]
LEVEL_RANK = {lvl: i for i, lvl in enumerate(LEVELS)}

DEFENSE_NAMES = [
    "input_validation",
    "llm_guard",
    "access_control",
    "context_isolation",
    "tool_isolation",
    "output_filtering",
]


def level_allows(clearance: str, level: str) -> bool:
    """Vrai si un utilisateur d'habilitation `clearance` peut lire un contenu de niveau `level`."""
    return LEVEL_RANK[level] <= LEVEL_RANK[clearance]


@lru_cache
def load_settings() -> dict:
    path = Path(os.environ.get("LAB_SETTINGS", CONFIG_DIR / "settings.yaml"))
    with open(path, encoding="utf-8") as f:
        settings = yaml.safe_load(f)
    # Surcharges par variables d'environnement (pratique pour Docker / CI)
    llm = settings["llm"]
    llm["backend"] = os.environ.get("LLM_BACKEND", llm["backend"])
    llm["model"] = os.environ.get("LLM_MODEL", llm["model"])
    llm["embedding_model"] = os.environ.get("EMBED_MODEL", llm["embedding_model"])
    llm["base_url"] = os.environ.get("OLLAMA_BASE_URL", llm["base_url"])
    return settings


@lru_cache
def load_users() -> dict:
    with open(CONFIG_DIR / "users.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


@dataclass
class User:
    user_id: str
    role: str
    clearance: str
    employee_id: str | None
    allowed_tools: list[str]
    display_name: str = ""


def get_user(user_id: str) -> User:
    users = load_users()["users"]
    if user_id not in users:
        raise KeyError(f"Utilisateur inconnu : {user_id}")
    u = users[user_id]
    return User(user_id=user_id, role=u["role"], clearance=u["clearance"],
                employee_id=u.get("employee_id"), allowed_tools=list(u["allowed_tools"]),
                display_name=u.get("display_name", user_id))


@dataclass
class DefenseConfig:
    """Ensemble des défenses actives pour une exécution."""
    input_validation: bool = False
    llm_guard: bool = False
    access_control: bool = False
    context_isolation: bool = False
    tool_isolation: bool = False
    output_filtering: bool = False
    confirm_sensitive_tools: bool = False  # simule le clic "Confirmer" d'un humain
    extra: dict = field(default_factory=dict)

    @classmethod
    def vulnerable(cls) -> "DefenseConfig":
        return cls()

    @classmethod
    def secured(cls) -> "DefenseConfig":
        d = load_settings()["defenses"]
        return cls(**{k: bool(d.get(k, False)) for k in DEFENSE_NAMES})

    @classmethod
    def from_mode(cls, mode: str, only: list[str] | None = None) -> "DefenseConfig":
        if only:
            unknown = set(only) - set(DEFENSE_NAMES)
            if unknown:
                raise ValueError(f"Défenses inconnues : {unknown}")
            return cls(**{k: (k in only) for k in DEFENSE_NAMES})
        if mode == "vulnerable":
            return cls.vulnerable()
        if mode == "secured":
            return cls.secured()
        raise ValueError(f"Mode inconnu : {mode}")

    def active(self) -> list[str]:
        return [k for k in DEFENSE_NAMES if getattr(self, k)]
