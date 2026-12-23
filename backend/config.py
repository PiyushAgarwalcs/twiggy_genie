"""
Loads required application settings and configures JSON logging.
Where it fits       : application setup.
Used by             : backend.main.
Key rules           : required secrets and database settings must be present at startup.
"""

import json
import logging
import os
from datetime import UTC, datetime

from dotenv import load_dotenv

load_dotenv()


def required_setting(name: str) -> str:
    """Returns a required setting or raises a clear startup error."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Required setting {name} is missing")
    return value


DATABASE_URL = required_setting("DATABASE_URL")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
MCP_URL = os.getenv("MCP_URL", f"http://127.0.0.1:{os.getenv('PORT', '8000')}/mcp")
TOKEN_SECRET = required_setting("TOKEN_SECRET")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
MCP_ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("MCP_ALLOWED_HOSTS", "localhost:*,127.0.0.1:*,[::1]:*").split(",")
    if host.strip()
]
OPENING_HOURS_CHECK_ENABLED = os.getenv(
    "OPENING_HOURS_CHECK_ENABLED", "true"
).strip().lower() not in {"false", "0", "no"}
ORDER_STATUS_INTERVAL_SECONDS = max(0.01, float(os.getenv("ORDER_STATUS_INTERVAL_SECONDS", "5")))


class JsonFormatter(logging.Formatter):
    """Formats log records as one JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        """Returns the record with timestamp, severity, and message as JSON."""
        return json.dumps(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "level": record.levelname,
                "message": record.getMessage(),
            }
        )


logging.basicConfig(level=logging.INFO, handlers=[logging.StreamHandler()])
logging.getLogger().handlers[0].setFormatter(JsonFormatter())
