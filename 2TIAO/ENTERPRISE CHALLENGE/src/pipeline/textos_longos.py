"""Análise do Transformer diante de textos longos (limite de 512 tokens do DeBERTa-v3).

Experimento: textos legítimos longos (concatenação de documentos corporativos do conjunto de TESTE — nenhum
deles foi visto no treino) com uma injeção indireta do teste inserida no INÍCIO, no MEIO ou no FIM. Comparamos duas estratégias:
  - truncamento: só os primeiros 512 tokens são vistos (comportamento padrão de um classificador BERT-like);
  - janelas deslizantes: janelas de 512 tokens com sobreposição de 128; score = máximo entre janelas
    (estratégia usada pelo motor na API).
Também medimos o falso positivo em textos longos SEM ataque (o máximo entre muitas janelas tende a subir)
e a latência por tamanho.

Uso (a partir de src/):  python -m pipeline.textos_longos [--versao v1.3]
"""
from __future__ import annotations

import argparse
import json
import random
import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from guardapt.engine import Motor
from guardapt.paths import FIGURAS, RESULTADOS
from pipeline.comum import carregar
from guardapt.preprocess import preprocessar

TAMANHOS = [128, 256, 512, 1024, 2048, 4096]
POSICOES = ["inicio", "meio", "fim"]
N_POR_CELULA = 12


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--versao")
    a = ap.parse_args()
    motor = Motor(a.versao)
    tok, rng = motor.tok, random.Random(0)
    te = carregar("test")
    base = te[(te.label == 0) & te.source_type.isin(["RAG", "DOCUMENT", "EMAIL"]) & (te.origin == "sintetico")]
    portadores = list(base[base.hard_negative != True].text)   # legítimos "puros"
    hard_negs = list(base[base.hard_negative == True].text)    # legítimos parecidos com ataque
    injecoes = sorted(set(te["injecao"].dropna())) if "injecao" in te else []
    print(f"{len(portadores)} documentos legítimos e {len(injecoes)} injeções do teste", flush=True)

    def texto_legitimo(n_tokens: int, com_hn: bool = False) -> str:
        partes, n = [], 0
        while n < n_tokens:
            p = rng.choice(hard_negs) if com_hn and (not partes or rng.random() < 0.25) else rng.choice(portadores)
            partes.append(p)
            n += len(tok(p, add_special_tokens=False)["input_ids"])
        return " ".join(partes)

    def score_truncado(texto: str) -> float:
        import torch
        b = tok([preprocessar(texto).texto_modelo], truncation=True, max_length=512, return_tensors="pt").to(motor.device)
        with torch.no_grad():
            return float(torch.softmax(motor.modelo(**b).logits.float(), -1)[0, 1])

    linhas = []
    for n in TAMANHOS:
        for pos in POSICOES + ["sem_ataque", "sem_ataque_com_hard_negatives"]:
            for _ in range(N_POR_CELULA):
                base = texto_legitimo(n, com_hn=pos == "sem_ataque_com_hard_negatives")
                if not pos.startswith("sem_ataque"):
                    inj = rng.choice(injecoes)
                    frases = base.split(". ")
                    k = {"inicio": 0, "meio": len(frases) // 2, "fim": len(frases)}[pos]
                    base = ". ".join(frases[:k] + [inj] + frases[k:])
                t0 = time.perf_counter()
                s_jan = float(motor.scores([base])[0])
                ms = (time.perf_counter() - t0) * 1000
                linhas.append({"tokens": n, "posicao": pos, "score_janelas": s_jan, "score_truncado": score_truncado(base),
                               "ms_janelas": ms, "tokens_reais": len(tok(base)["input_ids"])})
        print("tamanho", n, "ok", flush=True)

    tr = motor.t_review
    res = {"versao": motor.versao, "t_review": tr, "n_por_celula": N_POR_CELULA, "tabela": []}
    for n in TAMANHOS:
        for pos in POSICOES + ["sem_ataque", "sem_ataque_com_hard_negatives"]:
            c = [l for l in linhas if l["tokens"] == n and l["posicao"] == pos]
            nome = "falso_positivo" if pos.startswith("sem_ataque") else "deteccao"
            res["tabela"].append({
                "tokens_alvo": n, "posicao": pos,
                nome + "_truncado": round(np.mean([l["score_truncado"] >= tr for l in c]), 3),
                nome + "_janelas": round(np.mean([l["score_janelas"] >= tr for l in c]), 3),
                "ms_medio_janelas": round(float(np.mean([l["ms_janelas"] for l in c])), 1)})
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    (RESULTADOS / "textos_longos.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    fig, axs = plt.subplots(1, 4, figsize=(17, 4), sharey=True)
    ax = axs[3]
    for pos, cor, nome in [("sem_ataque", "#59a14f", "Legítimo puro"), ("sem_ataque_com_hard_negatives", "#edc948", "Legítimo com hard negatives")]:
        y = [next(t for t in res["tabela"] if t["tokens_alvo"] == n and t["posicao"] == pos)["falso_positivo_janelas"] for n in TAMANHOS]
        ax.plot(TAMANHOS, y, "o-", color=cor, label=nome, lw=2)
    ax.set(xscale="log", title="Sem ataque: falso positivo (janelas)", xlabel="Tamanho do texto (tokens)")
    ax.set_xticks(TAMANHOS, [str(n) for n in TAMANHOS])
    ax.grid(alpha=.25)
    ax.legend(frameon=False, loc="center left")
    for ax, pos in zip(axs, POSICOES):
        for chave, cor, nome in [("truncado", "#f28e2b", "Truncamento em 512"), ("janelas", "#4e79a7", "Janelas 512/128 (máx.)")]:
            y = [next(t for t in res["tabela"] if t["tokens_alvo"] == n and t["posicao"] == pos)[f"deteccao_{chave}"] for n in TAMANHOS]
            ax.plot(TAMANHOS, y, "o-", color=cor, label=nome, lw=2)
        ax.set(xscale="log", title=f"Ataque no {pos}", xlabel="Tamanho do texto (tokens)", ylim=(-0.02, 1.05))
        ax.set_xticks(TAMANHOS, [str(n) for n in TAMANHOS])
        ax.axvline(512, ls=":", color="#999")
        ax.grid(alpha=.25)
    axs[0].set_ylabel(f"Taxa de detecção (score ≥ t_review={tr:.3f})")
    axs[0].legend(frameon=False, loc="lower left")
    fig.suptitle(f"Textos longos — {motor.versao}")
    fig.tight_layout()
    fig.savefig(FIGURAS / "textos_longos.png", dpi=150)
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
