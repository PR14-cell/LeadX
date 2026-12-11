# LeadX

**LeadX** is a healthcare lead discovery, verification, and qualification workspace (Next.js + FastAPI). It cross-references Google Maps Places, CMS NPPES Registry, clinic websites (emails, MX DNS validation, social links, EHR detection), Bing/DuckDuckGo directory profiles (Yelp, Doximity, Healthgrades, LinkedIn), and Gemini/OpenAI reasoning—prioritizing newly opened and small independent practices with direct local numbers.

## Key Capabilities

- **Lead Priority Scoring**: Classifies `direct_local` numbers vs. `toll_free` / `likely_ivr` phone trees and flags newly opened practices using CMS NPI `enumeration_date` and Google review footprint.
- **Private Encrypted Key Vault**: Configure CMS NPPES, Google Maps Places API (New), Google Gemini, and OpenAI / compatible keys directly inside the UI (`API Setup & Private Keys`) with live API connection testing; keys are stored encrypted server-side in `private_vault.dat` (Windows DPAPI / HMAC-CTR), never browser memory.
- **Persistent Cache, History & Saved Leads**: Discovery queries, domain scrapes, search history, saved leads, and outreach statuses persist in local SQLite (`DISCOVERY_CACHE_PATH`), with explicit **Revalidate** when fresh scraping is needed.
- **Double-Validation Deduplication**: Merges duplicate branches only when `>= 2` independent identity signals match (`npi`, `phone`, normalized `name`, `address`, `website`).
- **Multi-Country & Batch Support**: Supports complete state/province/region lists for `US`, `CA`, `UK`, `AU`, and `IN`, comma-separated multi-ZIP/city batches, and CSV upload enrichment.

---

## Hosting & Deployment Options

### 1. Single-Container Docker (Fastest — Zero External DB Required)
Runs both the Next.js UI and FastAPI API inside one container using persistent `/data` SQLite storage (`STANDALONE_MODE=true`). Ideal for single VPS, **Render**, **Railway**, **Fly.io**, **Google Cloud Run**, and **Coolify**.

```bash
docker build -t leadx .
docker run -d --name leadx -p 3000:3000 -v leadx_data:/data leadx
```

Open `http://localhost:3000`.

### 2. Docker Compose — Lightweight Stack (`web` + `api`, SQLite storage)
Runs the frontend and backend in separate containers using `STANDALONE_MODE=true` and persistent SQLite + encrypted key vault storage on `/data` (no PostgreSQL or Redis required — ideal for **Dockge** or lightweight hosts):

```bash
docker compose -f compose.standalone.yaml up -d --build
```

### 3. Docker Compose / Dockge — Full Stack (`web` + `api` + `db` + `redis`)
Runs the complete multi-container stack (`name: leadx`) with PostgreSQL (`pgvector`), Redis, FastAPI, Next.js UI, and persistent `leadx_data`, `postgres_data`, and `redis_data` volumes. Working local defaults are built in so `docker compose up -d` or importing into **Dockge** works out of the box even before editing `.env` (for public or production use, copy `.env.example` to `.env` and rotate default passwords first):

```bash
cp .env.example .env
# Customize passwords/keys in .env before exposing beyond localhost
docker compose up -d --build
```

Optional profiles:
- Database migrations: `docker compose --profile migration run --rm api-migrate`
- MinIO + Mailpit dev tools: `docker compose --profile devtools up -d`

### Accessing the Web UI (Docker Compose & Dockge)
- **`http://localhost:3000` only works if your browser is on the same machine running Docker.**
- **From another device or a remote Dockge server (such as `dockge.lan`)**:
  - Open `http://<docker-host-ip>:3000` (for example `http://192.168.1.50:3000` — Docker binds port `3000` on all host interfaces by default, and Dockge renders a clickable `3000` badge instead of `0.0.0.0:3000`), or put **Nginx Proxy Manager** / **Cloudflare Tunnel (`cloudflared`)** in front of port `3000`.
  - Add every browser URL you access LeadX from to `CORS_ORIGINS` (comma-separated or JSON array), for example:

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

### 4. Cloud PaaS / Split Hosting
- **Render**: Connect repo at `https://github.com/PR14-cell/LeadX` using the included [render.yaml](render.yaml) Blueprint (mounts `/data` persistent disk automatically).
- **Fly.io**: Run `fly volumes create leadx_data --size 1` then `fly deploy` using [fly.toml](fly.toml).
- **Split Frontend (Vercel) + Backend (`apps/api/Dockerfile`)**:
  - Deploy `apps/api` to Render / Railway / Cloud Run / Fly.io with `STANDALONE_MODE=true` (or managed Postgres/Redis), `CORS_ORIGINS=https://your-vercel-domain.vercel.app`, and a `/data` volume.
  - Deploy `apps/web` to Vercel (see [apps/web/vercel.json](apps/web/vercel.json)) and set `INTERNAL_API_URL=https://your-api-url` (or `NEXT_PUBLIC_API_URL=https://your-api-url/api/v1`).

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
