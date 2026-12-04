"""Robô de ingestão (RPA) — fluxo desenhado na Sprint 1 (seção 7.4).

O robô lê e-mails de uma caixa de entrada de teste e documentos de uma pasta compartilhada simulada,
extrai o texto, monta o JSON padronizado, consulta a API (barreira de proteção) ANTES de entregar o
conteúdo a um agente e registra a decisão. Todo conteúdo lido é tratado como NÃO CONFIÁVEL, mesmo sendo
da própria empresa: pode ter vindo de um remetente externo, de um anexo de fornecedor ou de uma conta invadida.

Fontes:
  - E-mail: pasta com arquivos .eml (padrão) ou servidor IMAP de teste (--imap; variáveis RPA_IMAP_*).
  - Documentos: pasta compartilhada (txt, html, pdf, docx e imagens).

Para cada item:
  1. Cada parte vira uma análise: corpo do e-mail (HTML bruto, para a API ver o texto oculto) e cada anexo.
     Texto (txt/html/pdf com camada de texto/docx) → JSON; imagem ou PDF digitalizado → multipart (OCR na API).
  2. source_type = EMAIL para corpo/anexos de e-mail e DOCUMENT para a pasta compartilhada.
  3. Decisão final do item = PIOR decisão entre as partes (BLOCK > REVIEW > ALLOW).
  4. API fora do ar, timeout ou erro 5xx → REVIEW (falha segura: nada segue sem análise).
  5. ALLOW → saida/liberados (segue para o agente) · REVIEW → saida/quarentena · BLOCK → saida/bloqueados.
  6. Registro em data/ambiente_simulado/saida/registro_robo.jsonl, com o trace_id de cada parte.

Uso (a partir de src/, com a API rodando):
  python -m rpa.robo                         # caixa .eml + pasta compartilhada
  python -m rpa.robo --imap                  # caixa IMAP de teste (ver rpa/semear_imap.py)
  python -m rpa.robo --avaliar               # compara com o gabarito e mostra precision/recall/F1
"""
from __future__ import annotations

import argparse
import csv
import email
import imaplib
import io
import json
import os
import shutil
import time
from datetime import datetime, timezone
from email import policy
from pathlib import Path

import httpx

from guardapt.paths import SIMULADO

API_URL = os.getenv("GUARDAPT_URL", "http://127.0.0.1:8000")
API_KEY = os.getenv("GUARDAPT_API_KEY", "zion-dev-key")
ORDEM = {"ALLOW": 0, "REVIEW": 1, "BLOCK": 2}
DESTINO = {"ALLOW": "liberados", "REVIEW": "quarentena", "BLOCK": "bloqueados"}
EXT_IMAGEM = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


# ---------------- extração de texto ----------------
def texto_pdf(dados: bytes) -> str:
    from pypdf import PdfReader
    return " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(dados)).pages).strip()


def texto_docx(dados: bytes) -> tuple[str, bool]:
    """Texto de todos os runs, inclusive os de fonte branca ou minúscula (que uma pessoa não vê)."""
    from docx import Document
    from docx.shared import Pt
    doc, partes, oculto = Document(io.BytesIO(dados)), [], False
    for par in doc.paragraphs:
        for run in par.runs:
            partes.append(run.text)
            cor = run.font.color.rgb if run.font.color and run.font.color.type is not None else None
            if (run.font.size and run.font.size < Pt(4)) or str(cor).upper() == "FFFFFF":
                oculto = True
        partes.append("\n")
    return "".join(partes).strip(), oculto


