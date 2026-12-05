"""Settings from environment / .env. One instance per process via get_settings()."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # SIE Serverless (US-region key)
    sie_api_key: str = ""
    sie_base_url: str = "https://api.superlinked.com"
    sie_fake: bool = False  # 1 = offline FakeSIE

    # Planner. Default is SIE-served Qwen3.8 (needs no Anthropic key); "anthropic" uses Claude.
    planner_provider: str = "sie"  # sie | anthropic
    planner_model: str = "claude-opus-5-5"
    planner_effort: str = "low"
    anthropic_api_key: str = ""

    # WhatsApp: simulator now, graph.facebook.com later
    graph_base_url: str = "http://localhost:8090"
    graph_api_version: str = "v26.0"
    wa_access_token: str = "sim-token"
    wa_app_secret: str = "sim-app-secret"
    wa_verify_token: str = "gaadidesk-verify"
    default_phone_number_id: str = "SIM_PHONE_ID"

    # Mocks
    portal_base_url: str = "http://localhost:8100/portal"
    ticketing_base_url: str = "http://localhost:8100/ticketing"

    # Behaviour
    burst_quiet_s: float = 8.0  # demo; 30 in production
    burst_max_wait_s: float = 90.0
    clarify_ttl_min: float = 30.0
    tz: str = "Asia/Kolkata"
    ablation_arm: str = "full"
    ops_token: str = "ops-dev-token"
    media_retention_days: int = 30  # stored media is deleted this long after incident close (see app/maintenance.py)

    # Paths
    db_path: str = str(ROOT / "gaadidesk.db")
    media_dir: str = str(ROOT / "data" / "media")
    index_dir: str = str(ROOT / "data" / "index")
    trace_dir: str = str(ROOT / "traces")
    config_dir: str = str(ROOT / "config")
    sops_dir: str = str(ROOT / "data" / "sops")
    agent_base_url: str = Field(default="http://localhost:8000")


@lru_cache
def get_settings() -> Settings:
    return Settings()
