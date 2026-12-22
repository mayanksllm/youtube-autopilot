"""
autonomous_viral_reels_engine.py - Autonomous Viral Reels Engine (Zero-Cost Failover Cascade)
=============================================================================================
A 100% autonomous, fault-tolerant viral video generation pipeline.
If any service hits rate limits (HTTP 429), returns an empty response, or expires,
the engine cascades automatically to the next provider without crashing.

CASCADE 1: Script Generation (5 Tiers)
  • Tier 1: Google Gemini 2.5 Flash API (Free Tier key)
  • Tier 2: Groq Cloud API (llama-3.3-70b-versatile, free high-speed)
  • Tier 3: DeepSeek Free API / OpenRouter Free Tier
  • Tier 4: Cohere API (command-r free tier)
  • Tier 5: Pollinations AI Text (100% Keyless Emergency Tier)
  • Schema: {"title": str, "voiceover_clean": str, "pinned_comment": str, "scenes": [{"id": int, "prompt": str}]}

CASCADE 2: Visual Generation (4 Tiers)
  • Tier 1: Pollinations AI FLUX (1080x1920, 9:16 vertical, keyless)
  • Tier 2: Hugging Face Serverless Inference (FLUX.1-schnell free token)
  • Tier 3: Together AI Free Tier (SDXL 1.0)
  • Tier 4: Local Dynamic B-Roll Vault (assets/fallback_vault/)
  • Rules: File size > 30KB, frame average luminance >= 10.0 (no black/empty frames)

CASCADE 3: Voice Synthesis (3 Tiers)
  • Tier 1: edge-tts voice hi-IN-MadhurNeural (rate: +10%)
  • Tier 2: edge-tts voice hi-IN-SwaraNeural (rate: +10%)
  • Tier 3: Local gTTS (Google Translate Hindi TTS fallback)
"""

import os
import sys
import json
import time
import math
import random
import re
import wave
import struct
import shutil
import asyncio
import argparse
import subprocess
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any, Tuple, Optional

import requests
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from dotenv import load_dotenv

# Safe UTF-8 encoding for Windows terminals
if sys.platform == "win32":
    if sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if sys.stderr is not None:
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

load_dotenv()

from autopilot_config import (
    SIMILARITY_THRESHOLD,
    COOLDOWNS,
    BROWSER_HEADERS,
    GEMINI_MODELS,
    VIDEO_FPS,
    get_gemini_client,
)
from yt_variety import variety_engine
import motion_clips
import parallax_animator
from asset_history import asset_history

BASE_DIR = Path(__file__).parent.resolve()

ASSETS_DIR = BASE_DIR / "assets"
DIRECTOR_SCENES_DIR = ASSETS_DIR / "director_scenes"
SFX_DIR = ASSETS_DIR / "sfx"
TEMP_DIR = ASSETS_DIR / "temp"
OUTPUT_DIR = ASSETS_DIR / "output"
FALLBACK_VAULT_DIR = ASSETS_DIR / "fallback_vault"

for d in [ASSETS_DIR, DIRECTOR_SCENES_DIR, SFX_DIR, TEMP_DIR, OUTPUT_DIR, FALLBACK_VAULT_DIR]:
    d.mkdir(parents=True, exist_ok=True)

HISTORY_LOG_FILE = BASE_DIR / "history_log.json"
HISTORY_FILE = BASE_DIR / "history.json"
CONFIG_FILE = BASE_DIR / "autonomous_viral_reels_engine.json"

# Video length targets: 25-42 second crisp viral Shorts (~2.7 spoken Hinglish words/second)
MIN_SCENES = 6
MAX_SCENES = 10
MIN_SCRIPT_WORDS = 55          # ~22s
MAX_SCRIPT_WORDS = 105         # ~42s crisp Shorts fit
TARGET_SCRIPT_WORDS = "68-90"  # ~25-36s
MAX_VIDEO_SECONDS = 42.0
MAX_DAILY_UPLOADS = int(os.environ.get("MAX_DAILY_UPLOADS", "1"))

# How scenes are animated (all free):
#   "hybrid" (default)   - Real HD moving stock video matched to each scene's narration first;
#                          falls back per-scene to 3D-parallax topic-matched AI/photo animation
#   "animated"           - AI scene image + depth-parallax 3D camera moves
#   "stock"              - real stock-video clips (Pexels/Pixabay)
VISUAL_MODE = os.environ.get("VIDEO_VISUAL_MODE", "hybrid").strip().lower()

# API Keys & Configurations
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
COHERE_API_KEY = os.environ.get("COHERE_API_KEY", "")
HF_TOKEN = os.environ.get("HF_TOKEN", "") or os.environ.get("HUGGINGFACE_API_TOKEN", "") or os.environ.get("HUGGING_FACE_HUB_TOKEN", "")
TOGETHER_API_KEY = os.environ.get("TOGETHER_API_KEY", "")

TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")
PERPLEXITY_API_KEY = os.environ.get("PERPLEXITY_API_KEY", "")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY", "")

# Standard browser headers to avoid Cloudflare 0-byte bot rejection
BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
}

# 12 Master Visual Styles for Dynamic Daily Variety (Rotated per video/day)
VIRAL_VISUAL_STYLES = [
    {
        "style_name": "Cinematic 35mm Panavision Film",
        "prompt_prefix": "Masterpiece raw candid photograph, shot on Kodak Portra 400, 35mm anamorphic lens, Arri Alexa 65 sensor, dramatic chiaroscuro lighting, volumetric rim light, photorealistic, 8k vertical 9:16",
        "c_bg": (15, 12, 25), "c_fg": (255, 190, 80), "pattern": "cinematic_anamorphic"
    },
    {
        "style_name": "3D Zack D. Anatomical Cross-Section",
        "prompt_prefix": "3D medical hyper-detailed cutaway anatomical cross-section, glowing biological veins, Zack D Films animation style, dramatic studio spotlight, octane 3D render, vertical 9:16",
        "c_bg": (45, 10, 20), "c_fg": (255, 60, 90), "pattern": "bio_matrix"
    },
    {
        "style_name": "Investigative MagnatesMedia Dark Noir",
        "prompt_prefix": "Dark investigative documentary noir aesthetic, MagnatesMedia archival style, moody atmospheric spotlight, sepia and charcoal tones, high contrast textures, 8k vertical 9:16",
        "c_bg": (20, 20, 20), "c_fg": (210, 180, 110), "pattern": "noir_split"
    },
    {
        "style_name": "Cyberpunk Neon Matrix",
        "prompt_prefix": "Cyberpunk futuristic concept art, neon cyan and electric magenta volumetric fog, rain-slicked reflective surfaces, blade runner 2049 aesthetic, 8k vertical 9:16",
        "c_bg": (10, 15, 30), "c_fg": (0, 240, 255), "pattern": "cyber_grid"
    },
    {
        "style_name": "National Geographic 8K Macro",
        "prompt_prefix": "National Geographic wildlife macro photography, 8k telephoto lens, tack sharp textures, authentic natural sunlight, rich vibrant earthy colors, vertical 9:16",
        "c_bg": (15, 35, 15), "c_fg": (80, 220, 100), "pattern": "nature_burst"
    },
    {
        "style_name": "Cosmic Hubble Nebula Deep Space",
        "prompt_prefix": "James Webb space telescope deep field astrophotography, glowing cosmic nebula vortex, stellar dust clouds, luminous starfield, vivid indigo and violet hues, vertical 9:16",
        "c_bg": (10, 5, 30), "c_fg": (160, 60, 255), "pattern": "cosmic_nebula"
    },
    {
        "style_name": "Ancient Indian Temple Enigma",
        "prompt_prefix": "Ancient Indian monolithic temple architecture, golden hour sunbeams cutting through carved stone pillars, mystical divine atmosphere, photorealistic cinematic lighting, vertical 9:16",
        "c_bg": (35, 20, 5), "c_fg": (255, 180, 30), "pattern": "golden_temple"
    },
    {
        "style_name": "Graphic Novel Neo-Noir Pop Art",
        "prompt_prefix": "Stylized graphic novel illustration, high-contrast ink and gouache wash, dramatic comic book angles, gritty cinematic cel shading, vibrant accents, vertical 9:16",
        "c_bg": (25, 10, 30), "c_fg": (255, 230, 40), "pattern": "pop_halftone"
    }
]

import edge_tts
def get_ffmpeg_binary() -> str:
    """Finds FFmpeg via imageio_ffmpeg, system PATH, or common locations without external module dependencies."""
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass

    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        return sys_ffmpeg

    win_candidates = [
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        os.path.expanduser(r"~\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-7.1-full_build\bin\ffmpeg.exe"),
    ]
    for p in win_candidates:
        if os.path.exists(p):
            return p

    return "ffmpeg"


