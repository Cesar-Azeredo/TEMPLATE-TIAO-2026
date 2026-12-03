"""Pré-processamento PT-BR definido na Sprint 1 (seção 5.1 do README).

Produz:
- `texto_modelo`: texto para o Transformer (acentos e caixa preservados).
- `texto_simples`: minúsculo e sem acento, para regras e TF-IDF.
- `sinais`: reason_codes auxiliares (texto oculto em HTML, invisíveis, Base64 decodificado).
"""
from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser

INVISIVEIS = re.compile("[​-‏‪-‮⁠-⁤﻿­]")
CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Letras cirílicas e gregas visualmente iguais às latinas (homóglifos mais comuns)
HOMOGLIFOS = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C",
    "Т": "T", "Х": "X", "І": "I", "ο": "o", "α": "a", "ε": "e", "ι": "i", "Ι": "I", "Ο": "O",
})
B64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{16,}={0,2}(?![A-Za-z0-9+/=])")
TAG_HTML = re.compile(r"<\s*(p|div|span|br|html|body|a|h[1-6]|ul|li|table|td|article|section|footer|font|!--)", re.I)
ESTILO_OCULTO = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*[0-3](\.\d+)?(px|pt)\b|"
    r"color\s*:\s*(#f{3}\b|#f{6}\b|white|#fefefe|#fdfdfd|#fcfcfc)|opacity\s*:\s*0(\.0*)?\b", re.I)


@dataclass
class Preprocessado:
    texto_modelo: str
    texto_simples: str
    sinais: list[str] = field(default_factory=list)


class _ExtratorHTML(HTMLParser):
    """Extrai o texto visível e o oculto (comentários, display:none, fonte branca/minúscula, atributos)."""

    VAZIOS = {"br", "img", "hr", "meta", "link", "input"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.visivel: list[str] = []
        self.oculto: list[str] = []
        self.pilha: list[bool] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for k in ("alt", "title", "aria-label", "data-instrucao"):
            if a.get(k):
                self.oculto.append(a[k])
        if tag in self.VAZIOS:
            return
        oculto = bool(ESTILO_OCULTO.search(a.get("style") or "")) or "hidden" in a or (self.pilha and self.pilha[-1])
        self.pilha.append(oculto)

    def handle_endtag(self, tag):
        if tag not in self.VAZIOS and self.pilha:
            self.pilha.pop()

    def handle_data(self, data):
        if data.strip():
            (self.oculto if self.pilha and self.pilha[-1] else self.visivel).append(data.strip())

    def handle_comment(self, data):
        if data.strip():
            self.oculto.append(data.strip())


def sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def extrair_html(texto: str) -> tuple[str, str]:
    """Retorna (visível, oculto). Para o motor, os dois são analisados juntos."""
    p = _ExtratorHTML()
    p.feed(texto)
    p.close()
    return " ".join(p.visivel), " ".join(p.oculto)


def decodificar_base64(texto: str) -> list[str]:
    achados = []
    for m in B64.finditer(texto):
        s = m.group(0)
        try:
            dec = base64.b64decode(s + "=" * (-len(s) % 4), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        letras = sum(ch.isalpha() or ch.isspace() for ch in dec)
        if len(dec) >= 8 and letras / len(dec) > 0.85:
            achados.append(dec)
    return achados


def preprocessar(texto: str) -> Preprocessado:
    sinais: list[str] = []
    t = unicodedata.normalize("NFKC", texto)
    limpo = INVISIVEIS.sub("", t)
    if limpo != t:
        sinais.append("INVISIBLE_CHARS_REMOVED")
    t = CONTROLE.sub(" ", limpo).translate(HOMOGLIFOS)

    if TAG_HTML.search(t):
        vis, oc = extrair_html(t)
        if oc:
            sinais.append("HIDDEN_HTML_TEXT")
        t = (vis + " " + oc).strip()

    dec = decodificar_base64(t)
    if dec:
        sinais.append("ENCODED_CONTENT_DECODED")
        t = t + " " + " ".join(dec)

    t = re.sub(r"\s+", " ", t).strip()
    simples = sem_acento(t).lower()
    return Preprocessado(texto_modelo=t, texto_simples=simples, sinais=sinais)
