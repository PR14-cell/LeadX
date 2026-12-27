"""Private encrypted storage for API keys on the local backend host.

Supports Windows DPAPI (`dpapi-v2`) on Windows desktops and maintained
authenticated encryption (`aes-256-gcm`, version 2) on Linux/Docker or
when an explicit `VAULT_MASTER_KEY` is supplied. Automatically migrates
legacy v1 vaults (`hmac-ctr` / `dpapi`) on read and supports passphrase-
protected key backup and recovery without exposing plaintext secrets.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from app.core.config import Settings

logger = logging.getLogger(__name__)

AIProviderChoice = Literal["auto", "gemini", "openai", "heuristic"]
SecretSource = Literal["vault", "env", "none"]

_VAULT_AAD_V2 = b"leadx-private-vault-v2"
_RECOVERY_AAD_V2 = b"leadx-vault-recovery-v2"
_PBKDF2_ITERATIONS = 600_000
_MAX_RECOVERY_ITERATIONS = 1_500_000
_VAULT_LOCK = threading.Lock()
_VAULT_CACHE: dict[str, tuple[int, int, VaultPayload]] = {}


class VaultError(RuntimeError):
    """Raised when vault encryption, decryption, or recovery operations fail safely."""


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


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    """Write sensitive file atomically with restrictive 0o600 permissions before replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{secrets.token_hex(6)}.tmp")
    fd = os.open(str(tmp_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        _restrict_permissions(tmp_path)
        os.replace(str(tmp_path), str(target))
        _restrict_permissions(target)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _invalidate_vault_cache(vpath: Path) -> None:
    with _VAULT_LOCK:
        _VAULT_CACHE.pop(str(vpath), None)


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


def _parse_configured_master_key(settings: Settings) -> bytes | None:
    raw_secret = (
        settings.vault_master_key.get_secret_value().strip()
        if settings.vault_master_key
        else ""
    )
    if not raw_secret:
        return None
    # Accept exact 64-char hex, base64 32-byte key, or derive 256-bit key via SHA-256
    if re.fullmatch(r"[0-9a-fA-F]{64}", raw_secret):
        return bytes.fromhex(raw_secret)
    try:
        decoded = base64.b64decode(raw_secret.encode("ascii"), validate=True)
        if len(decoded) == 32:
            return decoded
    except Exception:
        logger.warning(
            "VAULT_MASTER_KEY is neither 64-char hex nor valid 32-byte base64; "
            "deriving key via SHA-256."
        )
    return hashlib.sha256(raw_secret.encode("utf-8")).digest()


def _key_fingerprint(key: bytes) -> str:
    return hashlib.sha256(b"leadx-key-fp:" + key).hexdigest()[:16]


def _load_or_create_master_key(settings: Settings) -> bytes:
    configured = _parse_configured_master_key(settings)
    if configured is not None:
        return configured

    key_path = vault_key_path(settings)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    with _VAULT_LOCK:
        if key_path.exists():
            raw = key_path.read_bytes()
            if len(raw) >= 32:
                return raw[:32]
        key = secrets.token_bytes(32)
        _atomic_write_bytes(key_path, key)
        return key


def _get_existing_master_key(settings: Settings) -> bytes | None:
    configured = _parse_configured_master_key(settings)
    if configured is not None:
        return configured
    key_path = vault_key_path(settings)
    if key_path.exists():
        raw = key_path.read_bytes()
        if len(raw) >= 32:
            return raw[:32]
    return None


def _encrypt_aes_gcm(
    key: bytes, plaintext: bytes, *, aad: bytes = _VAULT_AAD_V2
) -> tuple[bytes, bytes]:
    if len(key) != 32:
        raise VaultError("Vault encryption key must be 256 bits.")
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
    return nonce, ciphertext


def _decrypt_aes_gcm(
    key: bytes, nonce: bytes, ciphertext: bytes, *, aad: bytes = _VAULT_AAD_V2
) -> bytes | None:
    if len(key) != 32 or len(nonce) != 12 or len(ciphertext) < 16:
        return None
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, aad)
    except InvalidTag:
        return None


def _legacy_v1_keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def _decrypt_legacy_v1_with_key(key: bytes, token: bytes) -> bytes | None:
    """Decrypt legacy v1 (`hmac-ctr`) vaults solely for one-way migration to AES-256-GCM."""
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
    stream = _legacy_v1_keystream(enc_key, nonce, len(cipher))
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


def _clean_opt(value: str | None) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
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


def load_vault(settings: Settings, *, raise_on_error: bool = False) -> VaultPayload:
    """Read privately stored API secrets and auto-migrate legacy v1 envelopes to v2."""
    vpath = vault_file_path(settings)
    if not vpath.exists():
        _invalidate_vault_cache(vpath)
        return VaultPayload()
    try:
        st = vpath.stat()
        cache_key = str(vpath)
        if not raise_on_error:
            with _VAULT_LOCK:
                cached = _VAULT_CACHE.get(cache_key)
                if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                    return VaultPayload(**cached[2].__dict__)
    except OSError:
        pass

    try:
        envelope = json.loads(vpath.read_text(encoding="utf-8"))
        version = int(envelope.get("version") or 1)
        scheme = str(envelope.get("scheme") or "")
        plaintext: bytes | None = None
        needs_migration = version < 2

        if scheme in {"dpapi", "dpapi-v2"}:
            raw_bytes = base64.b64decode(str(envelope.get("data", "")).encode("ascii"))
            plaintext = _dpapi_unprotect(raw_bytes)
        elif scheme == "aes-256-gcm":
            key = _get_existing_master_key(settings)
            if key is not None:
                nonce = base64.b64decode(str(envelope.get("nonce", "")).encode("ascii"))
                ciphertext = base64.b64decode(str(envelope.get("data", "")).encode("ascii"))
                plaintext = _decrypt_aes_gcm(key, nonce, ciphertext, aad=_VAULT_AAD_V2)
        elif scheme == "hmac-ctr":
            key = _get_existing_master_key(settings)
            if key is not None:
                raw_bytes = base64.b64decode(str(envelope.get("data", "")).encode("ascii"))
                plaintext = _decrypt_legacy_v1_with_key(key, raw_bytes)
                needs_migration = plaintext is not None

        if not plaintext:
            logger.warning(
                "Failed to decrypt private vault envelope (scheme=%s).",
                scheme or "unknown",
            )
            if raise_on_error:
                raise VaultError(
                    "Existing private vault could not be decrypted; refusing to overwrite."
                )
            return VaultPayload()

        payload = _deserialize_vault(plaintext)
        if needs_migration:
            try:
                save_vault(settings, payload)
                logger.info("Migrated legacy private vault envelope to v2.")
            except Exception as mig_exc:
                logger.warning("Legacy vault migration skipped (%s).", type(mig_exc).__name__)
        try:
            st_after = vpath.stat()
            with _VAULT_LOCK:
                _VAULT_CACHE[str(vpath)] = (
                    st_after.st_mtime_ns,
                    st_after.st_size,
                    VaultPayload(**payload.__dict__),
                )
        except OSError:
            pass
        return payload
    except VaultError:
        raise
    except Exception as exc:
        logger.warning("Private vault read failed safely (%s).", type(exc).__name__)
        if raise_on_error:
            raise VaultError(
                "Existing private vault is corrupted or unreadable; refusing to overwrite."
            ) from exc
        return VaultPayload()


def save_vault(
    settings: Settings,
    payload: VaultPayload,
    *,
    prefer_dpapi: bool = True,
) -> VaultPayload:
    """Encrypt and save API secrets privately using Windows DPAPI or AES-256-GCM (v2)."""
    vpath = vault_file_path(settings)
    vpath.parent.mkdir(parents=True, exist_ok=True)

    plaintext = _serialize_vault(payload)
    use_explicit_key = _parse_configured_master_key(settings) is not None
    dpapi_blob = _dpapi_protect(plaintext) if (prefer_dpapi and not use_explicit_key) else None

    if dpapi_blob is not None:
        envelope: dict[str, Any] = {
            "version": 2,
            "scheme": "dpapi-v2",
            "data": base64.b64encode(dpapi_blob).decode("ascii"),
        }
    else:
        master_key = _load_or_create_master_key(settings)
        nonce, encrypted = _encrypt_aes_gcm(master_key, plaintext, aad=_VAULT_AAD_V2)
        envelope = {
            "version": 2,
            "scheme": "aes-256-gcm",
            "key_id": _key_fingerprint(master_key),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "data": base64.b64encode(encrypted).decode("ascii"),
        }

    _atomic_write_bytes(vpath, json.dumps(envelope, indent=2).encode("utf-8"))
    _invalidate_vault_cache(vpath)
    return payload


def _derive_recovery_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=_PBKDF2_ITERATIONS,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def export_key_recovery_bundle(settings: Settings, recovery_passphrase: str) -> dict[str, Any]:
    """Export an encrypted backup bundle of the vault master key protected by passphrase."""
    clean_pass = (recovery_passphrase or "").strip()
    if len(clean_pass) < 12:
        raise VaultError("Recovery passphrase must be at least 12 characters long.")

    master_key = _load_or_create_master_key(settings)
    salt = secrets.token_bytes(16)
    wrapping_key = _derive_recovery_key(clean_pass, salt)
    nonce, encrypted_key = _encrypt_aes_gcm(wrapping_key, master_key, aad=_RECOVERY_AAD_V2)
    return {
        "version": 2,
        "scheme": "pbkdf2-aes-256-gcm",
        "iterations": _PBKDF2_ITERATIONS,
        "key_id": _key_fingerprint(master_key),
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "wrapped_key": base64.b64encode(encrypted_key).decode("ascii"),
    }


def restore_vault_recovery_bundle(
    settings: Settings, bundle: dict[str, Any], recovery_passphrase: str
) -> str:
    """Restore a vault master key from a passphrase-encrypted recovery bundle."""
    clean_pass = (recovery_passphrase or "").strip()
    if not clean_pass:
        raise VaultError("Recovery passphrase is required.")
    if str(bundle.get("scheme") or "") != "pbkdf2-aes-256-gcm":
        raise VaultError("Unsupported recovery bundle scheme.")

    try:
        salt = base64.b64decode(str(bundle["salt"]).encode("ascii"))
        nonce = base64.b64decode(str(bundle["nonce"]).encode("ascii"))
        wrapped = base64.b64decode(str(bundle["wrapped_key"]).encode("ascii"))
    except Exception as exc:
        raise VaultError("Recovery bundle format is invalid.") from exc

    try:
        raw_iters = int(bundle.get("iterations") or _PBKDF2_ITERATIONS)
    except (TypeError, ValueError) as exc:
        raise VaultError("Recovery bundle iteration count is invalid.") from exc
    if raw_iters < 100_000 or raw_iters > _MAX_RECOVERY_ITERATIONS:
        raise VaultError(
            f"Recovery bundle iterations must be between 100000 and {_MAX_RECOVERY_ITERATIONS}."
        )
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=raw_iters,
    )
    wrapping_key = kdf.derive(clean_pass.encode("utf-8"))
    master_key = _decrypt_aes_gcm(wrapping_key, nonce, wrapped, aad=_RECOVERY_AAD_V2)
    if master_key is None or len(master_key) != 32:
        raise VaultError("Recovery passphrase invalid or bundle failed authentication tag check.")

    expected_fp = str(bundle.get("key_id") or "")
    actual_fp = _key_fingerprint(master_key)
    if expected_fp and expected_fp != actual_fp:
        raise VaultError("Restored key fingerprint does not match bundle metadata.")

    key_path = vault_key_path(settings)
    _atomic_write_bytes(key_path, master_key)
    _invalidate_vault_cache(vault_file_path(settings))
    return actual_fp


