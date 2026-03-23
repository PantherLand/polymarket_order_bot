# Usage Reference

## Required dependencies

```bash
python3 -m pip install -r requirements.txt
```

## Environment

Supported environment variables:

- `POLYMARKET_PRIVATE_KEY`: wallet private key used for EIP-712 order signing
- `POLYMARKET_FUNDER`: funded address for proxy/email wallets
- `POLYMARKET_SIGNATURE_TYPE`: `0` for EOA, `1` for Magic/email wallets, `2` for proxy wallets
- `POLYMARKET_HOST`: defaults to `https://clob.polymarket.com`
- `POLYMARKET_GAMMA_HOST`: defaults to `https://gamma-api.polymarket.com`
- `POLYMARKET_CHAIN_ID`: defaults to `137`

## Common commands

Inspect a binary market:

```bash
python3 scripts/polymarket_order.py inspect --slug <market-slug> --outcome yes
```

Inspect with execution estimate:

```bash
python3 scripts/polymarket_order.py inspect \
  --slug <market-slug> \
  --outcome yes \
  --side buy \
  --size 50
```

Preview a resting bid:

```bash
python3 scripts/polymarket_order.py place \
  --slug <market-slug> \
  --outcome yes \
  --side buy \
  --price 0.42 \
  --size 50 \
  --order-type gtc
```

Preview an immediate-or-cancel style sell:

```bash
python3 scripts/polymarket_order.py place \
  --slug <market-slug> \
  --outcome no \
  --side sell \
  --price 0.57 \
  --size 40 \
  --order-type fak
```

Submit the order:

```bash
python3 scripts/polymarket_order.py place ... --live
```
