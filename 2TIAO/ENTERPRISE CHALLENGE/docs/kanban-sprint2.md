# Kanban — fechamento da Sprint 2 e planejamento da Sprint 3

Quadro oficial: https://trello.com/b/nbJ12mfZ/fiap — colunas *Backlog · A fazer · Em andamento · Em revisão · Concluído*, etiquetas por disciplina (NLP, GenAI, RPA, Visão, Front, Governança, API). Este arquivo espelha o quadro para a banca; os cartões abaixo devem ser criados/movidos no Trello com o mesmo texto.

## ✅ Concluído na Sprint 2

| Cartão | Etiqueta | Responsável | Evidência |
|---|---|---|---|
| Baixar e traduzir deepset + Lakera/gandalf para PT-BR | NLP | Cesar | `src/pipeline/baixar_traduzir.py`, `data/raw/` |
| Escrever sementes: ataques, injeções indiretas, portadores, hard negatives | GenAI | Cesar · Phellype | `data/seeds/sinteticos/` |
| Dataset v1 e v1.1 com split por grupo, deduplicação e conjunto de FPR separado | NLP | Cesar | `src/pipeline/construir_dataset.py`, `data/processed/` |
| Pré-processamento PT-BR (NFKC, invisíveis, homóglifos, HTML oculto, Base64) | NLP | Cesar | `src/guardapt/preprocess.py` |
| Baseline simbólico (10 regras) — v0.1 | NLP | Cesar | `src/guardapt/rules.py` |
| Baseline TF-IDF + Regressão Logística — v0.2 e v0.3 | NLP | Cesar | `src/pipeline/treinar_baselines.py` |
| DeBERTa sem ajuste (v1.0) e fine-tuning LoRA (v1.1, v1.2, v1.3) | NLP | Cesar | `src/pipeline/treinar_lora.py`, `models/` |
| Avaliação: P/R/F1/AUC, matriz, ROC, FPR × limiar, escolha dos limiares | NLP | Cesar | `src/pipeline/avaliar.py`, `docs/resultados/`, `docs/figuras/` |
| Análise de textos longos (truncamento × janelas) | GenAI | Cesar | `src/pipeline/textos_longos.py` |
| Pipeline de OCR (OpenCV + EasyOCR) e conjunto de 24 imagens | Visão | Carlos | `src/guardapt/ocr.py`, `src/pipeline/gerar_imagens.py`, `avaliar_ocr.py` |
| API v1: `POST /v1/analyze`, auth, validação, erros, rate limit, `/health` | API | Carlos | `src/guardapt/api/` |
| Base de eventos (SQLite) com mascaramento de dados pessoais | API | Carlos | `src/guardapt/api/eventos.py` |
| Testes automatizados da API | API | Carlos | `src/testes/test_api.py` |
| Medição de latência da API | API | Carlos | `src/pipeline/latencia_api.py` |
| Ambiente simulado (e-mails e documentos com instruções ocultas) | RPA | Carlos | `src/pipeline/gerar_ambiente_simulado.py` |
| Robô de ingestão (pasta .eml e IMAP) com falha segura | RPA | Carlos | `src/rpa/robo.py`, `docker-compose.imap.yml` |
| Tela simples (texto e imagem, decisão, score, origem, erros) | Front | Phellype | `src/frontend/index.html` |
| Registro de versões do modelo | Governança | Phellype | `models/registry.json`, `src/guardapt/registry.py` |
| Licenças e procedência de cada exemplo | Governança | Phellype | `data/LICENSES.md` |
| Documento de riscos atualizado com limitações observadas | Governança | Phellype | `docs/riscos.md` |
| README da Sprint 2 e roteiro do vídeo | Doc | Phellype | `README.md`, `docs/roteiro-video-sprint2.md` |

## ⏳ Pendente (passa para a Sprint 3)

| Cartão | Motivo | Responsável |
|---|---|---|
| **Revisão humana dos exemplos sintéticos** (preencher `data/seeds/revisao_sinteticos.csv`) | Obrigatória antes da entrega final; hoje todos estão `pendente` | Todos (dupla revisão nos duvidosos) |
| Ampliar o dataset para a meta de ~6.000 textos e ≥ 35% de hard negatives | Dataset v1.1 tem ~1.900 textos | Cesar |
| Reduzir a FPR nos hard negatives de USER (perguntas sobre prompt injection) | Erro mais frequente observado | Cesar |
| Limiares por `source_type` | Exige mais exemplos por origem para não sobreajustar | Cesar |
| Exportação ONNX + INT8 e medição em CPU pura | Planejado para CS3 | Cesar |
| Comparação EasyOCR × Tesseract | Tesseract não instalado nesta Sprint | Carlos |
| Corpus WEB por web scraping e robô lendo páginas | Previsto pelo enunciado para Sprint futura | Carlos |
| Migrar a base de eventos para PostgreSQL + Docker Compose | CS3 (US-ENT-01) | Carlos |
| Portal administrativo (login, painel, histórico, revisão, exportação) | CS3 (US-ADM-01 a 05) | Phellype |
| Avaliador LLM em lote + revisão humana | CS3 (US-ADM-04) | Phellype |
| ASR com faster-whisper (US-MOT-05) | CS3 | Carlos |

## 🎯 Responsabilidades na Sprint 3 (CS3 · Serviço)

| Integrante | Foco |
|---|---|
| **Cesar** | Dataset v2 (escala e revisão), textos longos na API (`highlights`), ONNX INT8, limiares por origem, relatório do modelo |
| **Carlos** | Docker Compose (API + PostgreSQL + portal + worker), ASR, OCR com Tesseract, robô ponta a ponta com web scraping, testes |
| **Phellype** | Portal MVP com JWT, avaliador LLM com saída estruturada, fila de revisão humana, exportação CSV/JSON |
