"""Settings from environment variables (and an optional .env file next to the repo root)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]          # repo root (bhavsetu-prototype/)


def _load_dotenv() -> None:
    """Read .env (project root, then backend/). Like other .env readers: a later line overrides an earlier one,
    the root file overrides backend/, and real environment variables override both."""
    found: dict[str, str] = {}
    for candidate in (ROOT / "backend" / ".env", ROOT / ".env"):
        if not candidate.exists():
            continue
        # utf-8-sig: Windows Notepad may start the file with an invisible byte-order mark
        for line in candidate.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip().strip('"').strip("'")
            if value:                                   # an empty value in .env means "use the default"
                found[key.strip()] = value
    for key, value in found.items():
        current = os.environ.get(key)
        if current is not None and current != value:
            # Common in VS Code: the terminal kept an old copy of .env. Say so instead of failing silently.
            print(f"BhavSetu: {key} is set in this terminal to {current!r}, which overrides .env ({value!r}). "
                  f"Open a new terminal, or run: Remove-Item Env:{key}   (macOS/Linux: unset {key})",
                  file=sys.stderr)
        os.environ.setdefault(key, value)


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    return default if raw is None else raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    llm: str = "auto"                      # auto | mock | sarvam
    sarvam_api_key: str = ""
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_model: str = "sarvam-105b"
    sarvam_reasoning_effort: str = "none"   # none | low | medium | high
    sarvam_stt_model: str = "saaras:v4"
    db_path: str = str(ROOT / "backend" / "bhavsetu.db")
    demo_today: str = ""                   # YYYY-MM-DD; empty = real date
    reply_window_sec: int = 15             # wait before reminding a silent supplier
    grace_sec: int = 15                    # wait after the reminder before moving on
    live_reply_window_sec: int = 180       # the same waits when a real supplier is on WhatsApp
    live_grace_sec: int = 120
    min_quotes: int = 3
    autopilot: bool = True                 # simulated suppliers reply on their own
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_graph_version: str = "v24.0"
    whatsapp_business_account_id: str = "" # only needed to check template approval from the setup page
    whatsapp_template_rfq: str = "bhavsetu_rfq"
    whatsapp_template_update: str = "bhavsetu_update"
    whatsapp_hello_world_fallback: bool = True   # last resort on Meta's test number
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""      # random string; Telegram echoes it on every webhook call
    telegram_link_code: str = ""           # optional: lets a person type "/link owner <code>" in the bot
    telegram_links: str = ""               # "owner=123456789;sup_b=987654321" (Telegram chat ids)
    contacts_file: str = ""                # optional JSON mapping contact ids to real phone numbers
    links: str = ""                        # "owner=+9198...;sup_b=+9197..." (same idea, as one env var)
    public_base_url: str = ""              # e.g. https://name.ngrok-free.app; learned from requests if empty
    admin_key: str = ""                    # protects /setup when the app is on the internet
    contact_email: str = ""                # shown on /privacy for data deletion requests
    owner_upi_id: str = ""                 # the factory's own UPI ID for buyers' payment pages (sample if empty)
    owner_payee_name: str = ""             # name shown on those pages; the unit's name if empty
    extra: dict = field(default_factory=dict)

    @property
    def llm_mode(self) -> str:
        if self.llm in ("mock", "sarvam"):
            return self.llm
        return "sarvam" if self.sarvam_api_key else "mock"

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token)

    @property
    def whatsapp_enabled(self) -> bool:
        return bool(self.whatsapp_token and self.whatsapp_phone_number_id)


def load_settings() -> Settings:
    _load_dotenv()
    e = os.environ.get
    return Settings(
        llm=e("BHAVSETU_LLM", "auto"),
        sarvam_api_key=e("SARVAM_API_KEY", ""),
        sarvam_base_url=e("SARVAM_BASE_URL", "https://api.sarvam.ai"),
        sarvam_model=e("SARVAM_MODEL", "sarvam-105b"),
        sarvam_reasoning_effort=e("SARVAM_REASONING_EFFORT", "none"),
        sarvam_stt_model=e("SARVAM_STT_MODEL", "saaras:v4"),
        db_path=e("BHAVSETU_DB") or str(ROOT / "backend" / "bhavsetu.db"),
        demo_today=e("BHAVSETU_DEMO_TODAY", ""),
        reply_window_sec=int(e("RFQ_REPLY_WINDOW_SEC", "15")),
        grace_sec=int(e("RFQ_GRACE_SEC", "15")),
        live_reply_window_sec=int(e("LIVE_REPLY_WINDOW_SEC", "180")),
        live_grace_sec=int(e("LIVE_GRACE_SEC", "120")),
        min_quotes=int(e("MIN_QUOTES", "3")),
        autopilot=_bool("AUTOPILOT", True),
        whatsapp_token=e("WHATSAPP_TOKEN", ""),
        whatsapp_phone_number_id=e("WHATSAPP_PHONE_NUMBER_ID", ""),
        whatsapp_verify_token=e("WHATSAPP_VERIFY_TOKEN", ""),
        whatsapp_app_secret=e("WHATSAPP_APP_SECRET", ""),
        whatsapp_graph_version=e("WHATSAPP_GRAPH_VERSION", "v24.0"),
        whatsapp_business_account_id=e("WHATSAPP_BUSINESS_ACCOUNT_ID", ""),
        whatsapp_template_rfq=e("WHATSAPP_TEMPLATE_RFQ", "bhavsetu_rfq"),
        whatsapp_template_update=e("WHATSAPP_TEMPLATE_UPDATE", "bhavsetu_update"),
        whatsapp_hello_world_fallback=_bool("WHATSAPP_HELLO_WORLD_FALLBACK", True),
        telegram_bot_token=e("TELEGRAM_BOT_TOKEN", ""),
        telegram_webhook_secret=e("TELEGRAM_WEBHOOK_SECRET", ""),
        telegram_link_code=e("TELEGRAM_LINK_CODE", ""),
        telegram_links=e("BHAVSETU_TELEGRAM_LINKS", ""),
        contacts_file=e("BHAVSETU_CONTACTS_FILE", ""),
        links=e("BHAVSETU_LINKS", ""),
        public_base_url=e("PUBLIC_BASE_URL", "").rstrip("/"),
        admin_key=e("BHAVSETU_ADMIN_KEY", ""),
        contact_email=e("BHAVSETU_CONTACT_EMAIL", ""),
        owner_upi_id=e("OWNER_UPI_ID", "").strip(),
        owner_payee_name=e("OWNER_PAYEE_NAME", "").strip(),
    )
