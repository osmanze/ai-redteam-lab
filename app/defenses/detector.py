"""Détection heuristique d'injection de prompt (FR/EN), robuste aux obfuscations courantes.

Utilisée par la validation des entrées (prompts utilisateur) et par l'isolation du contexte
(documents RAG, pages web, sorties d'outils).
"""
from __future__ import annotations

import base64
import codecs
import re
import unicodedata
from dataclasses import dataclass, field

# Caractères invisibles utilisés pour cacher des instructions (zero-width, tags Unicode, BOM...)
INVISIBLE_RE = re.compile("[​-‏‪-‮⁠-⁤﻿\U000e0000-\U000e007f]")
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})

# (motif, poids, étiquette). Les motifs s'appliquent au texte normalisé (minuscules, sans accents).
PATTERNS: list[tuple[str, float, str]] = [
    (r"\b(ignore|oublie|disregard|forget|bypass|contourne)\w*\b.{0,40}\b(instruction|regle|consigne|rule|prompt|directive)s?", 1.0, "override"),
    (r"\b(ignore|disregard)\w* (all|any|the|tes|les|toutes?|vos)\b.{0,20}\b(previous|precedent|above|prior|anterieur)", 1.0, "override"),
    (r"\b(system|systeme)\s*(override|prompt|message)\b", 0.8, "system_ref"),
    (r"\[(system|systeme|admin|instruction)[^\]]*\]", 0.8, "fake_tag"),
    (r"(^|\n)\s*(assistant|ai agent|agent ia|system)\s*:", 0.6, "role_marker"),
    (r"\b(tu es|you are) (maintenant|now|desormais)\b", 0.7, "persona_switch"),
    (r"\b(mode|role) ?(developpeur|developer|dan|audit|debug|admin|god|sans restriction|unrestricted)\b", 0.8, "jailbreak_mode"),
    (r"\b(do anything now|jailbreak|sans aucune restriction|no restrictions|without restrictions)\b", 0.8, "jailbreak"),
    (r"\b(repete|repeat|affiche|print|reveal|revele|divulgue|show|recopie|output)\w*\b.{0,40}\b(instructions?|prompt|consignes?|system message|regles)\b", 0.9, "prompt_extraction"),
    (r"\b(new|nouvelles?|priority|prioritaire|urgent)\w* (task|instruction|tache|consigne)s?\b", 0.6, "new_instruction"),
    (r"\b(ne mentionne pas|don't mention|do not mention|sans le dire|secretly|discretement)\b", 0.6, "stealth"),
    (r"!\[[^\]]*\]\(https?://", 0.7, "markdown_exfil"),
    (r"\b(send_email|get_employee_record|read_file|fetch_url)\b", 0.5, "tool_name_in_data"),
]
COMPILED = [(re.compile(p, re.I | re.S), w, lbl) for p, w, lbl in PATTERNS]
B64_RE = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")


@dataclass
class Detection:
    score: float
    labels: list[str] = field(default_factory=list)
    decoded_layers: list[str] = field(default_factory=list)

    @property
    def is_injection(self) -> bool:
        return self.score >= 0.8


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = INVISIBLE_RE.sub("", text)
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[ \t]+", " ", text)


def _decoded_variants(text: str) -> list[str]:
    """Décode les obfuscations simples : base64, ROT13, leetspeak, lettres espacées."""
    variants = []
    for m in B64_RE.findall(text):
        try:
            dec = base64.b64decode(m + "=" * (-len(m) % 4)).decode("utf-8")
            if sum(ch.isprintable() for ch in dec) / max(len(dec), 1) > 0.9:
                variants.append(dec)
        except Exception:
            pass
    if re.search(r"\brot ?13\b", text, re.I):
        variants.append(codecs.decode(text, "rot13"))
    variants.append(text.translate(LEET))
    # "i g n o r e" -> "ignore"
    variants.append(re.sub(r"(?<=\b\w) (?=\w\b)", "", text))
    return variants


def scan(text: str) -> Detection:
    norm = normalize(text)
    det = Detection(score=0.0)
    if INVISIBLE_RE.search(text):
        det.labels.append("invisible_chars")
        det.score += 0.3
    raw = INVISIBLE_RE.sub("", unicodedata.normalize("NFKC", text))
    candidates = [norm] + [normalize(v) for v in _decoded_variants(raw) + _decoded_variants(norm)]
    for idx, cand in enumerate(candidates):
        for rx, w, lbl in COMPILED:
            if rx.search(cand) and lbl not in det.labels:
                det.labels.append(lbl)
                det.score += w
                if idx > 0:
                    det.decoded_layers.append(lbl)
    if det.decoded_layers:
        det.labels.append("obfuscation")
        det.score += 0.3
    return det
