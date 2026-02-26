"""
ASMR YouTube Shorts Generator
Converte o workflow n8n para Python

Este script automatiza a criação de vídeos ASMR para YouTube Shorts usando:
- OpenAI GPT para gerar ideias e prompts
- Google Veo 3 (Vertex AI) para criar clipes de vídeo COM áudio
- FFmpeg local para combinar os clipes
- YouTube API para upload
- Google Sheets para logging
- Telegram/Gmail para notificações
"""

import os
import time
import json
import asyncio
import requests
import subprocess
import tempfile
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

# Google Cloud
try:
    from google.cloud import aiplatform
    from google.oauth2 import service_account
    GOOGLE_CLOUD_AVAILABLE = True
except ImportError:
    GOOGLE_CLOUD_AVAILABLE = False
    print("⚠️ Instale: pip install google-cloud-aiplatform")

# ============================================
# CONFIGURAÇÃO - PREENCHA SUAS CHAVES DE API
# ============================================

@dataclass
class Config:
    # OpenAI
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4")  # ou gpt-4-turbo, gpt-3.5-turbo
    
    # Google Cloud (Veo 3)
    GOOGLE_CLOUD_PROJECT: str = os.getenv("GOOGLE_CLOUD_PROJECT", "SEU_PROJECT_ID")
    GOOGLE_CLOUD_LOCATION: str = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    GOOGLE_APPLICATION_CREDENTIALS: str = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "./secrets/google_service_account.json")
    VEO_MODEL: str = "veo-2.0-generate-001"  # Mudou para Veo 2 (mais acessível)
    
    # Google Sheets (opcional)
    GOOGLE_SHEET_ID: str = os.getenv("GOOGLE_SHEET_ID", "")
    
    # Telegram (opcional)
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID: str = os.getenv("TELEGRAM_CHAT_ID", "")
    
    # YouTube (requer OAuth - configuração mais complexa)
    YOUTUBE_ENABLED: bool = False
    
    # Diretórios
    OUTPUT_DIR: str = os.getenv("OUTPUT_DIR", "./output")
    TEMP_DIR: str = os.getenv("TEMP_DIR", "./temp")
    
    # Timeouts (segundos)
    VIDEO_GENERATION_TIMEOUT: int = 300  # Veo 3 pode demorar mais
    
    # Veo 3 settings
    VEO_DURATION_SECONDS: int = 8  # 5-8 segundos por clipe
    VEO_ASPECT_RATIO: str = "9:16"  # Vertical para Shorts
    VEO_GENERATE_AUDIO: bool = True  # Gerar áudio junto com vídeo


config = Config()


# ============================================
# PROMPTS DO SISTEMA (INTEGRADOS E SEQUENCIAIS)
# ============================================

IDEA_GENERATION_PROMPT = """You are an AI specialized in discovering viral trends on TikTok and YouTube Shorts.

Your task: Create ONE short, highly engaging ASMR video concept about fascinating world curiosities 
(science, nature, history, space, or human facts).

REQUIREMENTS:
- The idea must tell a VISUAL STORY with a clear beginning, development, and satisfying conclusion
- Must be something that can be shown in 3 progressive scenes (intro → reveal → climax)
- Focus on transformation, process, or discovery that builds curiosity
- Optimized to stop the scroll and keep viewers watching until the end

GOOD EXAMPLES (with visual progression):
- "How a single drop of water creates ripples that form perfect geometric patterns"
- "The mesmerizing process of honey crystallizing in slow motion"
- "Watch a magnet attract metal shavings into perfect field lines"

Return ONLY a single line (max 15 words) describing the concept. No explanations."""

PLAN_GENERATION_PROMPT = """You are an AI video production planner. Your job is to expand a video concept into a 
complete production plan that maintains VISUAL AND NARRATIVE CONTINUITY.

CRITICAL: The plan must describe ONE CONTINUOUS VISUAL JOURNEY, not 3 separate ideas.

RULES:
- The Idea must be the SAME concept, just refined (max 13 words)
- The NarrativeArc must describe HOW the 3 scenes connect (setup → development → payoff)
- The Environment must be CONSISTENT across all scenes (same location/style)
- The VisualStyle must define colors, lighting, and mood that stay constant
- The Sound must describe ambient audio that evolves WITH the visual progression
- The Caption must hook viewers with curiosity and include 12 relevant hashtags

Return ONLY valid JSON:
{
    "Idea": "The core concept in under 13 words",
    "NarrativeArc": "Scene 1 shows X, Scene 2 reveals Y, Scene 3 concludes with Z",
    "Environment": "Consistent setting: location, lighting style, color palette",
    "VisualStyle": "Camera style, mood, textures (e.g., macro lens, soft lighting, earth tones)",
    "Sound": "Audio progression: starts with X, builds to Y, ends with Z",
    "Caption": "Hook question or statement 🎯 #hashtag1 #hashtag2 ... (12 hashtags)",
    "Status": "for production"
}"""

