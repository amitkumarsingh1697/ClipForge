"""Environment variables and settings.

All values come from the environment (or a .env file). Nothing here is a secret
default: anything left empty disables the feature that needs it.
"""
import logging
import re
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.engine.context import current_settings


log = logging.getLogger(__name__)

GRAPH_API_VERSION = "v26.0"
RETIRED_GRAPH_API = 21  # v21.0 stops on 2027-01-21; see developers.facebook.com/docs/graph-api/changelog/versions


def valid_gstin(v: str) -> bool:
    """15 characters: state, PAN, a number, Z and a check character over the others."""
    if not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", v):
        return False
    digits, total = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", 0
    for i, c in enumerate(v[:14]):
        n = digits.index(c) * (i % 2 + 1)
        total += n // 36 + n % 36
    return v[14] == digits[-total % 36]


class Settings(BaseSettings):
    # env_ignore_empty: a blank `KEY=` line in .env means "use the default", not "parse an empty string"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    # --- storage -----------------------------------------------------------
    data_dir: Path = Path("/data")
    db_path: Path | None = None  # defaults to <data_dir>/jobs.sqlite3

    # --- API security (FIX: the spec exposed an unauthenticated HTTP upload) -
    api_token: str = ""  # required header X-API-Token on every ingest endpoint
    # Extra host names the app may be opened under (comma list), e.g. a Tailscale or tunnel name. localhost, IP
    # addresses and this computer's own name always work.
    allowed_hosts: str = ""
    max_upload_mb: int = 2048

    # --- hosted edition only (the local edition uses SQLite and needs neither) ---
    database_url: str = ""            # postgresql+psycopg://… as a member of clipforge_app: cannot bypass isolation
    migration_database_url: str = ""  # the owner of the tables; used only by `alembic upgrade head`
    public_url: str = ""              # the address people open, e.g. https://app.example.com
    # How account emails leave: smtps://user:password@host:465, smtp+starttls://user:password@host:587, or
    # file:///some/folder to write them to disk while developing
    mail_url: str = ""
    notice_delay_s: int = 60         # events in this time after the first one share an email
    mail_from: str = ""               # ClipForge <no-reply@example.com>
    # Master keys for stored credentials, newest first: id:base64 of 32 bytes, separated by commas
    credential_keys: str = ""
    # ClipForge's own registration at each company, for connecting the clients' accounts. Empty: that platform is off
    google_client_id: str = ""        # of type "Web application", with <PUBLIC_URL>/connect and /drive as redirect addresses
    google_client_secret: str = ""
    google_picker_key: str = ""       # an API key for the Google Picker, for videos from Google Drive. Browsers see it
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_login_config_id: str = ""    # Facebook Login for Business: the configuration with the permissions
    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    # AI servers that belong to whoever runs this server, for example on their own Mac: name=address, separated by commas.
    # Names: ollama, lmstudio, openai (any other with that interface). Every workspace can choose them, without a key.
    local_ai: str = ""                # ollama=http://localhost:11434,lmstudio=http://localhost:1234/v1
    video_links: bool = False         # videos from links (YouTube, Twitch, ...). See docs/ENVIRONMENT_CONFIGURATION.md first
    fetch_proxy: str = ""             # set by the worker: the way out for downloads, see app/core/filter_proxy.py
    youtube_insights: bool = False    # learn from YouTube's numbers too: only after YouTube has allowed derived metrics
    platforms_test_url: str = ""      # stand-ins for all platforms, on this computer only (scripts/platform_double.py)
    # Payments. Without all three keys nothing is sold, new workspaces get the Preview plan, and nobody has a trial
    razorpay_key_id: str = ""         # rzp_test_… or rzp_live_…
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    trial_days: int = 14
    # Who sells ClipForge: on the invoices and on the public pages
    seller_name: str = ""
    seller_address: str = ""
    seller_email: str = ""
    seller_gstin: str = ""            # with it, prices get 18% GST on top. Without it, no tax is charged
    seller_sac: str = ""              # the service code on GST invoices. The accountant knows it
    terms_version: str = ""           # the date of the terms and the privacy page, 2027-03-01. Empty: both say that they are drafts
    # S3-compatible storage. Leave the endpoint empty for AWS
    storage_endpoint: str = ""
    storage_region: str = "auto"
    storage_bucket: str = ""
    storage_access_key: str = ""
    storage_secret_key: str = ""
    hosted_max_upload_gb: int = 10
    hosted_max_video_hours: int = 6
    # The worker's own disk: scratch folders, and source videos that several clips are cut from
    work_dir: Path = Path("/tmp/clipforge")
    source_cache_gb: int = 20
    job_timeout_min: int = 120
    # Refuse passwords known from leaks. Sends the first 5 characters of the password's SHA-1 to
    # api.pwnedpasswords.com, never the password or the email.
    password_breach_check: bool = True

    # --- queue -------------------------------------------------------------
    redis_url: str = "redis://redis:6379/0"
    celery_eager: bool = False  # run tasks inline (CLI / tests), no Redis needed
    # celery: Redis + Celery workers (server/Docker)
    # thread: background threads in one process (`python -m app.cli serve`, e.g. on a Mac)
    # inline: run each step synchronously (CLI one-shots, tests)
    task_mode: str = "celery"

    # --- highlight detection / clip shape -----------------------------------
    clip_min_s: float = 15.0
    clip_target_s: float = 30.0
    clip_max_s: float = 300.0  # Shorts count up to 3 min; longer clips upload as normal videos
    clips_per_source: int = 3  # long VODs yield up to N clips
    output_formats: str = "vertical"  # comma list of vertical,portrait,square,landscape
    output_width: int = 1080   # legacy; formats decide the size now
    output_height: int = 1920
    max_output_mb: float = 48.0  # Telegram bot upload limit is 50 MB (bigger clips get a preview copy)
    caption_style: str = "pop"     # pop | classic | minimal | none
    hook_overlay: bool = True      # big hook title for the first seconds
    hook_seconds: float = 3.0
    progress_bar: bool = True
    jump_cuts: bool = True         # remove dead air between sentences (only when there is speech)
    zoom_punch: bool = True        # punch-in zooms on key words
    cover_intro: bool = True       # cover image as the first frames (so every platform shows it as the thumbnail)
    payoff_tease: bool = True      # open with ~2 s of the clip's payoff moment, then play the clip
    payoff_replay: bool = True     # end on a slow-motion, zoomed replay of the payoff (loops back into the tease)
    beat: bool = True              # background beat under the clip, ducked under speech (data/music or built-in)
    beat_volume: float = 0.12      # 0-1 before ducking

    # --- transcription ------------------------------------------------------
    whisper_model: str = "small"  # tiny/base/small/medium/large-v3
    whisper_device: str = "auto"  # cpu / cuda / auto
    whisper_compute_type: str = "int8"
    whisper_language: str | None = None  # None = auto-detect
    captions_enabled: bool = True
    caption_words_per_line: int = 3
    caption_font: str = "DejaVu Sans"

    # --- live streams -------------------------------------------------------
    # Live streams are not recorded in full: only a rolling buffer of the last LIVE_BUFFER_S seconds is on disk,
    # and the window around each chat spike (or audio spike, without chat) is saved as a clip.
    live_segment_s: int = 10  # buffer piece length
    live_buffer_s: int = 300
    live_max_hours: float = 6.0
    live_max_streams: int = 2  # watched at the same time; more wait for a free place
    live_reconnect_min: float = 10  # keep trying this long when the connection is lost
    live_resume_min: float = 30  # after a restart, go on with streams that were watched this recently
    live_keep_days: int = 7  # moments nobody chose are deleted after this
    live_max_waiting: int = 40  # per stream; the weakest one makes room
    live_min_free_gb: float = 2  # save no more moments when the disk is this full
    live_chat: bool = True  # watch YouTube/Twitch live chat for spikes
    live_chat_ratio: float = 2.5  # chat speed vs its recent median that counts as a spike
    live_highlight_ratio: float = 1.6  # fallback: segment audio peak vs rolling median
    live_audio_with_chat_ratio: float = 2.2  # with chat working, audio alone must be this much louder to clip
    live_chat_lag_s: float = 8.0  # chat delay until it is measured for the stream (stream latency + typing)
    # Finished YouTube videos/streams: use the "Most replayed" graph and download only its peaks
    most_replayed: bool = True

    # --- Telegram -------------------------------------------------------------
    telegram_bot_token: str = ""
    telegram_owner_chat_id: int = 0  # only this user can approve / submit links
    telegram_webhook_secret: str = ""  # checked against X-Telegram-Bot-Api-Secret-Token

    # --- YouTube --------------------------------------------------------------
    youtube_client_secrets: Path | None = None  # client_secret.json (Desktop app type)
    youtube_privacy: str = "public"  # public | unlisted | private
    youtube_category_id: str = "20"  # fallback only: each clip gets a matching category (trailers -> 1, games -> 20)
    # Clips from the same video posted minutes apart look like duplicate spam: the next one is scheduled this
    # many minutes after the previous one (0 = off). "Publish now anyway" overrides it.
    publish_spacing_min: int = 90

    # --- Instagram ------------------------------------------------------------
    instagram_user_id: str = ""  # IG *Business/Creator* account id
    instagram_access_token: str = ""  # long-lived token (60 days, auto-refreshed)
    instagram_app_id: str = ""  # needed only for automatic token refresh
    instagram_app_secret: str = ""
    graph_api_version: str = GRAPH_API_VERSION

    # --- TikTok (Content Posting API) ---------------------------------------------
    tiktok_privacy: str = "SELF_ONLY"  # unaudited TikTok apps may only post privately

    # --- logs: text for a person, json for a server that collects them ---------
    log_format: str = "text"

    # --- misc -----------------------------------------------------------------
    default_hashtags: str = "#shorts"
    host: str = "127.0.0.1"
    port: int = 8000

    @field_validator("seller_gstin")
    @classmethod
    def _gstin(cls, v: str) -> str:
        if v and not valid_gstin(v):
            raise ValueError("SELLER_GSTIN is not a valid GSTIN")
        return v

    @field_validator("local_ai")
    @classmethod
    def _local_ai(cls, v: str) -> str:
        for part in filter(None, map(str.strip, v.split(","))):
            name, _, url = part.partition("=")
            if name not in ("ollama", "lmstudio", "openai") or not re.fullmatch(r"https?://[^\s@/]+(/\S*)?", url):
                raise ValueError("LOCAL_AI looks like ollama=http://localhost:11434,lmstudio=http://localhost:1234/v1")
        return v

    @property
    def local_ai_urls(self) -> dict[str, str]:
        parts = (p.strip().partition("=") for p in self.local_ai.split(",") if p.strip())
        return {name: url.rstrip("/") for name, _, url in parts}

    @field_validator("graph_api_version")
    @classmethod
    def _supported_graph_version(cls, v: str) -> str:
        """.env files copied from the old example pin v21.0, which would break Instagram and Facebook posting."""
        m = re.fullmatch(r"v?(\d+)(?:\.\d+)?", v.strip())
        if m and int(m.group(1)) <= RETIRED_GRAPH_API:
            log.warning("GRAPH_API_VERSION=%s is retired by Meta; using %s. Remove the line from .env.", v,
                        GRAPH_API_VERSION)
            return GRAPH_API_VERSION
        return v.strip()

    @property
    def mode(self) -> str:
        return "inline" if self.celery_eager else self.task_mode

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw_clips"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed_clips"

    @property
    def temp_dir(self) -> Path:
        return self.data_dir / "temp"

    @property
    def live_dir(self) -> Path:
        return self.data_dir / "live"

    @property
    def secrets_dir(self) -> Path:
        return self.data_dir / "secrets"

    @property
    def database(self) -> Path:
        return self.db_path or self.data_dir / "jobs.sqlite3"

    def ensure_dirs(self) -> None:
        for d in (self.raw_dir, self.processed_dir, self.temp_dir, self.live_dir, self.secrets_dir):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def _from_environment() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s


def get_settings() -> Settings:
    return current_settings() or _from_environment()


get_settings.cache_clear = _from_environment.cache_clear
