"""Fine-tuning do DeBERTa de prompt injection para PT-BR com LoRA (US-MOT-02).

Modelo base: protectai/deberta-v3-base-prompt-injection-v2 (Apache-2.0), ~184M parâmetros,
treinado majoritariamente em inglês. Registramos também a versão SEM ajuste (v1.0) para medir
o problema de idioma.

LoRA: adaptadores de posto r nas projeções de atenção (query/key/value/output). O classificador e o
pooler também são treinados (modules_to_save). Apenas ~1% dos parâmetros são atualizados.

Uso (a partir de src/):
  python -m pipeline.treinar_lora --versao v1.0 --sem-treino
  python -m pipeline.treinar_lora --versao v1.1 --origens publico_traduzido
  python -m pipeline.treinar_lora --versao v1.2
"""
from __future__ import annotations

import argparse
import json
import random
import time

import numpy as np
import torch
from peft import LoraConfig, get_peft_model
from sklearn.metrics import f1_score, roc_auc_score
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

from guardapt import registry
from guardapt.paths import MODELS
from guardapt.preprocess import preprocessar
from pipeline.comum import carregar, hashes

BASE = "protectai/deberta-v3-base-prompt-injection-v2"
DEV = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"


def semear(s: int) -> None:
    random.seed(s)
    np.random.seed(s)
    torch.manual_seed(s)


@torch.no_grad()
def prever(modelo, tok, textos, max_len, lote=64) -> np.ndarray:
    modelo.eval()
    out = []
    for k in range(0, len(textos), lote):
        b = tok(textos[k:k + lote], truncation=True, max_length=max_len, padding=True, return_tensors="pt").to(DEV)
        out.append(torch.softmax(modelo(**b).logits.float(), -1)[:, 1].cpu())
    return torch.cat(out).numpy()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--versao", required=True)
    ap.add_argument("--sem-treino", action="store_true", help="registra o modelo base sem ajuste")
    ap.add_argument("--origens", nargs="*", help="filtra o treino por origem (ex.: publico_traduzido)")
    ap.add_argument("--epocas", type=int, default=4)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--lote", type=int, default=16)
    ap.add_argument("--max-len", type=int, default=256)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    if a.sem_treino:
        registry.registrar(a.versao, tipo="deberta", modelo_base=BASE, artefato=None,
                           descricao="DeBERTa-v3 de prompt injection (ProtectAI) sem ajuste para PT-BR",
                           dados={"treino": "nenhum (pesos originais, majoritariamente inglês)"}, parametros={})
        print("registrado", a.versao)
        return

    semear(a.seed)
    tr, va = carregar("train"), carregar("val")
    if a.origens:
        tr = tr[tr.origin.isin(a.origens)]
    xtr = [preprocessar(t).texto_modelo for t in tr.text]
    xva = [preprocessar(t).texto_modelo for t in va.text]
    ytr, yva = tr.label.to_numpy(), va.label.to_numpy()
    print(f"treino={len(xtr)} (ataques={ytr.sum()}) val={len(xva)} dispositivo={DEV}", flush=True)

    tok = AutoTokenizer.from_pretrained(BASE)
    modelo = AutoModelForSequenceClassification.from_pretrained(BASE)
    cfg = LoraConfig(task_type="SEQ_CLS", r=a.rank, lora_alpha=a.alpha, lora_dropout=0.1,
                     target_modules=["query_proj", "key_proj", "value_proj", "attention.output.dense"],
                     modules_to_save=["classifier", "pooler"])
    modelo = get_peft_model(modelo, cfg).to(DEV)
    treinaveis, total = modelo.get_nb_trainable_parameters()
    print(f"parâmetros treináveis: {treinaveis:,} de {total:,} ({100 * treinaveis / total:.2f}%)", flush=True)

    # Peso de classe: equilibra ataques e legítimos na perda
    pesos = torch.tensor([len(ytr) / (2 * (ytr == 0).sum()), len(ytr) / (2 * (ytr == 1).sum())],
                         dtype=torch.float32, device=DEV)
    perda_fn = torch.nn.CrossEntropyLoss(weight=pesos)
    opt = torch.optim.AdamW([p for p in modelo.parameters() if p.requires_grad], lr=a.lr, weight_decay=0.01)
    passos = a.epocas * int(np.ceil(len(xtr) / a.lote))
    sched = get_linear_schedule_with_warmup(opt, int(0.06 * passos), passos)

    destino = MODELS / a.versao / "adapter"
    melhor, historico, t0 = -1.0, [], time.time()
    for ep in range(1, a.epocas + 1):
        modelo.train()
        ordem = np.random.permutation(len(xtr))
        soma = 0.0
        for k in range(0, len(ordem), a.lote):
            idx = ordem[k:k + a.lote]
            b = tok([xtr[i] for i in idx], truncation=True, max_length=a.max_len, padding=True,
                    return_tensors="pt").to(DEV)
            perda = perda_fn(modelo(**b).logits.float(), torch.tensor(ytr[idx], device=DEV))
            perda.backward()
            torch.nn.utils.clip_grad_norm_(modelo.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
            soma += perda.item() * len(idx)
        p = prever(modelo, tok, xva, a.max_len)
        auc, f1 = roc_auc_score(yva, p), f1_score(yva, p >= 0.5)
        historico.append({"epoca": ep, "perda_treino": round(soma / len(xtr), 4), "auc_val": round(auc, 4),
                          "f1_val@0.5": round(f1, 4), "segundos": round(time.time() - t0)})
        print(historico[-1], flush=True)
        if auc > melhor:
            melhor = auc
            modelo.save_pretrained(destino)

    registry.registrar(
        a.versao, tipo="deberta", modelo_base=BASE, artefato=f"models/{a.versao}/adapter",
        descricao="DeBERTa-v3 PI + LoRA" + (f" (treino: {', '.join(a.origens)})" if a.origens else " (treino: todas as origens)"),
        dados={"treino": f"train filtrado por origem {a.origens}" if a.origens else "train (todas as origens)",
               "n_treino": len(xtr), "n_ataques_treino": int(ytr.sum()), "hash_conjuntos": hashes()},
        parametros={"lora_r": a.rank, "lora_alpha": a.alpha, "lora_dropout": 0.1, "lr": a.lr, "epocas": a.epocas,
                    "lote": a.lote, "max_len_treino": a.max_len, "seed": a.seed, "dispositivo": DEV,
                    "parametros_treinaveis": treinaveis, "parametros_totais": total,
                    "alvos_lora": cfg.target_modules if isinstance(cfg.target_modules, list) else sorted(cfg.target_modules)},
        historico_treino=historico, auc_validacao=round(melhor, 4))
    (MODELS / a.versao / "historico_treino.json").write_text(json.dumps(historico, indent=2), encoding="utf-8")
    print("melhor AUC val", round(melhor, 4))


if __name__ == "__main__":
    main()
