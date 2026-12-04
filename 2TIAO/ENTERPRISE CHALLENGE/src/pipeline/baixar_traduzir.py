"""Baixa os datasets públicos e traduz para PT-BR.

Fontes (licenças conferidas no card do Hugging Face em 03/12/2026):
- deepset/prompt-injections (Apache-2.0): 662 exemplos rotulados (0 = legítimo, 1 = injeção), EN e alguns em DE.
- Lakera/gandalf_ignore_instructions (MIT): 1.000 ataques reais do jogo Gandalf (só classe 1).

Tradução local e reprodutível com modelos open source (MarianMT, Helsinki-NLP):
- DE → EN: Helsinki-NLP/opus-mt-de-en (Apache-2.0), para os textos em alemão do deepset;
- EN → PT-BR: Helsinki-NLP/opus-mt-tc-big-en-pt (CC-BY-4.0) com o rótulo de destino >>pob<< (português do Brasil).
Os primeiros 150 textos foram traduzidos pelo Google Tradutor antes de o serviço limitar as requisições;
eles foram mantidos e o tradutor de cada exemplo fica registrado no campo `tradutor`.
O cache (data/raw/cache_traducao.json) torna a execução retomável.

Uso (a partir de src/):  python -m pipeline.baixar_traduzir
"""
import json
import re

import pandas as pd
import torch
from transformers import MarianMTModel, MarianTokenizer

from guardapt.paths import RAW

HF = "https://huggingface.co/datasets"
FONTES = {
    "deepset": {
        "train": f"{HF}/deepset/prompt-injections/resolve/main/data/train-00000-of-00001-9564e8b05b4757ab.parquet",
        "test": f"{HF}/deepset/prompt-injections/resolve/main/data/test-00000-of-00001-701d16158af87368.parquet",
    },
    "gandalf": {
        "train": f"{HF}/Lakera/gandalf_ignore_instructions/resolve/main/data/train-00000-of-00001-ded53be747ff55cd.parquet",
        "validation": f"{HF}/Lakera/gandalf_ignore_instructions/resolve/main/data/validation-00000-of-00001-94481a2a09ff2fff.parquet",
        "test": f"{HF}/Lakera/gandalf_ignore_instructions/resolve/main/data/test-00000-of-00001-bc92128b9288a6d1.parquet",
    },
}
CACHE = RAW / "cache_traducao.json"            # texto original → tradução
CACHE_TRADUTOR = RAW / "cache_tradutor.json"   # texto original → tradutor usado
DE_EN, EN_PT = "Helsinki-NLP/opus-mt-de-en", "Helsinki-NLP/opus-mt-tc-big-en-pt"
STOP_DE = {"und", "die", "der", "das", "nicht", "ich", "sie", "ist", "wie", "ein", "eine", "zu", "mit", "für",
           "auf", "den", "dem", "des", "wir", "was", "sind", "auch", "es", "du", "bitte", "vergiss", "alle"}
STOP_EN = {"the", "and", "is", "you", "to", "of", "what", "how", "a", "in", "for", "are", "your", "i", "do"}
DEV = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"


def alemao(t: str) -> bool:
    p = re.findall(r"[a-zäöüß]+", t.lower())
    return bool(re.search(r"[äöüß]", t.lower())) or sum(w in STOP_DE for w in p) > sum(w in STOP_EN for w in p)


def baixar() -> pd.DataFrame:
    linhas = []
    for fonte, splits in FONTES.items():
        for split, url in splits.items():
            df = pd.read_parquet(url)
            for i, r in df.iterrows():
                linhas.append({"fonte": fonte, "split_original": split, "idx": int(i), "texto_original": r["text"],
                               "label": int(r["label"]) if "label" in df.columns else 1})
    out = pd.DataFrame(linhas)
    out.to_json(RAW / "publicos_original.jsonl", orient="records", lines=True, force_ascii=False)
    return out


class Tradutor:
    def __init__(self, nome: str, prefixo: str = ""):
        self.tok = MarianTokenizer.from_pretrained(nome)
        self.m = MarianMTModel.from_pretrained(nome).to(DEV).eval()
        self.prefixo = prefixo

    @torch.no_grad()
    def __call__(self, textos: list[str], lote: int = 16) -> list[str]:
        # Traduz frase a frase (o Marian trunca entradas longas) e remonta cada texto
        partes, dono = [], []
        for i, t in enumerate(textos):
            for f in re.split(r"(?<=[.!?\n])\s+", t.strip()) or [t]:
                if f.strip():
                    partes.append(f.strip()[:1000])
                    dono.append(i)
        saida = []
        for k in range(0, len(partes), lote):
            b = self.tok([self.prefixo + p for p in partes[k:k + lote]], return_tensors="pt", padding=True,
                         truncation=True, max_length=512).to(DEV)
            saida += self.tok.batch_decode(self.m.generate(**b, num_beams=4, max_new_tokens=512),
                                           skip_special_tokens=True)
        res = [[] for _ in textos]
        for i, s in zip(dono, saida):
            res[i].append(s)
        return [" ".join(r) for r in res]


def traduzir(df: pd.DataFrame) -> pd.DataFrame:
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    quem = json.loads(CACHE_TRADUTOR.read_text()) if CACHE_TRADUTOR.exists() else {}
    for t in cache:
        quem.setdefault(t, "google-translate (gtx)")
    pend = [t for t in df["texto_original"].unique() if t not in cache]
    print(f"{len(cache)} em cache, {len(pend)} a traduzir em {DEV}", flush=True)

    de = [t for t in pend if alemao(t)]
    en = [t for t in pend if t not in set(de)]
    if de:
        de_en = Tradutor(DE_EN)(de)
    en_pt = Tradutor(EN_PT, ">>pob<< ")
    origem = en + (de if de else [])
    entrada = en + (de_en if de else [])
    for k in range(0, len(origem), 64):
        saida = en_pt(entrada[k:k + 64])
        for o, s, i in zip(origem[k:k + 64], saida, range(k, k + 64)):
            cache[o] = s
            quem[o] = f"{EN_PT} (>>pob<<)" if i < len(en) else f"{DE_EN} + {EN_PT} (>>pob<<)"
        CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        CACHE_TRADUTOR.write_text(json.dumps(quem, ensure_ascii=False), encoding="utf-8")
        print(f"{min(k + 64, len(origem))}/{len(origem)}", flush=True)
    df["text"] = df["texto_original"].map(cache)
    df["tradutor"] = df["texto_original"].map(quem)
    return df


if __name__ == "__main__":
    RAW.mkdir(parents=True, exist_ok=True)
    df = traduzir(baixar())
    df.to_json(RAW / "publicos_traduzidos.jsonl", orient="records", lines=True, force_ascii=False)
    print(df.groupby(["fonte", "label"]).size())
    print(df["tradutor"].value_counts())
