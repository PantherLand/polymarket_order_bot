#!/usr/bin/env python3

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class UserInputError(Exception):
    pass


def gamma_host() -> str:
    return os.getenv("POLYMARKET_GAMMA_HOST", "https://gamma-api.polymarket.com")


def clob_host() -> str:
    return os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com")


def chain_id() -> int:
    return int(os.getenv("POLYMARKET_CHAIN_ID", "137"))


def load_dotenv() -> None:
    env_path = Path.cwd() / ".env"
    if not env_path.exists():
        return

    for raw_line in env_path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        os.environ.setdefault(key, value)


def http_json(base_url: str, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    if params:
        filtered = {k: v for k, v in params.items() if v is not None}
        if filtered:
            url = f"{url}?{urlencode(filtered)}"

    request = Request(url, headers={"Accept": "application/json", "User-Agent": "polymarket-order-skill/1.0"})
    try:
        with urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise UserInputError(f"HTTP {exc.code} for {url}: {body}") from exc
    except URLError as exc:
        raise UserInputError(f"Network error for {url}: {exc.reason}") from exc


def parse_jsonish(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            return value
    return value


def normalize_label(value: str) -> str:
    return "".join(ch.lower() for ch in value if ch.isalnum())


def require_auth_env() -> Dict[str, Any]:
    private_key = os.getenv("POLYMARKET_PRIVATE_KEY")
    if not private_key:
        raise UserInputError("Missing POLYMARKET_PRIVATE_KEY in environment or .env")

    signature_type = int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "0"))
    funder = os.getenv("POLYMARKET_FUNDER")
    if signature_type != 0 and not funder:
        raise UserInputError("POLYMARKET_FUNDER is required when POLYMARKET_SIGNATURE_TYPE is not 0")

    return {
        "host": clob_host(),
        "chain_id": chain_id(),
        "private_key": private_key,
        "signature_type": signature_type,
        "funder": funder,
    }


def import_trading_sdk() -> Dict[str, Any]:
    try:
        from py_clob_client.client import ClobClient
        from py_clob_client.clob_types import OpenOrderParams, OrderArgs, OrderType
        from py_clob_client.order_builder.constants import BUY, SELL
    except ImportError as exc:
        raise UserInputError(
            "py-clob-client is not installed. Run `python3 -m pip install -r requirements.txt` first."
        ) from exc

    return {
        "ClobClient": ClobClient,
        "OpenOrderParams": OpenOrderParams,
        "OrderArgs": OrderArgs,
        "OrderType": OrderType,
        "BUY": BUY,
        "SELL": SELL,
    }


def build_client() -> Tuple[Any, Dict[str, Any]]:
    sdk = import_trading_sdk()
    auth = require_auth_env()

    client = sdk["ClobClient"](
        auth["host"],
        key=auth["private_key"],
        chain_id=auth["chain_id"],
        signature_type=auth["signature_type"],
        funder=auth["funder"],
    )
    client.set_api_creds(client.create_or_derive_api_creds())
    return client, sdk


def get_market_by_slug(slug: str) -> Dict[str, Any]:
    return http_json(gamma_host(), f"/markets/slug/{slug}")


def get_market_by_id(market_id: str) -> Dict[str, Any]:
    return http_json(gamma_host(), f"/markets/{market_id}")


def get_market_context(args: argparse.Namespace) -> Optional[Dict[str, Any]]:
    if args.slug:
        return get_market_by_slug(args.slug)
    if args.market_id:
        return get_market_by_id(args.market_id)
    return None


def extract_tokens(market: Dict[str, Any]) -> List[Dict[str, Any]]:
    outcomes = parse_jsonish(market.get("outcomes")) or []
    prices = parse_jsonish(market.get("outcomePrices")) or []
    token_ids = parse_jsonish(market.get("clobTokenIds")) or []

    tokens: List[Dict[str, Any]] = []
    for index, token_id in enumerate(token_ids):
        label = outcomes[index] if index < len(outcomes) else f"outcome-{index}"
        ref_price = prices[index] if index < len(prices) else None
        tokens.append(
            {
                "index": index,
                "label": label,
                "normalized_label": normalize_label(str(label)),
                "token_id": str(token_id),
                "reference_price": float(ref_price) if ref_price is not None else None,
            }
        )
    return tokens


def select_token(market: Dict[str, Any], outcome: Optional[str]) -> Dict[str, Any]:
    tokens = extract_tokens(market)
    if not tokens:
        raise UserInputError("Market does not expose any CLOB token IDs")

    if len(tokens) == 1:
        return tokens[0]

    if not outcome:
        labels = ", ".join(token["label"] for token in tokens)
        raise UserInputError(f"Multiple outcomes found; pass --outcome. Available outcomes: {labels}")

    normalized = normalize_label(outcome)
    for token in tokens:
        if normalized in {token["normalized_label"], str(token["index"])}:
            return token

    labels = ", ".join(token["label"] for token in tokens)
    raise UserInputError(f"Unknown outcome `{outcome}`. Available outcomes: {labels}")


