"""Logging configuration with a redaction filter for API-key-like strings."""

from __future__ import annotations

import logging
import re
import sys

_SECRET_PATTERNS = [
    re.compile(r"gsk_[A-Za-z0-9]{8,}"),  # Groq keys
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)\S+"),
    re.compile(r"(?i)(authorization:\s*bearer\s+)\S+"),
]

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


class RedactSecretsFilter(logging.Filter):
    """Masks anything that looks like a credential before it is emitted."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = message
        for pattern in _SECRET_PATTERNS:
            redacted = pattern.sub(
                lambda m: (m.group(1) if m.groups() else "") + "***REDACTED***", redacted
            )
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def configure_logging(level: str | int = "INFO") -> None:
    """Configure the ``transmutiq`` logger hierarchy (idempotent)."""
    logger = logging.getLogger("transmutiq")
    logger.setLevel(level)
    if not any(getattr(h, "_transmutiq", False) for h in logger.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        handler.addFilter(RedactSecretsFilter())
        handler._transmutiq = True  # type: ignore[attr-defined]
        logger.addHandler(handler)
    logger.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return a child of the ``transmutiq`` logger."""
    if not name.startswith("transmutiq"):
        name = f"transmutiq.{name}"
    return logging.getLogger(name)
