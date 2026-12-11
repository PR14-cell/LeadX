# LeadX

**LeadX** is a healthcare lead discovery, verification, and qualification workspace (Next.js + FastAPI). It cross-references Google Maps Places, CMS NPPES Registry, clinic websites (emails, MX DNS validation, social links, EHR detection, RDAP domain-age checks), directory profiles (Yelp, Doximity, Healthgrades, LinkedIn), and Gemini/OpenAI reasoning—prioritizing newly opened and small independent practices with direct local numbers.

## Key Capabilities

- **New-Clinic & Direct-Line Priority Scoring**: Classifies `direct_local` numbers vs. `toll_free` / `likely_ivr` phone trees and flags newly opened practices using CMS NPI `enumeration_date`, cached RDAP domain age, Google review footprint, and optional chain/franchise exclusions.
- **Rate-Limit Guardrails & Daily Quota Cap**: Built-in per-host concurrency limits, delay + jitter, `429`/`503` exponential backoff, circuit breakers, slow sequential cache warming, and a daily Google Places request budget (`GOOGLE_PLACES_DAILY_QUOTA`).
- **Private Encrypted Key Vault**: Configure CMS NPPES, Google Maps Places API (New), Google Gemini, OpenAI / compatible keys, and outbound safety limits directly inside the UI (**API Keys** modal) with live connection testing; keys are stored encrypted server-side in `/data/private_vault.dat` (Windows DPAPI / HMAC-CTR), never browser memory.
- **Persistent Cache, History & Saved Leads**: Discovery queries, domain scrapes, search history, saved leads, outreach statuses, and quota counters persist in SQLite (`/data/discovery_cache.sqlite`), with **Revalidate**, **Deduplicate** (`>= 2` independent signals), and **CSV / Excel (`.xlsx`)** exports.
- **Multi-Country & Batch Support**: Supports `US`, `CA`, `UK`, `AU`, and `IN` with full state/province/region lists, custom result limits (`1–500` or all available), stop-scraping cancellation, comma-separated multi-ZIP/city batches, and CSV upload enrichment.

---

## Easy Hosting Guide

Choose whichever setup fits your environment—every option keeps your saved leads, history, cache, and encrypted API keys safe in `/data` (`leadx_data`).