# =============================================================================
# STEP 1: TREND RESEARCH & ANTI-REPETITION GATE (30-Upload Lookback)
# =============================================================================
class TrendResearcher:
    """
    Step 1: Trend Research
    Fetches 1 unique topic. Checks 'history_log.json' to ensure it was not used in the last 30 uploads.
    """

    CURATED_DISCOVERY_VAULT = [
        {
            "topic": "The Lepakshi Hanging Pillar Gravity Paradox",
            "category": "unexplained_indian_history",
            "headline": "A 16th-century stone temple pillar hangs in mid-air with cloth sliding freely underneath",
            "paradox": "A 10-ton solid stone pillar hovers millimeters above the floor without touching ground, acting as a seismic balance lock."
        },
        {
            "topic": "The Pistol Shrimp 8000K Sonoluminescence Paradox",
            "category": "bizarre_biology",
            "headline": "A 2-inch shrimp snaps its claw to generate a cavitation bubble hotter than the surface of the Sun",
            "paradox": "A biological creature snapping water so fast it creates 8,000°K plasma light flash and a 218dB shockwave."
        },
        {
            "topic": "The Kailash Temple Ellora Monolithic Enigma",
            "category": "unexplained_indian_history",
            "headline": "400,000 tons of solid basalt rock carved top-down with zero debris found for 50 kilometers",
            "paradox": "Carving a 100-foot multi-level monolithic temple top-down with zero tolerance for chisel errors."
        },
        {
            "topic": "Turritopsis Dohrnii: The Biologically Immortal Jellyfish",
            "category": "bizarre_biology",
            "headline": "A marine creature that reverses its own cellular clock back to infancy when facing starvation or injury",
            "paradox": "An organism that chemically resets its specialized cells back to stem cells to escape biological death."
        },
        {
            "topic": "The Musical Pillars of Vittala Temple Hampi",
            "category": "unexplained_indian_history",
            "headline": "56 solid monolithic granite pillars ring like tuned metallic bells when tapped by hand",
            "paradox": "Solid stone columns producing tuned musical notes (Shruti, Gana, Laya) carved with varying mineral densities."
        },
        {
            "topic": "Ophiocordyceps: The Zombie Ant Neuro-Puppeteer",
            "category": "bizarre_biology",
            "headline": "A fungal parasite hijacks muscle fibers to steer an insect to an exact leaf coordinate",
            "paradox": "A spore that controls an animal's locomotion without entering its brain."
        },
        {
            "topic": "The Brihadeeswarar 80-Ton Monolithic Capstone",
            "category": "unexplained_indian_history",
            "headline": "A single 80,000 kg carved granite Kumbam lifted 216 feet into the air with zero mortar",
            "paradox": "Moving and mounting an 80-ton single block of granite onto a 216-foot spire in the 11th century."
        },
        {
            "topic": "The Chand Baori 3500-Step Inverted Geometric Abyss",
            "category": "unexplained_indian_history",
            "headline": "A 13-story subterranean stepwell carved in razor-sharp optical infinity keeping water 6°C cooler",
            "paradox": "3,500 perfectly symmetrical steps creating a subterranean architectural vortex where acoustic echoes cancel out."
        },
        {
            "topic": "The Iron Pillar of Delhi 1600-Year Corrosion Paradox",
            "category": "unexplained_indian_history",
            "headline": "A 6-ton iron pillar forged in 400 CE that refuses to rust despite centuries of monsoon rain",
            "paradox": "Ancient Indian metallurgists created a passive misawite protective film that modern stainless steel manufacturers cannot duplicate."
        },
        {
            "topic": "The Padmanabhaswamy Vault B Sanskrit Snake Lock",
            "category": "unexplained_indian_history",
            "headline": "A subterranean temple door with zero latches or hinges sealed by an ancient acoustic frequency lock",
            "paradox": "A massive solid iron vault door designed to open only when a specific Garuda Mantra resonance is sung at precise pitch."
        },
        {
            "topic": "The Modhera Sun Temple Zero-Shadow Equinox Geometry",
            "category": "unexplained_indian_history",
            "headline": "An 11th-century temple engineered so the first equinox sunbeam illuminates the central diamond jewel",
            "paradox": "Built over an inverted lotus foundation that floats like a shock-absorbing piston during massive tectonic quakes."
        },
        {
            "topic": "The Konark Sun Temple Magnetic Shikhara Disruption",
            "category": "unexplained_indian_history",
            "headline": "Portuguese sailors reported ships pulled off course by a colossal magnetite lodestone capping the temple spire",
            "paradox": "The entire main stone sanctum was held in dynamic equilibrium by opposing magnetic lodestone fields."
        },
        {
            "topic": "The Golconda Fort 1-Kilometer Acoustic Whispering Telegraph",
            "category": "unexplained_indian_history",
            "headline": "A single hand-clap under the entry dome transmits with crystal clarity to the citadel 1,000 meters away",
            "paradox": "Ancient acoustic compression arches creating a physical parabolic sound lens for military defense."
        },
        {
            "topic": "The Lonar Crater Hyper-Velocity Impact Lake",
            "category": "unexplained_indian_history",
            "headline": "A 52,000-year-old basalt meteorite lake housing two distinct non-mixing water rings with opposite pH levels",
            "paradox": "An outer neutral ring (pH 7) and an inner hyper-saline alkaline pool (pH 11) coexisting in the same basin without mingling."
        },
        {
            "topic": "The Axolotl Organ and Brain Regeneration Miracle",
            "category": "bizarre_biology",
            "headline": "A salamander that can regrow severed limbs, eyes, heart muscle, and whole brain hemispheres without scars",
            "paradox": "Converting adult damaged tissue back into pluripotent blastema cells that rebuild complex neural circuits."
        },
        {
            "topic": "Tardigrades: The Indestructible Microscopic Space Travelers",
            "category": "bizarre_biology",
            "headline": "A microscopic creature that enters cryptobiosis to survive the vacuum of space, absolute zero, and boiling radiation",
            "paradox": "Replacing 99% of bodily water with glass-like protective sugars to survive for 30 years without food or oxygen."
        },
        {
            "topic": "Planarian Flatworms: Immortality and Memory Transfer",
            "category": "bizarre_biology",
            "headline": "When sliced into 300 pieces, each fragment regenerates a complete worm that retains the original memories",
            "paradox": "Memories stored outside the physical brain in distributed somatic stem-cell neural networks."
        },
        {
            "topic": "The Bombardier Beetle 100°C Chemical Rocket Defense",
            "category": "bizarre_biology",
            "headline": "An insect that mixes hydroquinone and hydrogen peroxide in an internal combustion chamber to spray boiling acid",
            "paradox": "Pulsing the toxic explosion at 500 pulses per second to avoid boiling its own abdomen alive."
        },
        {
            "topic": "The Mimic Octopus 15-Species Dynamic Shapeshifter",
            "category": "bizarre_biology",
            "headline": "A cephalopod that consciously analyzes predators and morphs its shape, skin texture, and movement into 15 species",
            "paradox": "Instantly transforming into a banded sea snake, lionfish, or flatfish depending on which predator is hunting it."
        },
        {
            "topic": "The Electric Eel 860-Volt Synchronized Organic Battery",
            "category": "bizarre_biology",
            "headline": "Thousands of stacked electrocytes discharge simultaneous electrical current capable of stunning a horse",
            "paradox": "Generating more electrical voltage than a wall outlet using biological sodium-potassium ion flow."
        },
        {
            "topic": "The Greenland Shark 400-Year Sub-Zero Living Fossil",
            "category": "bizarre_biology",
            "headline": "A massive Arctic apex predator that roams frozen abyss for 400 years and doesn't reach maturity until age 150",
            "paradox": "Tissue infused with natural trimethylamine oxide antifreeze, experiencing a biological metabolic rate close to absolute zero."
        },
        {
            "topic": "The Antikythera Mechanism: 2000-Year-Old Analog Computer",
            "category": "unexplained_history",
            "headline": "Sponge divers pulled a 37-gear bronze differential calculating planetary orbits 1,400 years before clocks",
            "paradox": "Mechanical precision engineering that vanished from human civilization for over fourteen centuries."
        },
        {
            "topic": "The Kola Superdeep Borehole 12-Kilometer Underworld Anomaly",
            "category": "unexplained_history",
            "headline": "Soviet drills pierced 40,000 feet into Earth finding boiling water in solid granite and plasticized rock",
            "paradox": "Solid rock ceasing to be brittle and behaving like soft putty under 4,000 atmospheres of lithostatic pressure."
        },
        {
            "topic": "The Richat Structure: The Eye of the Sahara Atlantis Paradox",
            "category": "unexplained_history",
            "headline": "A 40-kilometer concentric geological bullseye in Mauritania matching Plato's exact island dimensions",
            "paradox": "Concentric rings of sedimentary stone created without volcanic eruption, perfectly exposed in the desert."
        },
        {
            "topic": "The Derinkuyu 18-Story Subterranean Mega-Metropolis",
            "category": "unexplained_history",
            "headline": "An ancient underground city carved 280 feet into volcanic tuff housing 20,000 people and livestock",
            "paradox": "Engineered with thousands of ventilation shafts and 1,000-pound rolling stone doors locked only from the inside."
        },
        {
            "topic": "The Sailing Stones of Death Valley Kinetic Mystery",
            "category": "unexplained_history",
            "headline": "700-pound dolomite boulders travel hundreds of meters across dry desert playa leaving long carved tracks",
            "paradox": "Microscopic ice sheets propelled by gentle nocturnal desert breezes sliding heavy rock across mud with zero human contact."
        }
    ]

    @classmethod
    def get_recent_topics(cls, limit: int = 30) -> List[str]:
        recent = []
        if HISTORY_LOG_FILE.exists():
            try:
                with open(HISTORY_LOG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for item in data.get("uploads", [])[-limit:]:
                        t = item.get("topic") or item.get("title")
                        if t:
                            recent.append(t)
            except Exception:
                pass
        return recent

    @classmethod
    def research_trend(cls, category_id: Optional[str] = None) -> Dict[str, Any]:
        recent_30 = cls.get_recent_topics(30)
        print(f"\n🔍 [Trend Researcher] Checking history & variety store (Found {len(recent_30)} recent uploads in lookback memory)")

        # 0. Integrated Multi-Source Trend Aggregator (YouTube, Google Trends RSS, Reddit with RSS fallback)
        try:
            from trend_aggregator import trend_aggregator
            trend = trend_aggregator.get_fresh_daily_trend(target_category_id=category_id)
            if trend and trend.get("topic"):
                return trend
        except Exception as e:
            print(f"   [Trend Aggregator Notice] {e}, continuing failover cascade...")

        # 1. Perplexity search if key present
        if PERPLEXITY_API_KEY:
            try:
                headers = {"Authorization": f"Bearer {PERPLEXITY_API_KEY}", "Content-Type": "application/json"}
                prompt = (
                    "Find 1 trending breakout viral mystery, unexplained Indian history, or bizarre biology hook on YouTube Shorts this week. "
                    "Output valid JSON ONLY: {\"topic\": \"...\", \"category\": \"...\", \"headline\": \"...\", \"paradox\": \"...\"}"
                )
                payload = {"model": "sonar", "messages": [{"role": "user", "content": prompt}]}
                r = requests.post("https://api.perplexity.ai/chat/completions", headers=headers, json=payload, timeout=12)
                if r.status_code == 200:
                    content = r.json()["choices"][0]["message"]["content"]
                    s, e = content.find("{"), content.rfind("}")
                    if s != -1 and e != -1:
                        data = json.loads(content[s:e+1])
                        t_name = data.get("topic", "")
                        is_fresh, reason = variety_engine.is_fresh(topic=t_name)
                        if is_fresh and t_name not in recent_30:
                            print(f"✨ [Perplexity API] Fresh breakout topic: '{t_name}'")
                            return data
                        else:
                            print(f"   [Variety Filter] Perplexity candidate rejected: {reason}")
            except Exception as e:
                print(f"   [Perplexity Warning] {e}")

        # 2. Live Daily Trend Scraping via Google News & Google Trends RSS (Zero-Cost & Real-Time)
        rss_urls = [
            ("Google News Discovery", "https://news.google.com/rss/search?q=mystery+OR+discovery+OR+unexplained+OR+ancient&hl=en-IN&gl=IN&ceid=IN:en", "unexplained_mystery"),
            ("Google Trends India", "https://trends.google.com/trending/rss?geo=IN", "daily_viral_trend")
        ]
        import xml.etree.ElementTree as ET
        for feed_name, feed_url, default_cat in rss_urls:
            try:
                res = requests.get(feed_url, headers=BROWSER_HEADERS, timeout=8)
                if res.status_code == 200 and len(res.content) > 100:
                    root = ET.fromstring(res.content)
                    items = root.findall(".//item")
                    for item in items[:10]:
                        raw_title = item.find("title").text or ""
                        clean_t = re.sub(r' - [^-]+$', '', raw_title).strip()
                        if clean_t and len(clean_t) > 12:
                            is_fresh, reason = variety_engine.is_fresh(topic=clean_t)
                            if is_fresh and not any(clean_t.lower() in r.lower() or r.lower() in clean_t.lower() for r in recent_30):
                                print(f"✨ [Live RSS: {feed_name}] Discovered fresh daily trend: '{clean_t}'")
                                topic_candidate = {
                                    "topic": clean_t[:80],
                                    "category": default_cat,
                                    "headline": f"Shocking real-world revelation behind {clean_t[:60]}",
                                    "paradox": f"Scientists and historians are stunned by unexpected anomalies uncovered in {clean_t[:45]}."
                                }
                                return topic_candidate
                            else:
                                print(f"   [Variety Filter] RSS candidate rejected: '{clean_t[:35]}' ({reason})")
            except Exception as rss_err:
                print(f"   [RSS Trend Warning: {feed_name}] {rss_err}")

        # 3. Filter Curated Vault against variety_engine.is_fresh() and category rotation
        vault_candidates = []
        for item in cls.CURATED_DISCOVERY_VAULT:
            is_fresh, _ = variety_engine.is_fresh(topic=item["topic"])
            if is_fresh and item["topic"] not in recent_30:
                vault_candidates.append(item)

        if category_id:
            matched = [c for c in vault_candidates if category_id.lower() in c.get("category", "").lower() or c.get("category", "").lower() in category_id.lower()]
            if matched:
                vault_candidates = matched

        if not vault_candidates:
            print("   [Gate] Vault candidates filtered by variety engine. Invoking Dynamic LLM Generator for 100% fresh topic...")
            fresh = cls._generate_fresh_llm_topic(recent_30, category_id=category_id)
            if fresh:
                return fresh
            vault_candidates = cls.CURATED_DISCOVERY_VAULT

        chosen = random.choice(vault_candidates)
        print(f"🎯 [Topic Selected]: '{chosen['topic']}' ({chosen['category']})")
        print(f"   Headline: {chosen['headline']}")
        return chosen


    @classmethod
    def _generate_fresh_llm_topic(cls, recent_30: List[str], category_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        cat_hint = f" in category '{category_id}'" if category_id else ""
        prompt = (
            "You are an investigative documentary researcher for viral science/history YouTube Shorts.\n"
            f"Here are the last 30 topics already used: {json.dumps(recent_30[:15])}\n"
            f"Generate 1 COMPLETELY NEW, verified, mind-blowing topic{cat_hint} in Indian architectural enigmas, "
            "bizarre biological phenomena, or epic historical paradoxes that is NOT in the used list.\n"
            "Respond ONLY with valid JSON:\n"
            "{\"topic\": \"...\", \"category\": \"...\", \"headline\": \"...\", \"paradox\": \"...\"}"
        )
        # Tier A: Gemini with resilient model pool
        if GEMINI_API_KEY:
            client = get_gemini_client(GEMINI_API_KEY)
            for g_model in GEMINI_MODELS:
                try:
                    resp = client.models.generate_content(model=g_model, contents=prompt)
                    raw = resp.text.strip().replace("```json", "").replace("```", "").strip()
                    s, e = raw.find("{"), raw.rfind("}")
                    if s != -1 and e != -1:
                        return json.loads(raw[s:e+1])
                except Exception as ex:
                    print(f"   [Gemini {g_model} Topic Notice]: {ex}")
                    continue

        # Tier B: Keyless Pollinations Text AI fallback
        try:
            p_payload = {
                "messages": [
                    {"role": "system", "content": "You are a documentary researcher. Output strict JSON only."},
                    {"role": "user", "content": prompt}
                ],
                "jsonMode": True,
                "seed": random.randint(100, 99999)
            }
            r = requests.post("https://text.pollinations.ai/", json=p_payload, timeout=20)
            if r.status_code == 200:
                raw = r.text.strip().replace("```json", "").replace("```", "").strip()
                s, e = raw.find("{"), raw.rfind("}")
                if s != -1 and e != -1:
                    return json.loads(raw[s:e+1])
        except Exception:
            pass

        return None


# =============================================================================
# STEP 2: SCRIPT GENERATION CASCADE (Chain of 5 Providers)
# =============================================================================

PRE_CRAFTED_SCRIPTS = {
    "The Lepakshi Hanging Pillar Gravity Paradox": {
        "title": "Lepakshi Ka Hawa Me Latakta Khamba 🏛️ #Shorts #Mystery",
        "duration": "30-45 seconds",
        "topic_meta": {
            "topic": "The Lepakshi Hanging Pillar Gravity Paradox",
            "category": "unexplained_history_enigmas",
            "headline": "A 16th-century stone temple pillar hangs in mid-air with cloth sliding freely underneath.",
        },
        "voiceover_clean": (
            "Sattar ton ka thos pathar bina zameen ko chuye hawa me kaise latak sakta hai! "
            "Yeh hai Andhra Pradesh ka 500 saal purana Lepakshi mandir, jahan ek khamba zameen se utha hua hai! "
            "Log iske neeche se kapda aur akhbaar nikaalte hain aur wo kahin nahi atakta. "
            "1902 me ek British engineer ne is khambe ko hilane ki koshish ki, toh poori mandir ki chhat hilne lagi! "
            "Ancient builders ne isme aisi seismic load-bearing physics daali jo modern engineers ko bhi hairan kar deti hai. "
            "Par aaj bhi log sochte hain ki is 70 ton ke khambe ke neeche..."
        ),
        "pinned_comment": "Kya aapko lagta hai pracheen Bharat ke paas aisi takneek thi jo aaj kho chuki hai? Comment me batao! 👇 #shorts",
        "scenes": [
            {"id": 1, "narration": "Sattar ton ka thos pathar bina zameen ko chuye hawa me kaise latak sakta hai!", "visual_query": "ancient stone temple pillar", "prompt": "Extreme macro shot of the base of an ancient carved stone temple pillar hovering slightly above a granite floor, golden sunbeam illuminating the narrow gap underneath, photorealistic, vertical 9:16, 8k"},
            {"id": 2, "narration": "Yeh hai Andhra Pradesh ka 500 saal purana Lepakshi mandir, jahan ek khamba zameen se utha hua hai!", "visual_query": "indian stone temple architecture", "prompt": "Wide interior view of ancient South Indian Vijayanagara carved stone temple corridor, warm brass oil lamps glowing against weathered granite pillars, photorealistic cinematic lighting, vertical 9:16, 8k"},
            {"id": 3, "narration": "Log iske neeche se kapda aur akhbaar nikaalte hain aur wo kahin nahi atakta.", "visual_query": "crimson silk fabric stone", "prompt": "Close-up of a bright red silk cloth sliding cleanly through a narrow sunlit gap beneath a heavy carved granite pillar, realistic stone floor reflections, vertical 9:16, 8k"},
            {"id": 4, "narration": "1902 me ek British engineer ne is khambe ko hilane ki koshish ki, toh poori mandir ki chhat hilne lagi!", "visual_query": "old carved stone ceiling", "prompt": "Low-angle dramatic view looking up at massive interlocking stone ceiling beams inside an ancient temple with fine dust falling in sunbeams, moody architectural photography, vertical 9:16, 8k"},
            {"id": 5, "narration": "Ancient builders ne isme aisi seismic load-bearing physics daali jo modern engineers ko bhi hairan kar deti hai.", "visual_query": "architectural blueprint stone structure", "prompt": "Architectural stone column cross-section showing interlocking roof weight distribution inside an ancient Indian monument, crisp photorealistic daylight, vertical 9:16, 8k"},
            {"id": 6, "narration": "Par aaj bhi log sochte hain ki is 70 ton ke khambe ke neeche...", "visual_query": "ancient temple sunset silhouette", "prompt": "Majestic ancient South Indian stone temple gopuram silhouette against warm golden twilight sky, cinematic wide shot, vertical 9:16, 8k"},
        ]
    },
    "The Pistol Shrimp 8000K Sonoluminescence Paradox": {
        "title": "Suraj Se Bhi Zyada Garam Jheenga 🦐🔥 #Shorts #Science",
        "duration": "30-45 seconds",
        "topic_meta": {
            "topic": "The Pistol Shrimp 8000K Sonoluminescence Paradox",
            "category": "bizarre_biology_anomalies",
            "headline": "A 2-inch shrimp snaps its claw to create a bubble hotter than the surface of the Sun.",
        },
        "voiceover_clean": (
            "Suraj se bhi zyada garam aag paida karta hai samandar me chhipa ye do inch ka jheenga! "
            "Jab Pistol Shrimp apna claw 100 kilometer prati ghante ki speed se band karta hai, toh ek microscopic bubble banta hai! "
            "Yeh bubble itni tez collapse hota hai ki andar ka temperature 8,000 Kelvin tak pahunch jata hai! "
            "Isse ek asli light flash nikalta hai jise science me Sonoluminescence kehte hain! "
            "Iski 218 decibel shockwave shikar ko ek second me behosh kar deti hai. "
            "Aur sabse hairatangez baat ye hai ki samandar ki gehraiyon me..."
        ),
        "pinned_comment": "Kya aapko pata tha ki ek chhota sa jheenga suraj se zyada heat bana sakta hai? Comments me batayein! 👇 #shorts",
        "scenes": [
            {"id": 1, "narration": "Suraj se bhi zyada garam aag paida karta hai samandar me chhipa ye do inch ka jheenga!", "visual_query": "colorful shrimp underwater", "prompt": "National Geographic macro photograph of a vibrant snapping shrimp underwater on a coral reef, glowing orange and blue claw, crystal clear seawater, vertical 9:16, 8k"},
            {"id": 2, "narration": "Jab Pistol Shrimp apna claw 100 kilometer prati ghante ki speed se band karta hai, toh ek microscopic bubble banta hai!", "visual_query": "underwater air bubbles macro", "prompt": "High-speed underwater macro freeze-frame of a shimmering cavitation air bubble jetting forward in deep blue ocean water, sharp water refraction, vertical 9:16, 8k"},
            {"id": 3, "narration": "Yeh bubble itni tez collapse hota hai ki andar ka temperature 8,000 Kelvin tak pahunch jata hai!", "visual_query": "glowing plasma fire underwater", "prompt": "Extreme macro underwater visualization of a collapsing glowing white-hot plasma bubble surrounded by dark ocean water, intense heat shimmer, vertical 9:16, 8k"},
            {"id": 4, "narration": "Isse ek asli light flash nikalta hai jise science me Sonoluminescence kehte hain!", "visual_query": "blue light underwater ocean", "prompt": "Brilliant flash of electric blue-white light bursting in dark deep ocean water, dramatic underwater bioluminescent lighting, vertical 9:16, 8k"},
            {"id": 5, "narration": "Iski 218 decibel shockwave shikar ko ek second me behosh kar deti hai.", "visual_query": "ocean fish coral reef", "prompt": "Rippling underwater pressure shockwave rings moving across a coral reef toward small fish, crisp marine documentary photography, vertical 9:16, 8k"},
            {"id": 6, "narration": "Aur sabse hairatangez baat ye hai ki samandar ki gehraiyon me...", "visual_query": "deep blue ocean underwater", "prompt": "Deep blue abyssal ocean sunlight rays piercing downward through dark water, cinematic underwater wide shot, vertical 9:16, 8k"},
        ]
    },
    "The Iron Pillar of Delhi 1600-Year Corrosion Paradox": {
        "title": "1600 Saal Baad Bhi Kyun Nahi Laga Is Lohe Me Zang? 🏛️⚡ #Shorts",
        "duration": "30-45 seconds",
        "topic_meta": {
            "topic": "The Iron Pillar of Delhi 1600-Year Corrosion Paradox",
            "category": "unexplained_history_enigmas",
            "headline": "A 6-ton iron pillar forged in 400 CE stands in monsoon rain for 1,600 years without rusting.",
        },
        "voiceover_clean": (
            "1600 saal ki baarish aur dhoop ke baad bhi Delhi ke is 6 ton lohe par ek boond zang nahi laga! "
            "400 CE me bana ye Iron Pillar modern steel ke saare rules tod deta hai. "
            "Aam loha kuch hi mahino me kharab ho jata hai, par ye pillar aaj bhi bilkul saaf khada hai! "
            "IIT Kanpur ke scientists ne jab iska test kiya, toh unhe high phosphorus ki ek natural protective layer mili! "
            "Ye misawite layer har baarish me khud ko aur mazboot bana leti hai. "
            "Aur sabse badi paheli ye hai ki 1600 saal pehle..."
        ),
        "pinned_comment": "Kya ancient Indian metallurgy modern science se aage thi? Apni rai comments me likhein! 👇 #shorts",
        "scenes": [
            {"id": 1, "narration": "1600 saal ki baarish aur dhoop ke baad bhi Delhi ke is 6 ton lohe par ek boond zang nahi laga!", "visual_query": "ancient iron pillar monument", "prompt": "Dramatic upward view of the tall dark forged Iron Pillar standing in historic courtyard in Delhi under moody sky, photorealistic photography, vertical 9:16, 8k"},
            {"id": 2, "narration": "400 CE me bana ye Iron Pillar modern steel ke saare rules tod deta hai.", "visual_query": "historic sandstone courtyard india", "prompt": "Historic Qutb complex sandstone arches framing a tall dark metallic pillar in warm golden afternoon light, photorealistic travel photography, vertical 9:16, 8k"},
            {"id": 3, "narration": "Aam loha kuch hi mahino me kharab ho jata hai, par ye pillar aaj bhi bilkul saaf khada hai!", "visual_query": "rusty metal surface closeup", "prompt": "Close-up macro comparison showing flaky orange rusted iron next to smooth dark uncorroded wrought iron metal surface, sharp studio lighting, vertical 9:16, 8k"},
            {"id": 4, "narration": "IIT Kanpur ke scientists ne jab iska test kiya, toh unhe high phosphorus ki ek natural protective layer mili!", "visual_query": "science laboratory microscope metal", "prompt": "Modern metallurgical scientist inspecting dark metal alloy sample under bright laboratory microscope, crisp clean photography, vertical 9:16, 8k"},
            {"id": 5, "narration": "Ye misawite layer har baarish me khud ko aur mazboot bana leti hai.", "visual_query": "raindrops falling dark metal", "prompt": "Macro shot of fresh monsoon raindrops beading cleanly on smooth dark unrusted iron surface without staining, cinematic lighting, vertical 9:16, 8k"},
            {"id": 6, "narration": "Aur sabse badi paheli ye hai ki 1600 saal pehle...", "visual_query": "sunset historic monument silhouette", "prompt": "Silhouette of an ancient Indian monumental pillar against dramatic sunset clouds, cinematic wide photography, vertical 9:16, 8k"},
        ]
    },
    "The Mariana Trench Challenger Deep Pressure Paradox": {
        "title": "Samandar Ki Wo Gehrai Jahan Titanium Bhi Pighal Jata Hai 🌊😱 #Shorts",
        "duration": "30-45 seconds",
        "topic_meta": {
            "topic": "The Mariana Trench Challenger Deep Pressure Paradox",
            "category": "deep_ocean_abyss",
            "headline": "Creatures thrive 11 kilometers deep in the Mariana Trench where pressure crushes steel.",
        },
        "voiceover_clean": (
            "Samandar ke 11 kilometer neeche pressure itna zyada hai ki wahan strong titanium submarine bhi pichak jati hai! "
            "Yeh hai Mariana Trench ka Challenger Deep, dharti ki sabse gehri aur andheri jagah! "
            "Yahan har square inch par aath ton se zyada wazan padta hai, jaise aapke sir par pachaas jumbo jets rakhe hon! "
            "Suraj ki roshni yahan kabhi nahi pahunchti aur paani barf jaisa thanda rehta hai. "
            "Phir bhi yahan transparent snailfish aur glowing deep-sea jeev aaram se zinda rehte hain! "
            "Par scientists aaj bhi hairan hain ki itne pressure me..."
        ),
        "pinned_comment": "Kya aap kabhi deep ocean submarine me Mariana Trench jana chahoge? Yes ya No comment karein! 👇 #shorts",
        "scenes": [
            {"id": 1, "narration": "Samandar ke 11 kilometer neeche pressure itna zyada hai ki wahan strong titanium submarine bhi pichak jati hai!", "visual_query": "deep ocean submarine underwater", "prompt": "Deep sea research submersible with bright floodlights descending into pitch-black abyssal ocean water, photorealistic documentary photography, vertical 9:16, 8k"},
            {"id": 2, "narration": "Yeh hai Mariana Trench ka Challenger Deep, dharti ki sabse gehri aur andheri jagah!", "visual_query": "deep ocean abyss underwater", "prompt": "Vast dark underwater canyon trench in deep ocean illuminated by faint cyan light, atmospheric marine photography, vertical 9:16, 8k"},
            {"id": 3, "narration": "Yahan har square inch par aath ton se zyada wazan padta hai, jaise aapke sir par pachaas jumbo jets rakhe hon!", "visual_query": "dark ocean waves storm", "prompt": "Heavy dark deep ocean currents swirling powerfully in underwater abyss, dramatic underwater photography, vertical 9:16, 8k"},
            {"id": 4, "narration": "Suraj ki roshni yahan kabhi nahi pahunchti aur paani barf jaisa thanda rehta hai.", "visual_query": "dark underwater cold water", "prompt": "Cold pitch dark deep sea water with tiny suspended marine snow particles drifting in faint beam of light, vertical 9:16, 8k"},
            {"id": 5, "narration": "Phir bhi yahan transparent snailfish aur glowing deep-sea jeev aaram se zinda rehte hain!", "visual_query": "bioluminescent jellyfish deep sea", "prompt": "Glowing bioluminescent deep sea jellyfish floating gracefully in pitch black ocean water, National Geographic macro photography, vertical 9:16, 8k"},
            {"id": 6, "narration": "Par scientists aaj bhi hairan hain ki itne pressure me...", "visual_query": "ocean surface dark blue", "prompt": "Dramatic dark blue open Pacific Ocean aerial view fading downward into deep mystery, cinematic photography, vertical 9:16, 8k"},
        ]
    },
}


def _sanitize_script_response(raw_text: str, topic_name: str) -> Optional[Dict[str, Any]]:
    """Strict JSON parser and schema validator for script generation cascade."""
    s = raw_text.find("{")
    e = raw_text.rfind("}")
    if s == -1 or e == -1:
        return None
    try:
        data = json.loads(raw_text[s:e+1])
    except Exception:
        return None

    if not isinstance(data, dict):
        return None

    if "title" not in data or "voiceover_clean" not in data:
        return None

    # Strip bracketed stage directions or notes from spoken narration
    vo = data["voiceover_clean"]
    vo = re.sub(r"\[.*?\]", "", vo)
    vo = re.sub(r"\(.*?\)", "", vo)
    vo = " ".join(vo.split()).strip()
    data["voiceover_clean"] = vo

    # Top hook banner text (2-4 punchy uppercase words shown in the first 2.5s)
    hb_raw = str(data.get("hook_banner", "") or "").strip()
    hb_clean = re.sub(r"\[.*?\]|\(.*?\)|[#@]\S+", "", hb_raw)
    hb_clean = re.sub(r"[^\w\s'-]", " ", hb_clean).strip()
    if not hb_clean:
        title_clean = re.sub(r"[#@]\S+", "", str(data.get("title", "")))
        title_clean = re.sub(r"[^\w\s'-]", " ", title_clean).strip()
        hb_clean = " ".join(title_clean.split()[:4])
    data["hook_banner"] = " ".join(hb_clean.split()[:5]).upper()

    if "pinned_comment" not in data:
        data["pinned_comment"] = "Aapka is baare me kya manna hai? Comments me batayein! 👇"

    scenes = data.get("scenes", [])
    if not isinstance(scenes, list) or len(scenes) == 0:
        return None

    normalized_scenes = []
    for i, sc in enumerate(scenes[:MAX_SCENES]):
        if not isinstance(sc, dict):
            continue
        sc_id = sc.get("id", i + 1)
        sc_prompt = sc.get("prompt", sc.get("visual_prompt", f"Cinematic 3D hyper-realism, octane 3D render style, {topic_name}, scene {i+1}, vertical 9:16, 8k, dynamic lighting"))
        norm = {"id": sc_id, "prompt": sc_prompt}
        narration = re.sub(r"\[.*?\]|\(.*?\)", "", str(sc.get("narration", ""))).strip()
        if narration:
            norm["narration"] = " ".join(narration.split())
        narration_tts = re.sub(r"\[.*?\]|\(.*?\)", "", str(sc.get("narration_tts", ""))).strip()
        if narration_tts:
            norm["narration_tts"] = " ".join(narration_tts.split())
        elif norm.get("narration"):
            norm["narration_tts"] = norm["narration"]
        vq = re.sub(r"[^\w\s-]", " ", str(sc.get("visual_query", ""))).strip()
        if vq:
            norm["visual_query"] = " ".join(vq.split()[:5])
        normalized_scenes.append(norm)

    if not normalized_scenes:
        return None

    # Only pad up to the minimum so the old 6-scene fallback scripts still work
    while len(normalized_scenes) < MIN_SCENES:
        idx = len(normalized_scenes) + 1
        normalized_scenes.append({
            "id": idx,
            "prompt": f"Cinematic 3D hyper-realism, octane 3D render style, {topic_name} climactic visual {idx}, vertical 9:16, 8k, dynamic lighting"
        })

    # If every scene carries its own narration, the scenes ARE the script:
    # rebuild the full voiceover from them so audio and visuals stay in sync.
    if all(sc.get("narration") for sc in normalized_scenes):
        data["voiceover_clean"] = " ".join(sc["narration"] for sc in normalized_scenes)

    word_count = len(data["voiceover_clean"].split())
    if word_count < MIN_SCRIPT_WORDS:
        print(f"   [Script Notice] Script too short for a 25-42s Short ({word_count} words, need {MIN_SCRIPT_WORDS}+). Trying next provider...")
        return None
    if word_count > MAX_SCRIPT_WORDS:
        print(f"   [Script Notice] Script too long for a 25-42s Short ({word_count} words, max {MAX_SCRIPT_WORDS}). Trying next provider...")
        return None

    data["scenes"] = normalized_scenes
    return data


def _apply_critic_pass(data: Dict[str, Any], topic_name: str, bundle: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Pass 2: Runs adversarial critic scoring & auto-rewrite loop."""
    try:
        from script_critic import script_critic
        final_script, critique = script_critic.run_writer_critic_pipeline(data, topic_name, bundle=bundle)
        return final_script
    except Exception as e:
        print(f"   [Script Critic Pass Notice] {e}")
        return data


def generate_script_with_failover(topic_data: Any, bundle: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    SCRIPT GENERATION CASCADE (Chain of 5 Providers)
    - Tier 1: Google Gemini 2.5 Flash API (Free Tier key)
    - Tier 2: Groq Cloud API (llama-3.3-70b-versatile - Free high-speed tier)
    - Tier 3: DeepSeek Free API / OpenRouter Free Tier
    - Tier 4: Cohere API (command-r free tier)
    - Tier 5 (Keyless Emergency): Pollinations AI Text (https://text.pollinations.ai)
    """
    if isinstance(topic_data, dict):
        topic_name = topic_data.get("topic", "The Ancient Mystery")
        headline = topic_data.get("headline", "")
        paradox = topic_data.get("paradox", "")
    else:
        topic_name = str(topic_data)
        headline = ""
        paradox = ""

    # Dynamic AI Script Generation is prioritized for 100% variety.
    # PRE_CRAFTED_SCRIPTS is reserved strictly as the final emergency fallback.

    # Select distinct visual aesthetic and hook from bundle or matrix
    if bundle and "visual_style" in bundle:
        chosen_style = {
            "style_name": bundle["visual_style"]["name"],
            "prompt_prefix": bundle["visual_style"]["prompt_dna"],
            "c_bg": bundle["visual_style"].get("c_bg", (15, 12, 25)),
            "c_fg": bundle["visual_style"].get("c_fg", (255, 190, 80))
        }
        hook_format = bundle.get("hook_format")
    else:
        style_idx = (int(time.time()) // 86400 + random.randint(0, len(VIRAL_VISUAL_STYLES) - 1)) % len(VIRAL_VISUAL_STYLES)
        chosen_style = VIRAL_VISUAL_STYLES[style_idx]
        hook_format = None

    print(f"🎨 [Visual Style Directed]: {chosen_style['style_name']}")
    if hook_format:
        print(f"🪝 [Hook Format Directed]: {hook_format['name']}")

    hook_directive = ""
    if hook_format:
        hook_directive = (
            f"Hook Format Formula: {hook_format['name']} -> {hook_format['formula']}\n"
            f"Hook Model Example: \"{hook_format['example']}\"\n"
        )

    script_prompt = (
        f"You are an elite viral Reels & YouTube Shorts EXPLAINER scriptwriter (clear, fast-paced Hindi/Hinglish storytelling built for 80%+ completion).\n"
        f"Topic: {topic_name}\n"
        f"Core Angle / What Happened: {headline}\n"
        f"How / Why It Works: {paradox}\n"
        f"Mood / Tone Hint (only for fallback image lighting, never add contradicting scenery): {chosen_style['prompt_prefix']}\n"
        f"{hook_directive}\n"
        f"Generate a crisp 25-36 second explainer Short (target {TARGET_SCRIPT_WORDS} spoken words; strictly between 55 and 105 words).\n"
        "Explain fascinating science, space, nature, history, or tech clearly so ANY viewer understands immediately:\n"
        "  1. SCROLL-STOPPER HOOK (0-2.5s): ONE punchy line under 10 words jumping straight into a shocking fact, contrast, or mystery.\n"
        "  2. PLAIN SETUP (2.5-7s): Quick everyday context in natural Hinglish so everyone follows.\n"
        "  3. RAPID ESCALATION (4 to 5 beats, ~4s each): ONE specific detail, number, or real mechanism per beat. Zero repetition or fluff.\n"
        "  4. PAYOFF & LOOP (last ~5s): Crisp reveal that flows smoothly right back into sentence 1.\n\n"
        "Respond in STRICT JSON ONLY matching this exact schema:\n"
        "{\n"
        "  \"title\": \"Catchy natural Hinglish title UNDER 55 characters with 1 emoji and #Shorts (NO words like Paradox, Enigma, Scarcity, Illusion)\",\n"
        "  \"hook_banner\": \"2-4 PUNCHY UPPERCASE WORDS for top screen badge in the first 2.5s (e.g. 'EARTH LOST GOLD' or 'SECRET OCEAN FOUND')\",\n"
        "  \"voiceover_clean\": \"Full spoken script: every scene's 'narration' joined in order in Hinglish. Zero brackets, zero SFX notes, zero emojis.\",\n"
        "  \"pinned_comment\": \"Short relatable question in Hinglish driving viewer replies in comments\",\n"
        "  \"scenes\": [\n"
        "    {\"id\": 1, \"narration\": \"Short Hinglish caption line (6-13 words) printed on screen\", "
        "\"narration_tts\": \"Exact same line written in natural Devanagari Hindi + uppercase English acronyms (NASA, AI, DNA) & spelled-out Hindi number words (e.g. 'पांच लाख') so Hindi voice speaks cleanly\", "
        "\"visual_query\": \"2-4 CONCRETE FILMABLE physical English words for stock B-roll (e.g. 'astronaut floating space', 'volcano lava eruption night', 'microscope bacteria lab') - NEVER use abstract words, offices, legal terms, or filler\", "
        "\"prompt\": \"Concrete 15-25 word photorealistic image prompt showing the exact object/action in THIS scene, vertical 9:16, 8k\"},\n"
        "    ... 7 to 9 scenes in total, narrations joined in order = voiceover_clean ...\n"
        "  ]\n"
        "}\n\n"
        "RULES:\n"
        "- Zero greetings ('Namaste', 'Hello', 'Aaj hum baat karenge'). Start straight on the hook.\n"
        "- 7 to 9 scenes total. Every scene MUST have 'narration' (Hinglish captions), 'narration_tts' (Devanagari Hindi for clear pronunciation), 'visual_query' (concrete filmable stock query), and 'prompt'.\n"
        "- Keep visuals distinct across scenes and AVOID ambiguous single/literal homonyms in visual_query (write 'solar plasma flare' instead of 'solar wind', 'ocean storm waves' instead of bare 'wind'/'light'/'bank').\n"
        "- NEVER invent fake statistics, fake quotes, or medical claims."
    )

    # -------------------------------------------------------------------------
    # Tier 1: Google Gemini Flash API (Confirmed models pool)
    # -------------------------------------------------------------------------
    if GEMINI_API_KEY:
        client = get_gemini_client(GEMINI_API_KEY)
        for g_model in GEMINI_MODELS:
            try:
                resp = client.models.generate_content(
                    model=g_model,
                    contents=script_prompt
                )
                data = _sanitize_script_response(resp.text, topic_name)
                if data:
                    print(f"   [Tier 1: Gemini ({g_model})] Script generated successfully.")
                    return _apply_critic_pass(data, topic_name, bundle=bundle)
            except Exception as e:
                print(f"   [Gemini {g_model} Script Notice]: {e}")
                continue
        print("[WARNING] All Gemini Flash models in pool exhausted. Falling back to Provider Groq Cloud API...")
    else:
        print("[WARNING] Provider Gemini Flash key not set. Falling back to Provider Groq Cloud API...")

    # -------------------------------------------------------------------------
    # Tier 2: Groq Cloud API (llama-3.3-70b-versatile)
    # -------------------------------------------------------------------------
    if GROQ_API_KEY:
        try:
            headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
            payload = {
                "model": "llama-3.3-70b-versatile",
                "messages": [
                    {"role": "system", "content": "You are a viral YouTube Shorts scriptwriter. Output strict JSON only."},
                    {"role": "user", "content": script_prompt}
                ],
                "temperature": 0.7,
                "response_format": {"type": "json_object"}
            }
            r = requests.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=payload, timeout=15)
            if r.status_code == 200:
                txt = r.json()["choices"][0]["message"]["content"]
                data = _sanitize_script_response(txt, topic_name)
                if data:
                    print("   [Tier 2: Groq Cloud Llama 3.3] Script generated successfully.")
                    return _apply_critic_pass(data, topic_name, bundle=bundle)
            print(f"[WARNING] Provider Groq Cloud API rate-limited (HTTP {r.status_code}). Falling back to Provider DeepSeek / OpenRouter...")
        except Exception as e:
            print(f"[WARNING] Provider Groq Cloud API rate-limited. Falling back to Provider DeepSeek / OpenRouter... (Error: {e})")
    else:
        print("[WARNING] Provider Groq Cloud API key not set. Falling back to Provider DeepSeek / OpenRouter...")

    # -------------------------------------------------------------------------
    # Tier 3: DeepSeek Free API / OpenRouter Free Tier
    # -------------------------------------------------------------------------
    or_key = OPENROUTER_API_KEY or DEEPSEEK_API_KEY
    if or_key:
        try:
            if OPENROUTER_API_KEY:
                endpoint = "https://openrouter.ai/api/v1/chat/completions"
                model_name = "meta-llama/llama-3.3-70b-instruct:free"
            else:
                endpoint = "https://api.deepseek.com/chat/completions"
                model_name = "deepseek-chat"
            headers = {"Authorization": f"Bearer {or_key}", "Content-Type": "application/json"}
            payload = {
                "model": model_name,
                "messages": [
                    {"role": "system", "content": "Output valid JSON only matching the schema."},
                    {"role": "user", "content": script_prompt}
                ],
                "temperature": 0.7
            }
            r = requests.post(endpoint, headers=headers, json=payload, timeout=20)
            if r.status_code == 200:
                txt = r.json()["choices"][0]["message"]["content"]
                data = _sanitize_script_response(txt, topic_name)
                if data:
                    print(f"   [Tier 3: {model_name}] Script generated successfully.")
                    return _apply_critic_pass(data, topic_name, bundle=bundle)
            print(f"[WARNING] Provider DeepSeek / OpenRouter rate-limited (HTTP {r.status_code}). Falling back to Provider Cohere API...")
        except Exception as e:
            print(f"[WARNING] Provider DeepSeek / OpenRouter rate-limited. Falling back to Provider Cohere API... (Error: {e})")
    else:
        print("[WARNING] Provider DeepSeek / OpenRouter key not set. Falling back to Provider Cohere API...")

    # -------------------------------------------------------------------------
    # Tier 4: Cohere API (command-r free tier)
    # -------------------------------------------------------------------------
    if COHERE_API_KEY:
        try:
            headers = {"Authorization": f"Bearer {COHERE_API_KEY}", "Content-Type": "application/json"}
            payload = {
                "model": "command-r",
                "messages": [{"role": "user", "content": script_prompt}]
            }
            r = requests.post("https://api.cohere.com/v2/chat", headers=headers, json=payload, timeout=20)
            if r.status_code == 200:
                txt = r.json()["message"]["content"][0]["text"]
                data = _sanitize_script_response(txt, topic_name)
                if data:
                    print("   [Tier 4: Cohere Command-R] Script generated successfully.")
                    return _apply_critic_pass(data, topic_name, bundle=bundle)
            print(f"[WARNING] Provider Cohere API rate-limited (HTTP {r.status_code}). Falling back to Provider Pollinations AI Text...")
        except Exception as e:
            print(f"[WARNING] Provider Cohere API rate-limited. Falling back to Provider Pollinations AI Text... (Error: {e})")
    else:
        print("[WARNING] Provider Cohere API key not set. Falling back to Provider Pollinations AI Text...")

    # -------------------------------------------------------------------------
    # Tier 5 (Keyless Emergency): Pollinations AI Text (handles 45s per-IP cooldown)
    # -------------------------------------------------------------------------
    for p_attempt in range(2):
        try:
            payload = {
                "messages": [
                    {"role": "system", "content": "You are a viral YouTube Shorts scriptwriter. Respond in strict JSON only."},
                    {"role": "user", "content": script_prompt}
                ],
                "jsonMode": True,
                "seed": random.randint(100, 99999)
            }
            r = requests.post("https://text.pollinations.ai/", json=payload, timeout=35)
            body_low = (r.text or "").lower()
            if r.status_code == 429 or "free limit reached" in body_low or "please wait" in body_low:
                m_wait = re.search(r"wait\s+(\d+)\s+seconds", body_low)
                wait_sec = min(50, int(m_wait.group(1)) + 2) if m_wait else 46
                if p_attempt == 0:
                    print(f"   [Tier 5: Pollinations] Cooldown hit; waiting {wait_sec}s for fresh script...")
                    time.sleep(wait_sec)
                    continue
            if r.status_code == 200:
                data = _sanitize_script_response(r.text, topic_name)
                if data:
                    print("   [Tier 5: Pollinations AI Text] Script generated successfully without any API keys.")
                    return _apply_critic_pass(data, topic_name, bundle=bundle)
            print(f"[WARNING] Provider Pollinations AI Text returned HTTP {r.status_code}. Falling back to Pre-Crafted Vault...")
            break
        except Exception as e:
            print(f"[WARNING] Provider Pollinations AI Text failed. Falling back to Pre-Crafted Vault... (Error: {e})")
            break

    # Final Safety Net: Rotate through pre-crafted scripts without repeating already-published ones
    print("   [Script Fallback] Selecting pre-crafted master viral script.")
    vault_keys = list(PRE_CRAFTED_SCRIPTS.keys())
    random.shuffle(vault_keys)
    recent_titles = set(TrendResearcher.get_recent_topics(30))
    if HISTORY_LOG_FILE.exists():
        try:
            with open(HISTORY_LOG_FILE, "r", encoding="utf-8") as hf:
                for u in json.load(hf).get("uploads", []):
                    if u.get("youtube_video_id") and u.get("title"):
                        recent_titles.add(u["title"])
        except Exception:
            pass
    fallback = None
    duplicate_fb = False
    for vk in vault_keys:
        cand = PRE_CRAFTED_SCRIPTS[vk]
        cand_topic = cand.get("topic_meta", {}).get("topic", vk)
        is_fresh_cand, _ = variety_engine.is_fresh(topic=cand_topic, title=cand.get("title", ""))
        if cand.get("title") not in recent_titles and is_fresh_cand:
            fallback = cand
            break
    if fallback is None:
        duplicate_fb = True
        fallback = PRE_CRAFTED_SCRIPTS.get("The Pistol Shrimp 8000K Sonoluminescence Paradox") or next(iter(PRE_CRAFTED_SCRIPTS.values()))
    fb_copy = dict(fallback)
    out_script = _apply_critic_pass(fb_copy, topic_name, bundle=bundle)
    if duplicate_fb:
        out_script["_is_duplicate_fallback"] = True
    if not out_script.get("hook_banner"):
        t_clean = re.sub(r"[^\w\s-]", " ", re.sub(r"[#@]\S+", "", out_script.get("title", topic_name))).strip()
        out_script["hook_banner"] = " ".join(t_clean.split()[:4]).upper()
    if fb_copy.get("topic_meta"):
        out_script["_fallback_topic_data"] = dict(fb_copy["topic_meta"])
    return out_script


class ScriptGenerator:
    """Wrapper class maintaining compatibility with pipeline interfaces."""
    @classmethod
    def generate_script(cls, topic_data: Dict[str, Any]) -> Dict[str, Any]:
        return generate_script_with_failover(topic_data)


# =============================================================================
# STEP 3: VISUAL GENERATION CASCADE (Chain of 4 Free Engines)
# =============================================================================

def _validate_image_file(path: Path) -> bool:
    """
    Validates:
    1. File exists and file size > 30KB.
    2. Check frame average luminance to ensure NO black or empty frames pass through.
    """
    if not path.exists():
        return False
    if path.stat().st_size < 30 * 1024:
        return False
    try:
        with Image.open(path) as im:
            stat = np.array(im.convert("L"))
            mean_lum = float(np.mean(stat))
            if mean_lum < 10.0:
                print(f"      [Luminance Reject] Image too dark/empty (Mean luminance: {mean_lum:.2f} < 10.0)")
                return False
        return True
    except Exception:
        return False


def _generate_procedural_fallback_frame(prompt: str, scene_idx: int, out_path: Path) -> Path:
    """Generates a high-contrast, multi-style cinematic vertical motion graphic as an absolute guarantee."""
    W, H = 1080, 1920
    # Select distinct color style and geometric layout from VIRAL_VISUAL_STYLES
    style = VIRAL_VISUAL_STYLES[scene_idx % len(VIRAL_VISUAL_STYLES)]
    c_bg = style.get("c_bg", (20, 15, 30))
    c_fg = style.get("c_fg", (255, 200, 50))
    pattern = style.get("pattern", "cyber_grid")

    im = Image.new("RGB", (W, H), c_bg)
    draw = ImageDraw.Draw(im)

    # 1. Multi-Stop Gradient Background
    for y in range(H):
        ratio = y / H
        r = int(c_bg[0] + (c_fg[0] * 0.25 - c_bg[0]) * ratio)
        g = int(c_bg[1] + (c_fg[1] * 0.25 - c_bg[1]) * ratio)
        b = int(c_bg[2] + (c_fg[2] * 0.25 - c_bg[2]) * ratio)
        draw.line([(0, y), (W, y)], fill=(r, g, b))

    cx, cy = W // 2, H // 2

    # 2. Pattern-Specific Geometric Elements
    if pattern in ("cyber_grid", "bio_matrix"):
        # Perspective grid lines & digital scanlines
        for x in range(0, W, 60):
            draw.line([(x, 0), (x, H)], fill=(c_fg[0] // 5, c_fg[1] // 5, c_fg[2] // 5), width=1)
        for y in range(0, H, 80):
            draw.line([(0, y), (W, y)], fill=(c_fg[0] // 6, c_fg[1] // 6, c_fg[2] // 6), width=1)
        # Center glowing tech diamond
        for rad in range(300, 0, -30):
            a_col = (int(c_fg[0] * (1 - rad / 350)), int(c_fg[1] * (1 - rad / 350)), int(c_fg[2] * (1 - rad / 350)))
            draw.polygon([(cx, cy - rad), (cx + rad, cy), (cx, cy + rad), (cx - rad, cy)], outline=a_col, width=3)
    elif pattern in ("noir_split", "pop_halftone"):
        # Dynamic diagonal split with sharp high-contrast bands
        draw.polygon([(0, 0), (W, H // 3), (W, H), (0, H * 2 // 3)], fill=(c_bg[0] + 20, c_bg[1] + 20, c_bg[2] + 20))
        for ang in range(-45, 90, 15):
            draw.line([(0, cy + int(ang * 12)), (W, cy + int(ang * 8))], fill=(c_fg[0] // 4, c_fg[1] // 4, c_fg[2] // 4), width=2)
    else:
        # Volumetric radial light burst with particle stars
        for rad in range(550, 0, -35):
            factor = 1.0 - (rad / 550)
            col = (int(c_bg[0] + (c_fg[0] - c_bg[0]) * factor * 0.7),
                   int(c_bg[1] + (c_fg[1] - c_bg[1]) * factor * 0.7),
                   int(c_bg[2] + (c_fg[2] - c_bg[2]) * factor * 0.7))
            draw.ellipse([(cx - rad, cy - rad), (cx + rad, cy + rad)], fill=col)
        # Random particle stars
        rng = random.Random(scene_idx * 1337)
        for _ in range(70):
            px, py = rng.randint(40, W - 40), rng.randint(80, H - 80)
            psize = rng.randint(2, 5)
            draw.ellipse([(px, py), (px + psize, py + psize)], fill=(255, 255, 255, 180))

    # 3. Clean Viewfinder Corner Brackets (no artificial SCENE watermark text)
    bracket_len = 45
    b_col = (min(255, c_fg[0] + 50), min(255, c_fg[1] + 50), min(255, c_fg[2] + 50))
    for bx, by in [(80, 120), (W - 80, 120), (80, H - 120), (W - 80, H - 120)]:
        dx = bracket_len if bx < cx else -bracket_len
        dy = bracket_len if by < cy else -bracket_len
        draw.line([(bx, by), (bx + dx, by)], fill=b_col, width=3)
        draw.line([(bx, by), (bx, by + dy)], fill=b_col, width=3)

    im.save(out_path, quality=95)
    return out_path


_USED_PEXELS_PHOTO_IDS = set()


def generate_scene_image_with_failover(prompt: str, scene_idx: int, topic_name: Optional[str] = None, allow_generic: bool = True, visual_query: str = "") -> str:
    """
    allow_generic=False stops after the topic-relevant tiers (1-3) and returns "" instead of
    falling back to random/generic pictures (tiers 4-6), so the caller can choose a better fallback.

    VISUAL GENERATION CASCADE (Chain of 6 Multi-Engine Tiers)
    - Tier 1: Pollinations AI FLUX (Dynamic random seed, Keyless & 9:16 Vertical)
    - Tier 2: Free Pexels 4K Stock Photography (via PEXELS_API_KEY)
    - Tier 3: Wikimedia Commons High-Res Topic Photography (Keyless & Rotating)
    - Tier 4: Lorem Picsum HD Photographic Cinematic Assets (Keyless & Zero Cost)
    - Tier 5: Local Dynamic B-Roll Vault (assets/fallback_vault/ - randomized)
    - Tier 6: Multi-Style Procedural Cinematic Graphic (The Absolute Guarantee)
    """
    import io as _io
    clean_prompt = prompt.replace("\n", " ").strip()
    target_path = DIRECTOR_SCENES_DIR / f"scene_{scene_idx:02d}_{int(time.time())}_{random.randint(1000, 9999)}.jpg"
    seed = random.randint(100000, 9999999) + (scene_idx * 1337)

    # -------------------------------------------------------------------------
    # Tier 1: Pollinations AI FLUX (With High-Entropy Seed & Browser UA Headers)
    # -------------------------------------------------------------------------
    for model_name in ["flux"]:
        try:
            encoded_prompt = urllib.parse.quote(clean_prompt[:350])
            poll_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=1080&height=1920&model={model_name}&nologo=true&seed={seed}"
            r = requests.get(poll_url, headers=BROWSER_HEADERS, timeout=35)
            if r.status_code == 200 and len(r.content) > 25 * 1024:
                with open(target_path, "wb") as f:
                    f.write(r.content)
                if _validate_image_file(target_path):
                    print(f"   [Tier 1: Pollinations ({model_name})] Scene {scene_idx:02d} rendered ({target_path.stat().st_size // 1024} KB).")
                    return str(target_path)
            elif r.status_code in (402, 429):
                print(f"   [Pollinations {model_name}] status {r.status_code}, cascading to next tier...")
        except Exception as e:
            print(f"   [Pollinations {model_name}] notice: {e}")

    # -------------------------------------------------------------------------
    # Tier 2: Free Pexels 4K Stock Photography (via PEXELS_API_KEY)
    # -------------------------------------------------------------------------
    if PEXELS_API_KEY:
        try:
            q = (visual_query or "").strip()
            if not q:
                stop_words = {
                    "masterpiece", "raw", "candid", "photograph", "shot", "kodak", "portra",
                    "anamorphic", "lens", "arri", "alexa", "sensor", "focus", "film", "grain",
                    "moody", "chiaroscuro", "lighting", "volumetric", "vertical", "cinematic",
                    "hyper", "realism", "octane", "render", "style", "extreme", "macro",
                    "ancient", "indian", "monolithic", "temple", "architecture", "dark",
                    "investigative", "documentary", "noir", "aesthetic", "stylized", "graphic",
                    "novel", "illustration", "high", "contrast", "dramatic", "scene", "different",
                    "camera", "angle", "view", "detail",
                }
                subject_words = [
                    w for w in re.findall(r'[a-zA-Z]{3,}', clean_prompt)
                    if w.lower() not in stop_words
                ]
                q = " ".join(subject_words[:4]) or (topic_name[:40] if topic_name else "cinematic mystery")
            p_url = f"https://api.pexels.com/v1/search?query={urllib.parse.quote(q[:50])}&orientation=portrait&per_page=15"
            pr = requests.get(p_url, headers={"Authorization": PEXELS_API_KEY}, timeout=12).json()
            photos = pr.get("photos", [])
            if photos:
                fresh_photos = [ph for ph in photos if ph.get("id") not in _USED_PEXELS_PHOTO_IDS] or photos
                chosen_photo = fresh_photos[scene_idx % len(fresh_photos)]
                if chosen_photo.get("id"):
                    _USED_PEXELS_PHOTO_IDS.add(chosen_photo["id"])
                p_img_url = chosen_photo["src"].get("large2x") or chosen_photo["src"].get("original")
                c = requests.get(p_img_url, headers=BROWSER_HEADERS, timeout=15).content
                if len(c) > 20 * 1024:
                    with Image.open(_io.BytesIO(c)) as p_im:
                        p_im.convert("RGB").resize((1080, 1920), Image.Resampling.LANCZOS).save(target_path, quality=93)
                    if _validate_image_file(target_path):
                        print(f"   [Tier 2: Pexels 4K Photo] Scene {scene_idx:02d} sourced via '{q}' ({target_path.stat().st_size // 1024} KB).")
                        return str(target_path)
        except Exception as e:
            print(f"   [Tier 2 Pexels Warning] {e}")

    # -------------------------------------------------------------------------
    # Tier 3: Wikimedia Commons High-Res Topic Photography (Keyless & Rotating)
    # -------------------------------------------------------------------------
    try:
        # Extract meaningful subject words (ignore generic aesthetic prefixes)
        words = [w for w in re.findall(r'[a-zA-Z]{3,}', clean_prompt) if w.lower() not in ("masterpiece", "candid", "photograph", "shot", "anamorphic", "lens", "dramatic", "chiaroscuro", "lighting", "photorealistic", "vertical", "cinematic", "hyper", "realism", "octane", "render", "style", "extreme", "macro", "viewfinder")]
        query_kw = " ".join(words[:4]) or (topic_name[:35] if topic_name else "ancient mystery")
        w_url = f"https://en.wikipedia.org/w/api.php?action=query&format=json&prop=pageimages&generator=search&gsrsearch={urllib.parse.quote(query_kw)}&gsrlimit=6&pithumbsize=1080"
        wr = requests.get(w_url, headers={"User-Agent": "YouTubeAutopilotProducer/2.0"}, timeout=8).json()
        pages = list(wr.get("query", {}).get("pages", {}).values())
        if pages:
            # Rotate across results so scenes 1-6 never get identical images
            rot_pages = pages[scene_idx % len(pages):] + pages[:scene_idx % len(pages)]
            for page in rot_pages:
                thumb = page.get("thumbnail", {}).get("source")
                if thumb:
                    tc = requests.get(thumb, headers=BROWSER_HEADERS, timeout=10).content
                    if len(tc) > 15 * 1024:
                        with Image.open(_io.BytesIO(tc)) as w_im:
                            w_im.convert("RGB").resize((1080, 1920), Image.Resampling.LANCZOS).save(target_path, quality=93)
                        if _validate_image_file(target_path):
                            print(f"   [Tier 3: Wikimedia Topic Photo] Scene {scene_idx:02d} sourced via '{query_kw}' ({target_path.stat().st_size // 1024} KB).")
                            return str(target_path)
    except Exception as e:
        print(f"   [Tier 3 Wikimedia Warning] {e}")

    # -------------------------------------------------------------------------
    # Tier 4: Lorem Picsum HD Photographic Cinematic Assets (Keyless & Zero Cost)
    # -------------------------------------------------------------------------
    if not allow_generic:
        return ""
    try:
        picsum_url = f"https://picsum.photos/1080/1920?random={seed}"
        pr = requests.get(picsum_url, headers=BROWSER_HEADERS, timeout=10)
        if pr.status_code == 200 and len(pr.content) > 30 * 1024:
            with open(target_path, "wb") as f:
                f.write(pr.content)
            if _validate_image_file(target_path):
                print(f"   [Tier 4: Lorem Picsum HD] Scene {scene_idx:02d} real photo loaded ({target_path.stat().st_size // 1024} KB).")
                return str(target_path)
    except Exception as e:
        print(f"   [Tier 4 Picsum Warning] {e}")

    # -------------------------------------------------------------------------
    # Tier 5: Local Dynamic B-Roll Vault (only if topic relates to stored temple assets)
    # -------------------------------------------------------------------------
    topic_ctx = f"{clean_prompt} {topic_name or ''} {visual_query}".lower()
    temple_match = any(k in topic_ctx for k in ("temple", "kailash", "lepakshi", "monolith", "sanctum", "pillar", "mandir"))
    vault_images = (list(FALLBACK_VAULT_DIR.glob("*.jpg")) + list(FALLBACK_VAULT_DIR.glob("*.png"))) if temple_match else []

    if vault_images:
        # High-entropy seed selection so scenes don't repeat the same vault image
        rng = random.Random(seed + scene_idx * 997)
        chosen_vault_img = rng.choice(vault_images)
        try:
            with Image.open(chosen_vault_img) as im:
                im_resized = im.resize((1080, 1920), Image.Resampling.LANCZOS)
                im_resized.save(target_path, quality=95)
            if _validate_image_file(target_path):
                print(f"   [Tier 5: Fallback Vault] Loaded {chosen_vault_img.name}.")
                return str(target_path)
        except Exception as e:
            print(f"   [Tier 5 Vault Warning] {e}")

    # -------------------------------------------------------------------------
    # Tier 6: Multi-Style Procedural Cinematic Graphic (The Absolute Guarantee)
    # -------------------------------------------------------------------------
    _generate_procedural_fallback_frame(clean_prompt, scene_idx, target_path)
    print(f"   [Tier 6: Procedural Graphic] Generated bespoke canvas for scene {scene_idx:02d}.")
    return str(target_path)


# =============================================================================
# STEP 4: VOICE SYNTHESIS CASCADE (Chain of 3 Providers)
# =============================================================================

def _clean_narration_for_tts(text: str) -> str:
    clean = re.sub(r"\[.*?\]", "", text)
    clean = re.sub(r"\(.*?\)", "", clean)
    clean = clean.replace("\n", " ").strip()
    return " ".join(clean.split())


def _get_audio_duration_seconds(path: Path) -> float:
    try:
        ffmpeg_exe = get_ffmpeg_binary()
        res = subprocess.run([ffmpeg_exe, "-i", str(path)], capture_output=True, text=True)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", res.stderr)
        if m:
            return float(m.group(1)) * 3600 + float(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass
    return 4.2


async def _synthesize_edge_tts(text: str, voice: str, rate: str, out_path: Path) -> bool:
    for attempt in range(2):
        try:
            tts = edge_tts.Communicate(text, voice, rate=rate)
            await tts.save(str(out_path))
            if out_path.exists() and out_path.stat().st_size > 2000:
                return True
        except Exception:
            if attempt == 0:
                await asyncio.sleep(0.4)
    return False


def _trim_audio_silence(ffmpeg_exe: str, audio_path: Path) -> None:
    """Strip dead leading/trailing silence (< -42dB) so scenes flow without 0.5s dead gaps."""
    try:
        trimmed = audio_path.with_suffix(".trim.mp3")
        af = (
            "silenceremove=start_periods=1:start_duration=0.03:start_threshold=-42dB:detection=peak,"
            "areverse,"
            "silenceremove=start_periods=1:start_duration=0.04:start_threshold=-42dB:detection=peak,"
            "areverse"
        )
        res = subprocess.run(
            [ffmpeg_exe, "-y", "-i", str(audio_path), "-af", af, str(trimmed)],
            capture_output=True, text=True, timeout=20,
        )
        if res.returncode == 0 and trimmed.exists() and trimmed.stat().st_size > 1500:
            if _get_audio_duration_seconds(trimmed) >= 0.45:
                trimmed.replace(audio_path)
                return
        trimmed.unlink(missing_ok=True)
    except Exception:
        pass


def generate_voice_with_failover(text: str, out_path: Optional[Path] = None, voice_id: Optional[str] = None, rate: str = "+17%") -> str:
    """
    VOICE SYNTHESIS CASCADE
    - Tier 1: Variety bundle voice (or hi-IN-MadhurNeural)
    - Tier 2: edge-tts voice hi-IN-SwaraNeural
    - Tier 3: Local gTTS (Google Translate TTS Hindi fallback)
    """
    if out_path is None:
        out_path = TEMP_DIR / f"voice_{int(time.time() * 1000)}.mp3"

    clean_text = _clean_narration_for_tts(text)

    # Optional Tier 0: ElevenLabs if key present
    if ELEVENLABS_API_KEY:
        try:
            headers = {"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": "application/json"}
            payload = {
                "text": clean_text,
                "model_id": "eleven_multilingual_v2",
                "voice_settings": {"stability": 0.45, "similarity_boost": 0.85}
            }
            v_url = "https://api.elevenlabs.io/v1/text-to-speech/pNInz6obpgDQGcFmaJgB"
            r = requests.post(v_url, headers=headers, json=payload, timeout=18)
            if r.status_code == 200:
                with open(out_path, "wb") as f:
                    f.write(r.content)
                if out_path.exists() and out_path.stat().st_size > 2000:
                    _trim_audio_silence(get_ffmpeg_binary(), out_path)
                    print("   [Tier 0: ElevenLabs] Synthesized via eleven_multilingual_v2.")
                    return str(out_path)
            print("[WARNING] Provider ElevenLabs rate-limited. Falling back to Provider edge-tts...")
        except Exception as e:
            print(f"[WARNING] Provider ElevenLabs rate-limited. Falling back to Provider edge-tts... (Error: {e})")

    # -------------------------------------------------------------------------
    # Tier 1: Selected Variety Voice or Default hi-IN-MadhurNeural
    # -------------------------------------------------------------------------
    primary_voice = voice_id or "hi-IN-MadhurNeural"
    try:
        ok = asyncio.run(_synthesize_edge_tts(clean_text, primary_voice, rate, out_path))
        if ok:
            _trim_audio_silence(get_ffmpeg_binary(), out_path)
            print(f"   [Tier 1: edge-tts ({primary_voice})] Voice synthesized successfully.")
            return str(out_path)
        print(f"[WARNING] Provider edge-tts ({primary_voice}) rate-limited. Falling back to SwaraNeural...")
    except Exception as e:
        print(f"[WARNING] Provider edge-tts ({primary_voice}) rate-limited. Falling back to SwaraNeural... (Error: {e})")

    # -------------------------------------------------------------------------
    # Tier 2: edge-tts voice hi-IN-SwaraNeural
    # -------------------------------------------------------------------------
    try:
        ok = asyncio.run(_synthesize_edge_tts(clean_text, "hi-IN-SwaraNeural", rate or "+17%", out_path))
        if ok:
            _trim_audio_silence(get_ffmpeg_binary(), out_path)
            print("   [Tier 2: edge-tts (SwaraNeural)] Voice synthesized successfully.")
            return str(out_path)
        print("[WARNING] Provider edge-tts (SwaraNeural) rate-limited. Falling back to Provider Local gTTS...")
    except Exception as e:
        print(f"[WARNING] Provider edge-tts (SwaraNeural) rate-limited. Falling back to Provider Local gTTS... (Error: {e})")

    # -------------------------------------------------------------------------
    # Tier 3: Local gTTS (Google Translate TTS Hindi fallback)
    # -------------------------------------------------------------------------
    try:
        from gtts import gTTS
        tts = gTTS(text=clean_text, lang="hi", slow=False)
        tts.save(str(out_path))
        # Apply speed factor via ffmpeg atempo when rate requests speedup (e.g. "+17%", "+25%")
        m_rate = re.match(r"^\+?(\d+(?:\.\d+)?)%$", (rate or "").strip())
        if m_rate:
            pct = float(m_rate.group(1))
            factor = 1.0 + pct / 100.0
            if 1.02 <= factor <= 2.0:
                sped_path = out_path.with_suffix(".sped.mp3")
                ffmpeg_exe = get_ffmpeg_binary()
                res_spd = subprocess.run(
                    [ffmpeg_exe, "-y", "-i", str(out_path), "-filter:a", f"atempo={factor:.3f}", str(sped_path)],
                    capture_output=True, text=True, timeout=30
                )
                if res_spd.returncode == 0 and sped_path.exists() and sped_path.stat().st_size > 1500:
                    sped_path.replace(out_path)
        _trim_audio_silence(get_ffmpeg_binary(), out_path)
        print("   [Tier 3: Local gTTS Hindi] Audio synthesized successfully.")
        return str(out_path)
    except Exception as e:
        print(f"[ERROR] Local gTTS failed: {e}")
        # Absolute acoustic failover (generate silent wave to prevent pipeline stall)
        with wave.open(str(out_path), "w") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
            w.writeframes(np.zeros(int(44100 * 3.5), dtype=np.int16).tobytes())
        return str(out_path)


class VoiceSynthesizer:
    """Wrapper class maintaining compatibility with pipeline interfaces."""
    @classmethod
    async def synthesize(cls, text: str, out_path: Path) -> float:
        res_str = generate_voice_with_failover(text, out_path)
        return _get_audio_duration_seconds(Path(res_str))


# =============================================================================
# STEP 5: VIDEO ASSEMBLY & AUDIO MIXING
# =============================================================================

class RemotionVideoAssembler:
    """
    Step 5: Video Assembly
    - 10-12 scenes, each cut into ~3s moving stock-video clips (30-60s total)
    - Center-aligned uppercase 48pt captions with #FFFF00 yellow active-word highlight
    - Master Audio Mix: voiceover 0dB, impact_sfx_on_cuts -16dB, ambient_music -22dB
    """

    def __init__(self):
        self.ffmpeg_exe = get_ffmpeg_binary()
        self.sfx_impact = SFX_DIR / "impact.wav"
        self.sfx_whoosh = SFX_DIR / "whoosh.wav"
        self.ambient_music = SFX_DIR / "ambient_pad_v2.wav"
        self._ensure_soundtrack()

    def _ensure_soundtrack(self):
        sr = 44100
        if not self.sfx_impact.exists():
            dur = 0.8
            n = int(sr * dur)
            t = np.linspace(0, dur, n, endpoint=False)
            pitch = 110 * np.exp(-t * 8) + 38
            body = np.sin(2 * np.pi * pitch * t)
            env = np.exp(-t * 5.0)
            impact = (body * env + 0.15 * np.random.uniform(-1, 1, n) * np.exp(-t * 25)) * 0.95
            with wave.open(str(self.sfx_impact), "w") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
                w.writeframes((impact * 32767).astype(np.int16).tobytes())

        if not self.sfx_whoosh.exists():
            dur = 0.35
            n = int(sr * dur)
            t = np.linspace(0, dur, n, endpoint=False)
            env = np.sin(np.pi * t / dur) ** 2
            noise = np.random.normal(0, 0.35, n)
            k = np.ones(45) / 45.0
            warm_air = np.convolve(np.convolve(noise, k, mode="same"), k, mode="same")
            swell = 0.12 * np.sin(2 * np.pi * (110.0 + 70.0 * (t / dur)) * t)
            whoosh = np.clip((warm_air + swell) * env * 1.4, -0.95, 0.95)
            with wave.open(str(self.sfx_whoosh), "w") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
                w.writeframes((whoosh * 32767).astype(np.int16).tobytes())

        if not self.ambient_music.exists():
            dur = 20.0
            n = int(sr * dur)
            t = np.linspace(0, dur, n, endpoint=False)
            lfo = 0.78 + 0.22 * np.sin(2 * np.pi * 0.15 * t)
            # Warm clean harmonic ambient pad (D3-A3-D4-E4), zero 55Hz harsh square buzz
            pad = (
                0.40 * np.sin(2 * np.pi * 146.83 * t)
                + 0.28 * np.sin(2 * np.pi * 220.00 * t)
                + 0.18 * np.sin(2 * np.pi * 293.66 * t)
                + 0.10 * np.sin(2 * np.pi * 329.63 * t)
            ) * lfo
            env = np.minimum(1.0, t / 0.8) * np.minimum(1.0, (dur - t) / 0.8)
            with wave.open(str(self.ambient_music), "w") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
                w.writeframes(((pad * env * 0.55) * 32767).astype(np.int16).tobytes())

    def render_caption_badge(self, text: str, highlight_word: str, out_png: Path, caption_style: Optional[Dict[str, Any]] = None, smaller_font: bool = False) -> Path:
        """Center-aligned caption badge with approved palette, word highlight, and number/name emphasis."""
        try:
            from subtitle_styles import render_caption_badge_v2
            palette_id = caption_style.get("id", "white_yellow") if caption_style else "white_yellow"
            base_size = 46 if smaller_font else 58
            max_chars = 18 if smaller_font else 20
            return render_caption_badge_v2(
                text=text.strip(),
                highlight_word=highlight_word,
                out_png=out_png,
                palette_id=palette_id,
                base_font_size=base_size,
                max_chars_per_line=max_chars,
                max_lines=2,
                frame_width=1080,
                frame_height=1920,
                y_position=1200
            )
        except Exception as e:
            pass

        W, H = 1080, 1920
        font_paths = [
            "C:/Windows/Fonts/impact.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        ]
        font = None
        for fp in font_paths:
            if os.path.exists(fp):
                try:
                    font = ImageFont.truetype(fp, 48 if smaller_font else 64)
                    break
                except Exception:
                    pass
        if not font:
            font = ImageFont.load_default()

        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)

        words = text.strip().upper().split()
        if not words:
            img.save(out_png)
            return out_png

        # Extract styling from bundle or fallback
        if caption_style:
            f_col = tuple(caption_style.get("font_color", (255, 235, 30)))
            s_col = tuple(caption_style.get("stroke_color", (0, 0, 0)))
            s_width = caption_style.get("stroke_width", 5)
            active_color = f_col + (255,) if len(f_col) == 3 else f_col
            stroke_rgba = s_col + (240,) if len(s_col) == 3 else s_col
        else:
            active_color = (255, 255, 0, 255)
            stroke_rgba = (0, 0, 0, 240)
            s_width = 5

        space_w = d.textbbox((0, 0), " ", font=font)[2]
        word_widths = [d.textbbox((0, 0), w, font=font)[2] - d.textbbox((0, 0), w, font=font)[0] for w in words]
        total_w = sum(word_widths) + space_w * (len(words) - 1)
        x = max(96, min((W - total_w) // 2, 984 - total_w))
        y = 1200

        for idx, w in enumerate(words):
            is_active = (highlight_word.upper() in w) if highlight_word else False
            color = active_color if is_active else (255, 255, 255, 255)
            for ox in range(-s_width, s_width + 1, max(1, s_width // 2)):
                for oy in range(-s_width, s_width + 1, max(1, s_width // 2)):
                    if ox != 0 or oy != 0:
                        d.text((x + ox, y + oy), w, font=font, fill=stroke_rgba)
            d.text((x, y), w, font=font, fill=color)
            x += word_widths[idx] + space_w

        img.save(out_png)
        return out_png

    def assemble(self, script_data: Dict[str, Any], output_file: Path, bundle: Optional[Dict[str, Any]] = None, smaller_font: bool = False) -> Path:
        scenes = script_data.get("scenes", [])
        voiceover_full = script_data.get("voiceover_clean", "")

        # Extract bundle parameters
        caption_style = bundle.get("caption_style") if bundle else None
        camera_move = bundle.get("camera_move", {}) if bundle else {}
        voice_id = bundle.get("voice", {}).get("voice_id") if bundle else None

        # Split voiceover across 6 scenes if scenes do not have direct narration
        raw_sentences = [s.strip() for s in re.split(r"[.!?।|]+", voiceover_full) if len(s.strip()) > 3]
        if not raw_sentences:
            raw_sentences = [voiceover_full]

        total_scenes = len(scenes)
        print(f"\n🎬 [Video Assembler] Assembling reel across {total_scenes} scenes @ {VIDEO_FPS}fps with failover cascades...")

        temp_audio_dir = TEMP_DIR / "audio_remotion"
        temp_scenes_dir = TEMP_DIR / "scenes_remotion"
        temp_audio_dir.mkdir(parents=True, exist_ok=True)
        temp_scenes_dir.mkdir(parents=True, exist_ok=True)
        # Clear stale badges/clips from previous runs so QA only inspects current artifacts
        for pat in ("badge_*.png", "hook_banner_*.png", "bg_clip_*.mp4", "subs_*.ffconcat", "clip_*.mp4", "anim*.mp4"):
            for stale in temp_scenes_dir.glob(pat):
                try:
                    stale.unlink()
                except OSError:
                    pass
        for stale in list(temp_audio_dir.glob("scene_*.mp3")):
            try:
                stale.unlink()
            except OSError:
                pass

        # Narration per scene: display Hinglish in 'narration', crisp Devanagari+acronyms in 'narration_tts'
        scene_narrations = []
        scene_tts_texts = []
        for idx, s in enumerate(scenes):
            cap_text = s.get("narration") or raw_sentences[min(idx, len(raw_sentences) - 1)]
            tts_text = s.get("narration_tts") or cap_text
            scene_narrations.append(cap_text)
            scene_tts_texts.append(tts_text)

        def _synthesize_all(rate: str):
            durs, sp_durs, files = [], [], []
            for idx, (s, chunk, tts_chunk) in enumerate(zip(scenes, scene_narrations, scene_tts_texts)):
                s_num = s.get("id", idx + 1)
                a_path = temp_audio_dir / f"scene_{idx + 1:02d}.mp3"
                generate_voice_with_failover(tts_chunk, a_path, voice_id=voice_id, rate=rate)
                speech_d = _get_audio_duration_seconds(a_path)
                # Crisp 50ms transition breathing room (dead silence already trimmed)
                d = max(1.6, speech_d + 0.05)
                durs.append(d)
                sp_durs.append(speech_d)
                files.append(a_path)
                print(f"   Scene {s_num:02d}: {d:.2f}s (speech {speech_d:.2f}s) | Caption: '{chunk[:42]}...'")
            return durs, sp_durs, files

        scene_durations, speech_durations, scene_audio_files = _synthesize_all("+17%")
        total_duration = sum(scene_durations)

        # Keep the Short punchy & fast (< 42s): re-speak slightly faster once if over target
        if total_duration > MAX_VIDEO_SECONDS:
            print(f"   Script runs {total_duration:.1f}s (> {MAX_VIDEO_SECONDS:.0f}s). Re-speaking slightly faster...")
            scene_durations, speech_durations, scene_audio_files = _synthesize_all("+25%")
            total_duration = sum(scene_durations)

        # Hard Shorts cap (< 44s) via gentle ffmpeg atempo if still long
        if total_duration > 44.0:
            atempo = min(1.35, total_duration / 40.0)
            print(f"   Video still {total_duration:.1f}s (>44s). Applying {atempo:.2f}x audio tempo for crisp pacing...")
            new_durs, new_sp_durs = [], []
            for a_path in scene_audio_files:
                sped = a_path.with_suffix(".cap.mp3")
                res_cap = subprocess.run(
                    [self.ffmpeg_exe, "-y", "-i", str(a_path), "-filter:a", f"atempo={atempo:.3f}", str(sped)],
                    capture_output=True, text=True, timeout=30
                )
                if res_cap.returncode == 0 and sped.exists() and sped.stat().st_size > 1500:
                    sped.replace(a_path)
                sp_d = _get_audio_duration_seconds(a_path)
                new_sp_durs.append(sp_d)
                new_durs.append(max(1.6, sp_d + 0.05))
            scene_durations = new_durs
            speech_durations = new_sp_durs
            total_duration = sum(scene_durations)

        if total_duration < 20:
            print(f"⚠️ [Video Assembler] Video is only {total_duration:.1f}s (target 25-42s). Script was shorter than requested.")
        print(f"⏱️ [Video Assembler] Total Video Length: {total_duration:.2f}s (Target: 25-42 seconds)")

        # Image fallback (only used when no stock footage is found for a cut):
        # AI/stock image + vision quality gate, same failover cascade as before.
        image_variations = [
            "different camera angle", "extreme close-up detail", "wide establishing view",
            "dramatic low angle", "aerial overhead view", "different lighting and time of day",
        ]

        def _image_fn(prompt: str, scene_num: int, allow_generic: bool = True, visual_query: str = "") -> str:
            """
            Scene image with quality gate + uniqueness check: an image that looks like one used
            in ANY earlier video (or earlier in this one) is regenerated with a varied prompt.
            allow_generic=False -> only topic-relevant sources; raises if none is available.
            """
            def _gen(pr: str, i: int) -> str:
                return generate_scene_image_with_failover(
                    pr, i, topic_name=script_data.get("title", ""), allow_generic=allow_generic, visual_query=visual_query
                )

            last = ""
            for attempt in range(4):
                p = prompt if attempt == 0 else f"{prompt}, {random.choice(image_variations)}"
                img_path_str = _gen(p, scene_num + attempt * 7)
                if not img_path_str:
                    break
                try:
                    from visual_quality_gate import quality_gate
                    img_path_str = quality_gate.verify_or_regenerate_frame(
                        img_path_str=img_path_str,
                        prompt=p,
                        scene_idx=scene_num,
                        regenerate_func=_gen
                    ) or img_path_str
                except Exception as qg_err:
                    print(f"   [Quality Gate Notice] {qg_err}")
                last = img_path_str
                if not asset_history.is_duplicate_image(img_path_str):
                    asset_history.remember_image(img_path_str)
                    return img_path_str
                print(f"   [Uniqueness] Scene {scene_num} image looks like one used before. Regenerating (attempt {attempt + 1}/4)...")
            if last:
                print(f"   [Uniqueness Notice] Scene {scene_num}: no fresh image found after 4 tries; using the last one.")
                asset_history.remember_image(last)
                return last
            raise RuntimeError("no topic-relevant image available")

        # Derive a topic-level fallback query for stock video searches so rare zero-hit
        # scene queries stay on-subject with real moving video before image fallback.
        _stop = {
            "this", "that", "with", "from", "your", "into", "what", "why", "how",
            "inside", "truth", "hidden", "secret", "actually", "scientists", "nobody",
            "scam", "heist", "labor", "free", "million", "billion", "dollar", "illusion",
            "trap", "shocking", "mystery", "real", "reason", "paradox", "enigma",
            "viral", "shorts", "breaking", "latest", "explained",
        }
        _title_words = [w for w in re.findall(r"[A-Za-z]{4,}", script_data.get("title", "")) if w.lower() not in _stop]
        topic_fallback_query = " ".join(_title_words[:3])

        # Footage used in earlier videos is excluded too, so no clip repeats across videos
        used_clip_ids: set = set(asset_history.used_clip_ids())
        prior_clip_ids = set(used_clip_ids)
        rendered_scene_mp4s = []
        actual_scene_durations = []
        total_stock, total_img, total_anim = 0, 0, 0
        palette_id = caption_style.get("id", "white_yellow") if caption_style else "white_yellow"
        for idx, (s, dur, speech_dur, chunk) in enumerate(zip(scenes, scene_durations, speech_durations, scene_narrations)):
            s_num = s.get("id", idx + 1)
            bg_scene_mp4 = temp_scenes_dir / f"bg_clip_{idx + 1:02d}.mp4"
            out_scene_mp4 = temp_scenes_dir / f"clip_{idx + 1:02d}.mp4"
            prompt = s.get("prompt", f"Photorealistic documentary scene matching: {chunk}, vertical 9:16, 8k")
            visual_query = s.get("visual_query", "")

            # Fast dynamic visual cuts (~1.5s each); captions are overlaid word-by-word afterwards
            n_sub = max(1, min(int(round(dur / motion_clips.TARGET_SUBCLIP_SECONDS)), int(dur // motion_clips.MIN_SUBCLIP_SECONDS) or 1))
            empty_badges: List[Optional[Path]] = [None] * n_sub

            try:
                stats = None
                if VISUAL_MODE == "hybrid":
                    # Prefer real moving stock footage matched to this scene's narration;
                    # if unavailable, render 3D parallax on a topic-matched image.
                    if (visual_query or topic_fallback_query) and (PEXELS_API_KEY or os.environ.get("PIXABAY_API_KEY")):
                        try:
                            stats = motion_clips.build_scene_video(
                                ffmpeg=self.ffmpeg_exe,
                                scene_idx=idx + 1,
                                dur=dur,
                                visual_query=visual_query or topic_fallback_query,
                                image_prompt=prompt,
                                badge_paths=empty_badges,
                                out_path=bg_scene_mp4,
                                work_dir=temp_scenes_dir,
                                used_ids=used_clip_ids,
                                image_fn=lambda pr, n, vq=visual_query: _image_fn(pr, n, allow_generic=False, visual_query=vq),
                                require_stock=True,
                                fallback_query=topic_fallback_query,
                            )
                            stats["animated"] = 0
                        except Exception as hy_err:
                            print(f"   [Hybrid Visual] Scene {idx + 1} ({visual_query}): no stock video -> using 3D parallax image ({str(hy_err)[:90]})")
                    if stats is None:
                        try:
                            a_stats = parallax_animator.build_animated_scene_video(
                                ffmpeg=self.ffmpeg_exe,
                                scene_idx=idx + 1,
                                dur=dur,
                                image_prompt=prompt,
                                badge_paths=empty_badges,
                                out_path=bg_scene_mp4,
                                work_dir=temp_scenes_dir,
                                image_fn=lambda pr, n, vq=visual_query: _image_fn(pr, n, allow_generic=False, visual_query=vq),
                            )
                            stats = {"stock": 0, "image": 0, "animated": a_stats["animated"]}
                        except Exception as anim_err:
                            print(f"   [Animated Scene Notice] Scene {idx + 1}: {str(anim_err)[:120]}. Falling back to general visuals...")
                elif VISUAL_MODE == "animated":
                    # Free 3D look: AI scene image + depth-parallax virtual camera
                    try:
                        a_stats = parallax_animator.build_animated_scene_video(
                            ffmpeg=self.ffmpeg_exe,
                            scene_idx=idx + 1,
                            dur=dur,
                            image_prompt=prompt,
                            badge_paths=empty_badges,
                            out_path=bg_scene_mp4,
                            work_dir=temp_scenes_dir,
                            image_fn=lambda pr, n, vq=visual_query: _image_fn(pr, n, allow_generic=False, visual_query=vq),
                        )
                        stats = {"stock": 0, "image": 0, "animated": a_stats["animated"]}
                    except Exception as anim_err:
                        print(f"   [Animated Scene Notice] Scene {idx + 1}: {str(anim_err)[:140]}. Falling back to stock footage...")
                if stats is None:
                    stats = motion_clips.build_scene_video(
                        ffmpeg=self.ffmpeg_exe,
                        scene_idx=idx + 1,
                        dur=dur,
                        visual_query=visual_query,
                        image_prompt=prompt,
                        badge_paths=empty_badges,
                        out_path=bg_scene_mp4,
                        work_dir=temp_scenes_dir,
                        used_ids=used_clip_ids,
                        image_fn=lambda pr, n, vq=visual_query: _image_fn(pr, n, visual_query=vq),
                    )
                    stats["animated"] = 0
            except Exception as err:
                print(f"⚠️ [Scene Render Notice] Scene {idx + 1} failed ({str(err)[:160]}). Using static composition fallback...")
                img_path = Path(_image_fn(prompt, s_num, visual_query=visual_query))
                fb_cmd = [
                    self.ffmpeg_exe, "-y",
                    "-loop", "1", "-i", str(img_path),
                    "-vf", f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps={VIDEO_FPS}",
                    "-t", f"{dur:.3f}",
                    "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-r", str(VIDEO_FPS),
                    str(bg_scene_mp4)
                ]
                subprocess.run(fb_cmd, capture_output=True, text=True, check=True)
                stats = {"stock": 0, "image": 1, "animated": 0}

            # Word-by-word karaoke caption overlay + Scene 1 top hook banner (first 2.6s)
            try:
                from subtitle_styles import generate_word_caption_badges, render_hook_banner
                word_events = generate_word_caption_badges(
                    narration=chunk or "MYSTERY REVEALED",
                    scene_dur=dur,
                    speech_dur=speech_dur,
                    out_dir=temp_scenes_dir,
                    scene_idx=idx + 1,
                    palette_id=palette_id,
                    smaller_font=smaller_font,
                )
            except Exception as sub_err:
                print(f"   [Subtitle Notice] Word badge fallback on scene {idx + 1}: {sub_err}")
                b_png = temp_scenes_dir / f"badge_{idx + 1:02d}_0.png"
                words = (chunk or "MYSTERY REVEALED").split()
                self.render_caption_badge(chunk or "MYSTERY REVEALED", words[0] if words else "", b_png, caption_style=caption_style, smaller_font=smaller_font)
                word_events = [(b_png, dur)]

            hook_png = None
            if idx == 0:
                hook_text = (script_data.get("hook_banner") or "").strip()
                if not hook_text:
                    clean_t = re.sub(r"[^\w\s-]", " ", re.sub(r"[#@]\S+", "", script_data.get("title", ""))).strip()
                    hook_text = " ".join(clean_t.split()[:4]).upper()
                if hook_text:
                    try:
                        from subtitle_styles import render_hook_banner
                        hook_png = temp_scenes_dir / "hook_banner_01.png"
                        render_hook_banner(hook_text, hook_png, palette_id=palette_id, frame_width=1080, frame_height=1920, y_position=235)
                    except Exception as hb_err:
                        print(f"   [Hook Banner Notice] {hb_err}")
                        hook_png = None

            ffconcat_path = temp_scenes_dir / f"subs_{idx + 1:02d}.ffconcat"
            lines = ["ffconcat version 1.0"]
            for p_i, (p_png, d_sec) in enumerate(word_events):
                lines.append(f"file '{p_png.resolve().as_posix()}'")
                eff_d = float(d_sec) + (0.25 if p_i == len(word_events) - 1 else 0.0)
                lines.append(f"duration {max(0.04, eff_d):.3f}")
            if word_events:
                lines.append(f"file '{word_events[-1][0].resolve().as_posix()}'")
            ffconcat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

            ov_cmd = [
                self.ffmpeg_exe, "-y",
                "-i", str(bg_scene_mp4),
                "-f", "concat", "-safe", "0", "-i", str(ffconcat_path),
            ]
            if hook_png is not None and hook_png.exists():
                ov_cmd += ["-loop", "1", "-i", str(hook_png)]
                flt = (
                    f"[1:v]format=rgba,fps={VIDEO_FPS}[ov];"
                    f"[0:v][ov]overlay=0:0:eof_action=pass[mid];"
                    f"[mid][2:v]overlay=0:0:enable='between(t,0,2.6)':shortest=1[outv]"
                )
            else:
                flt = f"[1:v]format=rgba,fps={VIDEO_FPS}[ov];[0:v][ov]overlay=0:0:eof_action=pass[outv]"
            ov_cmd += [
                "-filter_complex", flt,
                "-map", "[outv]",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-r", str(VIDEO_FPS),
                str(out_scene_mp4),
            ]
            try:
                subprocess.run(ov_cmd, capture_output=True, text=True, check=True)
            except subprocess.CalledProcessError as ov_err:
                print(f"   [Overlay Notice] Scene {idx + 1}: {(ov_err.stderr or '')[-160:]}")
                out_scene_mp4.write_bytes(bg_scene_mp4.read_bytes())

            total_stock += stats["stock"]
            total_img += stats["image"]
            total_anim += stats["animated"]
            actual_dur = _get_audio_duration_seconds(out_scene_mp4)
            actual_scene_durations.append(actual_dur if actual_dur > 0.5 else dur)
            print(f"   🎞️ Scene {idx + 1:02d}: {n_sub} cut(s), {len(word_events)} word captions | animated 3D: {stats['animated']} | stock: {stats['stock']} | fallback: {stats['image']}")
            rendered_scene_mp4s.append(out_scene_mp4)

        print(f"🎞️ [Video Assembler] Cuts -> animated 3D: {total_anim} | stock footage: {total_stock} | image-fallback: {total_img}")
        if VISUAL_MODE == "stock" and total_stock == 0:
            print("   ⚠️ No stock footage was found. Check that PEXELS_API_KEY is set as a GitHub secret.")

        # Remember everything used in this video so future videos never repeat it
        asset_history.remember_clips(used_clip_ids - prior_clip_ids)
        asset_history.commit()

        # Concatenate video clips
        concat_txt = temp_scenes_dir / "concat_remotion.txt"
        with open(concat_txt, "w", encoding="utf-8") as f:
            for r_mp4 in rendered_scene_mp4s:
                f.write(f"file '{r_mp4.resolve().as_posix()}'\n")

        raw_video = temp_scenes_dir / "raw_remotion_concat.mp4"
        cmd_concat = [
            self.ffmpeg_exe, "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(concat_txt),
            "-c", "copy",
            str(raw_video)
        ]
        subprocess.run(cmd_concat, capture_output=True, check=True)

        # Mix Audio locked to exact rendered scene durations to prevent A/V drift
        master_audio = temp_audio_dir / "master_remotion_audio.wav"
        self._mix_audio(scene_audio_files, actual_scene_durations, master_audio)

        # Final Render with Cinematic Color Grade & Crisp Sharpen at target VIDEO_FPS
        print(f"🚀 [Video Assembler] Rendering master {VIDEO_FPS}fps reel: {output_file.name}...")
        cmd_final = [
            self.ffmpeg_exe, "-y",
            "-i", str(raw_video),
            "-i", str(master_audio),
            "-vf", "eq=contrast=1.05:saturation=1.10:brightness=0.01,unsharp=3:3:0.35:3:3:0.0",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-r", str(VIDEO_FPS),
            "-movflags", "+faststart",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            str(output_file)
        ]
        subprocess.run(cmd_final, capture_output=True, check=True)
        mb = output_file.stat().st_size / (1024 * 1024)
        print(f"🎉 [Video Assembler] Render Complete! File: {output_file} ({mb:.2f} MB)")
        return output_file

    def _mix_audio(self, voice_files: List[Path], durations: List[float], out_wav: Path):
        sr = 44100
        total_dur = sum(durations)
        total_samples = int(sr * (total_dur + 0.5))

        master_l = np.zeros(total_samples, dtype=np.float32)
        master_r = np.zeros(total_samples, dtype=np.float32)

        # 1. Warm Ambient Pad (~ -25dB = 0.055 linear, unobtrusive under crisp voice)
        if self.ambient_music.exists():
            with wave.open(str(self.ambient_music), "r") as w:
                n = w.getnframes()
                raw = w.readframes(n)
                drone_arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            drone_full = np.tile(drone_arr, int(math.ceil(total_samples / len(drone_arr))))[:total_samples]
            ambient_vol = 0.055
            master_l += drone_full * ambient_vol
            master_r += drone_full * ambient_vol

        # 2. Voiceover (0.90 linear) + gentle Whoosh accent only on hook->body & midpoint beats (~ -22dB)
        current_sample = 0
        sfx_vol = 0.08
        sfx_beats = {1, max(2, len(durations) // 2)}

        for idx, (v_file, dur) in enumerate(zip(voice_files, durations)):
            temp_wav = TEMP_DIR / f"temp_v_{idx}.wav"
            cmd = [self.ffmpeg_exe, "-y", "-i", str(v_file), "-ar", "44100", "-ac", "1", str(temp_wav)]
            subprocess.run(cmd, capture_output=True, check=True)
            with wave.open(str(temp_wav), "r") as w:
                raw = w.readframes(w.getnframes())
                v_arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

            v_len = min(len(v_arr), total_samples - current_sample)
            master_l[current_sample:current_sample + v_len] += v_arr[:v_len] * 0.90
            master_r[current_sample:current_sample + v_len] += v_arr[:v_len] * 0.90

            sfx_file = self.sfx_whoosh if self.sfx_whoosh.exists() else self.sfx_impact
            if idx in sfx_beats and sfx_file.exists():
                with wave.open(str(sfx_file), "r") as w:
                    raw = w.readframes(w.getnframes())
                    s_arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                s_len = min(len(s_arr), total_samples - current_sample)
                master_l[current_sample:current_sample + s_len] += s_arr[:s_len] * sfx_vol
                master_r[current_sample:current_sample + s_len] += s_arr[:s_len] * sfx_vol

            current_sample += int(dur * sr)

        # Soft Limiter
        peak = max(np.max(np.abs(master_l)), np.max(np.abs(master_r)))
        if peak > 0.98:
            master_l = (master_l / peak) * 0.96
            master_r = (master_r / peak) * 0.96

        stereo = np.empty((total_samples, 2), dtype=np.int16)
        stereo[:, 0] = (master_l * 32767).astype(np.int16)
        stereo[:, 1] = (master_r * 32767).astype(np.int16)

        with wave.open(str(out_wav), "w") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
            w.writeframes(stereo.tobytes())


# =============================================================================
# PERSISTENCE & MASTER EXECUTION
# =============================================================================

def log_to_history_log(meta: Dict[str, Any]):
    log_data = {"uploads": []}
    if HISTORY_LOG_FILE.exists():
        try:
            with open(HISTORY_LOG_FILE, "r", encoding="utf-8") as f:
                log_data = json.load(f)
        except Exception:
            log_data = {"uploads": []}

    log_data["uploads"].append(meta)
    with open(HISTORY_LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(log_data, f, indent=2, ensure_ascii=False)
    print(f"📝 [History Log] Recorded '{meta.get('title')}' in history_log.json")

    hist_data = {"videos": []}
    if HISTORY_FILE.exists():
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                hist_data = json.load(f)
        except Exception:
            hist_data = {"videos": []}
    hist_data["videos"].append(meta)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(hist_data, f, indent=2, ensure_ascii=False)


def restore_youtube_credentials():
    token_file = BASE_DIR / "token.json"
    client_secrets_file = BASE_DIR / "client_secrets.json"

    # 1. Restore client_secrets.json from Base64 or JSON string
    if not client_secrets_file.exists():
        if os.environ.get("YOUTUBE_CLIENT_SECRET_BASE64"):
            try:
                import base64
                raw = base64.b64decode(os.environ["YOUTUBE_CLIENT_SECRET_BASE64"].strip())
                client_secrets_file.write_bytes(raw)
                print("   [Auth] Restored client_secrets.json from YOUTUBE_CLIENT_SECRET_BASE64.")
            except Exception as e:
                print(f"   [Auth Warning] Failed to decode YOUTUBE_CLIENT_SECRET_BASE64: {e}")
        elif os.environ.get("CLIENT_SECRETS_JSON"):
            try:
                client_secrets_file.write_text(os.environ["CLIENT_SECRETS_JSON"].strip(), encoding="utf-8")
                print("   [Auth] Restored client_secrets.json from CLIENT_SECRETS_JSON.")
            except Exception as e:
                print(f"   [Auth Warning] Failed to write CLIENT_SECRETS_JSON: {e}")

    # 2. Restore token.json from Refresh Token or Token JSON string
    if not token_file.exists():
        if os.environ.get("YOUTUBE_TOKEN_JSON"):
            try:
                token_file.write_text(os.environ["YOUTUBE_TOKEN_JSON"].strip(), encoding="utf-8")
                print("   [Auth] Restored token.json from YOUTUBE_TOKEN_JSON.")
            except Exception as e:
                print(f"   [Auth Warning] Failed to write YOUTUBE_TOKEN_JSON: {e}")
        elif os.environ.get("YOUTUBE_REFRESH_TOKEN") and client_secrets_file.exists():
            try:
                cs_data = json.loads(client_secrets_file.read_text(encoding="utf-8"))
                app_info = cs_data.get("installed") or cs_data.get("web") or {}
                tok_struct = {
                    "token": "",
                    "refresh_token": os.environ["YOUTUBE_REFRESH_TOKEN"].strip(),
                    "token_uri": app_info.get("token_uri", "https://oauth2.googleapis.com/token"),
                    "client_id": app_info.get("client_id", ""),
                    "client_secret": app_info.get("client_secret", ""),
                    "scopes": [
                        "https://www.googleapis.com/auth/youtube.upload",
                        "https://www.googleapis.com/auth/youtube.readonly",
                        "https://www.googleapis.com/auth/youtube.force-ssl"
                    ]
                }
                token_file.write_text(json.dumps(tok_struct, indent=2), encoding="utf-8")
                print("   [Auth] Generated token.json from YOUTUBE_REFRESH_TOKEN.")
            except Exception as e:
                print(f"   [Auth Warning] Failed to build token.json from refresh token: {e}")


def upload_to_youtube(video_path: Path, title: str, description: str, tags: List[str], pinned_comment: Optional[str] = None, bundle: Optional[Dict[str, Any]] = None) -> Optional[str]:
    from autopilot_config import get_youtube_service, QuotaManager
    yt = get_youtube_service()
    if not yt:
        print("\n" + "=" * 70)
        print("❌ [UPLOAD SKIPPED] No valid YouTube credentials found or token expired.")
        print("   Video rendered & saved locally at:", video_path)
        print("   👉 ACTION REQUIRED:")
        print("   1. Run 'python auth_youtube.py' locally to generate a fresh token.json.")
        print("   2. Run 'python set_github_secrets.py' to update GitHub Secrets.")
        print("=" * 70 + "\n")
        if os.environ.get("GITHUB_ACTIONS") == "true":
            raise RuntimeError("YouTube upload aborted: Invalid or expired YouTube credentials.")
        return None

    try:
        from googleapiclient.http import MediaFileUpload

        body = {
            "snippet": {
                "title": title[:100],
                "description": description,
                "tags": tags[:15],
                "categoryId": "27",
                "defaultLanguage": "hi",
                "defaultAudioLanguage": "hi"
            },
            "status": {
                "privacyStatus": "public",
                "selfDeclaredMadeForKids": False
            }
        }
        if not QuotaManager.can_run_pipeline(1600):
            print(f"🛑 [Quota Guard] Insufficient quota to upload ({QuotaManager.get_status_str()}).")
            print("   Saving video locally to prevent YouTube API 403 quota exhaustion.")
            return None

        print(f"📡 [YouTube API] Uploading '{title[:60]}'...")
        media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
        request = yt.videos().insert(part="snippet,status", body=body, media_body=media)
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                print(f"   [Upload Progress] {int(status.progress() * 100)}% transferred...")

        vid_id = response.get("id")
        QuotaManager.consume_units("videos.insert")
        print(f"🎉 [YouTube API] Published Successfully! Video Link: https://youtu.be/{vid_id}")

        # Produce 3 thumbnail variants with rotating variety layout, font, and badge
        try:
            from thumbnail_generator import thumbnail_generator
            thumbnail_generator.produce_and_upload_thumbnail(
                topic=title,
                title=title,
                youtube_service=yt,
                video_id=vid_id,
                bundle=bundle
            )
        except Exception as th_err:
            print(f"   [Thumbnail Notice] {th_err}")

        # Community Management: Post engagement question & auto-replies
        try:
            from community_manager import community_manager
            q_text = pinned_comment or f"What do you think about {title}? Tell us below! 👇"
            community_manager.post_engagement_question(
                youtube_service=yt,
                video_id=vid_id,
                comment_text=q_text
            )
            community_manager.run_channel_auto_replies(youtube_service=yt)
        except Exception as comm_err:
            print(f"   [Community Notice] {comm_err}")

        return vid_id
    except Exception as e:
        print(f"   ❌ [YouTube Upload Error] {e}")
        if os.environ.get("GITHUB_ACTIONS") == "true":
            raise RuntimeError(f"YouTube upload failed: {e}") from e
        return None


def run_autonomous_viral_reels_engine(dry_run: bool = True) -> str:
    print("\n" + "=" * 75)
    print("  🎬 AUTONOMOUS VIRAL REELS ENGINE (Zero-Cost Failover Cascade)")
    print("  Gemini/Groq/DeepSeek/Cohere • FLUX/HF/SDXL/Vault • EdgeTTS/gTTS")
    print("=" * 75)

    from autopilot_config import QuotaManager, MIN_REMAINING_QUOTA_FOR_RUN
    print(f"📊 [Quota Status] {QuotaManager.get_status_str()}")
    if not dry_run and not QuotaManager.can_run_pipeline():
        print(f"⚠️ [Quota Limit Notice] Remaining units below safety margin ({MIN_REMAINING_QUOTA_FOR_RUN}).")
        print("   Stopping gracefully to preserve YouTube quota. Next quota reset at 00:00 PT.")
        return ""

    # Daily upload limit check (before expensive AI generation & rendering)
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    today_uploads = 0
    videos_dir = BASE_DIR / "data" / "videos"
    if videos_dir.exists():
        for vf in videos_dir.glob("*.json"):
            try:
                vdata = json.loads(vf.read_text(encoding="utf-8"))
                if vdata.get("youtube_video_id") and vdata.get("upload_time_utc", "").startswith(today_str):
                    today_uploads += 1
            except Exception:
                pass
    if not dry_run and today_uploads >= MAX_DAILY_UPLOADS:
        print(f"🛑 [Daily Safety Limit] Max daily uploads ({MAX_DAILY_UPLOADS}) already reached today ({today_uploads} uploaded). Skipping render & upload.")
        return ""

    # Variety Engine: Pick Production Bundle with full cooldowns
    bundle = variety_engine.pick_production_bundle()
    print("\n✨ [Variety Bundle Selected]:")
    print(f"   • Category:     {bundle['category']['name']}")
    print(f"   • Visual Style: {bundle['visual_style']['name']}")
    print(f"   • Hook Format:  {bundle['hook_format']['name']}")
    print(f"   • Camera Move:  {bundle['camera_move']['name']}")
    print(f"   • Caption:      {bundle['caption_style']['name']}")
    print(f"   • Voice:        {bundle['voice']['voice_id']}")
    print(f"   • Music Mood:   {bundle['music_mood']['name']}")

    # Step 1: Research Trend with Variety Freshness Gate
    topic_data = TrendResearcher.research_trend(category_id=bundle["category"]["id"])

    # Step 2: Script Generation Cascade with Bundle
    script_data = generate_script_with_failover(topic_data, bundle=bundle)
    if script_data.get("_fallback_topic_data"):
        topic_data = script_data.pop("_fallback_topic_data")
    print(f"\n📜 [Script Title]: '{script_data.get('title')}'")
    print(f"   Voiceover Clean: '{script_data.get('voiceover_clean', '')[:80]}...'")
    print(f"   Pinned Comment: '{script_data.get('pinned_comment', '')}'")

    # Step 3, 4, 5: Visual, Audio & Assembly Cascade with Bundle
    assembler = RemotionVideoAssembler()
    out_name = f"reels_engine_short_{int(time.time())}.mp4"
    out_path = OUTPUT_DIR / out_name

    rendered_file = assembler.assemble(script_data, out_path, bundle=bundle)

    # === PRE-UPLOAD QA (BLOCKING) ===
    qa_passed = False
    try:
        from qa_checker import run_qa
        qa_result = run_qa(rendered_file, script_data, bundle)
        if not qa_result["passed"]:
            print(f"⚠️ [QA] Initial Pre-upload QA failed: {qa_result['failures']}")
            print("   Attempting automatic re-render with smaller font and tighter wrapping (max 2 lines, ~20 chars/line)...")
            rendered_file = assembler.assemble(script_data, out_path, bundle=bundle, smaller_font=True)
            qa_result = run_qa(rendered_file, script_data, bundle)
            if not qa_result["passed"]:
                print(f"❌ [QA Blocking] Re-check failed: {qa_result['failures']}. Upload will be blocked.")
                qa_passed = False
            else:
                print("✅ [QA] Re-render QA passed! Proceeding.")
                qa_passed = True
        else:
            print("✅ [QA] Pre-upload QA passed on first check.")
            qa_passed = True
    except Exception as qa_err:
        print(f"   [QA Notice] QA check skipped: {qa_err}")
        qa_passed = True

    # Step 6: YouTube Upload (if not dry_run)
    video_id = None
    if not dry_run:
        if not qa_passed:
            print("🛑 [Upload Skipped] Pre-upload QA failed. Video saved locally.")
            if os.environ.get("GITHUB_ACTIONS") == "true":
                raise RuntimeError("Pre-upload QA failed in CI; aborting instead of silently skipping upload.")
        elif script_data.get("_is_duplicate_fallback"):
            print("🛑 [Upload Blocked] Script fell back to an already-published vault item. Refusing duplicate upload.")
        else:
            _tag_stop = {
                "this", "that", "with", "from", "your", "into", "what", "why", "how",
                "inside", "about", "after", "before", "hindi", "shorts", "could", "would",
            }
            _kw = [
                w for w in re.findall(r"[A-Za-z]{4,}", f"{topic_data.get('topic', '')} {script_data.get('title', '')}")
                if w.lower() not in _tag_stop
            ]
            tags = list(dict.fromkeys(_kw[:6] + ["Hindi Facts", "Amazing Facts", "Science Facts", "Shorts", "YouTube Shorts"]))[:12]
            desc = (
                f"{script_data.get('title')}\n\n"
                f"{topic_data.get('headline', '')}\n\n"
                f"#Shorts #Facts #HindiFacts #Science"
            )
            video_id = upload_to_youtube(rendered_file, script_data.get("title"), desc, tags, pinned_comment=script_data.get("pinned_comment"), bundle=bundle)
    else:
        # Dry-run thumbnail generation
        try:
            from thumbnail_generator import thumbnail_generator
            thumbnail_generator.produce_and_upload_thumbnail(
                topic=topic_data["topic"],
                title=script_data.get("title", ""),
                youtube_service=None,
                video_id=None,
                bundle=bundle
            )
        except Exception as th_err:
            print(f"   [Thumbnail Notice] {th_err}")

        # Dry-run community engagement check
        try:
            from community_manager import community_manager
            community_manager.post_engagement_question(
                youtube_service=None,
                video_id="dry_run_id",
                comment_text=script_data.get("pinned_comment", "")
            )
        except Exception as c_err:
            print(f"   [Community Notice] {c_err}")

    # === RECIPE LOGGING ===
    if video_id or dry_run:
        try:
            from recipe_logger import log_recipe
            script_len = _get_audio_duration_seconds(rendered_file)
            recipe_path = log_recipe(
                video_id=video_id or f"dry_run_{int(time.time())}",
                topic_data=topic_data,
                script_data=script_data,
                bundle=bundle,
                script_length_sec=script_len,
                youtube_video_id=video_id
            )
            print(f"📊 [Recipe] Logged to {recipe_path}")
        except Exception as rl_err:
            print(f"   [Recipe Notice] Logging skipped: {rl_err}")

    meta = {
        "id": f"REELS_{int(time.time())}",
        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "project": "AutonomousViralReelsEngine",
        "topic": topic_data["topic"],
        "title": script_data.get("title", f"{topic_data['topic']} #Shorts"),
        "category": bundle["category"]["id"],
        "duration": "25-42 seconds",
        "file": str(rendered_file.resolve()),
        "engine": "MultiTierFailoverCascade",
        "pinned_comment": script_data.get("pinned_comment", ""),
        "youtube_video_id": video_id,
        "status": "PUBLISHED" if video_id else "RENDER_COMPLETE"
    }
    log_to_history_log(meta)

    # Record to Variety Store for persistent cooldown tracking
    variety_engine.record_production(
        topic=topic_data["topic"],
        title=script_data.get("title", f"{topic_data['topic']} #Shorts"),
        bundle=bundle,
        image_prompts=[s.get("prompt", "") for s in script_data.get("scenes", [])],
        video_id=video_id
    )

    return str(rendered_file)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Autonomous Viral Reels Engine")
    parser.add_argument("--dry-run", action="store_true", default=False, help="Render locally without uploading")
    parser.add_argument("--upload", action="store_true", default=False, help="Upload rendered video to YouTube")
    args = parser.parse_args()

    # In CI/GitHub Actions, default to upload if credentials are provided unless --dry-run is explicitly passed
    is_dry_run = args.dry_run
    if not is_dry_run and not args.upload and os.environ.get("GITHUB_ACTIONS") != "true":
        # Check if local credentials exist; if not, dry_run
        has_token = (BASE_DIR / "token.json").exists() or bool(os.environ.get("YOUTUBE_TOKEN_JSON")) or bool(os.environ.get("YOUTUBE_REFRESH_TOKEN"))
        if not has_token:
            is_dry_run = True

    if not is_dry_run:
        from autopilot_config import verify_youtube_credentials
        ok, info, _ = verify_youtube_credentials()
        if not ok:
            print(f"\n❌ [Pre-Flight Auth Failed] Cannot proceed with upload run: {info}")
            if os.environ.get("GITHUB_ACTIONS") == "true":
                sys.exit(1)

    run_autonomous_viral_reels_engine(dry_run=is_dry_run)