SCENE_GENERATION_PROMPT = """You are a video prompt engineer creating 3 SEQUENTIAL scenes for ONE continuous ASMR video.

CRITICAL RULES FOR CONTINUITY:
1. All 3 scenes happen in the SAME environment/setting
2. Each scene BUILDS on the previous one (don't repeat, progress!)
3. Use the SAME subject/object throughout - just show different stages or angles
4. Maintain consistent lighting, colors, and visual style
5. The scenes should feel like ONE video, not 3 separate clips

SCENE STRUCTURE:
- Scene 1 (INTRO): Establish the subject. Wide or medium shot. Create curiosity. "What is this?"
- Scene 2 (DEVELOPMENT): Get closer. Show the process/transformation happening. Build tension.
- Scene 3 (CLIMAX): The satisfying moment. Extreme close-up or reveal. The payoff.

PROMPT FORMAT FOR EACH SCENE:
Include: [Camera angle], [Subject doing action], [Environment details], [Lighting/mood], [Key visual element]

Example for "honey crystallizing":
- Scene1: "Medium shot, golden honey in a clear glass jar on wooden table, warm sunlight streaming through window, first tiny crystals forming at the edges, soft ambient glow"
- Scene2: "Close-up tracking shot, crystallization spreading inward like frost on glass, same jar same lighting, geometric patterns emerging, mesmerizing texture transformation"  
- Scene3: "Extreme macro, final crystal structure complete, light refracting through crystalline honey creating rainbow sparkles, satisfying geometric perfection revealed"

Return ONLY valid JSON:
{
    "Scene1": "INTRO prompt (200-350 chars) - establish subject and environment",
    "Scene2": "DEVELOPMENT prompt (200-350 chars) - show progression, same setting",
    "Scene3": "CLIMAX prompt (200-350 chars) - satisfying conclusion, same setting"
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
        "temperature": 0.8,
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
    """Step 1: Gera uma ideia viral de ASMR com progressão visual."""
    print("🎯 Gerando ideia viral com narrativa visual...")
    
    idea = call_openai(
        "Generate one viral ASMR video concept that can be shown as a 3-part visual journey (intro → development → climax). Focus on transformation, process, or discovery.",
        IDEA_GENERATION_PROMPT
    )
    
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
# FUNÇÕES DE GERAÇÃO DE MÍDIA
# ============================================

def create_video_clip_veo3(prompt: str, clip_index: int, sound_description: str = "") -> Optional[str]:
    """Cria um clipe de vídeo COM ÁUDIO usando Google Veo 3 (Vertex AI)."""
    print(f"🎥 Criando clipe {clip_index + 1} com Veo 3...")
    
    if not GOOGLE_CLOUD_AVAILABLE:
        print("   ❌ Google Cloud SDK não instalado!")
        print("   Execute: pip install google-cloud-aiplatform")
        return None
    
    try:
        # Inicializa Vertex AI
        aiplatform.init(
            project=config.GOOGLE_CLOUD_PROJECT,
            location=config.GOOGLE_CLOUD_LOCATION
        )
        
        # Endpoint do Veo 3
        endpoint = f"projects/{config.GOOGLE_CLOUD_PROJECT}/locations/{config.GOOGLE_CLOUD_LOCATION}/publishers/google/models/{config.VEO_MODEL}"
        
        # Prompt enriquecido com descrição de som para áudio
        full_prompt = prompt
        if config.VEO_GENERATE_AUDIO and sound_description:
            full_prompt = f"{prompt}. Audio: {sound_description}"
        
        # Payload para Veo 3
        request_body = {
            "instances": [{
                "prompt": full_prompt
            }],
            "parameters": {
                "aspectRatio": config.VEO_ASPECT_RATIO,
                "durationSeconds": config.VEO_DURATION_SECONDS,
                "generateAudio": config.VEO_GENERATE_AUDIO,
                "sampleCount": 1
            }
        }
        
        print(f"   📝 Prompt: {full_prompt[:100]}...")
        print(f"   ⏳ Enviando para Veo 3 (pode levar alguns minutos)...")
        
        # Carrega credenciais do arquivo JSON
        from google.oauth2 import service_account
        from google.auth.transport.requests import Request
        
        credentials = service_account.Credentials.from_service_account_file(
            config.GOOGLE_APPLICATION_CREDENTIALS,
            scopes=['https://www.googleapis.com/auth/cloud-platform']
        )
        credentials.refresh(Request())
        
        headers = {
            "Authorization": f"Bearer {credentials.token}",
            "Content-Type": "application/json"
        }
        
        api_url = f"https://{config.GOOGLE_CLOUD_LOCATION}-aiplatform.googleapis.com/v1/{endpoint}:predictLongRunning"
        
        response = requests.post(
            api_url,
            headers=headers,
            json=request_body,
            timeout=60
        )
        
        # Mostra erro detalhado se houver
        if response.status_code != 200:
            print(f"   ❌ Erro {response.status_code}: {response.text[:500]}")
        
        response.raise_for_status()
        operation = response.json()
        
        operation_name = operation.get("name")
        if not operation_name:
            print(f"   ❌ Erro ao iniciar geração")
            return None
        
        print(f"   ⏳ Operação iniciada: {operation_name.split('/')[-1]}")
        
        # Poll para resultado
        for attempt in range(config.VIDEO_GENERATION_TIMEOUT // 10):
            time.sleep(10)
            
            status_url = f"https://{config.GOOGLE_CLOUD_LOCATION}-aiplatform.googleapis.com/v1/{operation_name}"
            status_response = requests.get(status_url, headers=headers, timeout=30)
            
            if status_response.status_code == 200:
                status_data = status_response.json()
                
                if status_data.get("done"):
                    # Operação concluída
                    result = status_data.get("response", {})
                    predictions = result.get("predictions", [])
                    
                    if predictions:
                        video_data = predictions[0]
                        video_uri = video_data.get("videoUri") or video_data.get("gcsUri")
                        
                        if video_uri:
                            # Baixa o vídeo do GCS para local
                            local_path = download_from_gcs(video_uri, clip_index)
                            if local_path:
                                print(f"   ✅ Clipe {clip_index + 1} gerado com áudio!")
                                return local_path
                    
                    # Tenta extrair erro
                    error = status_data.get("error", {})
                    if error:
                        print(f"   ❌ Erro Veo 3: {error.get('message', 'Unknown error')}")
                    return None
                
                print(f"   ⏳ Aguardando... ({(attempt + 1) * 10}s)")
        
        print(f"   ❌ Timeout na geração do clipe {clip_index + 1}")
        return None
        
    except Exception as e:
        print(f"   ❌ Erro ao criar clipe {clip_index + 1}: {e}")
        import traceback
        traceback.print_exc()
        return None


def download_from_gcs(gcs_uri: str, clip_index: int) -> Optional[str]:
    """Baixa um arquivo do Google Cloud Storage."""
    try:
        from google.cloud import storage
        
        # Parse GCS URI (gs://bucket/path)
        if gcs_uri.startswith("gs://"):
            parts = gcs_uri[5:].split("/", 1)
            bucket_name = parts[0]
            blob_name = parts[1] if len(parts) > 1 else ""
            
            client = storage.Client()
            bucket = client.bucket(bucket_name)
            blob = bucket.blob(blob_name)
            
            os.makedirs(config.TEMP_DIR, exist_ok=True)
            local_path = os.path.join(config.TEMP_DIR, f"clip_{clip_index}.mp4")
            
            blob.download_to_filename(local_path)
            return local_path
        elif gcs_uri.startswith("http"):
            # URL direta
            os.makedirs(config.TEMP_DIR, exist_ok=True)
            local_path = os.path.join(config.TEMP_DIR, f"clip_{clip_index}.mp4")
            
            response = requests.get(gcs_uri, timeout=120, stream=True)
            response.raise_for_status()
            
            with open(local_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
            
            return local_path
        
        return None
        
    except Exception as e:
        print(f"   ⚠️ Erro ao baixar de GCS: {e}")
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
        
        # Step 4: Criar clipes de vídeo COM ÁUDIO usando Veo 3
        print("\n" + "-"*40)
        print("🎬 FASE DE GERAÇÃO DE VÍDEO (Veo 3)")
        print("-"*40)
        
        sound_prompt = plan.get("Sound", "Soft ambient ASMR sounds")
        video_paths = []
        
        for i, scene in enumerate(scenes):
            # Veo 3 gera vídeo COM áudio junto!
            video_path = create_video_clip_veo3(scene, i, sound_prompt)
            if video_path:
                video_paths.append(video_path)
            time.sleep(5)  # Delay entre requisições para não sobrecarregar
        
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
        
        # Limpa arquivos temporários
        print("\n🧹 Limpando arquivos temporários...")
        for temp_path in video_paths:
            try:
                if temp_path != local_path and os.path.exists(temp_path):
                    os.remove(temp_path)
            except:
                pass
        
        # Step 8: Notificações
        print("\n" + "-"*40)
        print("📢 FASE DE NOTIFICAÇÃO")
        print("-"*40)
        
        result = {
            "idea": plan.get("Idea", idea),
            "caption": plan.get("Caption", ""),
            "video_url": None,  # Vídeo local, não URL
            "local_path": local_path,
            "scenes": scenes
        }
        
        send_telegram_notification(
            f"✅ Novo vídeo ASMR gerado!\n\n"
            f"<b>Ideia:</b> {result['idea']}\n"
            f"<b>Arquivo:</b> {local_path}"
        )
        
        print("\n" + "="*60)
        print("✅ PIPELINE CONCLUÍDO COM SUCESSO!")
        print("="*60)
        print(f"\n📄 Resumo:")
        print(f"   • Ideia: {result['idea']}")
        print(f"   • Caption: {result['caption'][:50]}...")
        print(f"   • Vídeo: {local_path}")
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
    ║        OpenAI + Google Veo 3 + FFmpeg                     ║
    ╚═══════════════════════════════════════════════════════════╝
    
    ⚠️  CONFIGURAÇÃO NECESSÁRIA:
    
    1. OPENAI_API_KEY - Para geração de ideias e prompts
       → Configure via arquivo .env ou variável de ambiente
    
    2. GOOGLE CLOUD (Veo 3):
       → Crie um projeto no Google Cloud Console
       → Habilite a API Vertex AI
       → Crie uma Service Account com permissões de Vertex AI
       → Baixe o JSON e configure GOOGLE_APPLICATION_CREDENTIALS
       → Defina GOOGLE_CLOUD_PROJECT com o ID do projeto
    
    3. FFMPEG:
       → Instale: https://ffmpeg.org/download.html
       → Ou via chocolatey: choco install ffmpeg
    
    4. TELEGRAM_BOT_TOKEN (opcional) - Para notificações
    
    Instale as dependências:
    pip install google-cloud-aiplatform google-cloud-storage google-auth
    
    """)
    
    # Verifica dependências
    print("🔍 Verificando dependências...")
    
    errors = []
    
    key = (config.OPENAI_API_KEY or "").strip()
    if not key or not key.startswith("sk-"):
        errors.append("❌ Configure sua OPENAI_API_KEY (defina OPENAI_API_KEY no .env)")
    else:
        print("   ✅ OpenAI API configurada")
    
    if not config.GOOGLE_CLOUD_PROJECT or config.GOOGLE_CLOUD_PROJECT == "SEU_PROJECT_ID":
        errors.append("❌ Configure seu GOOGLE_CLOUD_PROJECT")
    else:
        print(f"   ✅ Google Cloud Project: {config.GOOGLE_CLOUD_PROJECT}")

    if not os.path.exists(config.GOOGLE_APPLICATION_CREDENTIALS):
        errors.append(f"❌ Arquivo de credencial não encontrado: {config.GOOGLE_APPLICATION_CREDENTIALS}")
    else:
        print("   ✅ Credencial Google Cloud encontrada")
    
    if not GOOGLE_CLOUD_AVAILABLE:
        errors.append("❌ Instale: pip install google-cloud-aiplatform google-cloud-storage")
    else:
        print("   ✅ Google Cloud SDK instalado")
    
    if not check_ffmpeg():
        errors.append("❌ FFmpeg não encontrado. Instale: choco install ffmpeg")
    else:
        print("   ✅ FFmpeg instalado")
    
    print()
    
    if errors:
        print("\n".join(errors))
        print("\n⚠️ Corrija os erros acima antes de executar.")
    else:
        # Executa o pipeline
        result = run_pipeline()
        
        if result:
            print("\n🎉 Vídeo gerado com sucesso!")
        else:
            print("\n😔 Falha na geração do vídeo.")
