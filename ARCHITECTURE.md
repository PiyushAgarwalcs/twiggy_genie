# Architecture

## Main parts

```text
Browser (Next.js on Vercel)
  ├─ Auth, profile, chat, cart and order screens
  └─ HTTP + Server-Sent Events ──> FastAPI backend (Render)
                                      ├─ Auth and REST routes
                                      ├─ Genie tool loop ──> Groq model API
                                      ├─ MCP tools and remote /mcp endpoint
                                      └─ SQLAlchemy ──> PostgreSQL
```

The frontend owns presentation and sends API requests. The FastAPI backend owns authentication, user preferences, filtering, cart math, checkout confirmation, and order state. The model proposes tool calls and text, but backend rules validate tool arguments and enforce commerce invariants. The MCP endpoint exposes the same ordering capabilities to external clients.

## Data model

- `users` stores account credentials and profile preferences: city, diet, allergens, and budget.
- `auth_tokens` stores token hashes, access kind, and expiry. Raw tokens are returned only at creation.
- `restaurants` and `dishes` hold the seeded catalog snapshot.
- `carts` and `cart_items` hold one current cart per user and its request limits.
- `confirmations` bind a checkout preview to a user, cart version, total, ETA, and expiry.
- `orders` and `order_items` preserve placed order details. A background simulator advances order statuses.
- `conversations` and `messages` persist separate chats, agent state, and tool traces.

The optional `get_usual_order` MCP tool ranks the signed-in user's prior non-cancelled purchases, then returns only dishes that still pass the current profile and restaurant availability checks in the saved city. Genie can use these results as grounded candidates; adding one still goes through normal cart validation and checkout confirmation.

Relationships and database constraints are defined in [`backend/models.py`](backend/models.py). At startup, SQLAlchemy creates missing tables and a small compatibility adjustment adds conversation metadata columns. There is no migration framework; structural schema changes need deliberate production-safe migration work before release.

## Search and profile preferences

The selected city and diet live in the account profile, outside chat history. Search tools receive server-derived profile filters, and search results are recorded as recent results for grounding later actions. Dish IDs accepted by cart tools must be present in valid recent search/menu results or already in the user's cart. Search is over the local seeded catalog; it does not query restaurant inventory or prove live availability.

## Order confirmation flow

1. Genie searches or reads a menu, then requests a cart mutation using a returned dish ID.
2. The backend validates that dish against recent results and applies price, quantity, restaurant, diet, allergen, and budget rules.
3. `preview_order` computes the exact item lines, total, and ETA, then creates a one-use confirmation bound to the cart version and expiry.
4. The agent records pending consent in conversation state. A qualifying affirmation advances the required consent steps; a decline clears consent.
5. `place_order` accepts the confirmation ID only when it remains valid, unused, and bound to the unchanged cart. The backend returns the saved order; the UI refreshes cart/order state from server responses and events.

The confirmation ID is a capability bound to the preview, user, cart version, and expiry. It prevents approval of a different or changed cart. It is not an “order” flag supplied by the model.

## Consent and security boundaries

- Authentication tokens are stored hashed in the database. Web and MCP tokens last 30 days; Genie tokens last 15 minutes; evaluation tokens last 24 hours.
- Checkout totals and order state come from backend code, never model-generated arithmetic.
- The browser's order button sends the exact `yes` affirmation after showing the preview. External MCP clients control their own UI and cannot be forced to ask a human; backend confirmation checks still apply.
- Dish and restaurant text is untrusted catalog data. Tool outputs are the source for claims about names, prices, and availability.
- Never commit `.env`, API keys, bearer tokens, or production database credentials.

## Operational limits and trade-offs

- The catalog is a seeded snapshot; no live inventory, payment, or restaurant integration exists.
- Schema creation uses `create_all` plus targeted startup SQL; there is no Alembic migration history.
- The browser keeps its access token in `sessionStorage`, so it is scoped to the current tab session but remains accessible to same-origin JavaScript.
- Hosting and model access use free tiers, which can sleep, rate-limit, or change latency.
- Render is configured for one application worker. This keeps the in-process order simulator simple, but is not a horizontally scaled job system.
- Order tracking is simulated and must not be represented as a real courier integration.

## Walkthrough notes

To explain a checkout, show the tool loop in `backend/agent.py`, the independent consent rules in `backend/agent_rules.py` and `backend/agent_consent.py`, then follow the preview and confirmation checks in the MCP checkout tools. A useful evaluation failure to discuss is the earlier tool-discovery bug: the loop read `inputSchema` while the MCP SDK exposed `input_schema`, leaving Genie without tools. Fixing discovery restored tool calls and the recorded evaluation reached 40/40 intents and 75/75 checks. The report predates the latest UI and grounding changes.
