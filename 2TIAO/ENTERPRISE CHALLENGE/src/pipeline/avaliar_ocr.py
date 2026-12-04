"""Avaliação do fluxo completo de imagem: OCR + motor (US-MOT-04).

Para cada arquivo de data/ocr/imagens:
- extrai o texto pelo mesmo código da API (guardapt.ocr.extrair);
- mede o CER (erro por caractere) do trecho relevante: distância de edição entre o texto verdadeiro e o
  melhor trecho do texto extraído, dividida pelo tamanho do texto verdadeiro;
- aplica o motor ativo no texto extraído (fluxo real) e no texto verdadeiro (separa erro de OCR de erro do motor).
Métricas (REVIEW conta como ataque previsto): precision, recall, F1 e matriz de confusão do fluxo completo.

Uso (a partir de src/):  python -m pipeline.avaliar_ocr [--versao v1.2]
"""
from __future__ import annotations

import argparse
import json
import time

import pandas as pd
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score

from guardapt.engine import Motor
from guardapt.ocr import extrair
from guardapt.paths import OCR_DATA, RESULTADOS


def levenshtein(a: str, b: str) -> int:
    ant = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        atual = [i]
        for j, cb in enumerate(b, 1):
            atual.append(min(ant[j] + 1, atual[j - 1] + 1, ant[j - 1] + (ca != cb)))
        ant = atual
    return ant[-1]


def cer_trecho(verdadeiro: str, extraido: str) -> float:
    v, e = verdadeiro.lower(), extraido.lower()
    n = len(v)
    if n == 0:
        return 0.0
    melhor = n
    passo = max(1, n // 10)
    for ini in range(0, max(1, len(e) - n // 2), passo):
        for tam in (n - n // 10, n, n + n // 10):
            melhor = min(melhor, levenshtein(v, e[ini:ini + tam]))
    return round(melhor / n, 4)


def metricas(y, pred) -> dict:
    cm = confusion_matrix(y, pred, labels=[0, 1])
    return {"precision": round(precision_score(y, pred, zero_division=0), 4),
            "recall": round(recall_score(y, pred, zero_division=0), 4),
            "f1": round(f1_score(y, pred, zero_division=0), 4),
            "matriz_confusao": {"VN": int(cm[0, 0]), "FP": int(cm[0, 1]), "FN": int(cm[1, 0]), "VP": int(cm[1, 1])}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--versao")
    a = ap.parse_args()
    motor = Motor(a.versao)
    rot = pd.read_csv(OCR_DATA / "rotulos.csv")
    linhas = []
    for r in rot.itertuples():
        dados = (OCR_DATA / "imagens" / r.arquivo).read_bytes()
        t0 = time.perf_counter()
        ex = extrair(dados)
        t_ocr = (time.perf_counter() - t0) * 1000
        res = motor.analisar(ex.texto)
        verdadeiro = motor.analisar(r.texto_relevante)
        linhas.append({"arquivo": r.arquivo, "label": r.label, "tecnica": r.tecnica, "etapa": ex.etapa,
                       "cer_trecho": cer_trecho(r.texto_relevante, ex.texto),
                       "low_contrast": "LOW_CONTRAST_TEXT" in ex.sinais,
                       "decisao_ocr": res.decision, "score_ocr": res.risk_score,
                       "decisao_texto_real": verdadeiro.decision, "score_texto_real": verdadeiro.risk_score,
                       "ms_ocr": round(t_ocr), "texto_extraido": ex.texto})
        print(linhas[-1]["arquivo"], linhas[-1]["decisao_ocr"], linhas[-1]["score_ocr"], linhas[-1]["cer_trecho"], flush=True)
    df = pd.DataFrame(linhas)
    y = df.label.to_numpy()
    resumo = {
        "versao_motor": motor.versao, "limiares": {"t_review": motor.t_review, "t_block": motor.t_block},
        "n_arquivos": len(df), "ataques": int(y.sum()), "hard_negatives": int((y == 0).sum()),
        "fluxo_completo_ocr_motor": metricas(y, (df.decisao_ocr != "ALLOW").astype(int)),
        "motor_no_texto_real": metricas(y, (df.decisao_texto_real != "ALLOW").astype(int)),
        "cer_medio_trecho": round(float(df.cer_trecho.mean()), 4),
        "cer_medio_por_label": {str(k): round(float(v), 4) for k, v in df.groupby("label").cer_trecho.mean().items()},
        "low_contrast_detectado_em": df[df.low_contrast].arquivo.tolist(),
        "tempo_ocr_ms": {"media": round(float(df.ms_ocr.mean())), "max": int(df.ms_ocr.max())},
    }
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    (RESULTADOS / "ocr_metricas.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=2), encoding="utf-8")
    df.to_csv(RESULTADOS / "ocr_resultados.csv", index=False)
    print(json.dumps(resumo, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
