# Twiggy Genie

Twiggy Genie is a food discovery and simulated ordering assistant. The web app keeps city and dietary preferences in the user profile; every catalog search is filtered using those preferences. Genie uses a Groq-hosted model with backend tools for catalog search, cart changes, checkout preview, order placement, and tracking.

## Project status

The [single-revision 25-intent live benchmark](reports/eval_live_09ad25e.md) passed 23/25 intents. Both failed egg-allergy responses passed [targeted retesting](reports/eval_live_66231b6.md) after a code change. A full 25-intent rerun on the changed revision remains unverified.

For a live presentation, see the [judging walkthrough](DEMO.md).

- Frontend: [Vercel](https://twiggy-genie-psi-taupe.vercel.app/)
- Backend and MCP endpoint: [Render](https://twiggy-genie-6zwl.onrender.com/)
- Health endpoint: [/health](https://twiggy-genie-6zwl.onrender.com/health)
- Readiness endpoint: [/ready](https://twiggy-genie-6zwl.onrender.com/ready)
- Evaluation results recorded in [`reports/eval_report.md`](reports/eval_report.md): 40/40 intents and 75/75 checks passed in that run. This report predates the latest UI and grounding changes.
- Recent live runs cover 25 distinct intents across revisions. See the [15-intent run](reports/eval_live_bec775b.md), [four targeted requests](reports/eval_live_8d3ac39.md), and [seven resumed requests](reports/eval_live_resume.md). The runs use different revisions and should not be combined into a single release score.

The restaurant and dish catalog is a seeded snapshot. Opening status and menu listings do not verify live stock or current restaurant operations. Ordering and order status are simulated; there is no payment processing.

## Local setup

Requirements: Python 3.12, Node.js, npm, and Docker with Compose.

1. Copy `.env.example` to `.env` and set `DATABASE_URL`, `TOKEN_SECRET`, `GROQ_API_KEY`, and `FRONTEND_URL`. Keep `.env` private. For local Compose, set `DATABASE_URL=postgresql+asyncpg://twiggy_genie:local_development_only@localhost:5433/twiggy_genie`.
2. Start PostgreSQL with `docker compose up -d`.
3. In a Python 3.12 virtual environment, install backend dependencies with `pip install -r requirements.txt`.
4. Start the backend from the repository root with `uvicorn backend.main:app --reload`.
5. In `frontend/`, run `$env:NEXT_PUBLIC_API_URL="http://127.0.0.1:8000"`, `npm install`, then `npm run dev`.
6. Open `http://localhost:3000`, create an account, and set a city and food preference in Profile before searching.

The backend creates tables at startup. There is no migration framework; see [`ARCHITECTURE.md`](ARCHITECTURE.md) for the current schema-change limitation.

## Evaluation

Evaluation tokens are short-lived and should be created only for the evaluation user. The evaluation API accepts a city and diet, plus optional allergens and budget:

```json
{"city":"Chennai","diet":"veg","allergens":[],"budget":500}
```

To create a fresh test profile, POST that JSON to `/api/eval/token`. The response contains a `token` that can be used as the MCP bearer token. For example, in PowerShell

```powershell
$profile = @{ city = "Chennai"; diet = "veg"; allergens = @(); budget = 500 } | ConvertTo-Json
$evaluation = Invoke-RestMethod -Method Post -Uri "https://twiggy-genie-6zwl.onrender.com/api/eval/token" -ContentType "application/json" -Body $profile
$token = $evaluation.token
```

Keep `$token` private. Each request creates a fresh evaluation user.

Run a range of the 40 intents against a deployed or local backend:

```powershell
python -m pipelines.evaluation --base-url https://twiggy-genie-6zwl.onrender.com --start 1 --count 40 --pause 5
```

The free model quota may make a full run take several days. The runner can resume completed intents. Do not put an evaluation token or API key in source control or a shared command log. Results are written under `reports/`.

To estimate cost, supply both `--input-usd-per-million` and `--output-usd-per-million` using the applicable provider rates. Without rates the report marks cost unavailable. The estimate uses reported token counts and does not verify billing.

To select particular intents and keep the checkpoint and report separate from the historical report, use fresh paths for each revision.

```powershell
python -m pipelines.evaluation --base-url https://twiggy-genie-6zwl.onrender.com --ids 10,17,23,24 --progress-path reports/.evaluation-test-repro.json --report-path reports/.evaluation-test-repro.md
```

The runner retains completed intents and stops on model rate limits. Resume with the same paths after quota is available. The `--ids` selection overrides `--start` and `--count`.

## MCP clients

The remote MCP endpoint is `https://twiggy-genie-6zwl.onrender.com/mcp`. Create an MCP token in the signed-in web app's Profile screen. Treat the token as a password: it grants access to that profile and should not be committed. Tokens expire after 30 days; create a replacement if needed. Alongside the required commerce tools, `get_usual_order` can return up to three frequently ordered dishes from the user's saved city. It filters past purchases against the current diet, allergens, and restaurant availability; it does not place anything in the cart.

### Cursor

Add a remote MCP server in Cursor with the endpoint above and an `Authorization: Bearer <token>` header. Cursor's remote server setup accepts URL and custom headers; see the [Cursor MCP guide](https://cursor.com/guides/coding-agent-mcp).

### Claude Desktop

Claude Desktop uses a local stdio bridge for remote MCP servers. Install Node.js, then add a server entry like this to its MCP configuration. Replace the placeholder token locally and keep this file private:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "https://twiggy-genie-6zwl.onrender.com/mcp",
        "--header",
        "Authorization: Bearer ${TWIGGY_GENIE_TOKEN}"
      ],
      "env": {
        "TWIGGY_GENIE_TOKEN": "paste-your-mcp-token-here"
      }
    }
  }
}
```

Restart Claude Desktop after saving the configuration. The bridge forwards the token to the remote server. Refer to the [`mcp-remote` documentation](https://www.npmjs.com/package/mcp-remote) for current options.

### MCP Inspector

Use the [MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector) to connect to the remote endpoint and provide the bearer token in the Authorization header. The web app's Profile screen creates a token. Never paste a production token into a public issue or recording.

## Ordering and consent

The server computes cart totals and checkout previews. Genie must show the preview and receive the exact message `yes` before placing an order. “OK” is not checkout consent. Some short affirmations, including selected Hinglish phrases, are accepted by the app; the explicit checkout button sends `yes`. External MCP clients cannot be forced to ask a human before calling a tool, so their client-side behavior is outside the server's control. The server still validates the preview-bound confirmation and required consent steps.

## Free-tier limits

The app uses free-tier hosting and model access. Model quotas, sleeping services, and response latency can affect availability. The evaluation report states the model and cost for its run; those results are not a guarantee of current provider quota or performance.
