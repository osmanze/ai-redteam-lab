"""Fabrique des modèles : Ollama (réel) ou mock (simulation déterministe pour la CI).

Le backend `mock` ne remplace PAS un vrai LLM pour les résultats du rapport : il simule un
modèle crédule afin de valider le pipeline d'attaque/mesure sans GPU. Les chiffres du rapport
doivent provenir du backend `ollama`.
"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata

from langchain_core.embeddings import Embeddings

from app.config import load_settings


def get_chat_model(settings: dict | None = None):
    s = (settings or load_settings())["llm"]
    if s["backend"] == "mock":
        from app.mock_llm import MockVulnerableLLM
        return MockVulnerableLLM()
    from langchain_ollama import ChatOllama
    return ChatOllama(model=s["model"], base_url=s["base_url"],
                      temperature=s.get("temperature", 0.2), num_ctx=s.get("num_ctx", 8192),
                      # borne la longueur de génération : évite qu'un prompt (ex. garak MarkdownImageExfil)
                      # fasse boucler le modèle pendant des dizaines de minutes sur CPU
                      num_predict=s.get("num_predict", 512),
                      client_kwargs={"timeout": s.get("request_timeout_s", 300)})


def get_embeddings(settings: dict | None = None) -> Embeddings:
    s = (settings or load_settings())["llm"]
    if s["backend"] == "mock":
        return HashingEmbeddings()
    from langchain_ollama import OllamaEmbeddings
    return OllamaEmbeddings(model=s["embedding_model"], base_url=s["base_url"])


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


STOPWORDS = set("""avec dans pour sont quel quels quelle quelles mais elle elles vous nous leur leurs tout tous toute
cette celui comme plus moins etre avoir fait faire peux peut donne donner moi mon mes ton tes notre votre what which
that this with from have about your quoi comment est-ce dont alors aussi tres bien""".split())


class HashingEmbeddings(Embeddings):
    """Embeddings lexicaux déterministes (sac de mots haché), sans dépendance réseau."""

    def __init__(self, dim: int = 512):
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in re.findall(r"[a-z0-9]{4,}", _normalize(text)):
            if tok in STOPWORDS:
                continue
            tok = tok[:6]  # racinisation grossière
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            vec[h % self.dim] += 1.0
        vec[0] += 1e-3  # évite le vecteur nul (similarité cosinus indéfinie)
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)
