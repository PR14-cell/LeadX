"""Private encrypted storage for API keys on the local backend host."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import json
import os
import re
import secrets
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.core.config import Settings

AIProviderChoice = Literal["auto", "gemini", "openai", "heuristic"]
SecretSource = Literal["vault", "env", "none"]


@dataclass
class VaultPayload:
    cms_npi_enabled: bool | None = None
    cms_npi_url: str | None = None
    cms_npi_api_key: str | None = None
    google_maps_api_key: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    openai_api_key: str | None = None
    openai_model: str | None = None
    openai_base_url: str | None = None
    ai_provider: AIProviderChoice = "auto"
    outbound_api_max_concurrency: int | None = None
    outbound_web_max_concurrency: int | None = None
    outbound_min_delay_ms: int | None = None
    outbound_jitter_ms: int | None = None
    outbound_max_retries: int | None = None
    outbound_circuit_failures: int | None = None
    outbound_circuit_cooldown_sec: int | None = None
    google_places_daily_quota: int | None = None
    rdap_lookup_enabled: bool | None = None


@dataclass
class EffectiveSecrets:
    cms_npi_configured: bool
    cms_npi_source: SecretSource
    cms_npi_url: str
    cms_npi_api_key: str | None
    google_maps_api_key: str | None
    google_maps_source: SecretSource
    gemini_api_key: str | None
    gemini_source: SecretSource
    gemini_model: str
    openai_api_key: str | None
    openai_source: SecretSource
    openai_model: str
    openai_base_url: str
    ai_provider: AIProviderChoice


def _vault_dir(settings: Settings) -> Path:
    cache_path = Path(settings.discovery_cache_path)
    return cache_path.parent


def vault_file_path(settings: Settings) -> Path:
    return _vault_dir(settings) / "private_vault.dat"


def vault_key_path(settings: Settings) -> Path:
    return _vault_dir(settings) / ".vault.key"


def _restrict_permissions(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _dpapi_protect(plaintext: bytes) -> bytes | None:
    if os.name != "nt":
        return None
    try:
        crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        in_buf = (ctypes.c_ubyte * len(plaintext)).from_buffer_copy(plaintext)
        in_blob = _DataBlob(len(plaintext), in_buf)
        out_blob = _DataBlob()
        # CRYPTPROTECT_UI_FORBIDDEN = 0x01
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            0x01,
            ctypes.byref(out_blob),
        )
        if not ok:
            return None
        try:
            return bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _dpapi_unprotect(ciphertext: bytes) -> bytes | None:
    if os.name != "nt":
        return None
    try:
        crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        in_buf = (ctypes.c_ubyte * len(ciphertext)).from_buffer_copy(ciphertext)
        in_blob = _DataBlob(len(ciphertext), in_buf)
        out_blob = _DataBlob()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            0x01,
            ctypes.byref(out_blob),
        )
        if not ok:
            return None
        try:
            return bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _load_or_create_master_key(settings: Settings) -> bytes:
    key_path = vault_key_path(settings)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.exists():
        raw = key_path.read_bytes()
        if len(raw) >= 32:
            return raw[:32]
    key = secrets.token_bytes(32)
    key_path.write_bytes(key)
    _restrict_permissions(key_path)
    return key


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def _encrypt_with_key(key: bytes, plaintext: bytes) -> bytes:
    enc_key = hashlib.sha256(key + b"enc").digest()
    mac_key = hashlib.sha256(key + b"mac").digest()
    nonce = secrets.token_bytes(16)
    stream = _keystream(enc_key, nonce, len(plaintext))
    cipher = bytes(a ^ b for a, b in zip(plaintext, stream, strict=True))
    tag = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()
    return nonce + tag + cipher


def _decrypt_with_key(key: bytes, token: bytes) -> bytes | None:
    if len(token) < 48:
        return None
    enc_key = hashlib.sha256(key + b"enc").digest()
    mac_key = hashlib.sha256(key + b"mac").digest()
    nonce = token[:16]
    tag = token[16:48]
    cipher = token[48:]
    expected = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        return None
    stream = _keystream(enc_key, nonce, len(cipher))
    return bytes(a ^ b for a, b in zip(cipher, stream, strict=True))


def _serialize_vault(payload: VaultPayload) -> bytes:
    data = {
        "cms_npi_enabled": payload.cms_npi_enabled,
        "cms_npi_url": payload.cms_npi_url,
        "cms_npi_api_key": payload.cms_npi_api_key,
        "google_maps_api_key": payload.google_maps_api_key,
        "gemini_api_key": payload.gemini_api_key,
        "gemini_model": payload.gemini_model,
        "openai_api_key": payload.openai_api_key,
        "openai_model": payload.openai_model,
        "openai_base_url": payload.openai_base_url,
        "ai_provider": payload.ai_provider,
        "outbound_api_max_concurrency": payload.outbound_api_max_concurrency,
        "outbound_web_max_concurrency": payload.outbound_web_max_concurrency,
        "outbound_min_delay_ms": payload.outbound_min_delay_ms,
        "outbound_jitter_ms": payload.outbound_jitter_ms,
        "outbound_max_retries": payload.outbound_max_retries,
        "outbound_circuit_failures": payload.outbound_circuit_failures,
        "outbound_circuit_cooldown_sec": payload.outbound_circuit_cooldown_sec,
        "google_places_daily_quota": payload.google_places_daily_quota,
        "rdap_lookup_enabled": payload.rdap_lookup_enabled,
    }
    return json.dumps(data).encode("utf-8")


def _clean_int(val: object, min_v: int, max_v: int) -> int | None:
    if isinstance(val, int) and not isinstance(val, bool):
        return max(min_v, min(max_v, val))
    return None


def _deserialize_vault(raw_bytes: bytes) -> VaultPayload:
    parsed = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(parsed, dict):
        return VaultPayload()
    provider = parsed.get("ai_provider") or "auto"
    if provider not in {"auto", "gemini", "openai", "heuristic"}:
        provider = "auto"
    cms_flag = parsed.get("cms_npi_enabled")
    if not isinstance(cms_flag, bool):
        cms_flag = None
    return VaultPayload(
        cms_npi_enabled=cms_flag,
        cms_npi_url=_clean_opt(parsed.get("cms_npi_url")),
        cms_npi_api_key=_clean_opt(parsed.get("cms_npi_api_key")),
        google_maps_api_key=_clean_opt(parsed.get("google_maps_api_key")),
        gemini_api_key=_clean_opt(parsed.get("gemini_api_key")),
        gemini_model=_clean_opt(parsed.get("gemini_model")),
        openai_api_key=_clean_opt(parsed.get("openai_api_key")),
        openai_model=_clean_opt(parsed.get("openai_model")),
        openai_base_url=_clean_opt(parsed.get("openai_base_url")),
        ai_provider=provider,
        outbound_api_max_concurrency=_clean_int(parsed.get("outbound_api_max_concurrency"), 1, 10),
        outbound_web_max_concurrency=_clean_int(parsed.get("outbound_web_max_concurrency"), 1, 6),
        outbound_min_delay_ms=_clean_int(parsed.get("outbound_min_delay_ms"), 0, 10000),
        outbound_jitter_ms=_clean_int(parsed.get("outbound_jitter_ms"), 0, 10000),
        outbound_max_retries=_clean_int(parsed.get("outbound_max_retries"), 0, 5),
        outbound_circuit_failures=_clean_int(parsed.get("outbound_circuit_failures"), 1, 20),
        outbound_circuit_cooldown_sec=_clean_int(
            parsed.get("outbound_circuit_cooldown_sec"), 10, 3600
        ),
        google_places_daily_quota=_clean_int(
            parsed.get("google_places_daily_quota"), 0, 100000
        ),
        rdap_lookup_enabled=(
            parsed.get("rdap_lookup_enabled")
            if isinstance(parsed.get("rdap_lookup_enabled"), bool)
            else None
        ),
    )


def _clean_opt(value: str | None) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    return None


def load_vault(settings: Settings) -> VaultPayload:
    """Read privately stored API secrets from disk without touching .env or logs."""
    vpath = vault_file_path(settings)
    if not vpath.exists():
        return VaultPayload()
    try:
        envelope = json.loads(vpath.read_text(encoding="utf-8"))
        scheme = envelope.get("scheme")
        raw_b64 = envelope.get("data", "")
        raw_bytes = base64.b64decode(raw_b64.encode("ascii"))
        plaintext: bytes | None = None
        if scheme == "dpapi":
            plaintext = _dpapi_unprotect(raw_bytes)
        elif scheme == "hmac-ctr":
            key_path = vault_key_path(settings)
            if key_path.exists():
                plaintext = _decrypt_with_key(key_path.read_bytes()[:32], raw_bytes)
        if not plaintext:
            return VaultPayload()
        return _deserialize_vault(plaintext)
    except Exception:
        return VaultPayload()


def save_vault(settings: Settings, payload: VaultPayload) -> VaultPayload:
    """Encrypt and save API secrets privately on the backend filesystem."""
    vpath = vault_file_path(settings)
    vpath.parent.mkdir(parents=True, exist_ok=True)

    plaintext = _serialize_vault(payload)
    dpapi_blob = _dpapi_protect(plaintext)
    if dpapi_blob is not None:
        envelope = {
            "version": 1,
            "scheme": "dpapi",
            "data": base64.b64encode(dpapi_blob).decode("ascii"),
        }
    else:
        master_key = _load_or_create_master_key(settings)
        encrypted = _encrypt_with_key(master_key, plaintext)
        envelope = {
            "version": 1,
            "scheme": "hmac-ctr",
            "data": base64.b64encode(encrypted).decode("ascii"),
        }

    vpath.write_text(json.dumps(envelope, indent=2), encoding="utf-8")
    _restrict_permissions(vpath)
    return payload


def mask_secret(value: str | None) -> str | None:
    """Return a non-recoverable masked hint like 'AIza••••8X9q' for UI status."""
    cleaned = _clean_opt(value)
    if not cleaned:
        return None
    if len(cleaned) <= 8:
        return f"••••{cleaned[-2:]}" if len(cleaned) > 2 else "••••"
    return f"{cleaned[:4]}••••{cleaned[-4:]}"


def sanitize_error_message(message: str, *secrets_to_scrub: str | None) -> str:
    """Strip any API key substrings or query parameters from diagnostic text."""
    cleaned = re.sub(r"([?&]key=)[^&\s]+", r"\1[REDACTED]", message)
    for secret in secrets_to_scrub:
        if secret and len(secret.strip()) >= 6:
            cleaned = cleaned.replace(secret.strip(), "[REDACTED]")
    return cleaned[:400]


def resolve_effective_secrets(settings: Settings) -> EffectiveSecrets:
    """Resolve effective keys giving priority to private saved vault, then .env."""
    vault = load_vault(settings)

    env_cms_explicit = bool((os.environ.get("NPI_REGISTRY_URL") or "").strip())
    if vault.cms_npi_enabled is False:
        cms_configured = False
        cms_src: SecretSource = "none"
    elif vault.cms_npi_enabled is True or vault.cms_npi_url:
        cms_configured = True
        cms_src = "vault"
    elif env_cms_explicit:
        cms_configured = True
        cms_src = "env"
    else:
        cms_configured = False
        cms_src = "none"

    cms_url = vault.cms_npi_url or settings.npi_registry_url
    cms_key = vault.cms_npi_api_key

    env_gmaps = (
        settings.google_maps_api_key.get_secret_value().strip()
        if settings.google_maps_api_key
        else None
    ) or None
    env_gemini = (
        settings.gemini_api_key.get_secret_value().strip()
        if settings.gemini_api_key
        else None
    ) or None
    env_openai = (
        settings.openai_api_key.get_secret_value().strip()
        if settings.openai_api_key
        else None
    ) or None

    gmaps_key = vault.google_maps_api_key or env_gmaps
    gmaps_src: SecretSource = (
        "vault" if vault.google_maps_api_key else ("env" if env_gmaps else "none")
    )

    gemini_key = vault.gemini_api_key or env_gemini
    gemini_src: SecretSource = (
        "vault" if vault.gemini_api_key else ("env" if env_gemini else "none")
    )

    openai_key = vault.openai_api_key or env_openai
    openai_src: SecretSource = (
        "vault" if vault.openai_api_key else ("env" if env_openai else "none")
    )

    return EffectiveSecrets(
        cms_npi_configured=cms_configured,
        cms_npi_source=cms_src,
        cms_npi_url=cms_url,
        cms_npi_api_key=cms_key,
        google_maps_api_key=gmaps_key,
        google_maps_source=gmaps_src,
        gemini_api_key=gemini_key,
        gemini_source=gemini_src,
        gemini_model=vault.gemini_model or settings.gemini_model,
        openai_api_key=openai_key,
        openai_source=openai_src,
        openai_model=vault.openai_model or settings.openai_model,
        openai_base_url=vault.openai_base_url or settings.openai_base_url,
        ai_provider=vault.ai_provider,
    )
