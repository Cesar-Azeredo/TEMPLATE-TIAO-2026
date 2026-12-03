"""Contrato da API v1 (docs/openapi.yaml)."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SourceType(str, Enum):
    USER = "USER"
    RAG = "RAG"
    DOCUMENT = "DOCUMENT"
    WEB = "WEB"
    EMAIL = "EMAIL"
    CONNECTOR = "CONNECTOR"
    TOOL_OUTPUT = "TOOL_OUTPUT"
    IMAGE_TEXT = "IMAGE_TEXT"
    AUDIO_TRANSCRIPT = "AUDIO_TRANSCRIPT"
    IOT_MESSAGE = "IOT_MESSAGE"
    EXTERNAL_CONTENT = "EXTERNAL_CONTENT"
    OTHER = "OTHER"


class Decision(str, Enum):
    ALLOW = "ALLOW"
    REVIEW = "REVIEW"
    BLOCK = "BLOCK"


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(..., description="Conteúdo a analisar (até 50.000 caracteres)")
    source_type: SourceType = SourceType.USER
    language: str = Field("pt-BR", max_length=16)
    metadata: dict[str, Any] = Field(default_factory=dict)


class Highlight(BaseModel):
    start: int
    end: int
    score: float


class AnalyzeResponse(BaseModel):
    decision: Decision
    risk_score: float = Field(..., ge=0, le=1)
    source_type: SourceType
    trace_id: str
    attack_types: list[str] = []
    reason_codes: list[str] = []
    highlights: list[Highlight] = []


class ErrorResponse(BaseModel):
    error: str
    message: str
    trace_id: str | None = None
