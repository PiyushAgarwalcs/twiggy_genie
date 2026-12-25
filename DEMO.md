# Judging walkthrough

## Three-minute run of show

1. Open the [web app](https://twiggy-genie-psi-taupe.vercel.app/) and sign in. Show the saved city, diet, allergens and budget in Profile. Use a prepared account with a city covered by the catalog.
2. Ask “Suggest something spicy under ₹300”. Show the streamed tool activity and the catalog cards. Explain that the results come from the seeded catalog and the profile filters are applied on the server.
3. Add a dish using its card, then ask “Make it two”. Show the cart and its updated total. If the model takes a different route, use the cart controls to set the quantity and explain the change.
4. Ask to preview the order. Show the line items and total before clicking **Yes, place order**. Open the order view and show the simulated status. No payment or real delivery occurs.
5. Show the remote MCP endpoint and tool list in a prepared MCP client. Demonstrate a catalog search using the same profile. If time permits, call `get_usual_order` after placing an order and explain that a new account has no history.

## Before presenting

- Open the app and the [readiness endpoint](https://twiggy-genie-6zwl.onrender.com/ready) ahead of time to allow for hosting startup.
- Prepare a signed-in account and a second browser tab for orders. Confirm the selected city and preferences match the demo.
- Prepare an MCP client using the setup in [README.md](README.md). Keep tokens out of the recording and screen share.
- Rehearse the entire path once. Model responses and latency vary. Keep a short recording of a successful run as a clearly labeled fallback if live services are slow.
- State the boundary up front. Restaurant listings are a snapshot, order status is simulated, and the project does not process payments or confirm live restaurant stock.

## Questions to expect

**Why does checkout need a confirmation ID?** The backend binds the preview to the user and cart version. A changed cart requires a new preview. See `backend/agent_consent.py` and the checkout flow described in `ARCHITECTURE.md`.

**How do you decide when to ask?** Genie uses the tool loop in `backend/agent.py` and the rules in `backend/agent_rules.py`. The model can ask for missing information, while the backend independently enforces checkout consent.

**Is the order real?** The order is persisted in the app and its status advances through a simulator. There is no restaurant dispatch or payment integration.

**What happened in an earlier evaluation failure?** The agent initially looked for `inputSchema` while the MCP SDK exposed `input_schema`. Tool discovery failed. The adapter was corrected and the historical report recorded 40/40 intents and 75/75 checks. See `ARCHITECTURE.md` and `reports/eval_report.md` for the scope of that run.

**Can another assistant use the same backend?** The remote `/mcp` endpoint exposes typed tools with a per-user token. The web agent uses the same commerce capabilities. An external client controls its own interface, so demonstrate the client actually rehearsed.
