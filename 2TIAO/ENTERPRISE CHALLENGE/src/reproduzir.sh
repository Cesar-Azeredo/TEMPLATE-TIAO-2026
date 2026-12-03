#!/usr/bin/env bash
# Reproduz toda a Sprint 2: dataset → baselines → LoRA → avaliação → OCR.
# Uso (a partir de src/):  bash reproduzir.sh   (pule a tradução com PULAR_TRADUCAO=1 se o cache existir)
set -euo pipefail
PY=${PY:-../.venv/bin/python}
[ "${PULAR_TRADUCAO:-0}" = "1" ] || $PY -m pipeline.baixar_traduzir
# Dataset v1 → versões da primeira rodada
$PY -m pipeline.construir_dataset --versao-dataset v1
cp ../data/processed/resumo_dataset.json ../data/processed/resumo_dataset_v1.json
$PY -m pipeline.treinar_baselines --versao v0.2
$PY -m pipeline.treinar_lora --versao v1.0 --sem-treino
$PY -m pipeline.treinar_lora --versao v1.1 --origens publico_traduzido
$PY -m pipeline.treinar_lora --versao v1.2
# Dataset v1.1 (+145 hard negatives só em treino/validação) → segunda rodada
$PY -m pipeline.construir_dataset --versao-dataset v1.1
$PY -m pipeline.treinar_baselines --versao v0.3
$PY -m pipeline.treinar_lora --versao v1.3
cp ../data/processed/resumo_dataset.json ../data/processed/resumo_dataset_v1.1.json
# Dataset v1.2 (estruturados + injeções sozinhas + ruído de OCR no treino) → terceira rodada
$PY -m pipeline.construir_dataset --versao-dataset v1.2
$PY -m pipeline.treinar_lora --versao v1.4
# Avaliação de todas as versões no mesmo teste e no mesmo conjunto de FPR
$PY -m pipeline.avaliar
$PY -m pipeline.gerar_imagens
$PY -m pipeline.avaliar_ocr
$PY -m pipeline.textos_longos
$PY -m pipeline.gerar_ambiente_simulado
