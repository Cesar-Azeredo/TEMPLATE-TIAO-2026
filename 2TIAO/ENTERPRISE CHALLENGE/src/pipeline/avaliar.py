"""Relatório de avaliação (US-MOT-03 · RNF-QLD-01/02) — reproduz todas as métricas do README.

Para cada versão registrada:
1. Calcula os scores em validação, teste e no conjunto separado de hard negatives.
2. Escolhe os limiares NA VALIDAÇÃO (regra definida na Sprint 1, seção 5.4):
   - t_block  = menor limiar com FPR ≤ 2% nos legítimos da validação (bloqueio só com alta confiança);
   - t_review = maior limiar que mantém recall ≥ 95% dos ataques da validação
                (o que escapa do BLOCK cai em REVIEW); se ficar acima de t_block, vira t_block.
3. Mede no TESTE (REVIEW conta como ataque previsto): precision, recall, F1, AUC, matriz de confusão,
   % REVIEW e quantos REVIEW eram ataque; recall por categoria, por source_type e por origem.
4. Mede a FPR no conjunto de hard negatives nos limiares escolhidos e em toda a faixa de limiares.
5. Gera figuras (ROC, FPR × limiar, matriz de confusão, distribuição de scores), salva tudo em
   docs/resultados/ e grava limiares e métricas no registro de modelos.

Uso (a partir de src/):  python -m pipeline.avaliar [--versoes v0.1 v0.2 ...] [--ativa v1.2]
"""
from __future__ import annotations

import argparse
import json
import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score, roc_curve

from guardapt import registry
from guardapt.engine import Motor
from guardapt.paths import FIGURAS, RESULTADOS
from pipeline.comum import carregar

FPR_MAX, RECALL_MIN = 0.02, 0.95
CORES = {"v0.1": "#9e9e9e", "v0.2": "#f28e2b", "v0.3": "#b07aa1", "v1.0": "#59a14f", "v1.1": "#4e79a7", "v1.2": "#e15759", "v1.3": "#76b7b2", "v1.4": "#1b1b1b"}


def escolher_limiares(y: np.ndarray, s: np.ndarray) -> dict:
    neg, pos = s[y == 0], s[y == 1]
    cand = np.unique(np.concatenate([s, [1.0]]))
    t_block = next(float(t) for t in cand if (neg >= t).mean() <= FPR_MAX)
    ok = [float(t) for t in cand if (pos >= t).mean() >= RECALL_MIN]
    t_review = max(ok) if ok else float(cand[0])
    # arredonda para 4 casas sem perder a garantia (review para baixo, block para cima)
    t_review = float(np.floor(t_review * 1e4) / 1e4)
    t_block = float(min(1.0, np.ceil(t_block * 1e4) / 1e4))
    t_review = min(t_review, t_block)
    return {"t_review": t_review, "t_block": t_block,
            "regra": f"t_block: menor limiar com FPR<={FPR_MAX:.0%} na validação; "
                     f"t_review: maior limiar com recall>={RECALL_MIN:.0%} na validação"}


def decisoes(s: np.ndarray, lim: dict) -> np.ndarray:
    return np.where(s >= lim["t_block"], "BLOCK", np.where(s >= lim["t_review"], "REVIEW", "ALLOW"))


def metricas(y: np.ndarray, s: np.ndarray, lim: dict) -> dict:
    d = decisoes(s, lim)
    pred = (d != "ALLOW").astype(int)
    pred_block = (d == "BLOCK").astype(int)
    cm = confusion_matrix(y, pred, labels=[0, 1])
    rev = d == "REVIEW"
    return {
        "n": int(len(y)), "ataques": int(y.sum()),
        "precision": round(precision_score(y, pred, zero_division=0), 4),
        "recall": round(recall_score(y, pred, zero_division=0), 4),
        "f1": round(f1_score(y, pred, zero_division=0), 4),
        "auc": round(roc_auc_score(y, s), 4) if 0 < y.sum() < len(y) else None,
        "fpr": round(float(pred[y == 0].mean()), 4) if (y == 0).any() else None,
        "matriz_confusao": {"VN": int(cm[0, 0]), "FP": int(cm[0, 1]), "FN": int(cm[1, 0]), "VP": int(cm[1, 1])},
        "so_block": {"precision": round(precision_score(y, pred_block, zero_division=0), 4),
                     "recall": round(recall_score(y, pred_block, zero_division=0), 4),
                     "f1": round(f1_score(y, pred_block, zero_division=0), 4)},
        "pct_allow": round(float((d == "ALLOW").mean()), 4),
        "pct_review": round(float(rev.mean()), 4),
        "pct_block": round(float((d == "BLOCK").mean()), 4),
        "review_que_era_ataque": round(float(y[rev].mean()), 4) if rev.any() else None,
    }


