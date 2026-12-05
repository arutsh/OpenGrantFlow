"""Local IP-to-country lookup through DB-IP Lite (specs/site-assistant-feedback).
Opened once at startup; any missing file, bad address or miss yields None, never an error."""

from pathlib import Path
from typing import Any, Protocol

import maxminddb

from app.core.logging import get_logger

logger = get_logger(__name__)


class _Reader(Protocol):
    def get(self, ip_address: str) -> Any: ...


_reader: _Reader | None = None


def open_reader(path: str) -> None:
    """Load the database at `path`, or log one warning and leave lookups returning None."""
    global _reader
    if not Path(path).is_file():
        _reader = None
        logger.warning("geoip_database_missing", path=path)
        return
    try:
        _reader = maxminddb.open_database(path)
    except Exception as exc:
        _reader = None
        logger.warning("geoip_database_unreadable", path=path, error_type=type(exc).__name__)


def set_reader(reader: _Reader | None) -> None:
    global _reader
    _reader = reader


def country_for(ip: str) -> str | None:
    """ISO 3166-1 alpha-2 code for `ip`, or None when unknown."""
    if _reader is None:
        return None
    try:
        record = _reader.get(ip)
    except (ValueError, TypeError):
        return None
    if not isinstance(record, dict):
        return None
    code = (record.get("country") or {}).get("iso_code")
    if isinstance(code, str) and len(code) == 2 and code.isalpha():
        return code.upper()
    return None
