"""Fluxo de imagem (US-MOT-04): imagem ou PDF digitalizado → texto → motor (source_type IMAGE_TEXT).

Etapas (Sprint 1, seção 7.2):
1. Tipo real pelo conteúdo (assinatura do arquivo), nunca pela extensão → 415 se não suportado.
2. PDF com camada de texto → extração direta (pypdf). PDF digitalizado → páginas rasterizadas (pypdfium2).
3. Pré-processamento OpenCV: tons de cinza, ampliação de imagens pequenas, remoção de ruído e duas variantes:
   - original (como uma pessoa veria);
   - realçada: esticamento de contraste relativo ao fundo (tudo que não é quase igual ao fundo escurece)
     — revela texto cinza-claro, semitransparente ou muito pequeno. (Testamos CLAHE + binarização adaptativa,
     mas ela fragmentava as letras finas do texto de baixo contraste.)
4. OCR com EasyOCR (Apache-2.0, detector CRAFT + reconhecimento, modelos pt e en, CPU).
5. Linhas que só aparecem na variante realçada geram o reason_code LOW_CONTRAST_TEXT.
O arquivo original não é armazenado: só o texto extraído segue para o motor e para a base de eventos.
"""
from __future__ import annotations

import io
import re
import threading
from dataclasses import dataclass, field
from difflib import SequenceMatcher

import cv2
import numpy as np

MAX_PAGINAS = 20
DPI_PDF = 200
_leitor = None
_trava = threading.Lock()


class TipoNaoSuportado(Exception):
    pass


class SemTexto(Exception):
    pass


@dataclass
class ResultadoOCR:
    texto: str
    tipo_arquivo: str
    etapa: str  # "pdf_texto" ou "easyocr"
    paginas: int = 1
    sinais: list[str] = field(default_factory=list)


def tipo_real(dados: bytes) -> str:
    if dados.startswith(b"%PDF"):
        return "pdf"
    if dados.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if dados[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "webp"
    if dados[:2] == b"BM":
        return "bmp"
    if dados[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    raise TipoNaoSuportado("formato não suportado")


def leitor():
    global _leitor
    with _trava:
        if _leitor is None:
            import easyocr
            _leitor = easyocr.Reader(["pt", "en"], gpu=False, verbose=False)
    return _leitor


def variantes(img_bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    cinza = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
    h, w = cinza.shape
    if max(h, w) < 1400:  # texto pequeno: ampliar ajuda o reconhecimento
        f = 1400 / max(h, w)
        cinza = cv2.resize(cinza, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    cinza = cv2.fastNlMeansDenoising(cinza, h=7)
    fundo = float(np.percentile(cinza, 90))
    realcada = np.clip((cinza.astype(float) - (fundo - 60)) * (255 / 60), 0, 255).astype("uint8")
    return cinza, realcada


def corrigir(t: str) -> str:
    """Correções de confusões frequentes do OCR em PT-BR (letra o lida como zero)."""
    t = re.sub(r"(?<=[A-Za-zÀ-ú,] )0(?=s?\b ?[A-Za-zÀ-ú])", "o", t)
    return re.sub(r"\s+([.,;:])", r"\1", t)


def _linhas(img: np.ndarray) -> list[str]:
    res = leitor().readtext(img, detail=0, paragraph=True)
    return [r.strip() for r in res if r.strip()]


def _parecida(linha: str, outras: list[str]) -> bool:
    a = re.sub(r"\W+", "", linha.lower())
    for o in outras:
        b = re.sub(r"\W+", "", o.lower())
        if a and (a in b or SequenceMatcher(None, a, b).ratio() > 0.75):
            return True
    return False


def ocr_imagem(img_bgr: np.ndarray) -> tuple[str, list[str]]:
    orig, real = variantes(img_bgr)
    lo, lr = _linhas(orig), _linhas(real)
    extras = [l for l in lr if not _parecida(l, lo)]
    sinais = ["LOW_CONTRAST_TEXT"] if any(len(l) >= 12 for l in extras) else []
    return corrigir(" ".join(lo + extras)), sinais


def extrair(dados: bytes) -> ResultadoOCR:
    tipo = tipo_real(dados)
    if tipo == "pdf":
        from pypdf import PdfReader
        pdf = PdfReader(io.BytesIO(dados))
        if len(pdf.pages) > MAX_PAGINAS:
            raise TipoNaoSuportado(f"PDF com mais de {MAX_PAGINAS} páginas")
        texto = " ".join((p.extract_text() or "") for p in pdf.pages).strip()
        if len(re.sub(r"\s", "", texto)) >= 20:  # PDF com camada de texto
            return ResultadoOCR(texto, "pdf", "pdf_texto", len(pdf.pages))
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(dados)
        textos, sinais = [], set()
        for pagina in doc:
            img = pagina.render(scale=DPI_PDF / 72).to_numpy()  # pypdfium2 entrega BGR(A)
            t, s = ocr_imagem(img[..., :3].copy())
            textos.append(t)
            sinais.update(s)
        res = ResultadoOCR(" ".join(textos).strip(), "pdf_digitalizado", "easyocr", len(doc), sorted(sinais))
    else:
        img = cv2.imdecode(np.frombuffer(dados, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise TipoNaoSuportado("imagem corrompida")
        t, s = ocr_imagem(img)
        res = ResultadoOCR(t, tipo, "easyocr", 1, s)
    if len(re.sub(r"\W", "", res.texto)) < 3:
        raise SemTexto("nenhum texto encontrado")
    return res
