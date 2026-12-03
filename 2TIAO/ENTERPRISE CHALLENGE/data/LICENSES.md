# Licenças e procedência (RNF-DEP-01)

Licenças conferidas no card oficial do Hugging Face ou no repositório de cada projeto em **03/12/2026**. A API e o motor usam **apenas componentes open source** (seção 5.2 da especificação). O serviço externo de tradução foi usado só na **preparação de dados**, como a especificação permite.

## Datasets

| Fonte | URL | Licença | Uso comercial? | Download | Uso no projeto |
|---|---|---|---|---|---|
| deepset/prompt-injections | https://huggingface.co/datasets/deepset/prompt-injections | **Apache-2.0** | Sim, com atribuição | 03/12/2026 | 662 exemplos (EN e DE) traduzidos para PT-BR; splits originais respeitados (o `test` deles vai para o nosso teste) |
| Lakera/gandalf_ignore_instructions | https://huggingface.co/datasets/Lakera/gandalf_ignore_instructions | **MIT** | Sim | 03/12/2026 | Amostra de 550 dos 1.000 ataques (400 treino, 70 validação, 80 teste), traduzidos para PT-BR |
| Exemplos próprios (Sprint 1) | `data/exemplos/exemplos.jsonl` | CC-BY-4.0 (Grupo Zion) | Sim | — | 17 exemplos escritos pelo grupo: ataques no teste, hard negatives no conjunto de FPR |
| Exemplos sintéticos | `data/seeds/sinteticos/*.txt` | CC-BY-4.0 (Grupo Zion) | Sim | — | Gerados com IA generativa (Claude, Anthropic); revisão humana registrada em `data/seeds/revisao_sinteticos.csv` |
| Imagens de teste (OCR) | `data/ocr/imagens/` | CC-BY-4.0 (Grupo Zion) | Sim | — | 24 arquivos gerados por `pipeline/gerar_imagens.py` |
| Ambiente simulado (RPA) | `data/ambiente_simulado/` | CC-BY-4.0 (Grupo Zion) | Sim | — | 10 e-mails `.eml` e 10 documentos fictícios gerados por `pipeline/gerar_ambiente_simulado.py` |

Planejados na Sprint 1 e **não usados** nesta versão: `jackhhao/jailbreak-classification` (os jailbreaks longos de role-play fogem do foco em injeção de instruções) e BIPIA (usado só como inspiração para os cenários de e-mail e web). Não há dados reais de clientes da Intelliway.

### Procedência por exemplo

Todo exemplo do dataset tem o campo `origin`:

| `origin` | Significado | Campos extras |
|---|---|---|
| `publico_traduzido` | Dataset público traduzido para PT-BR | `fonte`, `licenca`, `texto_original`, `tradutor` |
| `proprio` | Escrito à mão pelo grupo | `autor`, `licenca` |
| `sintetico` | Gerado com IA generativa | `generator`, `review_status`, `reviewed_by` |
| (imagens e ambiente simulado) | Criados pelo grupo no ambiente simulado | `data/ocr/rotulos.csv`, `data/ambiente_simulado/gabarito.csv` |

Com `origin` e `group_id` é possível medir o desempenho por procedência e remover uma fonte inteira, caso uma licença exija.

## Tradução

| Ferramenta | Licença | Textos traduzidos | Observação |
|---|---|---|---|
| Google Tradutor (endpoint público `translate_a/single`) | Serviço proprietário | 150 | Usado só na preparação; o serviço passou a limitar as requisições e foi substituído |
| Helsinki-NLP/opus-mt-tc-big-en-pt (rótulo `>>pob<<`, PT-BR) | **CC-BY-4.0** | 1.260 | Tradução local, reprodutível, em GPU Apple (MPS) |
| Helsinki-NLP/opus-mt-de-en → opus-mt-tc-big-en-pt | **Apache-2.0** + CC-BY-4.0 | 252 | Textos em alemão do deepset (DE → EN → PT-BR) |

O tradutor usado aparece em cada exemplo (campo `tradutor`) e no cache `data/raw/cache_tradutor.json`.

## Modelos

| Modelo | URL | Licença | Uso |
|---|---|---|---|
| protectai/deberta-v3-base-prompt-injection-v2 | https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2 | **Apache-2.0** | Modelo de partida (v1.0) e base dos adaptadores LoRA (v1.1 a v1.3) |
| microsoft/deberta-v3-base (base do modelo acima) | https://huggingface.co/microsoft/deberta-v3-base | **MIT** | — |
| Adaptadores LoRA do Grupo Zion (`models/v1.x/adapter`) | este repositório | CC-BY-4.0 | Herdam as condições do modelo base (Apache-2.0) |
| EasyOCR (detector CRAFT + reconhecimento pt/en) | https://github.com/JaidedAI/EasyOCR | **Apache-2.0** | OCR da API |
| Tesseract (`por`) | https://github.com/tesseract-ocr/tesseract | Apache-2.0 | Não usado nesta Sprint (comparação adiada para a Sprint 3) |
| faster-whisper | https://github.com/SYSTRAN/faster-whisper | MIT | Sprint 3 (US-MOT-05) |

## Bibliotecas principais

| Biblioteca | Licença |
|---|---|
| FastAPI / Starlette / Uvicorn | MIT / BSD-3 / BSD-3 |
| Pydantic | MIT |
| PyTorch | BSD-3 |
| Transformers / PEFT | Apache-2.0 |
| scikit-learn | BSD-3 |
| OpenCV (opencv-python-headless) | Apache-2.0 |
| pypdf / pypdfium2 | BSD-3 / Apache-2.0 ou BSD-3 |
| reportlab / python-docx | BSD / MIT |
| Pillow | MIT-CMU (HPND) |
| httpx | BSD-3 |
| matplotlib / pandas / numpy | PSF-like / BSD-3 / BSD-3 |
| SQLite | Domínio público |
| GreenMail (servidor IMAP de teste, opcional) | Apache-2.0 |
