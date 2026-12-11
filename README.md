# LeadX

**LeadX** is a healthcare lead discovery, verification, and qualification workspace (Next.js + FastAPI). It cross-references Google Maps Places, CMS NPPES Registry, clinic websites (emails, MX DNS validation, social links, EHR detection), Bing/DuckDuckGo directory profiles (Yelp, Doximity, Healthgrades, LinkedIn), and Gemini/OpenAI reasoning—prioritizing newly opened and small independent practices with direct local numbers.

## Key Capabilities

- **Lead Priority Scoring**: Classifies `direct_local` numbers vs. `toll_free` / `likely_ivr` phone trees and flags newly opened practices using CMS NPI `enumeration_date` and Google review footprint.
- **Private Encrypted Key Vault**: Configure CMS NPPES, Google Maps Places API (New), Google Gemini, and OpenAI / compatible keys directly inside the UI (`API Setup & Private Keys`) with live API connection testing; keys are stored encrypted server-side in `private_vault.dat` (Windows DPAPI / HMAC-CTR), never browser memory.
- **Persistent Cache, History & Saved Leads**: Discovery queries, domain scrapes, search history, saved leads, and outreach statuses persist in local SQLite (`DISCOVERY_CACHE_PATH`), with explicit **Revalidate** when fresh scraping is needed.
- **Double-Validation Deduplication**: Merges duplicate branches only when `>= 2` independent identity signals match (`npi`, `phone`, normalized `name`, `address`, `website`).
- **Multi-Country & Batch Support**: Supports complete state/province/region lists for `US`, `CA`, `UK`, `AU`, and `IN`, comma-separated multi-ZIP/city batches, and CSV upload enrichment.

---

## Hosting & Auto-Updating Deployment

### 1. Default Single-App Auto-Updating Stack (`compose.yaml` — Dockge & Docker)
Runs **one unified `leadx` container** (Next.js UI + FastAPI API + persistent `/data` SQLite cache, saved leads, history, and encrypted API vault) alongside **Watchtower**:
- Every push to `main` triggers [`.github/workflows/publish-image.yml`](.github/workflows/publish-image.yml), which verifies tests/builds and publishes `ghcr.io/pr14-cell/leadx:latest` (`linux/amd64` + `linux/arm64`).
- Within 5 minutes (`WATCHTOWER_POLL_INTERVAL=300`), every Dockge / Docker host running `compose.yaml` automatically pulls the updated image and restarts cleanly while preserving `/data` (`leadx_data`).

```bash
# Paste compose.yaml into Dockge OR run locally:
docker compose up -d
```

Open `http://localhost:3000` (on the host) or `http://<docker-host-ip>:3000` (from another device / `dockge.lan`).

### 2. Cloud PaaS Auto-Deploy (GitHub Webhooks)
Connect `https://github.com/PR14-cell/LeadX` (`main` branch) to your cloud host so pushes deploy everywhere automatically:
- **Render**: Blueprint in [`render.yaml`](render.yaml) (auto-deploys on `main`, or add optional `RENDER_DEPLOY_HOOK_URL` repo secret so deploys trigger after CI passes).
- **Fly.io**: Config in [`fly.toml`](fly.toml) (`fly volumes create leadx_data --size 1 && fly deploy`).
- **Coolify / Custom VPS**: Either pull `ghcr.io/pr14-cell/leadx:latest` or set optional `DEPLOY_WEBHOOK_URL` repo secret.
- **Split Vercel + Backend**: Deploy `apps/web` (`apps/web/vercel.json`) + `apps/api/Dockerfile` (`STANDALONE_MODE=true`, `CORS_ORIGINS=https://your-vercel-domain.vercel.app`).

### 3. Alternative Multi-Container Compose Stacks
- **2-container local-build (`web` + `api` SQLite)**: `docker compose -f compose.standalone.yaml up -d --build`
- **Full-stack PostgreSQL (`pgvector`) + Redis + API + Web**:
  ```bash
  docker compose -f compose.fullstack.yaml up -d --build
  docker compose -f compose.fullstack.yaml --profile migration run --rm api-migrate
  docker compose -f compose.fullstack.yaml --profile devtools up -d
  ```

### Accessing the Web UI (Docker Compose & Dockge)
- **`http://localhost:3000` only works if your browser is on the same machine running Docker.**
- **From another device or a remote Dockge server (such as `dockge.lan`)**:
  - Open `http://<docker-host-ip>:3000` (for example `http://192.168.1.50:3000` — Docker binds port `3000` on all host interfaces by default, and Dockge renders a clickable `3000` badge instead of `0.0.0.0:3000`), or put **Nginx Proxy Manager** / **Cloudflare Tunnel (`cloudflared`)** in front of port `3000`.
  - Default single-app `compose.yaml` sets `CORS_ORIGINS=*` (browser hits Next.js on `:3000` directly). When using `compose.fullstack.yaml` or split hosting, set `CORS_ORIGINS` explicitly:

```dotenv
CORS_ORIGINS=http://localhost:3000,http://192.168.1.50:3000,http://dockge.lan:3000
# or JSON array:
# CORS_ORIGINS=["http://localhost:3000","https://leadx.example.com"]
```

### Optional Headless Browser Sidecar (`--profile browser`)
LeadX keeps its default `api` image tiny (`512m` RAM) using fast HTTP pre-checks first. If you want Playwright JS inspection on JavaScript-only clinic websites without bloating `api`, enable the optional `browser` CDP sidecar profile:

```bash
# In .env:
ENABLE_BROWSER_ENRICHMENT=true
BROWSER_WS_ENDPOINT=http://browser:9222

# Start stack with optional browser sidecar:
docker compose --profile browser up -d
```

---

## Local Development

```powershell
# Terminal 1 — FastAPI API
$env:STANDALONE_MODE = "true"
apps\api\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir apps/api --host 127.0.0.1 --port 8000

# Terminal 2 — Next.js Web UI
npm --prefix apps/web run dev
```

Run checks:

```powershell
apps\api\.venv\Scripts\python -m ruff check apps/api
apps\api\.venv\Scripts\python -m pytest apps/api/tests -q
apps\web\node_modules\.bin\tsc -p apps\web\tsconfig.json --noEmit
npm --prefix apps\web run build
```
