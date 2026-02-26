# ASMR Shorts AI Generator

Pipeline em Python para gerar Shorts automaticamente com IA, combinando geração de roteiro/prompt, criação de vídeo, pós-processamento e upload.

## O que o projeto faz

- Gera ideia e planejamento do vídeo com OpenAI.
- Cria 3 cenas com continuidade narrativa.
- Gera vídeo por dois caminhos:
  - `asmr_video_generator.py`: OpenAI + Google Vertex AI (Veo) + FFmpeg.
  - `replicate.py`: OpenAI + Fal.ai + ElevenLabs + FFmpeg + YouTube.
- Faz composição final do vídeo localmente.
- Pode enviar notificação por Telegram.

## Stack

- Linguagem: Python 3.10+
- IA/LLM: OpenAI Chat Completions API
- Geração de vídeo: Google Vertex AI (Veo) e Fal.ai (Kling/MiniMax)
- Geração de áudio: ElevenLabs Sound Generation
- Mídia: FFmpeg
- Upload: YouTube Data API v3 (OAuth)
- HTTP: requests

## Estrutura

```text
.
├─ asmr_video_generator.py
├─ replicate.py
├─ requirements.txt
├─ .env.example
├─ docs/
│  ├─ references/
│  └─ workflows/
├─ secrets/                 # NÃO versionar
├─ output/                  # vídeos gerados
├─ temp/                    # arquivos temporários
└─ assets/                  # assets locais
```

## Configuração rápida

1. Criar ambiente virtual e instalar dependências:

```bash
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

2. Criar `.env` com base no exemplo:

```bash
copy .env.example .env
```

3. Adicionar credenciais locais na pasta `secrets/`:

- `secrets/google_service_account.json`
- `secrets/youtube_client_secret.json`
- `secrets/youtube_token.pickle` (gerado após primeiro login OAuth)

## Execução

```bash
python asmr_video_generator.py
```

ou

```bash
python replicate.py
```

## Segurança para repositório público

- Todas as chaves foram removidas do código e agora são lidas de variáveis de ambiente.
- `.gitignore` bloqueia `.env`, `secrets/`, tokens e saídas geradas.
- Recomendado: rotacionar todas as chaves que já ficaram expostas anteriormente.
