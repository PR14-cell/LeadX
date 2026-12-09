import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit


def normalize_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    normalized = normalized.casefold()
    return " ".join(re.findall(r"[a-z0-9]+", normalized))


def normalize_domain(value: str | None) -> str | None:
    if not value:
        return None
    candidate = value.strip()
    if not candidate:
        return None
    parsed = urlsplit(candidate if "://" in candidate else f"//{candidate}")
    host = parsed.hostname
    if not host:
        return None
    try:
        normalized = host.rstrip(".").encode("idna").decode("ascii").casefold()
    except UnicodeError:
        return None
    return normalized.removeprefix("www.")


def normalize_phone(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    if len(digits) == 10:
        return f"1{digits}"
    if len(digits) == 11 and digits.startswith("1"):
        return digits
    return digits or None


def normalize_npi(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if len(digits) != 10:
        raise ValueError("NPI must contain exactly 10 digits")
    return digits


def normalize_address(*parts: str | None) -> str:
    return normalize_name(" ".join(part for part in parts if part))


def normalize_email(value: str) -> str:
    return value.strip().casefold()


def normalize_profile_url(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlsplit(value.strip())
    if parsed.scheme.casefold() not in {"http", "https"} or not parsed.hostname:
        return None
    hostname = parsed.hostname.encode("idna").decode("ascii").casefold()
    netloc = hostname if parsed.port is None else f"{hostname}:{parsed.port}"
    path = re.sub(r"/+", "/", parsed.path).rstrip("/")
    return urlunsplit((parsed.scheme.casefold(), netloc, path, "", ""))
