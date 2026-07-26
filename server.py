"""MCP server exposing Robinhood account data and trading via robin_stocks.

Robinhood has no official public API; this wraps the same private endpoints
the mobile app uses (via the robin_stocks library). That is against
Robinhood's Terms of Service for automated access and can break without
notice if Robinhood changes their app. Use at your own risk, on your own
account only. See README.md for setup and risk details.
"""
from typing import Optional

from mcp.server.fastmcp import FastMCP
import robin_stocks.robinhood as r

from auth import ensure_login

mcp = FastMCP("robinhood")

_VALID_SIDES = {"buy", "sell"}
_VALID_TYPES = {"market", "limit", "stop", "stop_limit"}
_VALID_TIF = {"gtc", "gfd", "ioc", "opg"}


# ---------------------------------------------------------------------------
# Read-only tools
# ---------------------------------------------------------------------------

@mcp.tool()
def get_account_info() -> dict:
    """Get Robinhood account profile and portfolio summary (equity, buying power, cash)."""
    ensure_login()
    return {
        "account": r.load_account_profile(),
        "portfolio": r.load_portfolio_profile(),
    }


@mcp.tool()
def get_positions() -> dict:
    """Get current open stock positions with quantity, average cost, and market value."""
    ensure_login()
    return r.build_holdings()


@mcp.tool()
def get_quote(symbol: str) -> dict:
    """Get the latest quote (price, bid/ask, volume) for a stock ticker symbol."""
    ensure_login()
    quotes = r.get_quotes([symbol])
    return quotes[0] if quotes else {}


@mcp.tool()
def get_order_history(limit: int = 20) -> list:
    """Get recent stock order history (filled, pending, and cancelled orders), most recent first."""
    ensure_login()
    orders = r.get_all_stock_orders()
    return orders[:limit]


@mcp.tool()
def get_open_orders() -> list:
    """Get currently open (unfilled) stock orders."""
    ensure_login()
    return r.get_all_open_stock_orders()


@mcp.tool()
def get_watchlists() -> dict:
    """Get all Robinhood watchlists and the symbols in each."""
    ensure_login()
    lists = r.get_all_watchlists()
    result = {}
    for wl in lists.get("results", []):
        name = wl.get("display_name") or wl.get("name")
        if name:
            result[name] = r.get_watchlist_by_name(name)
    return result


# ---------------------------------------------------------------------------
# Trading tools
#
# No dry-run mode and no notional/size caps are enforced here by design.
# `confirm=True` is required on every order-affecting call solely as a
# fat-finger guard against an accidental or malformed tool invocation -- it
# is not a substitute for checking order parameters yourself.
# ---------------------------------------------------------------------------

def _validate_order_args(side: str, order_type: str, time_in_force: str,
                          limit_price: Optional[float], stop_price: Optional[float]) -> None:
    if side not in _VALID_SIDES:
        raise ValueError(f"side must be one of {sorted(_VALID_SIDES)}")
    if order_type not in _VALID_TYPES:
        raise ValueError(f"order_type must be one of {sorted(_VALID_TYPES)}")
    if time_in_force not in _VALID_TIF:
        raise ValueError(f"time_in_force must be one of {sorted(_VALID_TIF)}")
    if order_type in ("limit", "stop_limit") and limit_price is None:
        raise ValueError("limit_price is required for limit/stop_limit orders")
    if order_type in ("stop", "stop_limit") and stop_price is None:
        raise ValueError("stop_price is required for stop/stop_limit orders")


def _submit_order(symbol: str, side: str, quantity: float, order_type: str,
                   limit_price: Optional[float], stop_price: Optional[float],
                   time_in_force: str) -> dict:
    if side == "buy":
        if order_type == "market":
            return r.order_buy_market(symbol, quantity, timeInForce=time_in_force)
        if order_type == "limit":
            return r.order_buy_limit(symbol, quantity, limit_price, timeInForce=time_in_force)
        if order_type == "stop":
            return r.order_buy_stop_loss(symbol, quantity, stop_price, timeInForce=time_in_force)
        return r.order_buy_stop_limit(symbol, quantity, limit_price, stop_price, timeInForce=time_in_force)
    else:
        if order_type == "market":
            return r.order_sell_market(symbol, quantity, timeInForce=time_in_force)
        if order_type == "limit":
            return r.order_sell_limit(symbol, quantity, limit_price, timeInForce=time_in_force)
        if order_type == "stop":
            return r.order_sell_stop_loss(symbol, quantity, stop_price, timeInForce=time_in_force)
        return r.order_sell_stop_limit(symbol, quantity, limit_price, stop_price, timeInForce=time_in_force)


@mcp.tool()
def place_order(
    symbol: str,
    side: str,
    quantity: float,
    order_type: str = "market",
    limit_price: Optional[float] = None,
    stop_price: Optional[float] = None,
    time_in_force: str = "gtc",
    confirm: bool = False,
) -> dict:
    """Place a stock order on Robinhood. THIS SUBMITS A REAL TRADE WITH REAL MONEY.

    side: "buy" or "sell".
    order_type: "market", "limit", "stop", or "stop_limit".
    limit_price: required for "limit" and "stop_limit".
    stop_price: required for "stop" and "stop_limit".
    time_in_force: "gtc", "gfd", "ioc", or "opg".
    confirm: must be explicitly True to submit the order. This only guards
        against accidental invocation; it is not a size cap or a dry run.
    """
    if not confirm:
        return {"error": "confirm must be set to true to submit a real order. No order was placed."}
    _validate_order_args(side, order_type, time_in_force, limit_price, stop_price)
    ensure_login()
    return _submit_order(symbol, side, quantity, order_type, limit_price, stop_price, time_in_force)


@mcp.tool()
def cancel_order(order_id: str, confirm: bool = False) -> dict:
    """Cancel an open stock order by its order ID."""
    if not confirm:
        return {"error": "confirm must be set to true to cancel the order. No action taken."}
    ensure_login()
    return r.cancel_stock_order(order_id)


@mcp.tool()
def modify_order(
    order_id: str,
    symbol: str,
    side: str,
    quantity: float,
    order_type: str = "limit",
    limit_price: Optional[float] = None,
    stop_price: Optional[float] = None,
    time_in_force: str = "gtc",
    confirm: bool = False,
) -> dict:
    """Modify an existing order. THIS SUBMITS A REAL TRADE WITH REAL MONEY.

    Robinhood's API has no in-place order modification, so this cancels the
    existing order identified by order_id and places a new one with the
    given parameters. If the original order fills before the cancel goes
    through, the cancel will simply have no effect and the new order is
    still submitted -- check get_order_history afterward.
    """
    if not confirm:
        return {"error": "confirm must be set to true to modify the order. No action taken."}
    _validate_order_args(side, order_type, time_in_force, limit_price, stop_price)
    ensure_login()
    cancel_result = r.cancel_stock_order(order_id)
    new_order = _submit_order(symbol, side, quantity, order_type, limit_price, stop_price, time_in_force)
    return {"cancelled": cancel_result, "new_order": new_order}


if __name__ == "__main__":
    mcp.run()