| Method | Best For | Auto-Updates on `git push` | Containers |
| :--- | :--- | :--- | :--- |
| **[Dockge / Docker Compose (`compose.yaml`)](#1-easiest-dockge-or-docker-compose-recommended)** | Home server, NAS, VPS, Dockge (`dockge.lan`) | Yes (via Watchtower every 5 min) | `leadx` + `watchtower` |
| **[One-Command `docker run`](#2-one-command-docker-run-any-linux-vps)** | Quick VPS, Portainer, Unraid | Manual pull or Watchtower | 1 container (`leadx`) |
| **[Cloud PaaS (Render / Fly.io / Coolify)](#3-cloud-paas-render-flyio-coolify-vercel)** | Zero server maintenance, managed HTTPS | Yes (via GitHub webhooks / hooks) | Managed |
| **[Full Stack (`compose.fullstack.yaml`)](#4-enterprise-multi-container-stack-postgresql--redis)** | Separate PostgreSQL (`pgvector`) & Redis | Build from source | `db`, `redis`, `api`, `web` |

---

### 1. Easiest: Dockge or Docker Compose (Recommended)

You do **not** need to clone this repository or run separate `db`, `redis`, `api`, or `web` containers. GitHub Actions ([`.github/workflows/publish-image.yml`](.github/workflows/publish-image.yml)) automatically builds and publishes a single combined app image (`ghcr.io/pr14-cell/leadx:latest` for `amd64` and `arm64`) on every push to `main`.

1. **Copy [`compose.yaml`](compose.yaml)** into a new stack in **Dockge** (or save it as `compose.yaml` on your server).
2. Click **Deploy** in Dockge (or run `docker compose up -d`).
3. **Open LeadX in your browser**:
   - Same machine as Docker: `http://localhost:3000`
   - From another computer, phone, or remote Dockge host (`dockge.lan`): `http://<YOUR_DOCKER_HOST_IP>:3000` (e.g., `http://192.168.1.50:3000`)
4. **Add API keys (optional)**: Open LeadX -> click **API Keys** in the top bar -> enter Google Maps / Gemini / OpenAI keys and click **Save**. They persist encrypted in `/data/private_vault.dat` across restarts and updates.

**What you will see running in Dockge:**
- **`leadx` (`healthy`, port `3000`)**: Runs both the Next.js Web UI and FastAPI backend inside one container with SQLite storage on `/data` (`STANDALONE_MODE=true`).
- **`watchtower` (`healthy`)**: Checks GHCR every `300` seconds (`WATCHTOWER_POLL_INTERVAL`) and automatically updates `leadx` when new commits land on `main`, without touching `/data`.
- **`browser` (`N/A`)**: Optional headless Chromium sidecar behind `profiles: ["browser"]`. It stays stopped (`N/A`) to save RAM unless you enable it (see [Optional Headless Browser Sidecar](#optional-headless-browser-sidecar---profile-browser)).

---

### 2. One-Command `docker run` (Any Linux VPS)

If you just want one container with no Compose file:

```bash
docker run -d \
  --name leadx \
  --restart unless-stopped \
  -p 3000:3000 \
  -v leadx_data:/data \
  ghcr.io/pr14-cell/leadx:latest
```

To update manually later:

```bash
docker pull ghcr.io/pr14-cell/leadx:latest
docker rm -f leadx
docker run -d --name leadx --restart unless-stopped -p 3000:3000 -v leadx_data:/data ghcr.io/pr14-cell/leadx:latest
```

---

### 3. Cloud PaaS (Render, Fly.io, Coolify, Vercel)

Connect `https://github.com/PR14-cell/LeadX` (`main` branch) to your provider for automatic deploys on every push:

- **Render** ([`render.yaml`](render.yaml)):
  1. New -> **Blueprint** -> connect `PR14-cell/LeadX` (mounts `/data` persistent disk automatically).
  2. Optional: copy Render's **Deploy Hook URL** into GitHub repo secret `RENDER_DEPLOY_HOOK_URL` so Render deploys right after GitHub CI tests pass.
- **Fly.io** ([`fly.toml`](fly.toml)):
  ```bash
  fly launch --no-deploy
  fly volumes create leadx_data --size 1
  fly deploy
  ```
- **Coolify / Custom VPS Webhook**:
  - Deploy using Docker Compose (`compose.yaml`) or `ghcr.io/pr14-cell/leadx:latest`, or add optional GitHub secret `DEPLOY_WEBHOOK_URL` to trigger updates right after `publish-image` succeeds.
- **Split Hosting (Vercel UI + FastAPI Backend)**:
  - Backend: Deploy [`apps/api/Dockerfile`](apps/api/Dockerfile) to Render / Railway / Cloud Run / Fly.io with `STANDALONE_MODE=true`, `DISCOVERY_CACHE_PATH=/data/discovery_cache.sqlite`, `CORS_ORIGINS=https://your-app.vercel.app`, and a `/data` volume.
  - Frontend: Deploy `apps/web` to Vercel ([`apps/web/vercel.json`](apps/web/vercel.json)) and set `INTERNAL_API_URL=https://your-api-url`.

---

### 4. Enterprise Multi-Container Stack (PostgreSQL + Redis)

Use [`compose.fullstack.yaml`](compose.fullstack.yaml) only when you explicitly want separate PostgreSQL (`pgvector`), Redis, FastAPI, and Next.js containers (or use [`compose.standalone.yaml`](compose.standalone.yaml) to build separate `web` + `api` containers locally from source):

```bash
cp .env.example .env
# Edit POSTGRES_PASSWORD, POSTGRES_APP_PASSWORD, REDIS_PASSWORD, and CORS_ORIGINS in .env
docker compose -f compose.fullstack.yaml up -d --build
docker compose -f compose.fullstack.yaml --profile migration run --rm api-migrate
```

---

### Accessing Over LAN, Reverse Proxy, or Cloudflare Tunnel

- **`http://localhost:3000` only works when your browser is on the same machine running Docker.**
- **From another device on your network**, open `http://<docker-host-ip>:3000`.
- **HTTPS / Public Access (Recommended if exposing outside LAN)**: Put **Nginx Proxy Manager**, **Caddy**, **Traefik**, or **Cloudflare Tunnel (`cloudflared`)** in front of port `3000` instead of exposing Docker ports directly to the public internet.
- Default single-app `compose.yaml` sets `CORS_ORIGINS=*` (UI requests go through Next.js on `:3000`). If using `compose.fullstack.yaml` or split hosting, set `CORS_ORIGINS` explicitly in `.env`:

```dotenv
CORS_ORIGINS=http://localhost:3000,http://192.168.1.50:3000,http://dockge.lan:3000
# or JSON array:
# CORS_ORIGINS=["http://localhost:3000","https://leadx.example.com"]
```

---

### Optional Headless Browser Sidecar (`--profile browser`)

LeadX uses lightweight HTTP pre-checks first so the main container stays fast and low-RAM. Enable the optional `browser` CDP sidecar only if you want deep Playwright JavaScript rendering via **Deep inspect**:

```bash
# In .env:
ENABLE_BROWSER_ENRICHMENT=true
BROWSER_WS_ENDPOINT=http://browser:9222

# Start LeadX + optional browser sidecar:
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
apps\web\node_modules\.bin\tsc -p apps/web/tsconfig.json --noEmit
npm --prefix apps/web run build
```
