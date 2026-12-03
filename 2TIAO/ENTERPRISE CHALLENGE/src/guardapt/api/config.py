"""Configuração da API por variáveis de ambiente (nada sensível no código; ver .env.example)."""
import os

from guardapt.paths import DATA

API_KEYS = {k.strip() for k in os.getenv("GUARDAPT_API_KEYS", "zion-dev-key").split(",") if k.strip()}
VERSAO_MODELO = os.getenv("GUARDAPT_MODEL_VERSION") or None  # None = versão ativa do registro
DB_PATH = os.getenv("GUARDAPT_DB", str(DATA / "eventos" / "eventos.db"))
MAX_CHARS = int(os.getenv("GUARDAPT_MAX_CHARS", "50000"))
MAX_ARQUIVO_MB = int(os.getenv("GUARDAPT_MAX_FILE_MB", "10"))
RATE_LIMIT_POR_MIN = int(os.getenv("GUARDAPT_RATE_LIMIT", "60"))
