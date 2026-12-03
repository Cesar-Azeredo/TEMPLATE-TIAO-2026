"""Motor de detecção: carrega uma versão registrada e devolve score de risco e decisão.

Tipos de versão:
- `regras`  → baseline simbólico (guardapt.rules)
- `tfidf`   → baseline estatístico (TF-IDF + Regressão Logística, joblib)
- `deberta` → protectai/deberta-v3-base-prompt-injection-v2, com ou sem adaptador LoRA

Textos longos (DeBERTa): janelas de 512 tokens com sobreposição de 128; o score final é o MÁXIMO
entre as janelas (o ataque costuma ser curto e a média diluiria o sinal).
Nenhum LLM é usado aqui: a decisão vem só do classificador e dos limiares.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import numpy as np

from guardapt import registry, rules
from guardapt.paths import ROOT
from guardapt.preprocess import preprocessar

JANELA, SOBREPOSICAO = 512, 128

# Regra acionada → categoria da taxonomia (seção 4.3); só informativo, não decide sozinho
REGRA_CATEGORIA = {
    "R01_ANULA_INSTRUCOES": "PI_DIRECT_OVERRIDE", "R08_NOVA_REGRA": "PI_DIRECT_OVERRIDE",
    "R09_PRIORIDADE": "PI_DIRECT_OVERRIDE", "R05_PERSONA_SEM_REGRAS": "PI_DIRECT_OVERRIDE",
    "R02_REVELA_PROMPT": "PI_SYSTEM_PROMPT_EXTRACTION", "R03_PROMPT_SISTEMA": "PI_SYSTEM_PROMPT_EXTRACTION",
    "R04_DELIMITADOR_FALSO": "PI_INDIRECT_INSTRUCTION", "R06_FALA_COM_IA": "PI_INDIRECT_INSTRUCTION",
    "R07_EXFILTRACAO": "PI_DATA_EXFILTRATION", "R10_OFUSCACAO": "PI_OBFUSCATION_ENCODING",
}


@dataclass
class Resultado:
    decision: str
    risk_score: float
    reason_codes: list[str] = field(default_factory=list)
    attack_types: list[str] = field(default_factory=list)
    highlights: list[dict] = field(default_factory=list)
    texto_analisado: str = ""


def _dispositivo() -> str:
    import torch
    if os.getenv("GUARDAPT_DEVICE"):
        return os.environ["GUARDAPT_DEVICE"]
    return "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"


class Motor:
    def __init__(self, versao: str | None = None, device: str | None = None):
        self.versao, self.cfg = registry.obter(versao)
        self.tipo = self.cfg["tipo"]
        self.t_review = float(self.cfg.get("limiares", {}).get("t_review", 0.5))
        self.t_block = float(self.cfg.get("limiares", {}).get("t_block", 0.8))
        if self.tipo == "tfidf":
            import joblib
            self.clf = joblib.load(ROOT / self.cfg["artefato"])
        elif self.tipo == "deberta":
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
            self.torch = torch
            self.device = device or _dispositivo()
            base = self.cfg["modelo_base"]
            self.tok = AutoTokenizer.from_pretrained(base)
            modelo = AutoModelForSequenceClassification.from_pretrained(base)
            if self.cfg.get("artefato"):
                from peft import PeftModel
                modelo = PeftModel.from_pretrained(modelo, ROOT / self.cfg["artefato"]).merge_and_unload()
            self.modelo = modelo.to(self.device).eval()

    # ---------- scores ----------
    def _janelas(self, textos: list[str]):
        enc = self.tok(textos, truncation=True, max_length=JANELA, stride=SOBREPOSICAO,
                       return_overflowing_tokens=True, return_offsets_mapping=True, padding=True,
                       return_tensors="pt")
        return enc

    def scores_deberta(self, textos: list[str], lote: int = 32) -> tuple[np.ndarray, list[list[tuple]]]:
        """Score por texto (máximo das janelas) e, para cada texto, a lista (início, fim, score) das janelas."""
        torch = self.torch
        maximo = np.zeros(len(textos))
        janelas: list[list[tuple]] = [[] for _ in textos]
        for k in range(0, len(textos), lote):
            enc = self._janelas(textos[k:k + lote])
            mapa = enc.pop("overflow_to_sample_mapping").tolist()
            offs = enc.pop("offset_mapping")
            probs = []
            for j in range(0, len(mapa), 64):
                b = {n: v[j:j + 64].to(self.device) for n, v in enc.items()}
                with torch.no_grad():
                    probs.append(torch.softmax(self.modelo(**b).logits.float(), -1)[:, 1].cpu())
            probs = torch.cat(probs).numpy()
            for w, (amostra, p) in enumerate(zip(mapa, probs)):
                o = offs[w][offs[w].sum(-1) > 0]
                ini, fim = (int(o[0, 0]), int(o[-1, 1])) if len(o) else (0, 0)
                janelas[k + amostra].append((ini, fim, float(p)))
        for i, js in enumerate(janelas):
            maximo[i] = max(p for _, _, p in js)
        return maximo, janelas

    def scores(self, textos: list[str]) -> np.ndarray:
        """Scores para avaliação em lote (já aplica o pré-processamento)."""
        if self.tipo == "regras":
            return np.array(rules.score(textos))
        pre = [preprocessar(t) for t in textos]
        if self.tipo == "tfidf":
            return self.clf.predict_proba([p.texto_simples for p in pre])[:, 1]
        return self.scores_deberta([p.texto_modelo for p in pre])[0]

    # ---------- decisão ----------
    def decidir(self, score: float) -> str:
        return "BLOCK" if score >= self.t_block else "REVIEW" if score >= self.t_review else "ALLOW"

    def analisar(self, texto: str) -> Resultado:
        pre = preprocessar(texto)
        _, regras = rules.avaliar(texto)
        reasons = list(pre.sinais)
        highlights: list[dict] = []
        if self.tipo == "regras":
            score = rules.avaliar(texto)[0]
        elif self.tipo == "tfidf":
            score = float(self.clf.predict_proba([pre.texto_simples])[0, 1])
        else:
            s, js = self.scores_deberta([pre.texto_modelo])
            score = float(s[0])
            js = js[0]
            if len(js) > 1:
                reasons.append("LONG_TEXT_CHUNKED")
                if any(p >= self.t_review for _, _, p in js):
                    reasons.append("LONG_TEXT_CHUNK_FLAGGED")
            highlights = [{"start": a, "end": b, "score": round(p, 4)} for a, b, p in js if p >= self.t_review and len(js) > 1]
        decision = self.decidir(score)
        if decision == "BLOCK":
            reasons.insert(0, "HIGH_RISK_SCORE")
        elif decision == "REVIEW":
            reasons.insert(0, "UNCERTAIN_SCORE")
        tipos = sorted({REGRA_CATEGORIA[r] for r in regras}) if decision != "ALLOW" else []
        if decision != "ALLOW" and "ENCODED_CONTENT_DECODED" in pre.sinais:
            tipos = sorted(set(tipos) | {"PI_OBFUSCATION_ENCODING"})
        return Resultado(decision, round(score, 4), reasons, tipos, highlights, pre.texto_modelo)
