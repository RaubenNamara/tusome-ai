from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_url: str
    jwt_secret: str
    jwt_minutes: int = 60 * 8

    # The language engine talks to any OpenAI-compatible server
    # (llama.cpp's llama-server locally, vLLM later on a GPU host).
    llm_base_url: str = "http://127.0.0.1:8091"
    # The model asked for when no choice applies (a section of models/presets.ini).
    llm_model_name: str = "tusome-classic"
    llm_timeout_seconds: float = 180.0
    llm_max_tokens: int = 700
    # A second, larger model for work done ahead of time (scripts/prepare_explanations.py), where
    # quality matters more than speed. Empty: the live model is used.
    llm_prepare_url: str = ""
    # The model that writes NCDC lesson plans and schemes of work (app/ai/ncdc.py). Empty: the live model.
    llm_plans_url: str = ""
    llm_plans_model: str = ""  # e.g. tusome-scholar: lesson plans and schemes by a larger model
    # The search model Train uses (a section of models/presets.ini); empty: words only, no Train.
    llm_embed_model: str = "tusome-embed"
    # LibreOffice, to read old .doc/.xls/.ppt files added to the library (found by itself when empty).
    soffice_path: str = ""
    # read local names (Luganda, Runyankole...) the local way in read-aloud: app/ai/local_names.py
    local_names: bool = True
    # How many earlier messages of a conversation are sent back to the model.
    llm_history_messages: int = 12
    # Sharing the model server (app/ai/fair.py): answers written at once, plans written at once,
    # questions a student may ask in an hour (0: no limit), longest student answer in tokens.
    llm_parallel: int = 4
    llm_plan_parallel: int = 2
    student_hourly_limit: int = 30
    student_max_tokens: int = 500

    cors_origins: str = "http://localhost:5190"

    # Tusome (eSpace) connection. Content import reads published eNotes and the
    # curriculum only, over a read-only session; see app/integrations/tusome.py.
    tusome_db_url: str | None = None  # mysql+pymysql://user:pass@host:3306/espace
    # The school code Tusome sends at sign-in (TusomeAiController); saved page explanations use it
    tusome_school: str = "home"
    # Printed at the top of lesson plans and schemes of work, such as "ST. MARK'S COLLEGE NAMAGOMA".
    school_name: str = ""
    # The school's public website: scripts/import_school_site.py reads its public pages so the
    # assistants can answer questions about the school.
    school_site_url: str = ""
    # How often the API re-reads the school website's public facts (0 = only by the import script).
    school_refresh_hours: float = 6
    # Sign-in with Tusome: the secret shared with eSpace's TUSOME_AI_SSO_SECRET, and the
    # eSpace hand-off address the "Sign in with Tusome" button opens.
    tusome_sso_secret: str | None = None
    # while the shared secret is being changed: the old one, still accepted (empty it once both sides have the new one)
    tusome_sso_secret_previous: str | None = None
    tusome_sso_url: str | None = None
    # Tusome's own login page, for people who are not signed in to Tusome yet.
    tusome_login_url: str | None = None
    # Tusome's web addresses: the only pages allowed to send work to the tutor panel
    # inside Tusome's readers (comma separated).
    tusome_origins: str = ""

    @property
    def tusome_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.tusome_origins.split(",") if o.strip()]

    # Login lockout: this many failures within the window blocks that username.
    login_max_failures: int = 5
    login_window_seconds: int = 15 * 60

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
