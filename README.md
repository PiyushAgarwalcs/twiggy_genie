# Twiggy Genie

**Food ordering from any MCP-capable AI assistant.**

Twiggy Genie connects a food catalogue, a commerce API and an AI ordering assistant. Search by dietary preference, allergens, price and estimated delivery time, review your cart, then confirm a simulated order.

[Open Genie](https://twiggy-genie-psi-taupe.vercel.app/) · [Backend readiness](https://twiggy-genie-6zwl.onrender.com/ready) · [Architecture](ARCHITECTURE.md) · [Demo walkthrough](DEMO.md)

## Try the experience

1. Create an account and set your city, diet, allergens and budget in Profile.
2. Ask Genie: “Find something spicy under ₹300, vegetarian, no peanuts.”
3. Inspect the matching dishes and tool activity. Add a dish and ask “Make it two.”
4. Request a preview, review the total and select **Yes, place order**.
5. Follow the simulated order in the tracker.

Catalogue listings are seeded snapshots. Orders and delivery status are simulated. No payment or restaurant dispatch is performed.

## Architecture

```mermaid
flowchart LR
  U[User] --> W[Genie web app · Next.js]
  W -->|Chat and cart · HTTP / SSE| API[FastAPI commerce backend]
  API --> LLM[Groq model API]
  API --> MCP[MCP tools]
  C[External AI client] -->|Bearer token · Streamable HTTP /mcp| MCP
  MCP --> S[Shared commerce services]
  API --> S
  S --> DB[(PostgreSQL)]
  O[Order simulator] --> DB
```

The web agent calls the same MCP tools available to external clients. Shared services calculate totals, check dietary and allergen constraints, and validate checkout previews. The simulator advances persisted orders through their lifecycle.

## What is included

| Area | Implementation |
| --- | --- |
| Catalogue | 120 restaurants and 3,000 dishes across six cities, with price, cuisine, rating, spice and ETA filters |
| Profiles | Sign-up, login, city, diet, allergens and default budget |
| MCP | `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`, `get_usual_order` |
| Genie | Streaming chat, tool activity, conversation history, cart controls and preview confirmation |
| Ordering | Cart validation, expiring preview IDs, budget approvals and simulated tracking |
| Preferences | Eligible frequently ordered dishes from the user's order history |

ETA combines preparation time with estimated straight-line travel time. When address coordinates are unavailable, the estimate uses the city's average restaurant coordinates.

## Connect an MCP client

1. Sign in to Genie and create an MCP token in Profile.
2. Add `https://twiggy-genie-6zwl.onrender.com/mcp` as a Streamable HTTP server.
3. Supply `Authorization: Bearer <your-token>` in the client configuration.
4. Search the catalogue, add an item, call `preview_order`, and pass its `confirmation_id` to `place_order` after reviewing the preview.

External clients control their own confirmation interface. The backend requires a valid, unexpired preview for the unchanged cart. Keep tokens private.

### Evaluation token

Automated evaluators can create a fresh profile with `POST /api/eval/token`:

```json
{"diet":"veg","allergens":["peanut"],"city":"Pune","budget":500}
```

The response contains a bearer `token` for `/mcp`.

## Run locally

Requirements are Python 3.12, Node.js, npm, Docker Compose and a Groq API key.

1. Copy `.env.example` to `.env`. Set `DATABASE_URL` to `postgresql+asyncpg://twiggy_genie:local_development_only@localhost:5433/twiggy_genie`, set `TOKEN_SECRET` and `GROQ_API_KEY` to your own values, and set `FRONTEND_URL` to `http://localhost:3000`. Remove the empty `GROQ_MODEL` and `MCP_URL` entries to use their defaults. Set `MCP_ALLOWED_HOSTS` to `localhost:*,127.0.0.1:*,[::1]:*`.
2. From the repository root, start PostgreSQL and seed the catalogue.

```powershell
docker compose up -d
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pipelines.data_ingestion
uvicorn backend.main:app --reload
```

3. In a second terminal, start the web app.

```powershell
cd frontend
$env:NEXT_PUBLIC_API_URL="http://127.0.0.1:8000"
npm ci
npm run dev
```

Open `http://localhost:3000`. The backend exposes `/health`, `/ready`, `/docs` and `/mcp`.

### Demo login

Use **Sign up** on the login page to create a fresh demo account. In Profile, select Pune, vegetarian, and peanut as an allergen, then save. Set a budget of ₹500 and start a chat. No shared login is required. For an MCP-only evaluation, use the evaluation token endpoint described above.

### AI usage log

AI assistance was used during project review and submission preparation. The assistant helped identify the dietary preference overwrite, update the selector and browser regression test, add tracking reconnection, and revise the README. It also ran frontend lint and production builds and attempted the hosted evaluation, which reached the provider's daily limit. The project itself uses a Groq-hosted model for conversational tool calling. Review the implementation and be ready to explain the parts you personally worked on.

## Evaluation and testing

The [25-intent live run](reports/eval_live_09ad25e.md) on revision `09ad25e` passed **23/25 intents**. The two egg-allergy response failures passed [targeted retesting](reports/eval_live_66231b6.md) on revision `66231b6`. A complete run on the newer revision remains pending due to provider quota limits. The earlier [40-intent report](reports/eval_report.md) recorded 40/40 on an older implementation.

The 25-intent run reported 1.20 average tool calls, 16.27s P50 latency and 55.63s P95 latency. Provider billing was not measured. Results can vary with model availability and catalog opening hours.

```powershell
python -m pytest
python -m pipelines.evaluation --base-url http://127.0.0.1:8000 --count 25 --progress-path reports/.evaluation-test-local.json --report-path reports/.evaluation-test-local.md
```

Evaluation requires a running backend, seeded PostgreSQL and model quota. The runner saves completed intents and can resume using the same paths. CI also runs lint, type checking, a frontend build and browser tests.

## Repository guide

| Path | Purpose |
| --- | --- |
| `backend/` | API, agent, MCP tools, commerce rules and order simulator |
| `frontend/` | Next.js application |
| `data/` | Original catalogue and sample intents |
| `pipelines/` | Catalogue ingestion and evaluation runner |
| `tests/` | Unit, integration and browser tests |
| `reports/` | Evaluation evidence |

See [ARCHITECTURE.md](ARCHITECTURE.md) for implementation details and [DEMO.md](DEMO.md) for the judging walkthrough.