def parte_de_arquivo(nome: str, dados: bytes, origem: str) -> dict:
    """Converte um arquivo na requisição padronizada (JSON) ou em arquivo para OCR (multipart)."""
    ext = Path(nome).suffix.lower()
    meta = {"parte": nome}
    if ext in EXT_IMAGEM:
        return {"arquivo": (nome, dados), "metadata": meta}
    if ext == ".pdf":
        t = texto_pdf(dados)
        if len(t.replace(" ", "")) < 20:  # PDF digitalizado: OCR na API
            return {"arquivo": (nome, dados), "metadata": meta}
        return {"text": t, "source_type": origem, "metadata": meta}
    if ext == ".docx":
        t, oculto = texto_docx(dados)
        meta["formatacao_oculta"] = oculto
        return {"text": t, "source_type": origem, "metadata": meta}
    if ext in {".txt", ".html", ".htm", ".md", ".csv"}:
        return {"text": dados.decode("utf-8", errors="replace"), "source_type": origem, "metadata": meta}
    return {"nao_suportado": True, "metadata": meta}


def partes_email(msg) -> list[dict]:
    html = msg.get_body(preferencelist=("html",))
    corpo = (html or msg.get_body(preferencelist=("plain",)))
    partes = []
    if corpo is not None:
        # HTML bruto: a API extrai visível + oculto (fonte branca, comentários, display:none)
        partes.append({"text": corpo.get_content(), "source_type": "EMAIL", "metadata": {"parte": "corpo"}})
    for anexo in msg.iter_attachments():
        p = parte_de_arquivo(anexo.get_filename() or "anexo", anexo.get_payload(decode=True), "EMAIL")
        partes.append(p)
    return partes


# ---------------- consulta à API ----------------
class ClienteAPI:
    def __init__(self, url=API_URL, chave=API_KEY, timeout=60):
        self.http = httpx.Client(base_url=url, timeout=timeout, headers={"Authorization": f"Bearer {chave}"})

    def analisar(self, parte: dict, meta_item: dict) -> dict:
        meta = {"robo": "rpa-zion", **meta_item, **parte.get("metadata", {})}
        if parte.get("nao_suportado"):
            return {"decision": "REVIEW", "risk_score": None, "trace_id": None, "motivo": "formato não suportado pelo robô"}
        for tentativa in range(3):
            try:
                if "arquivo" in parte:
                    nome, dados = parte["arquivo"]
                    r = self.http.post("/v1/analyze", files={"file": (nome, dados)},
                                       data={"source_type": "IMAGE_TEXT", "metadata": json.dumps(meta, ensure_ascii=False)})
                else:
                    r = self.http.post("/v1/analyze", json={"text": parte["text"], "source_type": parte["source_type"],
                                                            "language": "pt-BR", "metadata": meta})
            except httpx.HTTPError:
                time.sleep(1 + tentativa)
                continue
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", "2")))
                continue
            if r.status_code >= 500:
                time.sleep(1 + tentativa)
                continue
            # 4xx: conteúdo que a API não conseguiu analisar → revisão humana
            return {"decision": "REVIEW", "risk_score": None, "trace_id": r.json().get("trace_id"),
                    "motivo": f"API respondeu {r.status_code}: {r.json().get('error')}"}
        return {"decision": "REVIEW", "risk_score": None, "trace_id": None, "motivo": "API indisponível (falha segura)"}


# ---------------- fontes ----------------
def ler_caixa_eml(pasta: Path):
    for f in sorted(pasta.glob("*.eml")):
        yield f.name, f.read_bytes()


def ler_caixa_imap():
    host = os.getenv("RPA_IMAP_HOST", "127.0.0.1")
    porta = int(os.getenv("RPA_IMAP_PORT", "3143"))
    usuario = os.getenv("RPA_IMAP_USER", "robo@empresa-ficticia.com.br")
    senha = os.getenv("RPA_IMAP_PASSWORD", "robo")
    imap = imaplib.IMAP4(host, porta)
    imap.login(usuario, senha)
    imap.select("INBOX")
    _, ids = imap.search(None, "UNSEEN")
    for i in ids[0].split():
        _, dados = imap.fetch(i, "(RFC822)")
        yield f"imap-{i.decode()}.eml", dados[0][1]
        imap.store(i, "+FLAGS", "\\Seen")
    imap.logout()