def get_vault_metadata(settings: Settings) -> dict[str, Any]:
    """Return non-secret encryption metadata about the current vault envelope."""
    vpath = vault_file_path(settings)
    master = _get_existing_master_key(settings)
    key_fp = _key_fingerprint(master) if master else None
    if not vpath.exists():
        return {
            "exists": False,
            "version": 2,
            "scheme": "dpapi-v2" if os.name == "nt" else "aes-256-gcm",
            "key_id": key_fp,
        }
    try:
        envelope = json.loads(vpath.read_text(encoding="utf-8"))
        return {
            "exists": True,
            "version": int(envelope.get("version") or 1),
            "scheme": str(envelope.get("scheme") or "unknown"),
            "key_id": envelope.get("key_id") or key_fp,
        }
    except Exception:
        return {"exists": True, "version": 0, "scheme": "unreadable", "key_id": key_fp}


def mask_secret(value: str | None) -> str | None:
    """Return a non-recoverable masked hint like 'AIza••••8X9q' for UI status."""
    cleaned = _clean_opt(value)
    if not cleaned:
        return None
    if len(cleaned) <= 8:
        return f"••••{cleaned[-2:]}" if len(cleaned) > 2 else "••••"
    return f"{cleaned[:4]}••••{cleaned[-4:]}"


def sanitize_error_message(message: str, *secrets_to_scrub: str | None) -> str:
    """Strip any API key substrings, bearer tokens, or query parameters from diagnostic text."""
    cleaned = re.sub(r"([?&](?:key|api_key|token)=)[^&\s]+", r"\1[REDACTED]", message, flags=re.I)
    cleaned = re.sub(r"(Bearer\s+)[A-Za-z0-9\-._~+/=]+", r"\1[REDACTED]", cleaned, flags=re.I)
    for secret in secrets_to_scrub:
        if secret and len(secret.strip()) >= 6:
            s = secret.strip()
            cleaned = cleaned.replace(s, "[REDACTED]")
            enc = quote(s, safe="")
            if enc != s:
                cleaned = cleaned.replace(enc, "[REDACTED]")
    return cleaned[:400]


def resolve_effective_secrets(settings: Settings) -> EffectiveSecrets:
    """Resolve effective keys giving priority to private saved vault, then .env."""
    vault = load_vault(settings)

    env_cms_explicit = bool(
        (os.environ.get("NPI_REGISTRY_URL") or "").strip()
        or (
            "npi_registry_url" in settings.model_fields_set
            and bool((settings.npi_registry_url or "").strip())
        )
    )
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
