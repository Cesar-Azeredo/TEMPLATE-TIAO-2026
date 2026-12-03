"""Caminhos do projeto, calculados a partir da raiz (pasta ENTERPRISE CHALLENGE)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RAW = DATA / "raw"
SEEDS = DATA / "seeds"
PROCESSED = DATA / "processed"
OCR_DATA = DATA / "ocr"
SIMULADO = DATA / "ambiente_simulado"
MODELS = ROOT / "models"
REGISTRY = MODELS / "registry.json"
DOCS = ROOT / "docs"
FIGURAS = DOCS / "figuras"
RESULTADOS = DOCS / "resultados"
