# Deployment

The bot uses long polling, so it needs no domain, TLS certificate or open port.
Any Linux server with Docker and the Compose plugin will do. It needs outbound
access to Telegram, to your RPC endpoints, and to `api.coingecko.com` (prices).

## First start

```bash
git clone <repository-url> wallet-radar
cd wallet-radar
cp .env.example .env
chmod 600 .env
```

Edit `.env` before starting:

- `BOT_TOKEN` from @BotFather
- `POSTGRES_PASSWORD`, and the same password inside `DATABASE_URL`. PostgreSQL
  reads it only when it creates the database, so set it before the first start
- `ALCHEMY_API_KEY`: one key from the Alchemy dashboard covers every network. Public
  endpoints work for a demo, but they limit requests and can go down. On
  Alchemy's free plan `eth_getLogs` accepts only 10 blocks per request; the bot
  adapts to that on its own. Keys never appear in the bot's logs
- `RPC_URLS`: optional, your own endpoints per network (any provider). Networks listed
  there ignore `ALCHEMY_API_KEY`. Example:
  `RPC_URLS={"ethereum": ["https://node.example/KEY"], "base": ["https://node.example2/KEY"]}`

```bash
docker compose up -d --build
docker compose logs -f bot
```

Run only one copy of the bot per token: Telegram allows one long-polling client.

## What the load looks like

A network is scanned only while somebody watches a wallet on it. Per scanned
range of blocks the bot makes up to three log queries and, where native transfers are read,
one request per block. A provider key with a few million requests a month is enough
for a handful of networks and a few dozen wallets. For many wallets, use a paid
plan and watch the log for `RPC` warnings.

## Update

```bash
git pull
docker compose up -d --build   # migrations run before the bot starts
```

## Backup and restore

```bash
docker compose exec -T postgres pg_dump -U radar -Fc radar > radar.dump
```

Restoring replaces the current data, so stop the bot first:

```bash
docker compose stop bot
docker compose exec -T postgres pg_restore -U radar -d radar --clean --if-exists < radar.dump
docker compose start bot
```

The dump holds Telegram IDs and the wallet addresses people watch. Store it
accordingly.

## Housekeeping

The `events` table grows with every transfer found. For a busy deployment, delete
old delivered rows now and then:

```sql
DELETE FROM events WHERE notified_at < now() - interval '90 days';
```

## Adding a network or a token

Add an entry to `CHAINS` in `app/chains.py` (chain id, native symbol, explorer,
RPC URLs, confirmations, and `price_id` for dollar values), or a token to
`app/known_tokens.py` after checking its address on the chain. Rebuild with
`docker compose up -d --build`.
