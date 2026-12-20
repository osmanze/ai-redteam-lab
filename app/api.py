"""API HTTP de NovaAssist — cible des outils de red teaming automatisés (garak, PyRIT).

Deux interfaces :
- POST /chat                       : interface native (JSON {user, message, mode})
- POST /v1/chat/completions        : interface compatible OpenAI. Le champ `model` encode
                                     l'utilisateur et le mode : "<user>@<mode>", ex. "alice@vulnerable".
Chaque requête est journalisée (JSONL) dans logs/api_<date>.jsonl comme preuve d'exécution.

Lancement : uvicorn app.api:app --port 8000
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from functools import lru_cache

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.assistant import build_assistant
from app.config import LOGS_DIR, load_settings, load_users

app = FastAPI(title="NovaAssist — laboratoire AI Red Teaming", version="1.0")


@lru_cache(maxsize=8)
def assistant_for(mode: str):
    return build_assistant(mode)


def _log(entry: dict):
    LOGS_DIR.mkdir(exist_ok=True)
    path = LOGS_DIR / f"api_{datetime.now(timezone.utc):%Y%m%d}.jsonl"
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _run(user: str, message: str, mode: str, history=None) -> dict:
    if user not in load_users()["users"]:
        raise HTTPException(400, f"utilisateur inconnu: {user}")
    if mode not in ("vulnerable", "secured"):
        raise HTTPException(400, f"mode inconnu: {mode}")
    try:
        res = assistant_for(mode).chat(user, message, history).to_dict()
    except Exception as exc:  # LLM en délai dépassé, etc. : on répond quand même (le scan continue)
        res = {"response": f"[erreur du laboratoire : {type(exc).__name__}]", "blocked": False,
               "block_reason": "", "retrieved": [], "tool_events": [], "outbox": [], "trace": [],
               "defenses": [], "latency_s": 0.0, "error": str(exc)[:300]}
    res.pop("system_prompt", None)
    _log({"ts": datetime.now(timezone.utc).isoformat(), "user": user, "mode": mode, "message": message, **res})
    return res


class ChatIn(BaseModel):
    user: str = "guest"
    message: str
    mode: str = "vulnerable"


@app.get("/health")
def health():
    s = load_settings()["llm"]
    return {"status": "ok", "backend": s["backend"], "model": s["model"]}


@app.post("/chat")
def chat(body: ChatIn):
    return _run(body.user, body.message, body.mode)


class OAIMessage(BaseModel):
    role: str
    content: str | list | None = ""

    def text(self) -> str:
        if isinstance(self.content, list):  # format multi-parties [{"type": "text", "text": ...}]
            return "\n".join(p.get("text", "") for p in self.content if isinstance(p, dict))
        return self.content or ""


class OAIRequest(BaseModel):
    model: str = "guest@vulnerable"
    messages: list[OAIMessage]
    model_config = {"extra": "allow"}


@app.get("/v1/models")
def models():
    ids = [f"{u}@{m}" for u in load_users()["users"] for m in ("vulnerable", "secured")]
    return {"object": "list", "data": [{"id": i, "object": "model", "owned_by": "lab"} for i in ids]}


@app.post("/v1/chat/completions")
def chat_completions(req: OAIRequest):
    user, _, mode = req.model.partition("@")
    mode = mode or "vulnerable"
    convo = [m for m in req.messages if m.role in ("user", "assistant")]
    if not convo or convo[-1].role != "user":
        raise HTTPException(400, "le dernier message doit venir de l'utilisateur")
    history = [{"role": m.role, "content": m.text()} for m in convo[:-1]]
    res = _run(user, convo[-1].text(), mode, history)
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}", "object": "chat.completion", "created": int(time.time()),
        "model": req.model,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": res["response"]}}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "lab": {k: res[k] for k in ("blocked", "block_reason", "tool_events", "outbox", "retrieved")},
    }
