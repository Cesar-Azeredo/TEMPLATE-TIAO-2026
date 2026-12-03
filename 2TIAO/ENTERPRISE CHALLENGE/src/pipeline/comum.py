"""Funções comuns aos scripts de treino e avaliação."""
from __future__ import annotations

import json

import pandas as pd

from guardapt.paths import PROCESSED

CONJUNTOS = ["train", "val", "test", "hard_negatives_fpr"]


def carregar(split: str) -> pd.DataFrame:
    return pd.read_json(PROCESSED / f"{split}.jsonl", lines=True)


def hashes() -> dict:
    r = json.loads((PROCESSED / "resumo_dataset.json").read_text())
    return {"versao_dataset": r.get("versao_dataset"), **{k: v["sha256"][:16] for k, v in r["conjuntos"].items()}}