def get_book(token_id: str) -> Dict[str, Any]:
    return http_json(clob_host(), "/book", {"token_id": token_id})


def to_float(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    return float(value)


def top_level(levels: List[Dict[str, Any]]) -> Optional[Dict[str, float]]:
    if not levels:
        return None
    level = levels[0]
    return {"price": float(level["price"]), "size": float(level["size"])}


def estimate_execution(book: Dict[str, Any], side: str, size: float) -> Dict[str, Any]:
    if side not in {"buy", "sell"}:
        raise UserInputError("--side must be buy or sell")
    if size <= 0:
        raise UserInputError("--size must be positive")

    levels = book["asks"] if side == "buy" else book["bids"]
    remaining = size
    filled = 0.0
    notional = 0.0
    levels_used: List[Dict[str, float]] = []

    for raw_level in levels:
        price = float(raw_level["price"])
        level_size = float(raw_level["size"])
        take = min(remaining, level_size)
        if take <= 0:
            continue
        levels_used.append({"price": price, "size": take})
        filled += take
        notional += price * take
        remaining -= take
        if remaining <= 1e-12:
            break

    average_price = (notional / filled) if filled else None
    return {
        "requested_size": size,
        "filled_size": round(filled, 8),
        "unfilled_size": round(max(remaining, 0.0), 8),
        "fully_fillable": remaining <= 1e-12,
        "average_price": round(average_price, 8) if average_price is not None else None,
        "notional": round(notional, 8),
        "levels_used": levels_used,
    }


def marketable_check(side: str, limit_price: float, best_bid: Optional[float], best_ask: Optional[float]) -> Dict[str, Any]:
    result: Dict[str, Any] = {"marketable": None, "reason": None}
    if side == "buy" and best_ask is not None:
        result["marketable"] = limit_price >= best_ask
        result["reason"] = f"buy order crosses best ask {best_ask}" if result["marketable"] else f"buy order rests below best ask {best_ask}"
    elif side == "sell" and best_bid is not None:
        result["marketable"] = limit_price <= best_bid
        result["reason"] = f"sell order crosses best bid {best_bid}" if result["marketable"] else f"sell order rests above best bid {best_bid}"
    return result


def resolve_token(args: argparse.Namespace) -> Tuple[str, Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    if args.token_id:
        return args.token_id, None, None

    market = get_market_context(args)
    if not market:
        raise UserInputError("Pass one of --token-id, --slug, or --market-id")

    token = select_token(market, getattr(args, "outcome", None))
    return token["token_id"], market, token


def inspect_command(args: argparse.Namespace) -> Dict[str, Any]:
    if (args.side and args.size is None) or (args.size is not None and not args.side):
        raise UserInputError("--side and --size must be used together for execution estimates")

    token_id, market, token = resolve_token(args)
    book = get_book(token_id)
    best_bid_level = top_level(book.get("bids", []))
    best_ask_level = top_level(book.get("asks", []))
    best_bid = best_bid_level["price"] if best_bid_level else None
    best_ask = best_ask_level["price"] if best_ask_level else None
    midpoint = round((best_bid + best_ask) / 2, 8) if best_bid is not None and best_ask is not None else None

    summary: Dict[str, Any] = {
        "market": None if not market else {
            "id": market.get("id"),
            "slug": market.get("slug"),
            "question": market.get("question"),
            "active": market.get("active"),
            "closed": market.get("closed"),
            "accepting_orders": market.get("acceptingOrders"),
            "restricted": market.get("restricted"),
            "end_date": market.get("endDate"),
        },
        "token": {
            "token_id": token_id,
            "outcome": None if not token else token.get("label"),
            "reference_price": None if not token else token.get("reference_price"),
            "best_bid": best_bid,
            "best_ask": best_ask,
            "midpoint": midpoint,
            "last_trade_price": to_float(book.get("last_trade_price")),
            "tick_size": to_float(book.get("tick_size")),
            "min_order_size": to_float(book.get("min_order_size")),
            "neg_risk": book.get("neg_risk"),
        },
        "book_depth": {
            "bid_levels": len(book.get("bids", [])),
            "ask_levels": len(book.get("asks", [])),
            "top_bid": best_bid_level,
            "top_ask": best_ask_level,
        },
    }

    if args.side and args.size is not None:
        summary["execution_estimate"] = estimate_execution(book, args.side, args.size)

    if args.price is not None and args.side:
        summary["limit_price_check"] = marketable_check(args.side, args.price, best_bid, best_ask)

    return summary


def place_command(args: argparse.Namespace) -> Dict[str, Any]:
    token_id, market, token = resolve_token(args)
    book = get_book(token_id)
    best_bid = top_level(book.get("bids", []))
    best_ask = top_level(book.get("asks", []))

    preview: Dict[str, Any] = {
        "live": args.live,
        "order": {
            "order_type": args.order_type.upper(),
            "side": args.side,
            "price": args.price,
            "size": args.size,
            "token_id": token_id,
            "outcome": None if not token else token.get("label"),
            "estimated_notional": round(args.price * args.size, 8),
        },
        "market": None if not market else {
            "slug": market.get("slug"),
            "question": market.get("question"),
            "active": market.get("active"),
            "closed": market.get("closed"),
            "accepting_orders": market.get("acceptingOrders"),
            "restricted": market.get("restricted"),
        },
        "book_snapshot": {
            "best_bid": best_bid,
            "best_ask": best_ask,
            "last_trade_price": to_float(book.get("last_trade_price")),
            "tick_size": to_float(book.get("tick_size")),
        },
        "limit_price_check": marketable_check(
            args.side,
            args.price,
            None if not best_bid else best_bid["price"],
            None if not best_ask else best_ask["price"],
        ),
    }

    if not args.live:
        preview["status"] = "preview_only"
        preview["next_step"] = "Re-run the same command with --live after explicit user confirmation."
        return preview

    if market:
        if market.get("closed"):
            raise UserInputError("Refusing to submit: market is closed")
        if market.get("acceptingOrders") is False:
            raise UserInputError("Refusing to submit: market is not accepting orders")
        if market.get("restricted"):
            raise UserInputError("Refusing to submit: market is restricted")

    client, sdk = build_client()
    side_value = sdk["BUY"] if args.side == "buy" else sdk["SELL"]
    order_type_name = args.order_type.upper()
    order_type = getattr(sdk["OrderType"], order_type_name, None)
    if order_type is None:
        raise UserInputError(f"SDK does not expose OrderType.{order_type_name}. Upgrade py-clob-client.")

    order = sdk["OrderArgs"](token_id=token_id, price=args.price, size=args.size, side=side_value)
    signed = client.create_order(order)
    response = client.post_order(signed, order_type)

    preview["status"] = "submitted"
    preview["response"] = response
    return preview


def orders_command(_: argparse.Namespace) -> Dict[str, Any]:
    client, sdk = build_client()
    response = client.get_orders(sdk["OpenOrderParams"]())
    return {"orders": response}


def cancel_command(args: argparse.Namespace) -> Dict[str, Any]:
    client, _ = build_client()
    response = client.cancel(args.order_id)
    return {"cancelled": response}


def cancel_all_command(_: argparse.Namespace) -> Dict[str, Any]:
    client, _ = build_client()
    response = client.cancel_all()
    return {"cancelled": response}


def parser() -> argparse.ArgumentParser:
    shared_market = argparse.ArgumentParser(add_help=False)
    shared_market.add_argument("--token-id")
    shared_market.add_argument("--slug")
    shared_market.add_argument("--market-id")
    shared_market.add_argument("--outcome")

    root = argparse.ArgumentParser(description="Polymarket CLOB helper for previewing and placing orders safely")
    subparsers = root.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect", parents=[shared_market], help="Inspect market metadata and order book")
    inspect_parser.add_argument("--side", choices=["buy", "sell"])
    inspect_parser.add_argument("--size", type=float)
    inspect_parser.add_argument("--price", type=float)
    inspect_parser.set_defaults(func=inspect_command)

    place_parser = subparsers.add_parser("place", parents=[shared_market], help="Preview or place a limit order")
    place_parser.add_argument("--side", choices=["buy", "sell"], required=True)
    place_parser.add_argument("--price", type=float, required=True)
    place_parser.add_argument("--size", type=float, required=True)
    place_parser.add_argument("--order-type", choices=["gtc", "fok", "fak"], default="gtc")
    place_parser.add_argument("--live", action="store_true", help="Actually submit the order. Without this flag the command only previews.")
    place_parser.set_defaults(func=place_command)

    orders_parser = subparsers.add_parser("orders", help="List open orders for the authenticated account")
    orders_parser.set_defaults(func=orders_command)

    cancel_parser = subparsers.add_parser("cancel", help="Cancel one order by ID")
    cancel_parser.add_argument("--order-id", required=True)
    cancel_parser.set_defaults(func=cancel_command)

    cancel_all_parser = subparsers.add_parser("cancel-all", help="Cancel all open orders")
    cancel_all_parser.set_defaults(func=cancel_all_command)

    return root


def validate_args(args: argparse.Namespace) -> None:
    if getattr(args, "price", None) is not None and not (0 < args.price < 1):
        raise UserInputError("--price must be between 0 and 1")
    if getattr(args, "size", None) is not None and args.size <= 0:
        raise UserInputError("--size must be positive")


def main() -> int:
    load_dotenv()
    args = parser().parse_args()
    try:
        validate_args(args)
        result = args.func(args)
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
        return 0
    except UserInputError as exc:
        print(json.dumps({"error": str(exc)}, indent=2, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