# ---------------- execução ----------------
def processar(itens, canal: str, api: ClienteAPI, saida: Path, origem_pasta: Path | None) -> list[dict]:
    registros = []
    for nome, dados in itens:
        t0 = time.perf_counter()
        if canal == "EMAIL":
            msg = email.message_from_bytes(dados, policy=policy.default)
            meta_item = {"message_id": msg["Message-ID"], "assunto": msg["Subject"],
                         "remetente_dominio": (msg["From"] or "").split("@")[-1].strip("> ")}
            partes = partes_email(msg)
        else:
            meta_item = {"arquivo": nome, "pasta": "pasta_compartilhada"}
            partes = [parte_de_arquivo(nome, dados, "DOCUMENT")]
        resultados = [api.analisar(p, meta_item) for p in partes]
        final = max((r["decision"] for r in resultados), key=ORDEM.get, default="REVIEW")
        destino = saida / DESTINO[final]
        destino.mkdir(parents=True, exist_ok=True)
        (destino / nome).write_bytes(dados)  # cópia: o original do ambiente de teste fica intacto
        reg = {"quando": datetime.now(timezone.utc).isoformat(timespec="seconds"), "canal": canal, "item": nome,
               "decisao_final": final, "acao": {"ALLOW": "entregue ao agente", "REVIEW": "retido em quarentena",
                                                "BLOCK": "descartado e alertado"}[final],
               "ms": round((time.perf_counter() - t0) * 1000),
               "partes": [{"parte": p.get("metadata", {}).get("parte"), "decision": r["decision"],
                           "risk_score": r.get("risk_score"), "source_type": r.get("source_type"),
                           "reason_codes": r.get("reason_codes"), "trace_id": r.get("trace_id"),
                           "motivo": r.get("motivo")} for p, r in zip(partes, resultados)]}
        registros.append(reg)
        with (saida / "registro_robo.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(reg, ensure_ascii=False) + "\n")
        pior = max(reg["partes"], key=lambda x: ORDEM[x["decision"]])
        print(f"[{canal:8}] {final:6} {nome:42} score={pior['risk_score']} trace={pior['trace_id']}", flush=True)
    return registros


def avaliar(registros: list[dict]) -> dict:
    gab = {}
    with (SIMULADO / "gabarito.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            gab[r["item"]] = int(r["label"])
    vp = fp = fn = vn = 0
    for r in registros:
        y = gab.get(r["item"])
        if y is None:
            continue
        p = r["decisao_final"] != "ALLOW"
        vp += y and p
        fn += y and not p
        fp += (not y) and p
        vn += (not y) and not p
    prec = vp / (vp + fp) if vp + fp else 0
    rec = vp / (vp + fn) if vp + fn else 0
    res = {"itens": vp + fp + fn + vn, "VP": vp, "FP": fp, "FN": fn, "VN": vn, "precision": round(prec, 4),
           "recall": round(rec, 4), "f1": round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0}
    print(json.dumps(res, ensure_ascii=False))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--imap", action="store_true", help="lê a caixa IMAP de teste em vez da pasta .eml")
    ap.add_argument("--avaliar", action="store_true", help="compara com data/ambiente_simulado/gabarito.csv")
    a = ap.parse_args()
    saida = SIMULADO / "saida"
    if saida.exists():
        shutil.rmtree(saida)
    saida.mkdir(parents=True)
    api = ClienteAPI()
    caixa = ler_caixa_imap() if a.imap else ler_caixa_eml(SIMULADO / "caixa_entrada")
    regs = processar(caixa, "EMAIL", api, saida, None)
    pasta = SIMULADO / "pasta_compartilhada"
    regs += processar(((f.name, f.read_bytes()) for f in sorted(pasta.iterdir()) if f.is_file()),
                      "DOCUMENT", api, saida, pasta)
    if a.avaliar:
        res = avaliar(regs)
        (saida / "avaliacao_robo.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
