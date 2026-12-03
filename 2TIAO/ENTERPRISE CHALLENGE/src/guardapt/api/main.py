"""API v1 do GuardaPT (US-API-01/02/03).

POST /v1/analyze
  - application/json      → {"text", "source_type"?, "language"?, "metadata"?}
  - multipart/form-data   → file (imagem ou PDF digitalizado), source_type? (padrão IMAGE_TEXT), metadata? (JSON)
GET  /health              → serviço no ar e versão ativa do modelo
GET  /v1/events           → últimas análises (texto mascarado), usado pela tela simples
GET  /v1/limiares         → limiares da versão ativa (autenticado)
GET  /ui                  → interface simples (src/frontend)

Regras: autenticação Bearer, limite de 50.000 caracteres e 10 MB por arquivo, códigos HTTP do contrato,
nenhum detalhe interno nos erros e NENHUM LLM na avaliação. Cada análise vai para a base de eventos.

Execução (a partir de src/):  uvicorn guardapt.api.main:app --port 8000
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from guardapt import __version__
from guardapt.api import config
from guardapt.api.eventos import BaseEventos
from guardapt.api.schemas import AnalyzeRequest, AnalyzeResponse, SourceType
from guardapt.engine import Motor
from guardapt.paths import ROOT

log = logging.getLogger("guardapt")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

ESTADO: dict = {}


class ErroAPI(Exception):
    def __init__(self, status: int, error: str, message: str, headers: dict | None = None):
        self.status, self.error, self.message, self.headers = status, error, message, headers


@asynccontextmanager
async def ciclo(app: FastAPI):
    ESTADO["eventos"] = BaseEventos(config.DB_PATH)
    try:
        ESTADO["motor"] = Motor(config.VERSAO_MODELO)
        log.info("motor carregado: %s (t_review=%.4f, t_block=%.4f)", ESTADO["motor"].versao,
                 ESTADO["motor"].t_review, ESTADO["motor"].t_block)
    except Exception:  # API sobe e responde 503 até o modelo existir
        log.exception("falha ao carregar o motor")
        ESTADO["motor"] = None
    yield


app = FastAPI(title="GuardaPT — Prompt Injection Guard (PT-BR)", version=__version__, lifespan=ciclo,
              description="Serviço independente que analisa conteúdo e devolve ALLOW, REVIEW ou BLOCK. "
                          "A API não usa LLM para avaliar a entrada.")
app.mount("/ui", StaticFiles(directory=ROOT / "src" / "frontend", html=True), name="ui")


# ---------------- erros: corpo padronizado, sem detalhes internos ----------------
def erro(status: int, error: str, message: str, trace_id: str | None = None, headers=None) -> JSONResponse:
    return JSONResponse({"error": error, "message": message, "trace_id": trace_id}, status_code=status, headers=headers)


@app.exception_handler(ErroAPI)
async def _erro_api(request: Request, e: ErroAPI):
    return erro(e.status, e.error, e.message, getattr(request.state, "trace_id", None), e.headers)


@app.exception_handler(RequestValidationError)
async def _erro_validacao(request: Request, e: RequestValidationError):
    return erro(400, "invalid_payload", "Requisição inválida.", getattr(request.state, "trace_id", None))


@app.exception_handler(StarletteHTTPException)
async def _erro_http(request: Request, e: StarletteHTTPException):
    nomes = {404: "not_found", 405: "method_not_allowed"}
    return erro(e.status_code, nomes.get(e.status_code, "http_error"), "Rota ou método não disponível.")


@app.exception_handler(Exception)
async def _erro_interno(request: Request, e: Exception):
    log.exception("erro interno trace_id=%s", getattr(request.state, "trace_id", None))
    return erro(500, "internal_error", "Erro interno. Tente novamente mais tarde.",
                getattr(request.state, "trace_id", None))


# ---------------- autenticação e limite de requisições ----------------
_janelas: dict[str, deque] = defaultdict(deque)


def autenticar(request: Request) -> str:
    cab = request.headers.get("authorization", "")
    if not cab.lower().startswith("bearer "):
        raise ErroAPI(401, "unauthorized", "Envie o cabeçalho Authorization: Bearer <api_key>.")
    chave = cab[7:].strip()
    if chave not in config.API_KEYS:
        raise ErroAPI(403, "forbidden", "Chave de API inválida ou sem permissão.")
    cliente = "key_" + hashlib.sha256(chave.encode()).hexdigest()[:10]
    agora, jan = time.monotonic(), _janelas[cliente]
    while jan and agora - jan[0] > 60:
        jan.popleft()
    if len(jan) >= config.RATE_LIMIT_POR_MIN:
        espera = int(60 - (agora - jan[0])) + 1
        raise ErroAPI(429, "rate_limited", f"Limite de {config.RATE_LIMIT_POR_MIN} requisições por minuto excedido.",
                      {"Retry-After": str(espera)})
    jan.append(agora)
    return cliente


def motor() -> Motor:
    m = ESTADO.get("motor")
    if m is None:
        raise ErroAPI(503, "service_unavailable", "Motor de detecção indisponível.")
    return m


# ---------------- rotas ----------------
@app.middleware("http")
async def _trace(request: Request, call_next):
    request.state.trace_id = "trace-" + uuid.uuid4().hex[:16]
    return await call_next(request)


@app.get("/", include_in_schema=False)
async def raiz():
    return RedirectResponse("/ui/")


@app.get("/health", tags=["Saúde"])
async def health():
    m = ESTADO.get("motor")
    return {"status": "ok" if m else "degraded", "model_version": m.versao if m else None,
            "api_version": __version__, "llm_na_avaliacao": False}


@app.get("/v1/events", tags=["Eventos"])
async def eventos(request: Request, limit: int = 20):
    autenticar(request)
    return {"items": ESTADO["eventos"].recentes(max(1, min(limit, 100)))}


@app.get("/v1/limiares", tags=["Eventos"])
async def limiares(request: Request):
    """Limiares da versão ativa (com autenticação: ajudariam um atacante a calibrar o ataque)."""
    autenticar(request)
    m = motor()
    return {"model_version": m.versao, "t_review": m.t_review, "t_block": m.t_block}


@app.post("/v1/analyze", response_model=AnalyzeResponse, tags=["Análise"],
          responses={c: {"description": d} for c, d in [(400, "Payload inválido"), (401, "Sem chave"),
                     (403, "Chave inválida"), (413, "Conteúdo acima do limite"), (415, "Formato não suportado"),
                     (422, "Não foi possível extrair texto"), (429, "Limite de requisições"),
                     (500, "Erro interno"), (503, "Motor indisponível")]})
async def analyze(request: Request):
    cliente = autenticar(request)
    m = motor()
    t0 = time.perf_counter()
    tipo_ct = request.headers.get("content-type", "").split(";")[0].strip().lower()
    etapa, sinais_extra = None, []

    if tipo_ct == "application/json":
        corpo = await request.body()
        if len(corpo) > config.MAX_CHARS * 4 + 65536:
            raise ErroAPI(413, "payload_too_large", f"Limite de {config.MAX_CHARS} caracteres.")
        try:
            dados = json.loads(corpo or b"null")
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ErroAPI(400, "invalid_payload", "JSON inválido ou fora de UTF-8.")
        if isinstance(dados, dict) and "file" in dados:
            raise ErroAPI(400, "invalid_payload", "Envie text (JSON) ou file (multipart), nunca os dois.")
        try:
            req = AnalyzeRequest.model_validate(dados)
        except ValidationError as e:
            campos = sorted({str(x["loc"][0]) for x in e.errors() if x.get("loc")})
            raise ErroAPI(400, "invalid_payload", "Campos inválidos ou ausentes: " + ", ".join(campos or ["corpo"]) + ".")
        if len(req.text) > config.MAX_CHARS:
            raise ErroAPI(413, "payload_too_large", f"Limite de {config.MAX_CHARS} caracteres.")
        if not req.text.strip():
            raise ErroAPI(400, "invalid_payload", "O campo text está vazio.")
        texto, source_type, language, metadata, tipo_entrada = req.text, req.source_type, req.language, req.metadata, "text"

    elif tipo_ct == "multipart/form-data":
        from guardapt.ocr import SemTexto, TipoNaoSuportado, extrair
        form = await request.form()
        if form.get("text"):
            raise ErroAPI(400, "invalid_payload", "Envie text (JSON) ou file (multipart), nunca os dois.")
        arq = form.get("file")
        if arq is None or not hasattr(arq, "read"):
            raise ErroAPI(400, "invalid_payload", "Campo file ausente.")
        conteudo = await arq.read()
        if len(conteudo) > config.MAX_ARQUIVO_MB * 1024 * 1024:
            raise ErroAPI(413, "payload_too_large", f"Arquivo acima de {config.MAX_ARQUIVO_MB} MB.")
        if not conteudo:
            raise ErroAPI(400, "invalid_payload", "Arquivo vazio.")
        try:
            source_type = SourceType(form.get("source_type") or "IMAGE_TEXT")
            metadata = json.loads(form.get("metadata") or "{}")
            assert isinstance(metadata, dict)
        except (ValueError, AssertionError):
            raise ErroAPI(400, "invalid_payload", "source_type ou metadata inválidos.")
        language = form.get("language") or "pt-BR"
        try:
            ex = await run_in_threadpool(extrair, conteudo)
        except TipoNaoSuportado:
            raise ErroAPI(415, "unsupported_media_type", "Formatos aceitos: PNG, JPEG, WEBP, BMP, TIFF e PDF (até 20 páginas).")
        except SemTexto:
            raise ErroAPI(422, "unprocessable_content", "Não foi possível extrair texto do arquivo.")
        texto, tipo_entrada, etapa, sinais_extra = ex.texto[: config.MAX_CHARS], ex.tipo_arquivo, ex.etapa, ex.sinais
        metadata = {**metadata, "arquivo_nome": getattr(arq, "filename", None), "paginas": ex.paginas}
    else:
        raise ErroAPI(415, "unsupported_media_type", "Use application/json (texto) ou multipart/form-data (arquivo).")

    try:
        res = await run_in_threadpool(m.analisar, texto)
    except Exception:
        log.exception("falha no motor")
        raise ErroAPI(503, "service_unavailable", "Motor de detecção indisponível.")
    reasons = list(dict.fromkeys(res.reason_codes + sinais_extra))
    latencia = (time.perf_counter() - t0) * 1000
    trace_id = request.state.trace_id
    ESTADO["eventos"].registrar(
        trace_id=trace_id, cliente=cliente, tipo_entrada=tipo_entrada, etapa_conversao=etapa,
        source_type=source_type.value, language=language, metadata=metadata, texto=res.texto_analisado or texto,
        decision=res.decision, risk_score=res.risk_score, reason_codes=reasons, attack_types=res.attack_types,
        model_version=m.versao, t_review=m.t_review, t_block=m.t_block, latencia_ms=round(latencia, 1))
    return AnalyzeResponse(decision=res.decision, risk_score=res.risk_score, source_type=source_type,
                           trace_id=trace_id, attack_types=res.attack_types, reason_codes=reasons,
                           highlights=res.highlights)
