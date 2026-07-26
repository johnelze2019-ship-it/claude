# Robinhood MCP Server

An MCP (Model Context Protocol) server that connects an MCP-compatible
assistant (e.g. Claude) to a personal Robinhood account for account/market
data and stock trading, using the [robin_stocks](https://github.com/jmfernandes/robin_stocks)
library.

## Important: read before using

- **Robinhood has no official public API.** This server talks to the same
  private endpoints the Robinhood mobile app uses. Automated access this way
  is against Robinhood's Terms of Service, and Robinhood can change or break
  these endpoints at any time without notice.
- **Trading tools submit real orders with real money.** There is no dry-run
  mode and no notional/size cap enforced by this server. The only built-in
  safeguard is that every order-affecting tool (`place_order`, `cancel_order`,
  `modify_order`) requires an explicit `confirm=true` argument, purely to
  guard against an accidental or malformed tool call. It does not validate
  that the trade itself makes sense — check every order's parameters
  yourself before confirming.
- Use only with your own account, and only if you understand and accept
  these risks.

## Setup

1. Create a virtual environment and install dependencies:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and fill in your credentials:

   ```bash
   cp .env.example .env
   ```

3. Set up MFA so the server can log in without interactive prompts:

   - In the Robinhood app: Settings → Security and privacy → Two-factor
     authentication → enable an **Authenticator app**.
   - When shown the QR code, look for a "can't scan it? enter this code
     manually" option — that string is your TOTP secret. Copy it into
     `ROBINHOOD_TOTP_SECRET` in `.env`.
   - This lets `auth.py` generate valid MFA codes on every login
     automatically (see `auth.py`'s `_mfa_code`).
   - If you'd rather not set up TOTP, you can instead put a fresh one-time
     SMS/app code in `ROBINHOOD_MFA_CODE` — but that only works for a single
     login, since the code expires immediately after use.

4. Credentials are read from environment variables only (via `.env`,
   loaded by `python-dotenv`). They are never written to disk elsewhere or
   logged. After the first successful login, `robin_stocks` caches a
   session token at `~/.tokens/robinhood.pickle` (outside this repo) so
   subsequent runs within the session's validity window don't need MFA
   again.

## Running the server

```bash
.venv/bin/python server.py
```

This runs the server over stdio, ready to be attached as an MCP server by
a compatible client.

## Connecting it to Claude

Add it as an MCP server in your client config, pointing at this project's
Python interpreter and `server.py`, for example in Claude Desktop's
`claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "robinhood": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["/absolute/path/to/server.py"]
    }
  }
}
```

Environment variables can also be supplied via an `env` block in that config
instead of a `.env` file, if you prefer to keep them out of the project
directory entirely.

## Available tools

Read-only:

- `get_account_info` — account profile and portfolio summary.
- `get_positions` — current stock holdings.
- `get_quote(symbol)` — latest quote for a ticker.
- `get_order_history(limit=20)` — recent orders (any status).
- `get_open_orders` — currently open/unfilled orders.
- `get_watchlists` — all watchlists and their symbols.

Trading (all require `confirm=true`, submit real orders):

- `place_order(symbol, side, quantity, order_type="market", limit_price=None, stop_price=None, time_in_force="gtc", confirm=False)`
- `cancel_order(order_id, confirm=False)`
- `modify_order(order_id, symbol, side, quantity, order_type="limit", limit_price=None, stop_price=None, time_in_force="gtc", confirm=False)`
  — Robinhood has no true in-place order modification, so this cancels the
  existing order and places a new one with the given parameters.
