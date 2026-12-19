"""Application settings with centralized configuration.

All hardcoded values and configuration should be defined here,
loaded from environment variables or config files.
"""

import os
import random
from pathlib import Path
from typing import Dict, Any, List
from dotenv import load_dotenv

# Do NOT override real environment variables: a var already present in the
# process environment (CI, docker, shell) takes precedence over .env.
# Without override=True, .env only fills in what is missing.
load_dotenv()


class Settings:
    """Centralized application settings."""

    # === Base Paths ===
    # Use environment override for containerized deployments where /app is the working dir
    # Default to project root directory for local development
    BASE_DIR = Path(os.getenv("BASE_DIR", Path(__file__).parent.parent))
    DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
    CACHE_DIR = Path(os.getenv("CACHE_DIR", DATA_DIR / "cache"))
    MODELS_DIR = Path(os.getenv("MODELS_DIR", BASE_DIR / "models"))
    IMAGES_DIR = Path(os.getenv("IMAGES_DIR", DATA_DIR / "images"))

    # === Domain (single source of truth for the public origin) ===
    SITE_DOMAIN = os.getenv("SITE_DOMAIN", "https://news.sagarebel.com")

    # === WordPress Configuration ===
    WP_HOSTING_API_BASE = os.getenv("WP_HOSTING_API_BASE", SITE_DOMAIN)
    WP_HOSTING_JWT_TOKEN = os.getenv("WP_HOSTING_JWT_TOKEN", "")
    WP_DEFAULT_IMAGE_URL = os.getenv(
        "WP_DEFAULT_IMAGE_URL", f"{SITE_DOMAIN}/wp-content/uploads/2026/08/logo__NBES.svg"
    )
    WP_SITE_URL = os.getenv("WP_SITE_URL", SITE_DOMAIN)
    WP_API_URL = os.getenv("WP_API_URL", f"{SITE_DOMAIN}/wp-json/wp/v2")
    WP_DEFAULT_CATEGORY = os.getenv("WP_DEFAULT_CATEGORY", "Noticias")
    WP_DEFAULT_IMAGE_ENDPOINT = os.getenv("WP_DEFAULT_IMAGE_ENDPOINT", "/image-310/")

    # WordPress credentials for auto token refresh
    WP_USER = os.getenv("WP_USER", "")
    WP_PASSWORD = os.getenv("WP_PASSWORD", "")

    # === Facebook Configuration ===
    FACEBOOK_PAGE_ID = os.getenv("FACEBOOK_PAGE_ID", "")
    FACEBOOK_PAGE_ACCESS_TOKEN = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "")
    FACEBOOK_APP_ID = os.getenv("FACEBOOK_APP_ID", "")
    FACEBOOK_APP_SECRET = os.getenv("FACEBOOK_APP_SECRET", "")
    FACEBOOK_GRAPH_API_VERSION = os.getenv("FACEBOOK_GRAPH_API_VERSION", "v23.0")
    FACEBOOK_GRAPH_API_BASE = os.getenv(
        "FACEBOOK_GRAPH_API_BASE", "https://graph.facebook.com"
    )

    # === Bluesky Configuration ===
    BLUESKY_HANDLE = os.getenv("BLUESKY_HANDLE", "")
    BLUESKY_APP_PASSWORD = os.getenv("BLUESKY_APP_PASSWORD", "")
    BLUESKY_PDS_URL = os.getenv("BLUESKY_PDS_URL", "https://bsky.social")

    # === Mastodon Configuration ===
    MASTODON_INSTANCE_URL = os.getenv(
        "MASTODON_INSTANCE_URL", "https://mastodon.social"
    )
    MASTODON_ACCESS_TOKEN = os.getenv("MASTODON_ACCESS_TOKEN", "")
    MASTODON_API_BASE = os.getenv(
        "MASTODON_API_BASE", None
    )  # Will be derived from instance URL

    # === Unsplash Configuration ===
    UNSPLASH_ACCESS_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "")
    UNSPLASH_API_URL = os.getenv(
        "UNSPLASH_API_URL", "https://api.unsplash.com/search/photos"
    )
    UNSPLASH_ORIENTATION = os.getenv("UNSPLASH_ORIENTATION", "landscape")
    UNSPLASH_PER_PAGE = int(os.getenv("UNSPLASH_PER_PAGE", "3"))

    # === Google Images Configuration ===
    GOOGLE_SEARCH_API_KEY = os.getenv("GOOGLE_SEARCH_API_KEY", "")
    GOOGLE_SEARCH_ENGINE_ID = os.getenv("GOOGLE_SEARCH_ENGINE_ID", "")
    GOOGLE_API_URL = os.getenv(
        "GOOGLE_API_URL", "https://www.googleapis.com/customsearch/v1"
    )

    # === Social Media Limits ===
    POST_LIMITS: Dict[str, int] = {
        "x": int(os.getenv("X_POST_LIMIT", "280")),
        "twitter": int(os.getenv("TWITTER_POST_LIMIT", "280")),
        "bluesky": int(os.getenv("BLUESKY_POST_LIMIT", "250")),
        "mastodon": int(os.getenv("MASTODON_POST_LIMIT", "500")),
        "facebook": int(os.getenv("FACEBOOK_POST_LIMIT", "63206")),
    }

    # Tweet truncation buffer (chars to reserve for URL/hashtags)
    TWEET_TRUNCATION_BUFFER = int(os.getenv("TWEET_TRUNCATION_BUFFER", "3"))

    # === AI Model Configuration ===
    # Default is "openrouter" — external provider used unless explicitly configured otherwise
    AI_PROVIDER = os.getenv("AI_PROVIDER", "openrouter")
    SUPPORTED_AI_PROVIDERS = ["openrouter", "gemini", "local", "mock", "groq", "nvidia"]

    AI_ADAPTER_MAP = {
        "gemini": "src.shared.adapters.ai.gemini_adapter.GeminiAdapter",
        "openrouter": "src.shared.adapters.ai.openrouter_adapter.OpenRouterAdapter",
        "local": "src.shared.adapters.ai.local_adapter.LocalAdapter",
        "mock": "src.shared.adapters.ai.local_adapter.MockAdapter",
        "groq": "src.shared.adapters.ai.groq_adapter.GroqAdapter",
        "nvidia": "src.shared.adapters.ai.nvidia_adapter.NVIDIAAdapter",
        "opencode": "src.shared.adapters.ai.opencode_adapter.OpenCodeAdapter",
    }

    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")
    # Gemma 4 31B: un modelo "it" (instruction-tuned) sin campo de razonamiento.
    # Los modelos con reasoning lo consumen del mismo presupuesto que max_tokens, se
    # agotan antes de emitir texto y devuelven content=None con finish_reason="length"
    # — medido: apodex-1.1-mini gastaba 6.937 tokens solo razonando y nunca llegaba
    # al texto, ni con 4096. Gemma resuelve el prompt de tweet (4.273 chars) con
    # finish=stop y reasoning=0, 4/4 en las pruebas.
    OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "google/gemma-4-31b-it:free")
    OPENROUTER_API_URL = os.getenv(
        "OPENROUTER_API_URL", "https://openrouter.ai/api/v1/chat/completions"
    )
    OPENROUTER_AUTH_URL = os.getenv(
        "OPENROUTER_AUTH_URL", "https://openrouter.ai/api/v1/auth/key"
    )
    OPENROUTER_REFERER = os.getenv("OPENROUTER_REFERER", SITE_DOMAIN)
    OPENROUTER_APP_TITLE = os.getenv("OPENROUTER_APP_TITLE", "news_bot")
    # Buffer para modelos con reasoning tokens (OpenRouter free models).
    # Los reasoning tokens consumen del mismo presupuesto que max_tokens.
    # Default 1024 tokens extra para cubrir el razonamiento.
    OPENROUTER_REASONING_BUFFER = int(os.getenv("OPENROUTER_REASONING_BUFFER", "1024"))
    WHISPER_MODEL = os.getenv("WHISPER_MODEL", "medium")

    # === Groq Transcription Configuration ===
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
    GROQ_API_URL = os.getenv(
        "GROQ_API_URL", "https://api.groq.com/openai/v1/audio/transcriptions"
    )
    GROQ_TTS_MODEL = os.getenv("GROQ_TTS_MODEL", "whisper-large-v3-turbo")

    # === NVIDIA NIM / API catalog Configuration ===
    # OpenAI-compatible chat completions endpoint.
    # Ejemplo de URL: https://integrate.api.nvidia.com/v1/chat/completions
    # Ejemplo de modelo: meta/llama-3.1-8b-instruct o nvidia/llama-3.1-nemotron-70b-instruct
    NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY", "")
    NVIDIA_API_URL = os.getenv(
        "NVIDIA_API_URL", "https://integrate.api.nvidia.com/v1/chat/completions"
    )
    NVIDIA_MODEL = os.getenv("NVIDIA_MODEL", "meta/llama-3.1-8b-instruct")

    # === OpenCode Adapter Configuration ===
    OPENCODE_API_KEY = os.getenv("OPENCODE_API_KEY", "")
    OPENCODE_API_URL = os.getenv(
        "OPENCODE_API_URL", "https://api.opencode.example.com/v1/chat/completions"
    )
    OPENCODE_MODEL = os.getenv("OPENCODE_MODEL", "meta/llama-3.1-8b-instruct")

    # === Local Model Configuration ===
    LOCAL_MODEL_PATH = MODELS_DIR / os.getenv("LOCAL_MODEL", "qwen2-7b-q4_k_m.gguf")
    LOCAL_MODEL_N_CTX = int(os.getenv("LOCAL_MODEL_N_CTX", "3072"))
    LOCAL_MODEL_N_GPU_LAYERS = int(os.getenv("LOCAL_MODEL_N_GPU_LAYERS", "26"))
    LOCAL_MODEL_N_BATCH = int(os.getenv("LOCAL_MODEL_N_BATCH", "64"))

    # === Fake News Detection Model ===
    # Path for pre-trained classic validator model (TF-IDF + LogisticRegression)
    # Falls back to heuristic rules if no model is found
    FAKE_NEWS_MODEL_DIR = BASE_DIR / "models" / "news_validator"

    # === Model Parameters ===
    MODEL_PARAMS_CONTENT: Dict[str, Any] = {
        "n_ctx": int(os.getenv("MODEL_N_CTX", "3072")),
        "n_gpu_layers": int(os.getenv("MODEL_N_GPU_LAYERS", "26")),
        "n_batch": int(os.getenv("MODEL_N_BATCH", "64")),
        "max_tokens_tweet": int(os.getenv("MODEL_MAX_TOKENS_TWEET", "120")),
        "max_tokens_thread": int(os.getenv("MODEL_MAX_TOKENS_THREAD", "300")),
        "temperature": float(os.getenv("MODEL_TEMPERATURE", "0.35")),
        "top_p": float(os.getenv("MODEL_TOP_P", "0.9")),
        "top_k": int(os.getenv("MODEL_TOP_K", "40")),
        "repeat_penalty": float(os.getenv("MODEL_REPEAT_PENALTY", "1.15")),
    }

    MODEL_PARAMS_ARTICLE: Dict[str, Any] = {
        "max_tokens": int(os.getenv("ARTICLE_MAX_TOKENS", "1024")),
        "temperature": float(os.getenv("ARTICLE_TEMPERATURE", "0.6")),
        "top_p": float(os.getenv("ARTICLE_TOP_P", "0.9")),
        "top_k": int(os.getenv("ARTICLE_TOP_K", "40")),
        "repetition_penalty": float(os.getenv("ARTICLE_REPETITION_PENALTY", "1.2")),
        "presence_penalty": float(os.getenv("ARTICLE_PRESENCE_PENALTY", "0.6")),
    }

    MODEL_PARAMS_THREAD: Dict[str, Any] = {
        "temperature": float(os.getenv("THREAD_TEMPERATURE", "0.4")),
        "top_p": float(os.getenv("THREAD_TOP_P", "0.9")),
        "top_k": int(os.getenv("THREAD_TOP_K", "50")),
        "max_tokens": int(os.getenv("THREAD_MAX_TOKENS", "1500")),
    }

    # === Gemini Configuration ===
    GEMINI_CONFIG: Dict[str, Any] = {
        "api_key": os.getenv("GEMINI_API_KEY", ""),
        "model_name": GEMINI_MODEL,
        "temperature": float(os.getenv("GEMINI_TEMPERATURE", "0.7")),
        "top_p": float(os.getenv("GEMINI_TOP_P", "0.9")),
        "max_output_tokens": int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "5000")),
        "enable_cost_tracking": os.getenv("GEMINI_ENABLE_COST_TRACKING", "true").lower()
        == "true",
        "max_cost_per_month_eur": float(
            os.getenv("GEMINI_MAX_COST_PER_MONTH_EUR", "5.0")
        ),
        "timeout": int(os.getenv("GEMINI_TIMEOUT", "30")),
        "retry_attempts": int(os.getenv("GEMINI_RETRY_ATTEMPTS", "2")),
    }

    # === API Keys ===
    API_KEYS = {
        "newsapi": os.getenv("NEWSAPI_KEY"),
        "census": os.getenv("CENSUS_API_KEY"),
        "grok": os.getenv("GROK_API_KEY"),
        "openrouter": os.getenv("OPENROUTER_API_KEY"),
        "gemini": os.getenv("GEMINI_API_KEY"),
        "nvidia": os.getenv("NVIDIA_API_KEY"),
        "opencode": os.getenv("OPENCODE_API_KEY"),
        "unsplash": os.getenv("UNSPLASH_ACCESS_KEY"),
        "google_search": os.getenv("GOOGLE_SEARCH_API_KEY"),
        "facebook": os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN"),
        "mastodon": os.getenv("MASTODON_ACCESS_TOKEN"),
    }

    # === News API Filters ===
    NEWS_FILTERS: Dict[str, Any] = {
        "exclude_sources": os.getenv(
            "NEWS_EXCLUDE_SOURCES",
            "el-mundo,el-pais,abc-news-es,la-vanguardia,20-minutos,marca,as,sport,news24",
        ).split(","),
        "q": os.getenv("NEWS_QUERY", ""),
        "pageSize": int(os.getenv("NEWS_PAGE_SIZE", "50")),
        "page": int(os.getenv("NEWS_PAGE", "1")),
        "keywords": os.getenv(
            "NEWS_KEYWORDS",
            "news,update,international,world,crisis,conflict,violence,economy,politics,population,regulation,wildlife,marine,murder,attack,stock,futures",
        ).split(","),
    }

    # === Trusted Sources ===
    TRUSTED_SOURCES: List[str] = os.getenv(
        "TRUSTED_SOURCES", "AP News,Reuters,Bloomberg.com,BBC News,NBC News"
    ).split(",")

    # === Copyright Risk Domains ===
    COPYRIGHT_DOMAINS: List[str] = os.getenv(
        "COPYRIGHT_DOMAINS",
        "elpais.com,elmundo.es,20minutos.es,marca.com,as.com,cincodias.elpais.es,bbc.com",
    ).split(",")

    # === Video Copyright Domains ===
    VIDEO_COPYRIGHT_DOMAINS: List[str] = os.getenv(
        "VIDEO_COPYRIGHT_DOMAINS",
        "youtube.com,youtu.be,tiktok.com,instagram.com,spotify.com,apple.com",
    ).split(",")

    # === Video Configuration ===
    ALLOWED_VIDEO_DOMAINS: List[str] = os.getenv(
        "ALLOWED_VIDEO_DOMAINS", "facebook.com,twitter.com,youtube.com"
    ).split(",")

    # === Cache Configuration ===
    CACHE_MAX_AGE_HOURS = int(os.getenv("CACHE_MAX_AGE_HOURS", "6"))
    CACHE_CLEANUP_MAX_AGE_HOURS = int(os.getenv("CACHE_CLEANUP_MAX_AGE_HOURS", "72"))

    # === Retry Configuration ===
    RETRY_MAX_ATTEMPTS = int(os.getenv("RETRY_MAX_ATTEMPTS", "3"))
    RETRY_BASE_DELAY = float(os.getenv("RETRY_BASE_DELAY", "2.0"))
    RETRY_MAX_DELAY = float(os.getenv("RETRY_MAX_DELAY", "60.0"))

    # === Topic Normalization ===
    TOPIC_NORMALIZATION_MAP: Dict[str, str] = {
        "Audio": os.getenv("TOPIC_AUDIO", "Noticias"),
        "Podcast": os.getenv("TOPIC_PODCAST", "Noticias"),
        "Video": os.getenv("TOPIC_VIDEO", "Noticias"),
        "Política": os.getenv("TOPIC_POLITICA", "Noticias"),
        "Política internacional": os.getenv("TOPIC_POLITICA_INTERNACIONAL", "Noticias"),
    }

    # === Jina Reader Configuration ===
    JINA_API_URL = os.getenv("JINA_API_URL", "https://r.jina.ai/")
    JINA_API_KEY = os.getenv("JINA_API_KEY", "")

    # === MongoDB Configuration ===
    MONGO_HOST = os.getenv("MONGO_HOST", "localhost")
    MONGO_PORT = int(os.getenv("MONGO_PORT", "27017"))
    MONGO_USER = os.getenv("MONGO_USER", "")
    MONGO_PASSWORD = os.getenv("MONGO_PASSWORD", "")
    MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "news_bot")
    USE_MONGODB = os.getenv("USE_MONGODB", "true").lower() == "true"

    # === Web Search Configuration ===
    SERPER_API_KEY = os.getenv("SERPER_API_KEY", "")
    TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")

    # === Logging Configuration ===
    LOG_DIR = os.getenv("LOG_DIR", "/app/logs")

    # === Deep Translator Configuration ===
    DEEP_TRANSLATOR_TARGET_LANG = os.getenv("DEEP_TRANSLATOR_TARGET_LANG", "es")
    DEEP_TRANSLATOR_SOURCE_LANG = os.getenv("DEEP_TRANSLATOR_SOURCE_LANG", "en")

    # === Spell Checker Configuration ===
    SPELL_CHECKER_LANG = os.getenv("SPELL_CHECKER_LANG", "es")

    # === TTS Configuration ===
    TTS_MODE = os.getenv("TTS_MODE", "speaches")  # "speaches" o "coqui"
    TTS_MODEL = os.getenv("TTS_MODEL", "speaches-ai/Kokoro-82M-v1.0-ONNX-int8")
    TTS_VOICE = os.getenv("TTS_VOICE", random.choice(["ef_dora", "em_alex"]))
    TTS_API_URL = os.getenv("TTS_API_URL", "http://localhost:5005")
    TTS_TIMEOUT = int(os.getenv("TTS_TIMEOUT", "120"))

    # === Coqui TTS Configuration ===
    COQUI_API_URL = os.getenv("COQUI_API_URL", "http://localhost:5002")
    COQUI_VOICE = os.getenv("COQUI_VOICE", "")
    COQUI_MODEL = os.getenv("COQUI_MODEL", "coqui-ai/tts")
    COQUI_LANGUAGE = os.getenv("COQUI_LANGUAGE", "es")
    COQUI_SPEED = float(os.getenv("COQUI_SPEED", "1.0"))
    COQUI_TIMEOUT = int(os.getenv("COQUI_TIMEOUT", "900000"))

    # Coqui stability parameters for artifact reduction
    COQUI_TEMPERATURE = float(os.getenv("COQUI_TEMPERATURE", "0.65"))
    COQUI_TOP_K = int(os.getenv("COQUI_TOP_K", "50"))
    COQUI_TOP_P = float(os.getenv("COQUI_TOP_P", "0.85"))
    COQUI_REPETITION_PENALTY = float(os.getenv("COQUI_REPETITION_PENALTY", "2.0"))
    COQUI_LENGTH_PENALTY = float(os.getenv("COQUI_LENGTH_PENALTY", "1.0"))
    COQUI_POST_PROCESSING = os.getenv("COQUI_POST_PROCESSING", "true").lower() == "true"

    # === Jetson TTS Configuration (/v1/audio/speech con voice + language) ===
    JETSON_TTS_API_URL = os.getenv("JETSON_TTS_API_URL", "http://100.90.16.33:8083")
    JETSON_TTS_VOICE = os.getenv("JETSON_TTS_VOICE", "cr_es_speaker")
    JETSON_TTS_LANGUAGE = os.getenv("JETSON_TTS_LANGUAGE", "es")
  
    # === Audio Converter Configuration (ffmpeg) ===
    FFMPEG_API_URL = os.getenv("FFMPEG_API_URL", "http://localhost:8082")
    AUDIO_CONVERTER_EXTERNAL_URL = os.getenv("AUDIO_CONVERTER_EXTERNAL_URL", "http://192.168.0.105:8083")
    AUDIO_CONVERTER_MODE = os.getenv("AUDIO_CONVERTER_MODE", "local")
    AUDIO_CONVERTER_PATH = os.getenv("AUDIO_CONVERTER_PATH", "/audio/convert-by-path")

    # === Video Generator Configuration ===
    VIDEO_GENERATOR_IMAGES_DIR = os.getenv("VIDEO_GENERATOR_IMAGES_DIR", "/tmp/images")

    @classmethod
    def ensure_directories(cls):
        """Create required directories if they don't exist."""
        for directory in [cls.DATA_DIR, cls.CACHE_DIR, cls.MODELS_DIR, cls.IMAGES_DIR]:
            directory.mkdir(parents=True, exist_ok=True)

    @classmethod
    def get_normalized_topic(cls, topic: str) -> str:
        """Normalize a topic to a standard category."""
        return cls.TOPIC_NORMALIZATION_MAP.get(topic, topic)


# Initialize directories on import
Settings.ensure_directories()
