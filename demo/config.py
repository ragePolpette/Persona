"""Configuration shared by the static page and the demo API."""

import re
from urllib.parse import urlsplit

LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def validate_origin(value: str) -> str:
    if any(character.isspace() or ord(character) < 33 for character in value):
        raise ValueError("An origin cannot contain whitespace.")
    parsed = urlsplit(value)
    port = parsed.port
    if port in ({"http": 80, "https": 443}.get(parsed.scheme), 0):
        raise ValueError("Omit the default port and avoid port zero.")
    if value != f"{parsed.scheme}://{parsed.netloc.lower()}":
        raise ValueError("Provide the complete, lowercase origin.")
    host = parsed.hostname
    if not host or (host != "::1" and not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host)):
        raise ValueError("Provide a valid hostname.")
    if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        raise ValueError("Provide an origin, without a path or credentials.")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in LOOPBACK):
        raise ValueError("Use HTTPS, or HTTP on localhost for development.")
    return value