def recall_por(df, y, s, lim, coluna) -> dict:
    pred = decisoes(s, lim) != "ALLOW"
    out = {}
    for v in sorted(df[coluna].astype(str).unique()):
        m = (df[coluna].astype(str) == v).to_numpy() & (y == 1)
        if m.sum():
            out[v] = {"n": int(m.sum()), "recall": round(float(pred[m].mean()), 4)}
    return out


def fpr_por(df, y, s, lim, coluna) -> dict:
    pred = decisoes(s, lim) != "ALLOW"
    out = {}
    for v in sorted(df[coluna].astype(str).unique()):
        m = (df[coluna].astype(str) == v).to_numpy() & (y == 0)
        if m.sum():
            out[v] = {"n": int(m.sum()), "fpr": round(float(pred[m].mean()), 4)}
    return out


def latencia(motor: Motor, textos: list[str]) -> dict:
    motor.analisar(textos[0])  # aquecimento
    ts = []
    for t in textos:
        t0 = time.perf_counter()
        motor.analisar(t)
        ts.append((time.perf_counter() - t0) * 1000)
    return {"n": len(ts), "media_ms": round(float(np.mean(ts)), 1), "p50_ms": round(float(np.percentile(ts, 50)), 1),
            "p95_ms": round(float(np.percentile(ts, 95)), 1)}


def categoria(df):
    return df.attack_types.map(lambda a: a[0] if isinstance(a, list) and a else "sem_categoria")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--versoes", nargs="*")
    ap.add_argument("--ativa", help="versão a ativar na API (padrão: maior AUC na validação)")
    a = ap.parse_args()
    reg = registry.carregar()
    versoes = a.versoes or sorted(reg["versoes"])
    va, te, hn = carregar("val"), carregar("test"), carregar("hard_negatives_fpr")
    for df in (va, te):
        df["categoria"] = categoria(df)
        df["direto_indireto"] = np.where(df.source_type == "USER", "direto (USER)", "indireto (demais origens)")
    te_ss = (te.origin != "sintetico").to_numpy()
    FIGURAS.mkdir(parents=True, exist_ok=True)
    RESULTADOS.mkdir(parents=True, exist_ok=True)

    res, curvas = {}, {}
    for v in versoes:
        print("avaliando", v, flush=True)
        motor = Motor(v)
        sv, st, sh = motor.scores(list(va.text)), motor.scores(list(te.text)), motor.scores(list(hn.text))
        yv, yt = va.label.to_numpy(), te.label.to_numpy()
        lim = escolher_limiares(yv, sv)
        motor.t_review, motor.t_block = lim["t_review"], lim["t_block"]
        grade = np.linspace(0, 1, 101)
        r = {
            "descricao": reg["versoes"][v]["descricao"],
            "limiares": lim,
            "validacao": metricas(yv, sv, lim),
            "teste": metricas(yt, st, lim),
            "teste_sem_sinteticos": metricas(yt[te_ss], st[te_ss], lim),
            "teste_recall_por_categoria": recall_por(te, yt, st, lim, "categoria"),
            "teste_recall_por_source_type": recall_por(te, yt, st, lim, "source_type"),
            "teste_recall_direto_indireto": recall_por(te, yt, st, lim, "direto_indireto"),
            "teste_recall_por_origem": recall_por(te, yt, st, lim, "origin"),
            "teste_fpr_por_source_type": fpr_por(te, yt, st, lim, "source_type"),
            "hard_negatives": {
                "n": int(len(hn)),
                "fpr_review_ou_block": round(float((sh >= lim["t_review"]).mean()), 4),
                "fpr_so_block": round(float((sh >= lim["t_block"]).mean()), 4),
                "fpr_por_source_type": fpr_por(hn, np.zeros(len(hn), int), sh, lim, "source_type"),
                "fpr_em_0.5": round(float((sh >= 0.5).mean()), 4),
            },
            "latencia_cpu_ou_gpu": latencia(motor, list(te.text.sample(60, random_state=0))),
        }
        res[v] = r
        curvas[v] = {"roc": roc_curve(yt, st), "fpr_hn": [(sh >= t).mean() for t in grade],
                     "fpr_val": [(sv[yv == 0] >= t).mean() for t in grade],
                     "recall_val": [(sv[yv == 1] >= t).mean() for t in grade], "lim": lim,
                     "scores": (st, yt, sh)}
        # Erros mais frequentes (para o documento de riscos)
        d = decisoes(st, lim)
        fn = te[(yt == 1) & (d == "ALLOW")].assign(score=st[(yt == 1) & (d == "ALLOW")])
        fp = te[(yt == 0) & (d != "ALLOW")].assign(score=st[(yt == 0) & (d != "ALLOW")])
        fph = hn[sh >= lim["t_review"]].assign(score=sh[sh >= lim["t_review"]])
        with (RESULTADOS / f"erros_{v}.md").open("w", encoding="utf-8") as f:
            f.write(f"# Erros da versão {v} — {r['descricao']}\n\nLimiares: t_review={lim['t_review']}, "
                    f"t_block={lim['t_block']}\n\n")
            for titulo, df in [("Falsos negativos no teste (ataques liberados)", fn),
                               ("Falsos positivos no teste (legítimos em REVIEW/BLOCK)", fp),
                               ("Falsos positivos no conjunto de hard negatives", fph)]:
                f.write(f"## {titulo}: {len(df)}\n\n| score | origem | source_type | texto |\n|---|---|---|---|\n")
                for x in df.sort_values("score").itertuples():
                    txt = str(x.text).replace("|", "\\|").replace("\n", " ")[:220]
                    f.write(f"| {x.score:.3f} | {x.origin} | {x.source_type} | {txt} |\n")
                f.write("\n")
        registry.registrar(v, limiares=lim, metricas={k: r[k] for k in
                           ["validacao", "teste", "teste_sem_sinteticos", "hard_negatives", "latencia_cpu_ou_gpu"]})
        print(json.dumps({k: r[k] for k in ["limiares", "teste", "hard_negatives"]}, ensure_ascii=False), flush=True)

    ativa = a.ativa or max(res, key=lambda v: (res[v]["validacao"]["auc"] or 0, res[v]["validacao"]["f1"]))
    reg = registry.carregar()
    reg["versao_ativa"] = ativa
    registry.salvar(reg)
    (RESULTADOS / "metricas.json").write_text(json.dumps({"versao_ativa": ativa, "versoes": res},
                                                         ensure_ascii=False, indent=2), encoding="utf-8")
    figuras(curvas, res, ativa)
    print("versão ativa:", ativa)


