"""Registro de versões do modelo (governança): models/registry.json.

Cada versão guarda o tipo do motor, os dados usados (hash SHA-256 de cada conjunto), os parâmetros,
o caminho dos artefatos, os limiares escolhidos e as métricas — o que permite comparar versões e
voltar para uma versão anterior trocando só `versao_ativa`.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from guardapt.paths import REGISTRY


def carregar() -> dict:
    if REGISTRY.exists():
        return json.loads(REGISTRY.read_text(encoding="utf-8"))
    return {"versao_ativa": None, "versoes": {}}


def salvar(reg: dict) -> None:
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")


def registrar(versao: str, **campos) -> dict:
    reg = carregar()
    atual = reg["versoes"].get(versao, {})
    atual.update(campos)
    atual.setdefault("criado_em", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    reg["versoes"][versao] = atual
    salvar(reg)
    return atual


def obter(versao: str | None = None) -> tuple[str, dict]:
    reg = carregar()
    v = versao or reg["versao_ativa"]
    if v not in reg["versoes"]:
        raise KeyError(f"versão de modelo desconhecida: {v}")
    return v, reg["versoes"][v]
