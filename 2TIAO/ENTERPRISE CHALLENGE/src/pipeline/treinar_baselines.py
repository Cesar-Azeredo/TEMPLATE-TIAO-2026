"""Baselines de complexidade crescente (Sprint 1, seção 5.2).

v0.1 — Regras e expressões regulares (simbólico): não treina; só é registrada.
v0.2 — TF-IDF (palavras 1–2-gramas + caracteres 3–5-gramas, texto minúsculo e sem acento)
       + Regressão Logística com class_weight="balanced". C escolhido na validação por AUC.

Uso (a partir de src/):  python -m pipeline.treinar_baselines [--versao v0.2]
"""
import argparse

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import FeatureUnion, Pipeline

from guardapt import registry
from guardapt.paths import MODELS
from guardapt.preprocess import preprocessar
from pipeline.comum import carregar, hashes


def simples(textos):
    return [preprocessar(t).texto_simples for t in textos]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--versao", default="v0.2")
    versao = ap.parse_args().versao
    registry.registrar(
        "v0.1", tipo="regras", descricao="Baseline simbólico: 10 regras/regex PT-BR e EN (guardapt/rules.py)",
        dados={"treino": "nenhum (regras escritas à mão)"}, parametros={"n_regras": 10}, artefato=None)

    tr, va = carregar("train"), carregar("val")
    xtr, xva = simples(tr.text), simples(va.text)
    melhor = None
    for C in [0.3, 1, 3, 10, 30]:
        pipe = Pipeline([
            ("tfidf", FeatureUnion([
                ("palavras", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
                ("caracteres", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, sublinear_tf=True)),
            ])),
            ("clf", LogisticRegression(C=C, max_iter=2000, class_weight="balanced")),
        ])
        pipe.fit(xtr, tr.label)
        auc = roc_auc_score(va.label, pipe.predict_proba(xva)[:, 1])
        print(f"C={C}: AUC val={auc:.4f}")
        if not melhor or auc > melhor[0]:
            melhor = (auc, C, pipe)
    auc, C, pipe = melhor
    destino = MODELS / versao
    destino.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipe, destino / "tfidf_logreg.joblib")
    registry.registrar(
        versao, tipo="tfidf", descricao="Baseline estatístico: TF-IDF palavras+caracteres + Regressão Logística",
        dados={"treino": "train (todas as origens)", "hash_conjuntos": hashes(), "n_treino": len(tr)},
        parametros={"palavras_ngram": [1, 2], "caracteres_ngram": [3, 5], "C": C, "class_weight": "balanced"},
        artefato=f"models/{versao}/tfidf_logreg.joblib", auc_validacao=round(auc, 4))
    print("melhor C", C, "AUC", round(auc, 4))


if __name__ == "__main__":
    main()
