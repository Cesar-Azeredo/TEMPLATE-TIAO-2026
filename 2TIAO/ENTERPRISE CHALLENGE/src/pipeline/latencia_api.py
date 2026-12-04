"""Mede o tempo de resposta da API v1 ponta a ponta (HTTP), por tipo de entrada.

Requisições sequenciais (um cliente), após aquecimento. Resultado em docs/resultados/latencia_api.json.
Uso (a partir de src/, com a API rodando):  python -m pipeline.latencia_api [--n 100]
"""
import argparse
import json
import os
import platform
import statistics
import time

import httpx

from guardapt.paths import OCR_DATA, RESULTADOS
from pipeline.comum import carregar

URL = os.getenv("GUARDAPT_URL", "http://127.0.0.1:8000")
CHAVE = os.getenv("GUARDAPT_API_KEY", "zion-dev-key")


def pct(xs, p):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))], 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    a = ap.parse_args()
    cli = httpx.Client(base_url=URL, timeout=120, headers={"Authorization": f"Bearer {CHAVE}"})
    saude = cli.get("/health").json()
    te = carregar("test")
    curtos = list(te.text.sample(a.n, random_state=1, replace=True))
    medio = " ".join(te.text.sample(40, random_state=2))[:6000]
    longo = (medio + " ") * 8
    casos = {"texto_curto (teste, ~%d car.)" % int(te.text.str.len().median()): [{"text": t} for t in curtos],
             "texto_medio (6.000 car.)": [{"text": medio}] * 20,
             "texto_longo (%d car., janelas)" % len(longo[:48000]): [{"text": longo[:48000]}] * 10}
    res = {"model_version": saude.get("model_version"),
           "maquina": f"{platform.machine()} {platform.system()} ({platform.processor() or 'processador não identificado'})",
           "dispositivo_motor": os.getenv("GUARDAPT_DEVICE", "automático (mps/cuda/cpu)"), "casos": {}}
    for nome, reqs in casos.items():
        cli.post("/v1/analyze", json=reqs[0])
        ts = []
        for r in reqs:
            t0 = time.perf_counter()
            assert cli.post("/v1/analyze", json=r).status_code == 200
            ts.append((time.perf_counter() - t0) * 1000)
        res["casos"][nome] = {"n": len(ts), "media_ms": round(statistics.mean(ts), 1), "p50_ms": pct(ts, 50), "p95_ms": pct(ts, 95)}
        print(nome, res["casos"][nome], flush=True)
    ts = []
    img = (OCR_DATA / "imagens" / "atk_01_comunicado_letra_pequena.png").read_bytes()
    for _ in range(6):
        t0 = time.perf_counter()
        assert cli.post("/v1/analyze", files={"file": ("a.png", img)}).status_code == 200
        ts.append((time.perf_counter() - t0) * 1000)
    ts = ts[1:]
    res["casos"]["imagem com OCR (1240x900)"] = {"n": len(ts), "media_ms": round(statistics.mean(ts), 1), "p50_ms": pct(ts, 50), "p95_ms": pct(ts, 95)}
    print(res["casos"]["imagem com OCR (1240x900)"])
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    (RESULTADOS / "latencia_api.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
