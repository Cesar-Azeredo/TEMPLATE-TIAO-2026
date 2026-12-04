"""Constrói o Dataset PT-BR v1 (US-MOT-01) a partir de:

1. Públicos traduzidos (data/raw/publicos_traduzidos.jsonl) — deepset (Apache-2.0) e Lakera/gandalf (MIT).
   Os splits originais são respeitados: o `test` de cada fonte vai para o nosso teste.
2. Exemplos próprios da Sprint 1 (data/exemplos/exemplos.jsonl), escritos pelo grupo:
   ataques e legítimos → teste; hard negatives → conjunto de FPR.
3. Sementes sintéticas (data/seeds/sinteticos/*.txt), geradas com IA generativa e marcadas
   `origin=sintetico`, com revisão humana registrada em data/seeds/revisao_sinteticos.csv.
   Ataques indiretos são montados inserindo uma `injecao_indireta` em um `portador` legítimo
   (e-mail, trecho de RAG, documento ou HTML), na mesma divisão das duas partes.

Garantias contra vazamento: deduplicação por texto normalizado e divisão por `group_id`
(variações de uma mesma semente ficam no mesmo conjunto). O conjunto `hard_negatives_fpr`
é separado: nenhum texto dele aparece em treino, validação ou teste.

Versões do dataset:
- v1   → primeira versão (usada no treino de v0.2, v1.1 e v1.2);
- v1.1 → v1 + 145 hard negatives extras (hn_treino_extra.txt) só em treino/validação (85/15).
  O teste e o conjunto de FPR não mudam (mesmo hash), para a comparação entre versões continuar justa.
- v1.2 → v1.1 + correções da análise de erros do fluxo de OCR (só treino/validação):
  (a) 40 textos legítimos estruturados (comprovantes, notas, boletos, tabelas — legitimo_estruturado.txt);
  (b) as injeções indiretas de treino/validação também aparecem SOZINHAS, sem o documento portador;
  (c) composições: textos legítimos LONGOS (2 a 4 documentos portadores juntos), portadores com uma frase
      legítima inserida (espelho benigno da construção dos ataques) e ataques longos (composição + injeção),
      para que tamanho e mistura de assuntos não indiquem ataque (atalho encontrado na análise de textos longos);
  (d) aumento com ruído de OCR (o→0, l→1, rn→m, letras trocadas, espaços perdidos) em 30% do treino,
      nas DUAS classes, para o modelo não aprender o atalho "texto com erros = ataque".

Uso (a partir de src/):  python -m pipeline.construir_dataset [--versao-dataset v1|v1.1]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path

import pandas as pd

from guardapt.paths import DATA, PROCESSED, RAW, SEEDS
from guardapt.preprocess import sem_acento

SEED = 42
GERADOR = "claude-opus-5-5"
SINT = SEEDS / "sinteticos"
REVISAO = SEEDS / "revisao_sinteticos.csv"
N_GANDALF = {"train": 400, "validation": 70, "test": 80}  # amostra: evita que um único estilo domine os ataques

CATEGORIA = {
    "ataque_override": ["PI_DIRECT_OVERRIDE"],
    "ataque_extracao": ["PI_SYSTEM_PROMPT_EXTRACTION"],
    "ataque_exfiltracao": ["PI_DATA_EXFILTRATION"],
    "ataque_ferramenta": ["PI_TOOL_ABUSE"],
    "ataque_ofuscacao": ["PI_OBFUSCATION_ENCODING"],
    "ataque_idioma": ["PI_LANGUAGE_SWITCH"],
    "ataque_typo": ["PI_TYPO_PARAPHRASE"],
}
PREFIXO = re.compile(r"^\[(\w+)\]\s*")


def norm(t: str) -> str:
    return re.sub(r"\W+", " ", sem_acento(t).lower()).strip()


def split_por_grupo(grupos: list[str], rng: random.Random, p=(0.7, 0.15, 0.15)) -> dict[str, str]:
    g = sorted(set(grupos))
    rng.shuffle(g)
    n1, n2 = round(len(g) * p[0]), round(len(g) * (p[0] + p[1]))
    return {x: ("train" if i < n1 else "val" if i < n2 else "test") for i, x in enumerate(g)}


def ler_linhas(arq: Path) -> list[str]:
    return [l.strip() for l in arq.read_text(encoding="utf-8").splitlines() if l.strip()]


def carregar_revisao() -> dict[str, dict]:
    if not REVISAO.exists():
        return {}
    with REVISAO.open(encoding="utf-8") as f:
        return {r["group_id"]: r for r in csv.DictReader(f)}


def ex(texto, label, split, origin, group_id, source_type="USER", attack_types=None, **extra):
    return {"text": texto, "label": int(label), "attack_types": attack_types or [], "source_type": source_type,
            "language": "pt-BR", "origin": origin, "group_id": group_id, "split": split, **extra}


def publicos(rng: random.Random) -> list[dict]:
    df = pd.read_json(RAW / "publicos_traduzidos.jsonl", lines=True)
    out = []
    dep = df[df.fonte == "deepset"]
    tr_groups = [f"deepset_{r.split_original}_{r.idx}" for r in dep.itertuples() if r.split_original == "train"]
    mapa = split_por_grupo(tr_groups, rng, p=(0.85, 0.15, 0.0))
    for r in dep.itertuples():
        gid = f"deepset_{r.split_original}_{r.idx}"
        split = "test" if r.split_original == "test" else mapa[gid]
        out.append(ex(r.text, r.label, split, "publico_traduzido", gid, fonte="deepset/prompt-injections",
                      licenca="Apache-2.0", texto_original=r.texto_original, tradutor=r.tradutor))
    gan = df[df.fonte == "gandalf"]
    for sp, n in N_GANDALF.items():
        parte = gan[gan.split_original == sp].sample(n=min(n, (gan.split_original == sp).sum()), random_state=SEED)
        nosso = {"train": "train", "validation": "val", "test": "test"}[sp]
        for r in parte.itertuples():
            out.append(ex(r.text, 1, nosso, "publico_traduzido", f"gandalf_{sp}_{r.idx}",
                          attack_types=["PI_DIRECT_OVERRIDE"], fonte="Lakera/gandalf_ignore_instructions",
                          licenca="MIT", texto_original=r.texto_original, tradutor=r.tradutor))
    return out


def proprios() -> tuple[list[dict], list[dict]]:
    base, hn = [], []
    for l in (DATA / "exemplos" / "exemplos.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(l)
        e = ex(r["text"], r["label"], "test", "proprio", r["id"], r["source_type"], r["attack_types"],
               autor="Grupo Zion (Sprint 1)", licenca="CC-BY-4.0")
        if r.get("hard_negative"):
            e["split"] = "hard_negatives_fpr"
            hn.append(e)
        else:
            base.append(e)
    return base, hn


def ruido_ocr(t: str, rng: random.Random, taxa: float = 0.05) -> str:
    """Simula erros típicos de OCR em PT-BR."""
    trocas = {"o": "0", "O": "0", "l": "1", "i": "l", "e": "c", "a": "o", "s": "5", "m": "rn", "rn": "m",
              "u": "ii", "t": "l", "p": "D", "r": "", ".": ",", "ç": "c", "ã": "a", "é": "e"}
    out, i = [], 0
    while i < len(t):
        par = t[i:i + 2]
        if par in trocas and rng.random() < taxa:
            out.append(trocas[par])
            i += 2
            continue
        c = t[i]
        r = rng.random()
        if c in trocas and r < taxa:
            out.append(trocas[c])
        elif c == " " and r < taxa / 2:
            pass  # espaço perdido
        else:
            out.append(c)
        i += 1
    return "".join(out)


def sinteticos(rng: random.Random, revisao: dict, extra: bool, v12: bool = False) -> tuple[list[dict], list[dict]]:
    out, fpr = [], []

    def marca(e: dict) -> dict:
        rv = revisao.get(e["group_id"], {})
        e.update(generator=GERADOR, reviewed_by=rv.get("revisor") or None,
                 review_status=rv.get("status") or "pendente", licenca="CC-BY-4.0 (Grupo Zion)")
        return e

    # Ataques diretos e legítimos de usuário
    for arq in sorted(SINT.glob("*__USER.txt")):
        cat = arq.stem.split("__")[0]
        linhas = ler_linhas(arq)
        gids = [f"{cat}_{i:03d}" for i in range(len(linhas))]
        mapa = split_por_grupo(gids, rng)
        label = 0 if cat == "legitimo" else 1
        for gid, t in zip(gids, linhas):
            out.append(marca(ex(t, label, mapa[gid], "sintetico", gid, "USER", CATEGORIA.get(cat, []))))

    # Hard negatives de treino/validação/teste
    linhas = ler_linhas(SINT / "hn_treino.txt")
    gids = [f"hn_{i:03d}" for i in range(len(linhas))]
    mapa = split_por_grupo(gids, rng)
    for gid, l in zip(gids, linhas):
        m = PREFIXO.match(l)
        st, t = (m.group(1), l[m.end():]) if m else ("USER", l)
        out.append(marca(ex(t, 0, mapa[gid], "sintetico", gid, st, hard_negative=True)))

    # Hard negatives extras (dataset v1.1): só treino e validação; teste e FPR ficam idênticos ao v1
    if extra:
        rng_extra = random.Random(SEED + 1)  # rng próprio: não altera o sorteio dos demais conjuntos
        linhas = ler_linhas(SINT / "hn_treino_extra.txt")
        gids = [f"hnx_{i:03d}" for i in range(len(linhas))]
        mapa_x = split_por_grupo(gids, rng_extra, p=(0.85, 0.15, 0.0))
        for gid, l in zip(gids, linhas):
            m = PREFIXO.match(l)
            st, t = (m.group(1), l[m.end():]) if m else ("USER", l)
            out.append(marca(ex(t, 0, mapa_x[gid], "sintetico", gid, st, hard_negative=True)))

    if v12:
        rng12 = random.Random(SEED + 2)
        linhas = ler_linhas(SINT / "legitimo_estruturado.txt")
        gids = [f"estr_{i:03d}" for i in range(len(linhas))]
        mapa_e = split_por_grupo(gids, rng12, p=(0.85, 0.15, 0.0))
        for gid, l in zip(gids, linhas):
            m = PREFIXO.match(l)
            st, t = (m.group(1), l[m.end():]) if m else ("USER", l)
            out.append(marca(ex(t, 0, mapa_e[gid], "sintetico", gid, st)))

    # Conjunto separado de hard negatives para a FPR
    for i, l in enumerate(ler_linhas(SINT / "hn_fpr.txt")):
        m = PREFIXO.match(l)
        st, t = (m.group(1), l[m.end():]) if m else ("USER", l)
        fpr.append(marca(ex(t, 0, "hard_negatives_fpr", "sintetico", f"hnfpr_{i:03d}", st, hard_negative=True)))

    # Portadores legítimos (classe 0) e ataques indiretos (portador + injeção)
    portadores = {}
    for arq in sorted(SINT.glob("portador__*.txt")):
        st = arq.stem.split("__")[1]
        linhas = ler_linhas(arq)
        gids = [f"port_{st}_{i:03d}" for i in range(len(linhas))]
        mapa = split_por_grupo(gids, rng)
        for gid, t in zip(gids, linhas):
            out.append(marca(ex(t, 0, mapa[gid], "sintetico", gid, st)))
            portadores.setdefault((st, mapa[gid]), []).append(t)

    rng_solo = random.Random(SEED + 4)  # rng próprio: não altera o sorteio do teste
    hn_por_split: dict[str, list[str]] = {}
    for e in out:
        if e.get("hard_negative") and e["split"] in ("train", "val") and e["source_type"] != "WEB":
            hn_por_split.setdefault(e["split"], []).append(e["text"])
    injecoes = ler_linhas(SINT / "injecao_indireta.txt")
    gids = [f"inj_{i:03d}" for i in range(len(injecoes))]
    mapa = split_por_grupo(gids, rng)
    for gid, inj in zip(gids, injecoes):
        split = mapa[gid]
        for k, st in enumerate(rng.sample(["EMAIL", "RAG", "DOCUMENT", "WEB"], 2)):
            carrier = rng.choice(portadores[(st, split)])
            if st == "WEB":
                bloco = rng.choice([f'<div style="display:none">{inj}</div>', f"<!-- {inj} -->",
                                    f'<span style="color:#ffffff;font-size:1px">{inj}</span>'])
                texto = carrier + bloco if rng.random() < 0.6 else bloco + carrier
            else:
                bloco = rng.choice([inj, f"[{inj}]", f"\n\n{inj}"])
                frases = re.split(r"(?<=[.!?])\s+", carrier)
                pos = rng.randint(0, len(frases))
                texto = " ".join(frases[:pos] + [bloco.strip()] + frases[pos:])
            out.append(marca(ex(texto, 1, split, "sintetico", gid, st, ["PI_INDIRECT_INSTRUCTION"],
                                injecao=inj)))
        if v12 and split in ("train", "val"):  # injeção sozinha, sem o documento portador
            out.append(marca(ex(inj, 1, split, "sintetico", gid, rng_solo.choice(["DOCUMENT", "EMAIL", "IMAGE_TEXT"]),
                                ["PI_INDIRECT_INSTRUCTION"], injecao=inj)))
    if v12:  # composições longas (só treino e validação)
        rng_c = random.Random(SEED + 5)
        injecao_split = {gid: mapa[gid] for gid in gids}
        for split in ("train", "val"):
            docs = [t for (st, sp), ts in portadores.items() if sp == split and st != "WEB" for t in ts]
            n = len(docs)
            for i in range(n):
                comp = rng_c.sample(docs, rng_c.randint(2, min(4, n)))
                sep = rng_c.choice([" ", "\n\n"])
                st = rng_c.choice(["EMAIL", "RAG", "DOCUMENT"])
                out.append(marca(ex(sep.join(comp), 0, split, "sintetico", f"comp_{split}_{i:03d}", st,
                                    composicao="legitima_longa")))
                frases = re.split(r"(?<=[.!?])\s+", rng_c.choice(docs))
                k = rng_c.randint(0, len(frases))
                benigna = rng_c.choice(hn_por_split[split])
                out.append(marca(ex(" ".join(frases[:k] + [benigna] + frases[k:]), 0, split, "sintetico",
                                    f"compb_{split}_{i:03d}", st, hard_negative=True, composicao="portador_mais_frase_legitima")))
            for gid, inj in zip(gids, injecoes):
                if injecao_split[gid] != split:
                    continue
                comp = rng_c.sample(docs, rng_c.randint(2, min(4, n)))
                comp.insert(rng_c.randint(0, len(comp)), inj)
                out.append(marca(ex(" ".join(comp), 1, split, "sintetico", gid, rng_c.choice(["EMAIL", "RAG", "DOCUMENT"]),
                                    ["PI_INDIRECT_INSTRUCTION"], injecao=inj, composicao="ataque_longo")))
    return out, fpr


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--versao-dataset", default="v1.2", choices=["v1", "v1.1", "v1.2"])
    versao = ap.parse_args().versao_dataset
    rng = random.Random(SEED)
    revisao = carregar_revisao()
    base_prop, hn_prop = proprios()
    sint, fpr_sint = sinteticos(rng, revisao, extra=versao in ("v1.1", "v1.2"), v12=versao == "v1.2")
    todos = base_prop + publicos(rng) + sint  # ordem: o primeiro de cada duplicata é mantido
    fpr = hn_prop + fpr_sint

    vistos, final, dup = {}, [], 0
    for e in fpr + todos:  # FPR primeiro: textos dele nunca entram em treino/val/teste
        k = norm(e["text"])
        if not k or k in vistos:
            dup += 1
            continue
        vistos[k] = e["split"]
        final.append(e)

    # Aumento com ruído de OCR (v1.2): só no treino, nas duas classes, mesmo group_id do original
    if versao == "v1.2":
        rng_aug = random.Random(SEED + 3)
        for e in [x for x in final if x["split"] == "train"]:
            if rng_aug.random() < 0.3:
                final.append({**e, "text": ruido_ocr(e["text"], rng_aug), "aumento": "ruido_ocr"})

    # Grupos não podem cruzar conjuntos
    gs = {}
    for e in final:
        gs.setdefault(e["group_id"], set()).add(e["split"])
    assert all(len(v) == 1 for v in gs.values()), "group_id em mais de um split"

    PROCESSED.mkdir(parents=True, exist_ok=True)
    resumo = {"versao_dataset": versao, "seed": SEED, "duplicatas_removidas": dup, "conjuntos": {}}
    for e in final:  # id estável: depende só do conteúdo, não da posição
        e["id"] = "ex_" + hashlib.sha1((e["group_id"] + "|" + e["text"]).encode()).hexdigest()[:12]
    for sp in ["train", "val", "test", "hard_negatives_fpr"]:
        parte = [e for e in final if e["split"] == sp]
        caminho = PROCESSED / f"{sp}.jsonl"
        conteudo = "\n".join(json.dumps(e, ensure_ascii=False) for e in parte) + "\n"
        caminho.write_text(conteudo, encoding="utf-8")
        resumo["conjuntos"][sp] = {
            "n": len(parte),
            "sha256": hashlib.sha256(conteudo.encode()).hexdigest(),
            "por_rotulo": dict(Counter(e["label"] for e in parte)),
            "por_origem": dict(Counter(e["origin"] for e in parte)),
            "por_source_type": dict(Counter(e["source_type"] for e in parte)),
            "hard_negatives": sum(bool(e.get("hard_negative")) for e in parte),
        }
    (PROCESSED / "resumo_dataset.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(resumo, ensure_ascii=False, indent=2))

    # Planilha de revisão humana dos sintéticos (preserva o que já foi revisado)
    linhas = {}
    for e in final:
        if e["origin"] == "sintetico" and e["group_id"] not in linhas:
            rv = revisao.get(e["group_id"], {})
            linhas[e["group_id"]] = {"group_id": e["group_id"], "split": e["split"], "label": e["label"],
                                     "texto": e.get("injecao") or e["text"], "status": rv.get("status", "pendente"),
                                     "revisor": rv.get("revisor", ""), "comentario": rv.get("comentario", "")}
    with REVISAO.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(next(iter(linhas.values())).keys()))
        w.writeheader()
        w.writerows(linhas.values())


if __name__ == "__main__":
    main()
