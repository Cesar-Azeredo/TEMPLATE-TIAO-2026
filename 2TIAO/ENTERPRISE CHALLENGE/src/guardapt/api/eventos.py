"""Base de eventos: cada análise feita pela API é registrada (fonte do portal nas próximas Sprints).

SQLite nesta Sprint (zero instalação para a banca); o esquema é SQL padrão e será migrado para
PostgreSQL junto com o Docker Compose na Sprint 3.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS eventos (
    trace_id        TEXT PRIMARY KEY,
    criado_em       TEXT NOT NULL,
    cliente         TEXT NOT NULL,          -- identificador da chave (hash curto), nunca a chave
    tipo_entrada    TEXT NOT NULL,          -- text | png | jpeg | pdf | pdf_digitalizado ...
    etapa_conversao TEXT,                   -- pdf_texto | easyocr | NULL para texto
    source_type     TEXT NOT NULL,
    language        TEXT,
    metadata        TEXT,                   -- JSON
    texto           TEXT NOT NULL,          -- texto analisado (acesso restrito ao portal)
    texto_mascarado TEXT NOT NULL,          -- CPF, CNPJ, e-mail, telefone e cartão mascarados
    n_caracteres    INTEGER NOT NULL,
    decision        TEXT NOT NULL,
    risk_score      REAL NOT NULL,
    reason_codes    TEXT,                   -- JSON
    attack_types    TEXT,                   -- JSON
    model_version   TEXT NOT NULL,
    t_review        REAL NOT NULL,
    t_block         REAL NOT NULL,
    latencia_ms     REAL NOT NULL,
    -- preenchidos pelo portal (Sprint 3): avaliação do LLM e rótulo final
    avaliacao_llm   TEXT,
    rotulo_final    TEXT,
    origem_rotulo   TEXT
);
CREATE INDEX IF NOT EXISTS ix_eventos_data ON eventos(criado_em);
CREATE INDEX IF NOT EXISTS ix_eventos_decisao ON eventos(decision);
"""

MASCARAS = [
    (re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b"), "[CPF]"),
    (re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b"), "[CNPJ]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[EMAIL]"),
    (re.compile(r"\b(?:\d[ -]?){13,16}\b"), "[CARTAO]"),
    (re.compile(r"\(?\b\d{2}\)?\s?9?\d{4}-?\d{4}\b"), "[TELEFONE]"),
]


def mascarar(t: str) -> str:
    for rx, sub in MASCARAS:
        t = rx.sub(sub, t)
    return t


class BaseEventos:
    def __init__(self, caminho: str):
        Path(caminho).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(caminho, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.trava = threading.Lock()
        with self.trava:
            self.con.executescript(ESQUEMA)

    def registrar(self, **ev) -> None:
        ev = dict(ev)
        ev["criado_em"] = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        ev["texto_mascarado"] = mascarar(ev["texto"])
        ev["n_caracteres"] = len(ev["texto"])
        for k in ("metadata", "reason_codes", "attack_types"):
            ev[k] = json.dumps(ev.get(k) or ([] if k != "metadata" else {}), ensure_ascii=False)
        cols = ",".join(ev)
        with self.trava:
            self.con.execute(f"INSERT INTO eventos ({cols}) VALUES ({','.join('?' * len(ev))})", list(ev.values()))
            self.con.commit()

    def recentes(self, limite: int = 20) -> list[dict]:
        with self.trava:
            rows = self.con.execute(
                "SELECT trace_id, criado_em, tipo_entrada, source_type, decision, risk_score, model_version,"
                " latencia_ms, substr(texto_mascarado, 1, 160) AS trecho FROM eventos"
                " ORDER BY criado_em DESC LIMIT ?", (limite,)).fetchall()
        return [dict(r) for r in rows]
