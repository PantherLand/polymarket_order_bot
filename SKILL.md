---
name: polymarket-order
version: 1.0.0
description: Create, preview, place, inspect, and cancel Polymarket CLOB orders from Codex or Claude using the official Polymarket APIs and Python client. Use when the user wants to buy or sell a Polymarket outcome, inspect a market order book, preview fill quality, list open orders, or cancel orders.
allowed-tools:
  - Bash
  - Read
---

# Polymarket Order

Use this skill for live Polymarket trading tasks. It is optimized for safety-first order execution: preview first, submit second.

## Safety Rules

- Never place a live order unless the user explicitly confirms in the current conversation that they want the trade submitted now.
- Default to preview mode. The `place` command only submits when `--live` is present.
- Always identify the exact market and outcome before trading. Prefer `--slug` + `--outcome`; use `--token-id` only when the token is already known.
- Before any live order, inspect the book and show the user the best bid, best ask, and the estimated execution quality for the requested size.
- If the market is `restricted`, `closed`, or not `acceptingOrders`, stop and tell the user instead of forcing a trade.
- Prefer `GTC` for resting limit orders. Use `FOK` for all-or-nothing immediate execution and `FAK` when partial fill is acceptable.
- For proxy/email wallets, the runtime must have both `POLYMARKET_FUNDER` and the correct `POLYMARKET_SIGNATURE_TYPE` set.

## Setup

Install dependencies once:

```bash
python3 -m pip install -r requirements.txt
```

Put secrets in environment variables or a local `.env` file:

```bash
POLYMARKET_PRIVATE_KEY=0x...
POLYMARKET_FUNDER=0x...                 # only for proxy/email/safe wallets
POLYMARKET_SIGNATURE_TYPE=1             # 0 = EOA, 1 = Magic/email, 2 = proxy wallet
POLYMARKET_HOST=https://clob.polymarket.com
POLYMARKET_CHAIN_ID=137
```

More command patterns live in [references/usage.md](references/usage.md).

## Workflow

### 1. Inspect the market first

Use `inspect` to resolve the market, outcome token, and order book:

```bash
python3 scripts/polymarket_order.py inspect \
  --slug bitboy-convicted \
  --outcome yes \
  --side buy \
  --size 25
```

This returns JSON with:

- market status
- resolved token ID
- best bid / ask / midpoint / last trade
- estimated fill for the requested size

### 2. Preview the exact order

Build the order with `place` but do **not** add `--live` yet:

```bash
python3 scripts/polymarket_order.py place \
  --slug bitboy-convicted \
  --outcome yes \
  --side buy \
  --price 0.21 \
  --size 25 \
  --order-type gtc
```

The output is a preview only. Show the preview to the user and confirm they want to submit.

### 3. Submit only after confirmation

Re-run the same command with `--live`:

```bash
python3 scripts/polymarket_order.py place \
  --slug bitboy-convicted \
  --outcome yes \
  --side buy \
  --price 0.21 \
  --size 25 \
  --order-type gtc \
  --live
```

### 4. Manage live orders

List open orders:

```bash
python3 scripts/polymarket_order.py orders
```

Cancel one order:

```bash
python3 scripts/polymarket_order.py cancel --order-id <order-id>
```

Cancel all open orders:

```bash
python3 scripts/polymarket_order.py cancel-all
```

## Decision Guidance

- If the user says “market buy/sell”, inspect the book first and use a marketable limit price with `FOK` or `FAK`; Polymarket market orders are implemented as immediately executable limit orders.
- If the user does not provide a price, do not invent one silently. Use the book snapshot to propose a defensible price and confirm it.
- If the user gives only a market slug without an outcome, inspect first and ask which outcome to trade when the market has multiple tokens.
- If the SDK is missing or auth env vars are incomplete, stop and tell the user exactly what is missing.
