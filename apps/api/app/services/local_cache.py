import hashlib
import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

_INIT_LOCK = threading.Lock()
_INITIALIZED_PATHS: set[str] = set()
_MAX_HISTORY_ROWS = 250


@contextmanager
def _ensure_db(db_path: str) -> Iterator[sqlite3.Connection]:
    path = Path(db_path)
    resolved_key = str(path.resolve())
    exists_before = path.exists()
    if not exists_before:
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000;")

    needs_init = not exists_before
    if not needs_init:
        with _INIT_LOCK:
            needs_init = resolved_key not in _INITIALIZED_PATHS

    if needs_init:
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
        except sqlite3.OperationalError:
            pass
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS discovery_query_cache (
                cache_key TEXT PRIMARY KEY,
                query_summary TEXT NOT NULL,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_dqc_expires_at
                ON discovery_query_cache(expires_at);

            CREATE TABLE IF NOT EXISTS onsite_domain_cache (
                domain TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                scraped_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_odc_expires_at
                ON onsite_domain_cache(expires_at);

            CREATE TABLE IF NOT EXISTS search_history (
                id TEXT PRIMARY KEY,
                cache_key TEXT NOT NULL,
                query_summary TEXT NOT NULL,
                country TEXT NOT NULL,
                state TEXT NOT NULL,
                city TEXT,
                postal_code TEXT,
                category TEXT NOT NULL,
                office_size TEXT NOT NULL,
                total_count INTEGER NOT NULL,
                duplicates_removed INTEGER NOT NULL,
                emails_found INTEGER NOT NULL,
                source_mode TEXT NOT NULL,
                from_cache INTEGER NOT NULL,
                revalidated INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                response_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_sh_created_at
                ON search_history(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_sh_cache_key
                ON search_history(cache_key);

            CREATE TABLE IF NOT EXISTS saved_leads (
                id TEXT PRIMARY KEY,
                lead_json TEXT NOT NULL,
                outreach_status TEXT NOT NULL DEFAULT 'new',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_sl_updated_at
                ON saved_leads(updated_at DESC);

            CREATE TABLE IF NOT EXISTS daily_quota_usage (
                usage_date TEXT NOT NULL,
                provider TEXT NOT NULL,
                request_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (usage_date, provider)
            );
            """
        )
        with _INIT_LOCK:
            _INITIALIZED_PATHS.add(resolved_key)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def build_query_cache_key(payload: dict[str, Any]) -> str:
    """Create a stable hash key for a discovery query excluding volatile secrets/flags."""
    normalized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def get_cached_query(db_path: str, cache_key: str) -> tuple[dict[str, Any], str] | None:
    """Return cached discovery response and timestamp if valid and not expired."""
    with _ensure_db(db_path) as conn:
        row = conn.execute(
            "SELECT response_json, created_at, expires_at FROM discovery_query_cache "
            "WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
        if not row:
            return None
        expires_at = datetime.fromisoformat(row["expires_at"])
        if expires_at <= datetime.now(UTC):
            return None
        return json.loads(row["response_json"]), row["created_at"]


def set_cached_query(
    db_path: str,
    cache_key: str,
    *,
    query_summary: str,
    response_dict: dict[str, Any],
    ttl_hours: int = 168,
) -> str:
    """Persist discovery response in local cache."""
    now = datetime.now(UTC)
    now_iso = now.isoformat()
    exp_iso = (now + timedelta(hours=ttl_hours)).isoformat()
    with _ensure_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO discovery_query_cache
                (cache_key, query_summary, response_json, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                query_summary = excluded.query_summary,
                response_json = excluded.response_json,
                created_at = excluded.created_at,
                expires_at = excluded.expires_at
            """,
            (cache_key, query_summary, json.dumps(response_dict), now_iso, exp_iso),
        )
        conn.execute(
            "DELETE FROM discovery_query_cache WHERE expires_at <= ?",
            (now_iso,),
        )
        conn.commit()
    return now_iso


def get_cached_onsite(db_path: str, domain: str) -> dict[str, Any] | None:
    """Return cached onsite website extraction if valid."""
    clean_domain = domain.strip().lower()
    if not clean_domain:
        return None
    with _ensure_db(db_path) as conn:
        row = conn.execute(
            "SELECT payload_json, expires_at FROM onsite_domain_cache WHERE domain = ?",
            (clean_domain,),
        ).fetchone()
        if not row:
            return None
        if datetime.fromisoformat(row["expires_at"]) <= datetime.now(UTC):
            return None
        return json.loads(row["payload_json"])


def set_cached_onsite(
    db_path: str, domain: str, payload: dict[str, Any], *, ttl_hours: int = 168
) -> None:
    """Persist scraped onsite domain data."""
    clean_domain = domain.strip().lower()
    if not clean_domain:
        return
    now = datetime.now(UTC)
    with _ensure_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO onsite_domain_cache (domain, payload_json, scraped_at, expires_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(domain) DO UPDATE SET
                payload_json = excluded.payload_json,
                scraped_at = excluded.scraped_at,
                expires_at = excluded.expires_at
            """,
            (
                clean_domain,
                json.dumps(payload),
                now.isoformat(),
                (now + timedelta(hours=ttl_hours)).isoformat(),
            ),
        )
        conn.execute(
            "DELETE FROM onsite_domain_cache WHERE expires_at <= ?",
            (now.isoformat(),),
        )
        conn.commit()


def record_history(
    db_path: str,
    *,
    cache_key: str,
    query_summary: str,
    country: str,
    state: str,
    city: str | None,
    postal_code: str | None,
    category: str,
    office_size: str,
    total_count: int,
    duplicates_removed: int,
    emails_found: int,
    source_mode: str,
    from_cache: bool,
    revalidated: bool,
    response_dict: dict[str, Any],
) -> str:
    """Record a search execution run into history."""
    run_id = uuid.uuid4().hex[:12]
    now_iso = datetime.now(UTC).isoformat()
    with _ensure_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO search_history (
                id, cache_key, query_summary, country, state, city, postal_code,
                category, office_size, total_count, duplicates_removed, emails_found,
                source_mode, from_cache, revalidated, created_at, response_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                cache_key,
                query_summary,
                country,
                state,
                city,
                postal_code,
                category,
                office_size,
                total_count,
                duplicates_removed,
                emails_found,
                source_mode,
                1 if from_cache else 0,
                1 if revalidated else 0,
                now_iso,
                json.dumps(response_dict),
            ),
        )
        conn.execute(
            """
            DELETE FROM search_history
            WHERE id NOT IN (
                SELECT id FROM search_history ORDER BY created_at DESC LIMIT ?
            )
            """,
            (_MAX_HISTORY_ROWS,),
        )
        conn.commit()
    return run_id


def list_history(db_path: str, *, limit: int = 50) -> list[dict[str, Any]]:
    """Return recent search history items (newest first)."""
    with _ensure_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, cache_key, query_summary, country, state, city, postal_code,
                   category, office_size, total_count, duplicates_removed, emails_found,
                   source_mode, from_cache, revalidated, created_at
            FROM search_history
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "cache_key": r["cache_key"],
                "query_summary": r["query_summary"],
                "country": r["country"],
                "state": r["state"],
                "city": r["city"],
                "postal_code": r["postal_code"],
                "category": r["category"],
                "office_size": r["office_size"],
                "total_count": r["total_count"],
                "duplicates_removed": r["duplicates_removed"],
                "emails_found": r["emails_found"],
                "source_mode": r["source_mode"],
                "from_cache": bool(r["from_cache"]),
                "revalidated": bool(r["revalidated"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]


def get_history_run(db_path: str, run_id: str) -> dict[str, Any] | None:
    """Return full saved search response for a given history entry."""
    with _ensure_db(db_path) as conn:
        row = conn.execute(
            "SELECT response_json FROM search_history WHERE id = ?",
            (run_id,),
        ).fetchone()
        if not row:
            return None
        return json.loads(row["response_json"])


def delete_history_run(db_path: str, run_id: str) -> bool:
    """Delete a single search history entry."""
    with _ensure_db(db_path) as conn:
        cur = conn.execute("DELETE FROM search_history WHERE id = ?", (run_id,))
        conn.commit()
        return cur.rowcount > 0


def list_saved_leads(db_path: str, *, limit: int = 500) -> list[dict[str, Any]]:
    """Return persistently saved leads from local SQLite (newest first)."""
    with _ensure_db(db_path) as conn:
        rows = conn.execute(
            "SELECT lead_json, outreach_status FROM saved_leads "
            "ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = json.loads(row["lead_json"])
            if isinstance(item, dict):
                item["outreach_status"] = row["outreach_status"] or item.get(
                    "outreach_status", "new"
                )
                out.append(item)
        return out


def upsert_saved_leads(db_path: str, items: list[dict[str, Any]]) -> int:
    """Save or update leads in local SQLite."""
    if not items:
        return 0
    now_iso = datetime.now(UTC).isoformat()
    written = 0
    with _ensure_db(db_path) as conn:
        for item in items:
            lead_id = str(item.get("id") or "").strip()
            if not lead_id:
                continue
            outreach = str(item.get("outreach_status") or "new")
            conn.execute(
                """
                INSERT INTO saved_leads (id, lead_json, outreach_status, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    lead_json = excluded.lead_json,
                    outreach_status = excluded.outreach_status,
                    updated_at = excluded.updated_at
                """,
                (lead_id, json.dumps(item), outreach, now_iso),
            )
            written += 1
        conn.commit()
    return written


def get_saved_lead(db_path: str, lead_id: str) -> dict[str, Any] | None:
    """Return a single saved lead from SQLite by ID."""
    with _ensure_db(db_path) as conn:
        row = conn.execute(
            "SELECT lead_json, outreach_status FROM saved_leads WHERE id = ?",
            (lead_id,),
        ).fetchone()
        if not row:
            return None
        payload = json.loads(row["lead_json"])
        if isinstance(payload, dict):
            payload["outreach_status"] = row["outreach_status"] or payload.get(
                "outreach_status", "new"
            )
            return payload
        return None


def update_saved_lead_crm(
    db_path: str,
    lead_id: str,
    *,
    outreach_status: str | None = None,
    crm_notes: str | None = None,
    crm_tags: list[str] | None = None,
    follow_up_date: str | None = None,
) -> dict[str, Any] | None:
    """Update outreach_status and lightweight CRM fields (notes, tags, follow-up) on a lead."""
    now_iso = datetime.now(UTC).isoformat()
    with _ensure_db(db_path) as conn:
        row = conn.execute(
            "SELECT lead_json, outreach_status FROM saved_leads WHERE id = ?", (lead_id,)
        ).fetchone()
        if not row:
            return None
        payload = json.loads(row["lead_json"])
        if not isinstance(payload, dict):
            payload = {"id": lead_id}
        next_status = (
            outreach_status or row["outreach_status"] or payload.get("outreach_status", "new")
        )
        payload["outreach_status"] = next_status
        if crm_notes is not None:
            payload["crm_notes"] = crm_notes
        if crm_tags is not None:
            payload["crm_tags"] = crm_tags
        if follow_up_date is not None:
            payload["follow_up_date"] = follow_up_date
        conn.execute(
            "UPDATE saved_leads SET lead_json = ?, outreach_status = ?, updated_at = ? "
            "WHERE id = ?",
            (json.dumps(payload), next_status, now_iso, lead_id),
        )
        conn.commit()
        return payload


def update_saved_lead_status(db_path: str, lead_id: str, outreach_status: str) -> bool:
    """Update outreach_status for a saved lead in SQLite."""
    updated = update_saved_lead_crm(db_path, lead_id, outreach_status=outreach_status)
    return updated is not None


def replace_saved_leads(db_path: str, items: list[dict[str, Any]]) -> int:
    """Replace the entire saved_leads store cleanly (e.g. after deduplication)."""
    now_iso = datetime.now(UTC).isoformat()
    written = 0
    with _ensure_db(db_path) as conn:
        conn.execute("DELETE FROM saved_leads")
        for item in items:
            lead_id = str(item.get("id") or "").strip()
            if not lead_id:
                continue
            outreach = str(item.get("outreach_status") or "new")
            conn.execute(
                """
                INSERT INTO saved_leads (id, lead_json, outreach_status, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    lead_json = excluded.lead_json,
                    outreach_status = excluded.outreach_status,
                    updated_at = excluded.updated_at
                """,
                (lead_id, json.dumps(item), outreach, now_iso),
            )
            written += 1
        conn.commit()
    return written


def delete_saved_lead(db_path: str, lead_id: str) -> bool:
    """Delete one saved lead from SQLite."""
    with _ensure_db(db_path) as conn:
        cur = conn.execute("DELETE FROM saved_leads WHERE id = ?", (lead_id,))
        conn.commit()
        return cur.rowcount > 0


def clear_saved_leads(db_path: str) -> None:
    """Remove all saved leads from SQLite."""
    with _ensure_db(db_path) as conn:
        conn.execute("DELETE FROM saved_leads")
        conn.commit()


def _today_utc_str() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def get_daily_quota_usage(db_path: str, provider: str = "google_places") -> int:
    """Return today's persisted outbound request count for a metered provider."""
    today = _today_utc_str()
    with _ensure_db(db_path) as conn:
        row = conn.execute(
            "SELECT request_count FROM daily_quota_usage WHERE usage_date = ? AND provider = ?",
            (today, provider),
        ).fetchone()
        return int(row["request_count"]) if row else 0


def increment_daily_quota(
    db_path: str,
    provider: str = "google_places",
    count: int = 1,
) -> int:
    """Atomically increment today's quota usage count and return the updated total."""
    if count <= 0:
        return get_daily_quota_usage(db_path, provider)
    today = _today_utc_str()
    with _ensure_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO daily_quota_usage (usage_date, provider, request_count)
            VALUES (?, ?, ?)
            ON CONFLICT(usage_date, provider) DO UPDATE SET
                request_count = daily_quota_usage.request_count + excluded.request_count
            """,
            (today, provider, count),
        )
        conn.commit()
        row = conn.execute(
            "SELECT request_count FROM daily_quota_usage WHERE usage_date = ? AND provider = ?",
            (today, provider),
        ).fetchone()
        return int(row["request_count"]) if row else count


def has_daily_quota(db_path: str, provider: str, daily_limit: int) -> bool:
    """Return True if unlimited (daily_limit <= 0) or usage is below daily_limit."""
    if daily_limit <= 0:
        return True
    return get_daily_quota_usage(db_path, provider) < daily_limit