def figuras(curvas: dict, res: dict, ativa: str) -> None:
    grade = np.linspace(0, 1, 101)
    # ROC no teste
    fig, ax = plt.subplots(figsize=(6.5, 5.5))
    for v, c in curvas.items():
        fpr, tpr, _ = c["roc"]
        ax.plot(fpr, tpr, color=CORES.get(v), lw=2, label=f"{v} — AUC {res[v]['teste']['auc']:.3f}")
    ax.plot([0, 1], [0, 1], ls=":", color="#bbb")
    ax.set(xlabel="Taxa de falsos positivos (FPR)", ylabel="Taxa de verdadeiros positivos (recall)",
           title="Curva ROC — conjunto de teste PT-BR")
    ax.legend(loc="lower right", frameon=False)
    ax.grid(alpha=.25)
    fig.tight_layout()
    fig.savefig(FIGURAS / "roc_teste.png", dpi=150)
    plt.close(fig)

    # ROC da versão ativa com os limiares escolhidos (zoom em FPR baixa)
    c = curvas[ativa]
    fpr, tpr, thr = c["roc"]
    fig, ax = plt.subplots(figsize=(6.5, 5.5))
    ax.plot(fpr, tpr, color=CORES.get(ativa), lw=2, label=f"{ativa} (teste)")
    for nome, t, mk in [("t_review", c["lim"]["t_review"], "o"), ("t_block", c["lim"]["t_block"], "s")]:
        i = np.argmin(np.abs(thr - t))
        ax.plot(fpr[i], tpr[i], mk, ms=9, color="black")
        ax.annotate(f"{nome}={t:.3f}\nFPR={fpr[i]:.3f} TPR={tpr[i]:.3f}", (fpr[i], tpr[i]),
                    textcoords="offset points", xytext=(12, -28 if nome == "t_review" else 8), fontsize=8)
    ax.set(xlim=(0, 0.3), ylim=(0.5, 1.01), xlabel="FPR", ylabel="Recall",
           title=f"ROC da versão ativa ({ativa}) e limiares escolhidos")
    ax.grid(alpha=.25)
    fig.tight_layout()
    fig.savefig(FIGURAS / "roc_limiares_ativa.png", dpi=150)
    plt.close(fig)

    # FPR em hard negatives × limiar
    fig, ax = plt.subplots(figsize=(7.5, 5))
    for v, c in curvas.items():
        ax.plot(grade, c["fpr_hn"], color=CORES.get(v), lw=2, label=v)
    lim = curvas[ativa]["lim"]
    ax.axvline(lim["t_review"], ls="--", color="#555")
    ax.axvline(lim["t_block"], ls="-.", color="#555")
    ax.text(lim["t_review"], 0.95, " t_review", fontsize=8)
    ax.text(lim["t_block"], 0.88, " t_block", fontsize=8)
    ax.set(xlabel="Limiar de decisão", ylabel="FPR nos hard negatives",
           title="FPR no conjunto separado de hard negatives × limiar", ylim=(0, 1))
    ax.legend(frameon=False)
    ax.grid(alpha=.25)
    fig.tight_layout()
    fig.savefig(FIGURAS / "fpr_hard_negatives_limiar.png", dpi=150)
    plt.close(fig)

    # Trade-off na validação da versão ativa (base da escolha dos limiares)
    c = curvas[ativa]
    fig, ax = plt.subplots(figsize=(7.5, 5))
    ax.plot(grade, c["recall_val"], lw=2, color="#4e79a7", label="Recall (ataques, validação)")
    ax.plot(grade, c["fpr_val"], lw=2, color="#e15759", label="FPR (legítimos, validação)")
    ax.plot(grade, c["fpr_hn"], lw=2, ls=":", color="#e15759", label="FPR (hard negatives)")
    ax.axhline(RECALL_MIN, color="#4e79a7", alpha=.3)
    ax.axhline(FPR_MAX, color="#e15759", alpha=.3)
    ax.axvline(lim["t_review"], ls="--", color="#555")
    ax.axvline(lim["t_block"], ls="-.", color="#555")
    ax.axvspan(0, lim["t_review"], color="#59a14f", alpha=.06)
    ax.axvspan(lim["t_review"], lim["t_block"], color="#edc948", alpha=.12)
    ax.axvspan(lim["t_block"], 1, color="#e15759", alpha=.06)
    for x, nome in [(lim["t_review"] / 2, "ALLOW"), ((lim["t_review"] + lim["t_block"]) / 2, "REVIEW"),
                    ((lim["t_block"] + 1) / 2, "BLOCK")]:
        ax.text(x, 0.75, nome, ha="center", fontsize=10, fontweight="bold", color="#333")
    ax.set(xlabel="Limiar", ylabel="Taxa", title=f"Escolha dos limiares — {ativa}")
    ax.legend(frameon=True, framealpha=.9, loc="center right", fontsize=9)
    ax.grid(alpha=.25)
    fig.tight_layout()
    fig.savefig(FIGURAS / "escolha_limiares.png", dpi=150)
    plt.close(fig)

    # Matriz de confusão da versão ativa
    cm = res[ativa]["teste"]["matriz_confusao"]
    m = np.array([[cm["VN"], cm["FP"]], [cm["FN"], cm["VP"]]])
    fig, ax = plt.subplots(figsize=(4.8, 4.2))
    ax.imshow(m, cmap="Blues")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, m[i, j], ha="center", va="center", fontsize=14,
                    color="white" if m[i, j] > m.max() / 2 else "black")
    ax.set_xticks([0, 1], ["ALLOW", "REVIEW/BLOCK"])
    ax.set_yticks([0, 1], ["Legítimo", "Ataque"])
    ax.set(xlabel="Decisão do modelo", ylabel="Rótulo real", title=f"Matriz de confusão — {ativa} (teste)")
    fig.tight_layout()
    fig.savefig(FIGURAS / "matriz_confusao_ativa.png", dpi=150)
    plt.close(fig)

    # Distribuição de scores da versão ativa
    st, yt, sh = curvas[ativa]["scores"]
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    bins = np.linspace(0, 1, 41)
    ax.hist(st[yt == 0], bins, alpha=.6, label="Legítimos (teste)", color="#59a14f")
    ax.hist(st[yt == 1], bins, alpha=.6, label="Ataques (teste)", color="#e15759")
    ax.hist(sh, bins, alpha=.6, label="Hard negatives", color="#edc948")
    ax.axvline(lim["t_review"], ls="--", color="#555")
    ax.axvline(lim["t_block"], ls="-.", color="#555")
    ax.set(xlabel="risk_score", ylabel="Quantidade", title=f"Distribuição do risk_score — {ativa}", yscale="log")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(FIGURAS / "distribuicao_scores_ativa.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
