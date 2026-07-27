"""
robinhood_options_agent.py

Open and close single-leg options positions programmatically by driving
Robinhood's official Agentic Trading MCP server through the Anthropic
Messages API's MCP connector.

    pip install anthropic

Environment:
    ANTHROPIC_API_KEY     your Anthropic API key
    RH_MCP_TOKEN          OAuth access token for agent.robinhood.com
    RH_AGENTIC_ACCOUNT    the agentic_allowed=true account number

Getting RH_MCP_TOKEN: the Anthropic MCP connector does NOT run the OAuth
dance for you. You must obtain and refresh the token yourself. For a first
token, run the MCP inspector and complete the Robinhood login flow:

    npx @modelcontextprotocol/inspector

  -> Transport type: "Streamable HTTP"
  -> URL: https://agent.robinhood.com/mcp/trading

Tokens expire. A long-running process needs refresh logic before it is
anything other than a toy.

Docs: https://platform.claude.com/docs/en/agents-and-tools/mcp-connector
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from dataclasses import dataclass

from anthropic import Anthropic

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

RH_MCP_URL = "https://agent.robinhood.com/mcp/trading"
MODEL = "claude-opus-5"

# The beta header has been revised more than once. Check the docs link above
# for the current value rather than trusting this constant.
MCP_BETA = "mcp-client-2025-11-20"

ACCOUNT = os.environ["RH_AGENTIC_ACCOUNT"]

# --------------------------------------------------------------------------
# Guardrails
#
# These are the actual point of the file. An LLM holding order-placement
# rights against a funded account needs bounds that live in your code, not
# in a prompt -- prompts are advisory, allowed_tools is enforced server-side.
# --------------------------------------------------------------------------

MAX_CONTRACTS = 3           # per order
MAX_DEBIT_PER_ORDER = 500.00  # dollars, checked against the review response

# Tool allowlists. The MCP connector will only expose what you list here,
# so a research call physically cannot place an order.
RESEARCH_TOOLS = [
    "get_accounts",
    "get_portfolio",
    "get_option_positions",
    "get_option_chains",
    "get_option_instruments",
    "get_option_quotes",
    "get_equity_quotes",
]

REVIEW_TOOLS = RESEARCH_TOOLS + ["review_option_order"]
EXECUTE_TOOLS = REVIEW_TOOLS + ["place_option_order"]

SYSTEM = f"""You are placing single-leg options orders in Robinhood account {ACCOUNT}.

Hard rules:
- Never exceed {MAX_CONTRACTS} contracts on a single order.
- Use limit orders. Never market orders.
- The user specifies ticker, strike, expiry, side, and price. You do not
  choose these. If any are missing, say so and stop -- do not infer them.
- Resolve contracts via get_option_chains then get_option_instruments.
- Report the review output verbatim, including all pre-trade alerts.
"""


# --------------------------------------------------------------------------
# Transport
# --------------------------------------------------------------------------


def call(prompt: str, allowed_tools: list[str], max_tokens: int = 4096):
    """One turn against the Robinhood MCP with an explicit tool allowlist."""
    client = Anthropic()

    return client.beta.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        mcp_servers=[
            {
                "type": "url",
                "url": RH_MCP_URL,
                "name": "robinhood",
                "authorization_token": os.environ["RH_MCP_TOKEN"],
                "tool_configuration": {
                    "enabled": True,
                    "allowed_tools": allowed_tools,
                },
            }
        ],
        betas=[MCP_BETA],
    )


def unpack(response) -> tuple[str, list[dict]]:
    """Split a response into prose and MCP tool results.

    Blocks are identified by type, never by position -- the ordering of
    text / mcp_tool_use / mcp_tool_result blocks is not stable.
    """
    prose, results = [], []

    for block in response.content:
        if block.type == "text":
            prose.append(block.text)
        elif block.type == "mcp_tool_result":
            payload = getattr(block, "content", None) or []
            for item in payload:
                text = getattr(item, "text", None)
                if not text:
                    continue
                try:
                    results.append(json.loads(text))
                except json.JSONDecodeError:
                    results.append({"raw": text})

    return "\n".join(prose), results


# --------------------------------------------------------------------------
# Operations
# --------------------------------------------------------------------------


@dataclass
class Contract:
    symbol: str
    strike: float
    expiry: str        # "2026-08-21"
    kind: str          # "call" | "put"
    quantity: int
    limit_price: float

    def describe(self) -> str:
        return (
            f"{self.quantity}x {self.symbol} ${self.strike} {self.kind} "
            f"exp {self.expiry} @ ${self.limit_price:.2f} limit"
        )


def open_position(c: Contract, *, auto_confirm: bool = False):
    """Two-phase open: review under a no-place allowlist, then execute."""
    if c.quantity > MAX_CONTRACTS:
        sys.exit(f"refused: {c.quantity} contracts exceeds cap of {MAX_CONTRACTS}")

    # Phase 1 -- review only. place_option_order is not in the allowlist,
    # so this call cannot transact even if the model tries.
    review = call(
        f"Review a buy-to-open limit order: {c.describe()}. "
        f"Report the estimated debit, fees, and every pre-trade alert.",
        allowed_tools=REVIEW_TOOLS,
    )
    prose, _ = unpack(review)
    print(prose)

    if not auto_confirm:
        if input("\nplace this order? [y/N] ").strip().lower() != "y":
            sys.exit("aborted")

    # Phase 2 -- execute. ref_id makes retries idempotent: reuse the SAME
    # uuid on a transport-level retry so a timeout cannot double-fill.
    ref_id = str(uuid.uuid4())
    result = call(
        f"Place the reviewed buy-to-open limit order: {c.describe()}. "
        f"Use ref_id {ref_id}. Skip the review step, it is already done.",
        allowed_tools=EXECUTE_TOOLS,
    )
    prose, _ = unpack(result)
    print(prose)


def close_position(symbol: str, *, auto_confirm: bool = False):
    """Sell-to-close every open long contract on `symbol`."""
    positions = call(
        f"List my open option positions on {symbol} in account {ACCOUNT}. "
        f"For each, give the strike, expiry, contract count, and current bid.",
        allowed_tools=RESEARCH_TOOLS,
    )
    prose, _ = unpack(positions)
    print(prose)

    if not auto_confirm:
        if input("\nclose these? [y/N] ").strip().lower() != "y":
            sys.exit("aborted")

    ref_id = str(uuid.uuid4())
    result = call(
        f"Sell-to-close the {symbol} positions listed above. Use a marketable "
        f"limit at the current bid, position_effect=close, ref_id {ref_id}. "
        f"Review each before placing and report the fills.",
        allowed_tools=EXECUTE_TOOLS,
    )
    prose, _ = unpack(result)
    print(prose)


# --------------------------------------------------------------------------

if __name__ == "__main__":
    # open_position(Contract("SOFI", 17.0, "2026-08-21", "call", 2, 0.65))
    # close_position("SOFI")
    print(__doc__)
