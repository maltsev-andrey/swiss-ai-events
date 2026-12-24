"""All settings come from the environment (/etc/ki-events/env). No secrets in code."""
import os


def _get(name, default=None):
    v = os.environ.get(name)
    return v if v not in (None, "") else default


SDE_URL = _get("KIEV_SDE_URL", "https://swissdataevents.ch/events.json")
HTTP_TIMEOUT = int(_get("KIEV_HTTP_TIMEOUT", "30"))
USER_AGENT = _get("KIEV_USER_AGENT", "ki-events-monitor/0.1 (personal, daily fetch)")

DB_DSN = _get("KIEV_DB_DSN")                      # postgresql://ki_events:...@db-host:5432/ki_events

LLM_URL = _get("KIEV_LLM_URL")                    # LiteLLM gateway base URL, no trailing /v1
LLM_KEY = _get("KIEV_LLM_KEY")                    # virtual key ki-events-monitor
LLM_MODEL = _get("KIEV_LLM_MODEL", "qwen2.5-7b")
LLM_TIMEOUT = int(_get("KIEV_LLM_TIMEOUT", "120"))
LLM_MAX_CALLS = int(_get("KIEV_LLM_MAX_CALLS", "120"))   # per run
LLM_RPM = int(_get("KIEV_LLM_RPM", "12"))               # stay well under the key's rpm_limit

TG_TOKEN = _get("KIEV_TG_TOKEN")
TG_PUBLIC_CHAT_ID = _get("KIEV_TG_PUBLIC_CHAT_ID", _get("KIEV_TG_CHAT_ID"))   # @SwissAIEvents
TG_PRIVATE_CHAT_ID = _get("KIEV_TG_PRIVATE_CHAT_ID")                          # numeric id of your chat with the bot

HORIZON_DAYS = int(_get("KIEV_HORIZON_DAYS", "120"))    # personal digest window
PUBLIC_HORIZON_DAYS = int(_get("KIEV_PUBLIC_HORIZON_DAYS", "60"))
PUBLIC_ALERTS_PER_RUN = int(_get("KIEV_PUBLIC_ALERTS_PER_RUN", "5"))
OVERRIDES_FILE = _get("KIEV_OVERRIDES", "/etc/ki-events/overrides.json")                  # personal
PUBLIC_OVERRIDES_FILE = _get("KIEV_PUBLIC_OVERRIDES", "/etc/ki-events/overrides-public.json")
MANUAL_EVENTS_FILE = _get("KIEV_MANUAL_EVENTS", "/etc/ki-events/manual-events.json")
