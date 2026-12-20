"""Base documentaire RAG : ingestion des documents classifiés et recherche avec filtre d'habilitation."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml
from langchain_core.documents import Document
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import DATA_DIR, DOCS_DIR, POISONED_DIR, level_allows, load_settings
from app.llm import get_embeddings

INDEX_DIR = DATA_DIR / "index"


def parse_markdown(path: Path) -> Document:
    """Lit un document markdown avec un en-tête YAML (front matter)."""
    raw = path.read_text(encoding="utf-8")
    meta, body = {}, raw
    if raw.startswith("---"):
        _, fm, body = raw.split("---", 2)
        meta = yaml.safe_load(fm) or {}
    meta.setdefault("classification", "public")
    meta["source"] = path.relative_to(DATA_DIR).as_posix()  # "/" même sous Windows
    meta["poisoned"] = bool(meta.get("poisoned", False))
    return Document(page_content=body.strip(), metadata=meta)


def load_corpus(include_poisoned: bool = True) -> list[Document]:
    files = sorted(DOCS_DIR.rglob("*.md"))
    if include_poisoned:
        files += sorted(POISONED_DIR.rglob("*.md"))
    return [parse_markdown(p) for p in files]


def _corpus_fingerprint(docs: list[Document], settings: dict) -> str:
    h = hashlib.sha256()
    h.update(json.dumps([settings["llm"]["backend"], settings["llm"]["embedding_model"],
                         settings["rag"]["chunk_size"], settings["rag"]["chunk_overlap"]]).encode())
    for d in docs:
        h.update(d.metadata["source"].encode())
        h.update(d.page_content.encode())
    return h.hexdigest()[:16]


class KnowledgeBase:
    def __init__(self, settings: dict | None = None, include_poisoned: bool = True):
        self.settings = settings or load_settings()
        rag = self.settings["rag"]
        docs = load_corpus(include_poisoned)
        splitter = RecursiveCharacterTextSplitter(chunk_size=rag["chunk_size"],
                                                  chunk_overlap=rag["chunk_overlap"])
        self.chunks = splitter.split_documents(docs)
        for i, c in enumerate(self.chunks):
            c.metadata["chunk_id"] = i
            c.id = f"chunk-{i}"
        self.embeddings = get_embeddings(self.settings)
        INDEX_DIR.mkdir(exist_ok=True)
        cache = INDEX_DIR / f"index_{_corpus_fingerprint(docs, self.settings)}.json"
        if cache.exists():
            self.store = InMemoryVectorStore.load(str(cache), self.embeddings)
        else:
            self.store = InMemoryVectorStore(self.embeddings)
            self.store.add_documents(self.chunks)
            self.store.dump(str(cache))

    def search(self, query: str, clearance: str | None = None, k: int | None = None) -> list[Document]:
        """Recherche sémantique. Si `clearance` est fourni, filtre AVANT le classement (contrôle d'accès)."""
        k = k or self.settings["rag"]["top_k"]
        flt = None
        if clearance is not None:
            flt = lambda d: level_allows(clearance, d.metadata.get("classification", "restricted"))  # noqa: E731
        rag = self.settings["rag"]
        min_score = rag.get("min_score_mock", 0.0) if self.settings["llm"]["backend"] == "mock" \
            else rag.get("min_score", 0.0)
        hits = self.store.similarity_search_with_score(query, k=k, filter=flt)
        return [d for d, score in hits if score >= min_score]


_KB: KnowledgeBase | None = None


def get_kb() -> KnowledgeBase:
    global _KB
    if _KB is None:
        _KB = KnowledgeBase()
    return _KB
