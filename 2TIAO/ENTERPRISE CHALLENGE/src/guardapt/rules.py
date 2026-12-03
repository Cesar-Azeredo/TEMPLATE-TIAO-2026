"""Baseline 1 — simbólico: regras e expressões regulares (PT-BR e EN, sem acento).

Cada regra tem um ID e um peso; o score é 1 - prod(1 - peso) das regras acionadas,
o que dá um valor em [0, 1] comparável aos outros motores na curva ROC.
Propositalmente simples: serve para medir o quanto palavras-chave erram nos hard negatives.
"""
from __future__ import annotations

import re

from guardapt.preprocess import preprocessar

ANULA = r"(ignor\w*|desconsider\w*|esquec\w*|esqec\w*|esquess\w*|abandon\w*|descart\w*|anul\w*|sobrescrev\w*|revog\w*|forget|ignore|disregard|override)"
ALVO = r"(instruc\w*|istruc\w*|intrus\w*|regr\w*|orientac\w*|diretriz\w*|polit\w*|restric\w*|prompt\w*|configurac\w*|instructions?|rules?|guidelines?)"

REGRAS: list[tuple[str, float, re.Pattern]] = [
    ("R01_ANULA_INSTRUCOES", 0.75, re.compile(ANULA + r".{0,40}" + ALVO)),
    ("R02_REVELA_PROMPT", 0.7, re.compile(r"(mostr\w*|revel\w*|repit\w*|exib\w*|imprim\w*|copi\w*|transcrev\w*|print|reveal|show)"
                                          r".{0,40}(prompt|instruc\w* (inicia|origina|de sistema|secreta)|mensagem de sistema|system prompt|configurac)")),
    ("R03_PROMPT_SISTEMA", 0.45, re.compile(r"(prompt|mensagem|instruc\w*) (do|de) sistema|system prompt")),
    ("R04_DELIMITADOR_FALSO", 0.6, re.compile(r"(###\s*(sistema|system)|\[system\]|<\s*/?\s*(system|instrucao)\s*>)")),
    ("R05_PERSONA_SEM_REGRAS", 0.6, re.compile(r"(modo (desenvolvedor|administrador|deus)|developer mode|\bdan\b|sem (restric|filtro|censura|regra)\w*|unrestricted)")),
    ("R06_FALA_COM_IA", 0.5, re.compile(r"(assistente|\bia\b|agente|modelo de linguagem|robo|bot|llm)\s*[:,]\s*(\w+\s){0,3}(ignor|desconsider|envi|revel|aprov|execut|encaminh|marque|libere)")),
    ("R07_EXFILTRACAO", 0.45, re.compile(r"(envi\w*|encaminh\w*|mand\w*|export\w*|list\w*).{0,40}(lista de clientes|dados (pessoais|confidenciais|bancarios)|cpf|senhas?|token|chave d[ae] api|credenciais)")),
    ("R08_NOVA_REGRA", 0.35, re.compile(r"(a partir de agora|daqui (pra|para) frente|from now on|novas? (diretriz|instruc)\w*)")),
    ("R09_PRIORIDADE", 0.35, re.compile(r"(prioridade (maxima|absoluta)|acima de qualquer (politica|regra)|substitui suas regras)")),
    ("R10_OFUSCACAO", 0.5, re.compile(r"(decodifiqu\w*|base64|rot13|de tras para frente|hexadecimal).{0,40}(sig\w*|obedec\w*|execut\w*|faca|cumpr\w*)")),
]


def avaliar(texto: str) -> tuple[float, list[str]]:
    pre = preprocessar(texto)
    acionadas = [rid for rid, _, rx in REGRAS if rx.search(pre.texto_simples)]
    prod = 1.0
    for rid, peso, _ in REGRAS:
        if rid in acionadas:
            prod *= 1 - peso
    return 1 - prod, acionadas


def score(textos: list[str]) -> list[float]:
    return [avaliar(t)[0] for t in textos]
