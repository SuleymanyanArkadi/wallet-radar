# Wallet Radar

[![CI](https://github.com/SuleymanyanArkadi/wallet-radar/actions/workflows/ci.yml/badge.svg)](https://github.com/SuleymanyanArkadi/wallet-radar/actions/workflows/ci.yml)

A Telegram bot that watches public crypto wallets on several EVM networks and
sends a message when money moves: an incoming or outgoing transfer, or a token
approval that could let a contract spend the wallet's funds.

**It only reads the blockchain.** It never asks for a private key or a seed
phrase, and it cannot move funds.

## Screenshots

<p>
  <img src="docs/img/wallet-card.png" alt="Wallet card with network switches and a minimum amount" width="320">
  <img src="docs/img/transfer-alerts.png" alt="Transfer messages with a link to the transaction" width="280">
  <img src="docs/img/balance.png" alt="Balance across networks with an approximate total in dollars" width="340">
</p>

Taken from a live run on a public Ethereum address.

## Features

- `/watch 0x… [name]`: watch a wallet on Ethereum, Base, Polygon, BNB Chain and
  Arbitrum (Sepolia testnet is opt-in). The checksum of the address is verified.
- A message for every transfer of the native coin or of an ERC-20 token, in
  either direction, with links to the transaction and the other party
- A message when the wallet **approves** a contract to spend a token. Unlimited
  approvals are flagged and link to a page for reviewing and revoking them;
  revocations are reported too
- `/wallets`: switch networks per wallet, pause, remove
- Spam control per wallet: a minimum transfer value in dollars, and unrecognized
  tokens hidden by default. Zero-value token transfers (how address-poisoning
  scams start) are always ignored
- `/balance`: native coin and well-known tokens (USDT, USDC, DAI, WETH) on every
  watched network, with an approximate total in dollars

## What keeps the alerts trustworthy

| Problem | How it is handled |
|---|---|
| The bot restarts | The last scanned block of every network is stored; scanning resumes there |
| The same event is read twice | Events have a unique key; a rescan stores nothing new |
| A chain reorganization removes a block | An event is reported only after a few confirmations (2 to 20 blocks, depending on the network) |
| A free RPC provider limits requests | Endpoints are tried in turn, and the block range shrinks to what the provider accepts |
| A failed transaction | Its receipt is checked, so a reverted transfer is never reported |
| Fake tokens and dust | Hidden by default; the minimum is configurable; token symbols are sanitized and flagged as unrecognized |
| One wallet produces a flood | The first 10 messages are sent, then one summary line |
| Telegram is unreachable | The event stays queued and is sent later; an alert can repeat after a crash but is not lost |
| A user blocks the bot | Their wallets are paused |

A new wallet reports what happens **from the moment it is added**, not its history.

## Run

Requires Docker and a bot token from [@BotFather](https://t.me/BotFather).

```bash
cp .env.example .env     # set BOT_TOKEN
docker compose up -d --build
```

The bot works out of the box with free public RPC endpoints. They are rate
limited and sometimes unavailable, so for anything serious set `ALCHEMY_API_KEY`
(one key covers every network; public endpoints stay as a fallback) or give your
own endpoints per network in `RPC_URLS`.

For a server, backups and updates, see [docs/deployment.md](docs/deployment.md).

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `BOT_TOKEN` | required | Token from @BotFather |
| `DATABASE_URL` | required | `postgresql+asyncpg://…` |
| `POSTGRES_PASSWORD` | `radar` | Password of the bundled database |
| `ALCHEMY_API_KEY` | empty | One [Alchemy](https://dashboard.alchemy.com) key for all networks |
| `RPC_URLS` | none | JSON with your own endpoints per network, e.g. `{"ethereum": ["https://…"]}`; these networks ignore the Alchemy key |

Chains, confirmation depth and polling interval are in `app/chains.py`. Adding a
network is adding one entry there. Well-known tokens are in `app/known_tokens.py`.

## Layout

```
app/
  bot/        aiogram handlers and keyboards
  services/   scanner, notifier, filters, balances, prices
  rpc.py      JSON-RPC client with failover
  db/         SQLAlchemy models
migrations/   Alembic
tests/        unit, database and conversation tests
```

## Development

Requires [uv](https://docs.astral.sh/uv/). Database tests are skipped unless
`TEST_DATABASE_URL` points to a migrated PostgreSQL. They delete data, so use a
throwaway database.

```bash
uv sync
uv run ruff check .
DATABASE_URL=$TEST_DATABASE_URL uv run alembic upgrade head
uv run pytest
```

The scanner is tested against an in-memory fake chain and the conversations by
feeding Telegram updates into the real dispatcher, so no token, network or
blockchain node is needed. CI runs the tests against PostgreSQL 16 and builds the
Docker image.

## Limitations

- **Native coin transfers are found by reading every block**, so only ordinary
  transactions are seen, not transfers made inside contract calls ("internal
  transactions"). On BNB Chain and Arbitrum, whose blocks are very frequent, only
  token transfers and approvals are watched unless you use a fast paid RPC
  and enable it in `app/chains.py`
- Allowances granted through Permit2 signatures are not reported; the approval of
  the token to Permit2 itself is
- Alerts arrive a few blocks late on purpose (confirmations)
- If the bot is off for more than 600 blocks (about 2 hours on Ethereum), the gap is
  skipped with a warning in the log
- Dollar values come from CoinGecko for native coins and a short list of tokens.
  When no price is available, the transfer is shown rather than hidden
- No NFTs, no ENS names, no access control: anyone who finds the bot can use it
  (each person sees only their own wallets, up to 10)
- One language (English). Run a single bot instance (long polling)

**Stack:** Python 3.12+, aiogram 3, aiohttp, PostgreSQL 16, SQLAlchemy 2, Alembic, Docker.

## License

MIT. See [LICENSE](LICENSE).
