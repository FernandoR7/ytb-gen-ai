"""
ASMR YouTube Shorts Generator
Versão com REPLICATE API + YOUTUBE UPLOAD

Este script automatiza a criação de vídeos ASMR para YouTube Shorts usando:
- OpenAI GPT para gerar ideias e prompts
- Replicate API para criar clipes de vídeo (MiniMax, Luma, etc.)
- FFmpeg local para combinar os clipes
- YouTube API para upload automático
- Telegram para notificações
"""

import os
import time
import json
import random
import requests
import subprocess
import pickle
from typing import Optional, List
from dataclasses import dataclass
from pathlib import Path

def load_env_file(env_path: str = ".env") -> None:
    """Loads key/value pairs from .env into process environment."""
    if not os.path.exists(env_path):
        return

    with open(env_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip("'").strip('"')
            if key:
                os.environ.setdefault(key, value)


load_env_file()

# Google/YouTube API
try:
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    YOUTUBE_API_AVAILABLE = True
except ImportError:
    YOUTUBE_API_AVAILABLE = False
    print("⚠️ Para upload no YouTube, instale: pip install google-auth-oauthlib google-api-python-client")

# Optional Fal.ai client
try:
    import fal_client
    FAL_CLIENT_AVAILABLE = True
except Exception:
    FAL_CLIENT_AVAILABLE = False

@dataclass
class Config:
    # OpenAI
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4")

    # ElevenLabs (para geração de áudio)
    ELEVENLABS_API_KEY: str = os.getenv("ELEVENLABS_API_KEY", "")

    # Fal.ai API
    # Obtenha sua chave em: https://fal.ai/dashboard/keys
    FAL_API_KEY: str = os.getenv("FAL_API_KEY", os.getenv("FAL_KEY", ""))

    # Modelo de vídeo no Fal.ai (opções):
    # - "fal-ai/minimax/video-01" (MiniMax - alta qualidade, mas LENTO ~10-15min)
    # - "fal-ai/kling-video/v2.5-turbo/pro/text-to-video" (Kling v2.5 Turbo PRO - rápido e estável)
    # - "fal-ai/hunyuan-video" (Hunyuan - gratuito)
    VIDEO_MODEL: str = "fal-ai/kling-video/v2.5-turbo/pro/text-to-video"

    # Telegram (opcional)
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID: str = os.getenv("TELEGRAM_CHAT_ID", "")

    # Diretórios
    OUTPUT_DIR: str = os.getenv("OUTPUT_DIR", "./output")
    TEMP_DIR: str = os.getenv("TEMP_DIR", "./temp")

    # Timeouts (segundos)
    VIDEO_GENERATION_TIMEOUT: int = 900  # 15 minutos max (MiniMax pode demorar)

    # Video settings
    VIDEO_DURATION_SECONDS: int = 20  # Duração de cada clipe (3 cenas x 20s = 60s total)
    VIDEO_ASPECT_RATIO: str = "9:16"  # Vertical para Shorts

    # Audio settings
    AUDIO_DURATION_SECONDS: int = 60  # Duração do áudio (igual ao vídeo total)

    # YouTube Upload
    YOUTUBE_ENABLED: bool = os.getenv("YOUTUBE_ENABLED", "true").lower() == "true"  # Ativar upload automático
    YOUTUBE_CLIENT_SECRETS: str = os.getenv("YOUTUBE_CLIENT_SECRETS", "./secrets/youtube_client_secret.json")
    YOUTUBE_TOKEN_FILE: str = os.getenv("YOUTUBE_TOKEN_FILE", "./secrets/youtube_token.pickle")  # Token salvo
    YOUTUBE_CATEGORY_ID: str = os.getenv("YOUTUBE_CATEGORY_ID", "22")  # 22 = People & Blogs, 27 = Education, 29 = Nonprofits & Activism
    YOUTUBE_PRIVACY: str = os.getenv("YOUTUBE_PRIVACY", "public")  # public, private, unlisted
    
    # (TikTok upload removed; keep pipeline focused on Fal.ai, ElevenLabs, YouTube)


config = Config()


# ============================================
# PROMPTS DO SISTEMA (CURIOSIDADES - CIÊNCIA, COSMO, NATUREZA)
# ============================================

# Lista de categorias para variar os temas
CATEGORIAS_CURIOSIDADES = [
    "space and cosmos (black holes, stars, galaxies, planets, nebulas)",
    "deep ocean mysteries (bioluminescence, giant creatures, underwater volcanoes)",
    "microscopic world (cells, bacteria, viruses, atoms, molecules)",
    "animal superpowers (camouflage, speed, strength, senses)",
    "natural phenomena (lightning, auroras, rainbows, tornadoes, earthquakes)",
    "human body secrets (brain, heart, eyes, immune system, DNA)",
    "chemistry magic (reactions, explosions, color changes, crystals)",
    "physics wonders (magnetism, gravity, light, sound waves, quantum)",
    "earth geology (volcanoes, caves, crystals, tectonic plates, fossils)",
    "insect world (ants, bees, butterflies, spiders, beetles)",
    "plant kingdom (carnivorous plants, giant trees, flowers, seeds)",
    "weather extremes (hurricanes, blizzards, heatwaves, floods)",
    "prehistoric life (dinosaurs, ice age, ancient creatures)",
    "optical illusions and perception tricks",
    "time and relativity (speed of light, time dilation)",
    "fire and combustion (flames, explosions, heat)",
    "water properties (surface tension, states of matter, waves)",
    "electricity and energy (lightning, static, power)",
    "food science (cooking reactions, fermentation, preservation)",
    "material science (metals, glass, diamonds, strongest materials)"
]

IDEA_GENERATION_PROMPT = """You are an AI specialized in discovering viral trends on TikTok and YouTube Shorts.

Your task: Create ONE short, highly engaging video concept about fascinating world curiosities:
- Mind-blowing science facts
- Space and cosmos mysteries
- Nature's incredible phenomena
- Human body amazing facts
- Historical curiosities
- Animal kingdom wonders
- Physics and chemistry magic
- Earth and geology secrets

REQUIREMENTS:
- The idea must tell a VISUAL STORY with a clear beginning, development, and satisfying conclusion
- Must be something that can be shown in 3 progressive scenes (intro → reveal → climax)
- Focus on transformation, process, or discovery that builds curiosity
- Should make viewers say "WOW, I didn't know that!"
- Optimized to stop the scroll and keep viewers watching until the end

GOOD EXAMPLES:
- "How a single drop of water creates ripples that form perfect geometric patterns"
- "The mesmerizing process of a star being born from cosmic dust"
- "Watch how a chameleon's tongue catches prey in slow motion"
- "The incredible moment lightning strikes sand and creates glass"
- "How your heart pumps enough blood to fill a swimming pool daily"
- "The terrifying size comparison: Earth vs the largest known star"

Return ONLY a single line (max 15 words) describing the concept. No explanations."""

PLAN_GENERATION_PROMPT = """You are an AI video production planner for educational curiosity content.
Your job is to expand a video concept into a complete production plan.

CRITICAL: Create ONE CONTINUOUS VISUAL JOURNEY that amazes and educates.

RULES:
- The Idea must be the SAME concept, just refined (max 13 words)
- The Title must be a SHORT, CATCHY title for YouTube/TikTok (max 60 chars, in Portuguese) - use curiosity hooks!
- The NarrativeArc must describe HOW the 3 scenes connect (setup → development → mind-blowing payoff)
- The Environment must be CONSISTENT across all scenes (same location/style)
- The VisualStyle must be CINEMATIC, macro/epic shots, vibrant colors
- The Sound must describe ambient audio that evolves WITH the visual progression
- The Caption must hook viewers with curiosity and include 12 relevant hashtags

TITLE EXAMPLES (in Portuguese - curiosity hooks):
- "Você Não Vai Acreditar no Tamanho do Sol 🌟"
- "O Que Acontece Quando um Raio Atinge Areia? ⚡"
- "Por Que Flamingos São Rosa? A Resposta é Incrível 🦩"
- "Seu Cérebro Faz Isso Enquanto Você Dorme 🧠"
- "A Criatura Mais Estranha do Oceano Profundo 🌊"
- "Como Nasce Uma Estrela? É Impressionante ✨"

Return ONLY valid JSON:
{
    "Idea": "The core concept in under 13 words",
    "Title": "Título CURIOSO em PORTUGUÊS (max 60 chars) com emoji - gancho de curiosidade!",
    "NarrativeArc": "Scene 1 shows X, Scene 2 reveals Y, Scene 3 concludes with mind-blowing Z",
    "Environment": "Consistent setting: location, lighting style, color palette",
    "VisualStyle": "Camera style, mood, textures (e.g., macro lens, space backdrop, nature close-up)",
    "Sound": "Audio progression: starts with X, builds to Y, ends with Z",
    "Caption": "Hook question or amazing fact 🤯🔬 #curiosidades #ciencia #natureza #fatos #universo #incrivel #voceabia #educacao #conhecimento #viral #fyp #shorts",
    "Status": "for production"
}"""

SCENE_GENERATION_PROMPT = """You are a video prompt engineer creating 3 SEQUENTIAL scenes for an educational curiosity video.

CRITICAL RULES FOR CONTINUITY:
1. All 3 scenes happen in the SAME environment/setting
2. Each scene BUILDS on the previous one (don't repeat, progress!)
3. Use the SAME subject/object throughout - just show different stages or angles
4. Maintain consistent lighting, colors, and visual style
5. The scenes should feel like ONE video, not 3 separate clips

SCENE STRUCTURE FOR CURIOSITY CONTENT:
- Scene 1 (HOOK/INTRO): Establish the subject. Create curiosity. "What is this?" or "Did you know?"
- Scene 2 (REVEAL/PROCESS): Show the transformation, process, or comparison. Build amazement.
- Scene 3 (MIND-BLOWN): The satisfying revelation. The "WOW" moment. The payoff.

VISUAL STYLE FOR CURIOSITY VIDEOS:
- Macro shots for small subjects (insects, molecules, textures)
- Epic wide shots for space/nature comparisons
- Dramatic lighting that enhances the subject
- Smooth camera movements (zoom in/out, tracking)
- Vibrant, saturated colors that pop on mobile

Example for "Lightning strikes sand and creates glass":
- Scene1: "Wide shot, dramatic desert landscape at dusk, dark storm clouds gathering, single lightning bolt streaking across purple sky, sand dunes in foreground, tension building, wind picking up sand particles"
- Scene2: "Close-up tracking shot, brilliant lightning bolt striking sand in slow motion, explosion of light and heat, sand particles flying, electric energy visible, ground glowing white-hot at impact point"
- Scene3: "Extreme macro shot, camera slowly revealing the formed fulgurite (lightning glass), crystalline structure catching golden sunset light, intricate branching patterns, nature's incredible art piece"

Return ONLY valid JSON:
{
    "Scene1": "HOOK prompt (200-350 chars) - establish subject and create curiosity",
    "Scene2": "REVEAL prompt (200-350 chars) - show the process/transformation",
    "Scene3": "WOW prompt (200-350 chars) - the mind-blowing conclusion"
}"""


# ============================================
# FUNÇÕES DE GERAÇÃO COM IA
# ============================================

def call_openai(prompt: str, system_message: str = "") -> str:
    """Chama a API da OpenAI para gerar texto."""
    headers = {
        "Authorization": f"Bearer {config.OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }
    
    messages = []
    if system_message:
        messages.append({"role": "system", "content": system_message})
    messages.append({"role": "user", "content": prompt})
    
    payload = {
        "model": config.OPENAI_MODEL,
        "messages": messages,
        "temperature": 1.0,  # Temperatura alta para mais criatividade e variação
        "max_tokens": 2000
    }
    
    response = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers=headers,
        json=payload,
        timeout=60
    )
    response.raise_for_status()
    
    return response.json()["choices"][0]["message"]["content"]


def generate_trendy_idea() -> str:
    """Step 1: Gera uma ideia viral com categoria aleatória para diversificar."""
    # Escolhe uma categoria aleatória
    categoria = random.choice(CATEGORIAS_CURIOSIDADES)
    print(f"🎯 Gerando ideia viral...")
    print(f"   🎲 Categoria sorteada: {categoria}")
    
    # Prompt específico para a categoria
    prompt = f"""Generate ONE unique viral video concept specifically about: {categoria}

The concept must:
- Be visually stunning and can be shown in 3 progressive scenes
- Focus on transformation, process, or mind-blowing discovery
- Make viewers say 'WOW!'
- Be DIFFERENT from common/overused ideas
- Be specific and detailed, not generic

Be creative and unique! Return ONLY a single line (max 15 words) describing the specific concept."""
    
    idea = call_openai(prompt, IDEA_GENERATION_PROMPT)
    
    print(f"   💡 Ideia: {idea}")
    return idea.strip()


def enrich_idea_into_plan(idea: str) -> dict:
    """Step 2: Expande a ideia em um plano de produção com continuidade narrativa."""
    print("📋 Expandindo ideia em plano de produção integrado...")
    
    prompt = f"""Take this video concept and create a complete production plan with VISUAL CONTINUITY.

Original concept:
"{idea}"

Important: 
- Define how the 3 scenes will connect narratively (NarrativeArc)
- Keep the environment CONSISTENT across all scenes
- Describe how the sound EVOLVES with the visuals
- The VisualStyle must remain the same throughout

Create a cohesive plan following the JSON format."""

    response = call_openai(prompt, PLAN_GENERATION_PROMPT)
    
    # Tenta extrair JSON da resposta
    try:
        # Remove possíveis marcadores de código
        clean_response = response.strip()
        if clean_response.startswith("```"):
            clean_response = clean_response.split("```")[1]
            if clean_response.startswith("json"):
                clean_response = clean_response[4:]
        
        plan = json.loads(clean_response)
        print(f"   ✅ Plano criado: {plan.get('Idea', 'N/A')}")
        print(f"   📖 Arco narrativo: {plan.get('NarrativeArc', 'N/A')[:80]}...")
        return plan
    except json.JSONDecodeError:
        print(f"   ⚠️ Erro ao parsear JSON, usando resposta bruta")
        return {
            "Idea": idea,
            "NarrativeArc": "Scene 1 introduces, Scene 2 develops, Scene 3 concludes",
            "Caption": f"{idea} #asmr #viral #satisfying #oddlysatisfying #relaxing #curiosity #science #nature #fyp #trending #shorts #amazing",
            "Environment": "Clean studio setting with soft consistent lighting throughout",
            "VisualStyle": "Macro lens, soft shadows, warm earth tones, smooth camera movements",
            "Sound": "Starts with soft ambient, builds with texture sounds, ends with satisfying resolution",
            "Status": "for production"
        }


def generate_scene_prompts(plan: dict) -> list:
    """Step 3: Gera prompts detalhados para cada cena com CONTINUIDADE VISUAL."""
    print("🎬 Gerando prompts de cenas sequenciais...")
    
    # Passa TODO o contexto do plano para garantir continuidade
    prompt = f"""Generate 3 SEQUENTIAL scene prompts for this video concept. 
The scenes must feel like ONE continuous video, not 3 separate clips.

CONCEPT: {plan.get('Idea', '')}

NARRATIVE ARC (follow this progression):
{plan.get('NarrativeArc', 'Scene 1 introduces, Scene 2 develops, Scene 3 concludes')}

ENVIRONMENT (keep CONSISTENT in all 3 scenes):
{plan.get('Environment', 'Clean studio setting')}

VISUAL STYLE (maintain throughout):
{plan.get('VisualStyle', 'Macro lens, soft lighting')}

SOUND DESIGN (for audio generation):
{plan.get('Sound', 'Soft ambient sounds')}

Remember:
- Scene 1 = INTRO (establish subject, create curiosity)
- Scene 2 = DEVELOPMENT (show process/transformation) 
- Scene 3 = CLIMAX (satisfying payoff/reveal)

All scenes must share the SAME subject, environment, and visual style.
Include camera angles, lighting, and specific visual details in each prompt."""

    response = call_openai(prompt, SCENE_GENERATION_PROMPT)
    
    try:
        clean_response = response.strip()
        if clean_response.startswith("```"):
            clean_response = clean_response.split("```")[1]
            if clean_response.startswith("json"):
                clean_response = clean_response[4:]
        
        scenes_data = json.loads(clean_response)
        scenes = [
            scenes_data.get("Scene1", ""),
            scenes_data.get("Scene2", ""),
            scenes_data.get("Scene3", "")
        ]
    except json.JSONDecodeError:
        # Fallback: cria cenas baseadas no plano
        print("   ⚠️ Erro ao parsear JSON, criando cenas baseadas no plano")
        base_idea = plan.get('Idea', 'Visual curiosity')
        env = plan.get('Environment', 'studio setting')
        scenes = [
            f"Medium shot establishing {base_idea}, {env}, soft lighting, creating curiosity",
            f"Close-up shot showing {base_idea} in progress, same {env}, building anticipation",
            f"Extreme close-up revealing {base_idea} climax, same {env}, satisfying conclusion"
        ]
    
    print("   🎬 Cenas geradas com continuidade:")
    for i, scene in enumerate(scenes):
        stage = ["INTRO", "DESENVOLVIMENTO", "CLÍMAX"][i]
        print(f"   📍 Cena {i+1} ({stage}): {scene[:70]}...")
    
    return scenes


# ============================================
# FUNÇÕES DE GERAÇÃO DE MÍDIA (FAL.AI)
# ============================================

def create_video_clip_fal(prompt: str, clip_index: int, plan: dict = None) -> Optional[str]:
    """Cria um clipe de vídeo usando Fal.ai API.

    `plan` é o plano de produção com keys como Title, NarrativeArc, Environment,
    VisualStyle e Sound. Usamos esse plano para gerar um prompt coeso que
    mantém continuidade entre cenas e solicita a duração correta por clipe.
    """
    print(f"🎥 Criando clipe {clip_index + 1} com Fal.ai ({config.VIDEO_MODEL})...")
    
    headers = {
        "Authorization": f"Key {config.FAL_API_KEY}",
        "Content-Type": "application/json"
    }
    
    # Enriquecer prompt com contexto do plano para garantir coesão narrativa
    total_scenes = 3
    scene_number = clip_index + 1
    plan_title = plan.get("Title") if plan else None
    narrative = plan.get("NarrativeArc") if plan else None
    environment = plan.get("Environment") if plan else None
    visual_style = plan.get("VisualStyle") if plan else None
    sound_design = plan.get("Sound") if plan else None

    enriched_prompt = """
You are a cinematic text-to-video model. Produce a visually cohesive short vertical clip
that fits into a 3-scene continuous narrative. Do NOT include any text overlays, timestamps,
or watermarks. Maintain continuity with the other scenes: keep the same environment,
visual style, camera language and sound progression described below.

Production context:
"""
    if plan_title:
        enriched_prompt += f"Title: {plan_title}\n"
    if environment:
        enriched_prompt += f"Environment: {environment}\n"
    if visual_style:
        enriched_prompt += f"VisualStyle: {visual_style}\n"
    if narrative:
        enriched_prompt += f"NarrativeArc: {narrative}\n"
    if sound_design:
        enriched_prompt += f"Sound: {sound_design}\n"

    enriched_prompt += (
        f"Scene {scene_number} of {total_scenes}: {prompt}\n"
        f"Instructions: produce a {config.VIDEO_ASPECT_RATIO} vertical video, duration {config.VIDEO_DURATION_SECONDS}s,"
        " smooth camera moves, cinematic lighting, no logos or UI, emphasize texture and motion."
    )

    # Configura payload baseado no modelo
    if "minimax" in config.VIDEO_MODEL:
        payload = {
            "prompt": enriched_prompt,
            "prompt_optimizer": True
        }
    elif "kling" in config.VIDEO_MODEL:
        payload = {
            "prompt": enriched_prompt,
            "duration": int(config.VIDEO_DURATION_SECONDS),
            "aspect_ratio": config.VIDEO_ASPECT_RATIO
        }
    elif "hunyuan" in config.VIDEO_MODEL:
        payload = {
            "prompt": enriched_prompt,
            "resolution": "720p",
            "aspect_ratio": config.VIDEO_ASPECT_RATIO,
            "num_frames": int(config.VIDEO_DURATION_SECONDS * 24)  # approx frames (24fps)
        }
    else:
        payload = {
            "prompt": enriched_prompt
        }
    
    try:
        print(f"   📝 Prompt: {prompt[:100]}...")
        print(f"   ⏳ Enviando para Fal.ai (queue)...")
        
        # Usa o endpoint correto para Kling v2.5 Turbo
        run_url = f"https://fal.run/{config.VIDEO_MODEL}"
        try:
            response = requests.post(
                run_url,
                headers=headers,
                json=payload,
                timeout=200  # Fal.ai pode demorar para responder
            )
        except requests.exceptions.ReadTimeout:
            print(f"   ⚠️ Timeout ao criar job no Fal.ai (demorou mais de 180s para responder). Tente novamente ou verifique o status do serviço.")
            return None
        if response.status_code not in [200, 201]:
            print(f"   ❌ Erro {response.status_code}: {response.text[:300]}")
            return None
        result = response.json()
        # Se o vídeo já veio pronto na resposta, baixa direto
        if "video" in result:
            vid = result["video"]
            video_url = vid.get("url") if isinstance(vid, dict) else vid
            if video_url:
                local_path = download_video_from_url(video_url, clip_index)
                if local_path:
                    print(f"   ✅ Clipe {clip_index + 1} gerado! [resposta direta]")
                    return local_path
            print(f"   ❌ Não encontrou URL de vídeo na resposta direta. Estrutura: {json.dumps(result, indent=2)[:500]}")
            # Mesmo sem vídeo, tenta polling se houver request_id
        # Caso contrário, segue fluxo normal (polling)
        request_id = result.get("request_id")
        if not request_id:
            print(f"   ❌ Erro: Não foi possível obter request_id e não há vídeo pronto na resposta.")
            return None
        print(f"   ⏳ Request criado: {request_id}")

        # Poll para resultado (intervalo de 15 segundos)
        result_url = f"https://fal.run/{config.VIDEO_MODEL}/result"
        poll_interval = 15  # segundos entre cada verificação
        max_attempts = config.VIDEO_GENERATION_TIMEOUT // poll_interval

        for attempt in range(max_attempts):
            print(f"   [LOG] Polling tentativa {attempt+1}/{max_attempts} - aguardando {poll_interval}s...")
            time.sleep(poll_interval)
            print(f"   [LOG] Fazendo POST para result_url: {result_url}")
            try:
                result_response = requests.post(result_url, headers=headers, json={"request_id": request_id}, timeout=60)
                print(f"   [LOG] status_code: {result_response.status_code}")
                print(f"   [LOG] Conteúdo bruto: {result_response.text[:300]}")
            except Exception as e:
                print(f"   ⚠️ Erro de conexão, tentando novamente... Detalhe: {e}")
                continue

            if result_response.status_code == 200:
                result_data = result_response.json()
                status = result_data.get("status")
                print(f"      [DEBUG] Status retornado: {status}")
                print(f"      [DEBUG] result_data: {json.dumps(result_data)[:300]}")
                if status and status.upper() in ["COMPLETED", "SUCCEEDED"]:
                    # Extrai URL do vídeo
                    video_url = None
                    if "video" in result_data:
                        vid = result_data["video"]
                        if isinstance(vid, dict):
                            video_url = vid.get("url")
                        elif isinstance(vid, str):
                            video_url = vid
                    if not video_url and "output" in result_data:
                        output = result_data["output"]
                        if isinstance(output, dict):
                            video_url = output.get("url") or output.get("video_url") or output.get("video")
                        elif isinstance(output, str):
                            video_url = output
                        elif isinstance(output, list) and len(output) > 0:
                            video_url = output[0] if isinstance(output[0], str) else output[0].get("url")
                    if not video_url and "url" in result_data:
                        video_url = result_data["url"]
                    if not video_url and "video_url" in result_data:
                        video_url = result_data["video_url"]
                    if video_url:
                        local_path = download_video_from_url(video_url, clip_index)
                        if local_path:
                            print(f"   ✅ Clipe {clip_index + 1} gerado!")
                            return local_path
                    print(f"   ❌ Não encontrou URL. Estrutura: {json.dumps(result_data, indent=2)[:500]}")
                    return None
                elif status and status.upper() in ["FAILED", "CANCELLED"]:
                    error = result_data.get("error", "Unknown error")
                    print(f"   ❌ Falha: {error}")
                    return None
                else:
                    # Mostra progresso
                    elapsed = (attempt + 1) * poll_interval
                    print(f"   ⏳ {status}... ({elapsed}s)")
            else:
                print(f"   ❌ Erro ao buscar resultado: {result_response.status_code}")
        print(f"   ❌ Timeout na geração do clipe {clip_index + 1}")
        return None
        
    except Exception as e:
        print(f"   ❌ Erro ao criar clipe {clip_index + 1}: {e}")
        import traceback
        traceback.print_exc()
        return None


def download_video_from_url(video_url: str, clip_index: int) -> Optional[str]:
    """Baixa um vídeo de uma URL."""
    try:
        os.makedirs(config.TEMP_DIR, exist_ok=True)
        local_path = os.path.join(config.TEMP_DIR, f"clip_{clip_index}.mp4")
        
        print(f"   💾 Baixando clipe {clip_index + 1}...")
        
        response = requests.get(video_url, timeout=120, stream=True)
        response.raise_for_status()
        
        with open(local_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        
        return local_path
        
    except Exception as e:
        print(f"   ⚠️ Erro ao baixar vídeo: {e}")
        return None


def combine_videos_ffmpeg(video_paths: List[str], output_path: str) -> Optional[str]:
    """Combina múltiplos vídeos usando FFmpeg local."""
    print("🎞️ Combinando clipes com FFmpeg...")
    
    if not video_paths:
        print("   ❌ Nenhum vídeo para combinar")
        return None
    
    # Se só tem um vídeo, apenas copia
    if len(video_paths) == 1:
        import shutil
        shutil.copy(video_paths[0], output_path)
        print(f"   ✅ Vídeo único copiado para: {output_path}")
        return output_path
    
    try:
        # Verifica se FFmpeg está instalado
        result = subprocess.run(
            ["ffmpeg", "-version"],
            capture_output=True,
            text=True
        )
        if result.returncode != 0:
            raise FileNotFoundError("FFmpeg não encontrado")
    except FileNotFoundError:
        print("   ❌ FFmpeg não está instalado!")
        print("   Instale: https://ffmpeg.org/download.html")
        print("   Ou via chocolatey: choco install ffmpeg")
        # Retorna o primeiro vídeo como fallback
        return video_paths[0] if video_paths else None
    
    try:
        # Cria arquivo de lista para FFmpeg
        os.makedirs(config.TEMP_DIR, exist_ok=True)
        list_file = os.path.join(config.TEMP_DIR, "video_list.txt")
        
        with open(list_file, 'w') as f:
            for path in video_paths:
                # Normaliza o caminho e escapa para FFmpeg
                normalized_path = os.path.abspath(path).replace('\\', '/')
                f.write(f"file '{normalized_path}'\n")
        
        print(f"   📋 Combinando {len(video_paths)} clipes...")
        
        # Executa FFmpeg para concatenar
        cmd = [
            "ffmpeg",
            "-y",  # Sobrescreve sem perguntar
            "-f", "concat",
            "-safe", "0",
            "-i", list_file,
            "-c:v", "libx264",  # Re-encode vídeo
            "-c:a", "aac",      # Re-encode áudio
            "-preset", "fast",
            "-crf", "23",
            output_path
        ]
        
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120
        )
        
        if result.returncode == 0 and os.path.exists(output_path):
            print(f"   ✅ Vídeo final criado: {output_path}")
            
            # Limpa arquivos temporários
            try:
                os.remove(list_file)
            except:
                pass
            
            return output_path
        else:
            print(f"   ❌ Erro FFmpeg: {result.stderr[:500]}")
            return video_paths[0] if video_paths else None
            
    except subprocess.TimeoutExpired:
        print("   ❌ Timeout na combinação de vídeos")
        return video_paths[0] if video_paths else None
    except Exception as e:
        print(f"   ❌ Erro ao combinar vídeos: {e}")
        return video_paths[0] if video_paths else None


def check_ffmpeg() -> bool:
    """Verifica se FFmpeg está instalado."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-version"],
            capture_output=True,
            text=True
        )
        return result.returncode == 0
    except FileNotFoundError:
        return False


# ============================================
# FUNÇÕES DE ÁUDIO (ELEVENLABS)
# ============================================

def generate_audio_elevenlabs(sound_description: str, duration_seconds: int = 30) -> Optional[str]:
    """Gera efeitos sonoros/música ambiente usando ElevenLabs Sound Generation.

    ElevenLabs limits generated sound duration to <=30s. If a longer audio is
    requested, this function will split the request into multiple segments,
    request each segment, then concatenate them with FFmpeg into a single file.
    """
    print(f"🔊 Gerando áudio com ElevenLabs...")
    print(f"   📝 Descrição: {sound_description[:80]}...")

    if not config.ELEVENLABS_API_KEY:
        print("   ⏭️ ELEVENLABS_API_KEY não configurada. Pulando geração de áudio.")
        return None

    MAX_ELEVEN_DURATION = 30.0

    try:
        os.makedirs(config.TEMP_DIR, exist_ok=True)

        headers = {
            "xi-api-key": config.ELEVENLABS_API_KEY,
            "Content-Type": "application/json"
        }

        # If duration within allowed limit, request directly
        if duration_seconds <= MAX_ELEVEN_DURATION:
            parts = [(duration_seconds, os.path.join(config.TEMP_DIR, "background_audio.mp3"))]
        else:
            # Split into chunks of at most MAX_ELEVEN_DURATION
            total = float(duration_seconds)
            parts = []
            idx = 0
            while total > 0:
                chunk = min(MAX_ELEVEN_DURATION, total)
                parts.append((chunk, os.path.join(config.TEMP_DIR, f"background_audio_part_{idx}.mp3")))
                total -= chunk
                idx += 1

        generated_paths = []

        for idx, (chunk_duration, out_path) in enumerate(parts):
            payload = {
                "text": f"Cinematic orchestral background music: {sound_description}. Epic, emotional, inspiring, no vocals.",
                "duration_seconds": float(chunk_duration),
                "prompt_influence": 0.5
            }

            print(f"   ⏳ Solicitando segmento {idx+1}/{len(parts)} ({chunk_duration}s) ao ElevenLabs...")
            response = requests.post(
                "https://api.elevenlabs.io/v1/sound-generation",
                headers=headers,
                json=payload,
                timeout=180
            )

            if response.status_code == 200:
                with open(out_path, 'wb') as f:
                    f.write(response.content)
                generated_paths.append(out_path)
                print(f"   ✅ Segmento salvo: {out_path}")
            else:
                print(f"   ⚠️ Erro ElevenLabs ({response.status_code}): {response.text[:300]}")
                # Cleanup partials
                for p in generated_paths:
                    try:
                        os.remove(p)
                    except:
                        pass
                return None

        # If only one part, return it
        if len(generated_paths) == 1:
            print(f"   ✅ Áudio gerado: {generated_paths[0]}")
            return generated_paths[0]

        # Concatenate parts with FFmpeg
        final_audio = os.path.join(config.TEMP_DIR, "background_audio_full.mp3")
        list_file = os.path.join(config.TEMP_DIR, "audio_parts.txt")
        with open(list_file, 'w', encoding='utf-8') as f:
            for p in generated_paths:
                # ffmpeg concat demuxer expects paths like: file '/abs/path'
                abs_path = os.path.abspath(p).replace('\\', '/')
                f.write(f"file '{abs_path}'\n")

        cmd = [
            "ffmpeg",
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", list_file,
            "-c:a", "libmp3lame",
            "-b:a", "192k",
            final_audio
        ]

        print("   ⏳ Concatenando segmentos de áudio com FFmpeg...")
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0 or not os.path.exists(final_audio):
            print(f"   ❌ Erro ao concatenar áudio: {result.stderr[:400]}")
            return None

        # Cleanup parts
        try:
            os.remove(list_file)
        except:
            pass
        for p in generated_paths:
            try:
                os.remove(p)
            except:
                pass

        print(f"   ✅ Áudio concatenado salvo: {final_audio}")
        return final_audio

    except Exception as e:
        print(f"   ❌ Erro ao gerar áudio: {e}")
        import traceback
        traceback.print_exc()
        return None


def add_audio_to_video(video_path: str, audio_path: str, output_path: str) -> Optional[str]:
    """Adiciona áudio a um vídeo usando FFmpeg."""
    print(f"🎵 Adicionando áudio ao vídeo...")
    
    try:
        # Comando FFmpeg para adicionar áudio ao vídeo
        # -stream_loop -1 faz o áudio repetir se for menor que o vídeo
        # -shortest corta quando o mais curto terminar (o vídeo)
        cmd = [
            "ffmpeg",
            "-y",  # Sobrescreve
            "-i", video_path,  # Vídeo de entrada
            "-stream_loop", "-1",  # Loop do áudio se necessário
            "-i", audio_path,  # Áudio de entrada
            "-c:v", "copy",  # Copia vídeo sem re-encode
            "-c:a", "aac",  # Encode áudio para AAC
            "-b:a", "192k",  # Bitrate do áudio
            "-shortest",  # Termina quando o vídeo acabar
            "-map", "0:v:0",  # Pega vídeo do primeiro input
            "-map", "1:a:0",  # Pega áudio do segundo input
            output_path
        ]
        
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120
        )
        
        if result.returncode == 0 and os.path.exists(output_path):
            print(f"   ✅ Vídeo com áudio salvo: {output_path}")
            return output_path
        else:
            print(f"   ❌ Erro FFmpeg: {result.stderr[:300]}")
            return None
            
    except Exception as e:
        print(f"   ❌ Erro ao adicionar áudio: {e}")
        return None

        
def download_video(video_url: str, filename: str) -> Optional[str]:
    """Baixa o vídeo final para o disco."""
    print(f"💾 Baixando vídeo...")
    
    try:
        os.makedirs(config.OUTPUT_DIR, exist_ok=True)
        filepath = os.path.join(config.OUTPUT_DIR, filename)
        
        response = requests.get(video_url, timeout=120, stream=True)
        response.raise_for_status()
        
        with open(filepath, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        
        print(f"   ✅ Vídeo salvo em: {filepath}")
        return filepath
        
    except Exception as e:
        print(f"   ❌ Erro ao baixar vídeo: {e}")
        return None


# ============================================
# FUNÇÕES DE NOTIFICAÇÃO (OPCIONAL)
# ============================================

def send_telegram_notification(message: str):
    """Envia notificação via Telegram."""
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        return
    
    try:
        url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": config.TELEGRAM_CHAT_ID,
            "text": message,
            "parse_mode": "HTML"
        }
        requests.post(url, json=payload, timeout=10)
        print("   📱 Notificação Telegram enviada!")
    except Exception as e:
        print(f"   ⚠️ Erro ao enviar Telegram: {e}")


# ============================================
# FUNÇÕES DE UPLOAD YOUTUBE
# ============================================

YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def get_youtube_credentials():
    """Obtém credenciais OAuth para o YouTube."""
    credentials = None
    
    # Tenta carregar token salvo
    if os.path.exists(config.YOUTUBE_TOKEN_FILE):
        with open(config.YOUTUBE_TOKEN_FILE, 'rb') as token:
            credentials = pickle.load(token)
    
    # Se não tem credenciais válidas, faz login
    if not credentials or not credentials.valid:
        if credentials and credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        else:
            if not os.path.exists(config.YOUTUBE_CLIENT_SECRETS):
                print(f"   ❌ Arquivo {config.YOUTUBE_CLIENT_SECRETS} não encontrado!")
                print("   → Baixe em: https://console.cloud.google.com/apis/credentials")
                return None
            
            flow = InstalledAppFlow.from_client_secrets_file(
                config.YOUTUBE_CLIENT_SECRETS, 
                YOUTUBE_SCOPES
            )
            credentials = flow.run_local_server(port=8080)
        
        # Salva o token para próximas execuções
        with open(config.YOUTUBE_TOKEN_FILE, 'wb') as token:
            pickle.dump(credentials, token)
    
    return credentials


def upload_to_youtube(video_path: str, title: str, description: str, tags: List[str] = None) -> Optional[str]:
    """Faz upload do vídeo para o YouTube como Short."""
    print("📤 Fazendo upload para o YouTube...")
    
    if not YOUTUBE_API_AVAILABLE:
        print("   ❌ Bibliotecas do YouTube não instaladas!")
        print("   Execute: pip install google-auth-oauthlib google-api-python-client")
        return None
    
    if not config.YOUTUBE_ENABLED:
        print("   ⏭️ Upload desabilitado nas configurações")
        return None
    
    try:
        # Obtém credenciais
        credentials = get_youtube_credentials()
        if not credentials:
            return None
        
        # Cria cliente da API
        youtube = build('youtube', 'v3', credentials=credentials)
        
        # Prepara o título para Shorts (adiciona #shorts se não tiver)
        if "#shorts" not in title.lower():
            title = f"{title} #Shorts"
        
        # Limita título a 100 caracteres
        if len(title) > 100:
            title = title[:97] + "..."
        
        # Tags padrão para conteúdo bíblico
        default_tags = [
            "shorts", "biblia", "jesus", "deus", "fe", "cristao", 
            "gospel", "oracao", "reflexao", "biblestudy", "godisgood"
        ]
        if tags:
            all_tags = tags + default_tags
        else:
            all_tags = default_tags
        
        # Limita a 500 caracteres total de tags
        all_tags = all_tags[:20]
        
        # Metadados do vídeo
        body = {
            'snippet': {
                'title': title,
                'description': description,
                'tags': all_tags,
                'categoryId': config.YOUTUBE_CATEGORY_ID,
                'defaultLanguage': 'pt-BR',
                'defaultAudioLanguage': 'pt-BR'
            },
            'status': {
                'privacyStatus': config.YOUTUBE_PRIVACY,
                'selfDeclaredMadeForKids': False,
                'madeForKids': False
            }
        }
        
        # Upload do vídeo
        media = MediaFileUpload(
            video_path,
            mimetype='video/mp4',
            resumable=True
        )
        
        print(f"   📝 Título: {title}")
        print(f"   🔒 Privacidade: {config.YOUTUBE_PRIVACY}")
        print(f"   ⏳ Enviando vídeo...")
        
        request = youtube.videos().insert(
            part=','.join(body.keys()),
            body=body,
            media_body=media
        )
        
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                print(f"   📊 Progresso: {int(status.progress() * 100)}%")
        
        video_id = response.get('id')
        video_url = f"https://youtube.com/shorts/{video_id}"
        
        print(f"   ✅ Upload concluído!")
        print(f"   🔗 URL: {video_url}")
        
        return video_url
        
    except Exception as e:
        print(f"   ❌ Erro no upload: {e}")
        import traceback
        traceback.print_exc()
        return None


    # TikTok upload removed — pipeline focuses on Fal.ai, ElevenLabs and YouTube


# ============================================
# PIPELINE PRINCIPAL
# ============================================

def run_pipeline():
    """Executa o pipeline completo de geração de vídeo ASMR."""
    print("\n" + "="*60)
    print("🚀 ASMR VIDEO GENERATOR - Pipeline Iniciado")
    print("="*60 + "\n")
    
    try:
        # Step 1: Gerar ideia
        idea = generate_trendy_idea()
        
        # Step 2: Expandir em plano
        plan = enrich_idea_into_plan(idea)
        
        # Step 3: Gerar prompts de cenas
        scenes = generate_scene_prompts(plan)
        
        # Step 4: Criar clipes de vídeo com Fal.ai
        print("\n" + "-"*40)
        print("🎬 FASE DE GERAÇÃO DE VÍDEO (Fal.ai)")
        print("-"*40)
        
        video_paths = []
        
        for i, scene in enumerate(scenes):
            video_path = create_video_clip_fal(scene, i, plan)
            if video_path:
                video_paths.append(video_path)
            time.sleep(3)  # Delay entre requisições
        
        if not video_paths:
            print("\n❌ Nenhum clipe foi gerado. Abortando pipeline.")
            return None
        
        print(f"\n   📹 {len(video_paths)} clipes gerados com sucesso!")
        
        # Step 5: Combinar vídeos com FFmpeg local
        print("\n" + "-"*40)
        print("🎞️ FASE DE COMPOSIÇÃO (FFmpeg)")
        print("-"*40)
        
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        filename = f"asmr_video_{timestamp}.mp4"
        os.makedirs(config.OUTPUT_DIR, exist_ok=True)
        output_path = os.path.join(config.OUTPUT_DIR, filename)
        
        local_path = combine_videos_ffmpeg(video_paths, output_path)
        
        if not local_path:
            print("\n❌ Falha na composição do vídeo final.")
            return None
        
        # Step 6: Gerar e adicionar áudio com ElevenLabs
        print("\n" + "-"*40)
        print("🔊 FASE DE ÁUDIO (ElevenLabs)")
        print("-"*40)
        
        # Gera áudio baseado na descrição do plano
        audio_description = plan.get("Sound", "Epic orchestral music, emotional, inspiring, cinematic background")
        audio_path = generate_audio_elevenlabs(audio_description, duration_seconds=config.AUDIO_DURATION_SECONDS)
        
        if audio_path:
            # Adiciona áudio ao vídeo
            final_output = os.path.join(config.OUTPUT_DIR, f"final_{timestamp}.mp4")
            video_with_audio = add_audio_to_video(local_path, audio_path, final_output)
            
            if video_with_audio:
                # Remove o vídeo sem áudio
                try:
                    os.remove(local_path)
                except:
                    pass
                local_path = video_with_audio
                print(f"   ✅ Vídeo final COM ÁUDIO: {local_path}")
            else:
                print("   ⚠️ Falha ao adicionar áudio, mantendo vídeo sem áudio")
        else:
            print("   ⚠️ Falha na geração de áudio, vídeo ficará sem som")
        
        # Limpa arquivos temporários
        print("\n🧹 Limpando arquivos temporários...")
        for temp_path in video_paths:
            try:
                if temp_path != local_path and os.path.exists(temp_path):
                    os.remove(temp_path)
            except:
                pass
        
        # Limpa áudio temporário
        if audio_path and os.path.exists(audio_path):
            try:
                os.remove(audio_path)
            except:
                pass
        
        # Step 8: Notificações
        print("\n" + "-"*40)
        print("📢 FASE DE NOTIFICAÇÃO")
        print("-"*40)
        
        # Step 9: Upload para YouTube
        print("\n" + "-"*40)
        print("📤 FASE DE UPLOAD (YouTube)")
        print("-"*40)
        
        youtube_url = None
        if config.YOUTUBE_ENABLED:
            # Prepara descrição para YouTube
            bible_ref = plan.get("BibleReference", "")
            caption = plan.get("Caption", "")
            video_title = plan.get("Title", plan.get("Idea", idea))
            
            description = f"""🙏 {plan.get('Idea', idea)}

📖 {bible_ref}

{caption}

---
✝️ Inscreva-se para mais conteúdo bíblico!
🔔 Ative o sininho para não perder nenhum vídeo!

#shorts #bible #jesus #faith #christian #god #prayer #blessed #gospel"""
            
            # Extrai hashtags do caption para tags
            tags = [word.replace("#", "") for word in caption.split() if word.startswith("#")]
            
            youtube_url = upload_to_youtube(local_path, video_title, description, tags)
        else:
            print("   ⏭️ Upload para YouTube desabilitado")

        # (TikTok upload removed)
        
        print("\n" + "="*60)
        print("✅ PIPELINE CONCLUÍDO COM SUCESSO!")
        print("="*60)
        
        # Usa o título gerado pelo plano
        video_title = plan.get("Title", plan.get("Idea", idea))
        bible_ref = plan.get("BibleReference", "")
        
        result = {
            "title": video_title,
            "idea": plan.get("Idea", idea),
            "bible_reference": bible_ref,
            "caption": plan.get("Caption", ""),
            "video_url": youtube_url,
            "local_path": local_path,
            "scenes": scenes
        }
        
        # Notificação com link do YouTube
        notification_msg = f"✅ Novo vídeo Bíblico gerado!\n\n<b>Título:</b> {result['title']}\n<b>Referência:</b> {result['bible_reference']}\n<b>Arquivo:</b> {local_path}"
        if youtube_url:
            notification_msg += f"\n\n🎬 <b>YouTube:</b> {youtube_url}"
        
        send_telegram_notification(notification_msg)
        
        print(f"\n📄 Resumo:")
        print(f"   • Título: {result['title']}")
        print(f"   • Referência: {result['bible_reference']}")
        print(f"   • Ideia: {result['idea']}")
        print(f"   • Caption: {result['caption'][:60]}...")
        print(f"   • Vídeo Local: {local_path}")
        if youtube_url:
            print(f"   • YouTube: {youtube_url}")
        print(f"   • Cenas geradas: {len(scenes)}")
        
        return result
        
    except Exception as e:
        print(f"\n❌ ERRO NO PIPELINE: {e}")
        import traceback
        traceback.print_exc()
        return None


# ============================================
# EXECUÇÃO
# ============================================

if __name__ == "__main__":
    print("""
    ╔═══════════════════════════════════════════════════════════╗
    ║        ASMR YouTube Shorts Video Generator                ║
    ║        OpenAI + Fal.ai + FFmpeg + YouTube                 ║
    ╚═══════════════════════════════════════════════════════════╝
    
    ⚠️  CONFIGURAÇÃO NECESSÁRIA:
    
    1. OPENAI_API_KEY - Para geração de ideias e prompts
       → Configure via arquivo .env ou variável de ambiente
    
    2. FAL_API_KEY:
       → Crie conta em: https://fal.ai
       → Obtenha chave em: https://fal.ai/dashboard/keys
    
    3. YOUTUBE UPLOAD (OAuth):
       → Acesse: https://console.cloud.google.com
       → Crie um projeto ou use existente
       → Ative "YouTube Data API v3"
       → Vá em Credenciais → Criar Credenciais → ID do cliente OAuth
       → Tipo: Aplicativo para Desktop
       → Baixe o JSON e salve em: ./secrets/youtube_client_secret.json
    
    4. FFMPEG:
       → Já instalado via: winget install ffmpeg
    
    """)
    
    # Verifica dependências
    print("🔍 Verificando dependências...")
    
    errors = []
    
    # Consider the API key configured if it looks like a real OpenAI key (starts with "sk-")
    key = (config.OPENAI_API_KEY or "").strip()
    if not key or not key.startswith("sk-"):
        errors.append("❌ Configure sua OPENAI_API_KEY (defina a variável de ambiente OPENAI_API_KEY)")
    else:
        print("   ✅ OpenAI API configurada")
    
    if not config.FAL_API_KEY:
        errors.append("❌ Configure seu FAL_API_KEY")
        errors.append("   → Obtenha em: https://fal.ai/dashboard/keys")
    else:
        print("   ✅ Fal.ai API configurada")
    
    if not check_ffmpeg():
        errors.append("❌ FFmpeg não encontrado. Execute: winget install ffmpeg")
    else:
        print("   ✅ FFmpeg instalado")
    
    # Verifica YouTube
    if config.YOUTUBE_ENABLED:
        if not YOUTUBE_API_AVAILABLE:
            errors.append("❌ Instale: pip install google-auth-oauthlib google-api-python-client")
        elif not os.path.exists(config.YOUTUBE_CLIENT_SECRETS):
            errors.append(f"❌ Arquivo {config.YOUTUBE_CLIENT_SECRETS} não encontrado")
            errors.append("   → Baixe em: https://console.cloud.google.com/apis/credentials")
        else:
            print("   ✅ YouTube API configurada")
    else:
        print("   ⏭️ YouTube Upload desabilitado")

    # (TikTok validation removed)
    
    print()
    
    if errors:
        print("\n".join(errors))
        print("\n⚠️ Corrija os erros acima antes de executar.")
    else:
        # Executa o pipeline
        result = run_pipeline()
        
        if result:
            print("\n🎉 Vídeo gerado com sucesso!")
            if result.get("video_url"):
                print(f"🔗 Assista em: {result['video_url']}")
        else:
            print("\n😔 Falha na geração do vídeo.")
