"""The chains the bot can watch. Adding a chain is adding one entry here."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Chain:
    chain_id: int
    key: str  # used in settings and in callback data
    name: str
    symbol: str  # the native coin
    explorer: str  # base URL of a block explorer
    rpc_urls: tuple[str, ...]  # public endpoints, tried in order
    confirmations: int  # events are reported this many blocks after they happen
    poll_seconds: float
    max_range: int  # blocks per eth_getLogs request; shrinks if the provider refuses it
    # Native transfers are found by reading every block, one request per block.
    # Chains with sub-second blocks need a paid RPC for that, so they report tokens only.
    scan_native: bool = True
    price_id: str | None = None  # CoinGecko id of the native coin, for dollar values
    alchemy: str | None = None  # network name in Alchemy URLs, <name>.g.alchemy.com


CHAINS: dict[str, Chain] = {
    chain.key: chain
    for chain in (
        Chain(
            1,
            "ethereum",
            "Ethereum",
            "ETH",
            "https://etherscan.io",
            ("https://ethereum-rpc.publicnode.com", "https://eth-mainnet.public.blastapi.io"),
            confirmations=3,
            poll_seconds=5,
            max_range=25,
            price_id="ethereum",
            alchemy="eth-mainnet",
        ),
        Chain(
            8453,
            "base",
            "Base",
            "ETH",
            "https://basescan.org",
            ("https://base-rpc.publicnode.com", "https://base.drpc.org"),
            confirmations=5,
            poll_seconds=4,
            max_range=25,
            price_id="ethereum",
            alchemy="base-mainnet",
        ),
        Chain(
            137,
            "polygon",
            "Polygon",
            "POL",
            "https://polygonscan.com",
            ("https://polygon-bor-rpc.publicnode.com",),
            confirmations=10,
            poll_seconds=4,
            max_range=25,
            price_id="polygon-ecosystem-token",
            alchemy="polygon-mainnet",
        ),
        Chain(
            56,
            "bsc",
            "BNB Chain",
            "BNB",
            "https://bscscan.com",
            ("https://bsc-rpc.publicnode.com",),
            confirmations=10,
            poll_seconds=3,
            max_range=25,
            scan_native=False,
            price_id="binancecoin",
            alchemy="bnb-mainnet",
        ),
        Chain(
            42161,
            "arbitrum",
            "Arbitrum",
            "ETH",
            "https://arbiscan.io",
            ("https://arbitrum-one-rpc.publicnode.com",),
            confirmations=20,
            poll_seconds=3,
            max_range=25,
            scan_native=False,
            price_id="ethereum",
            alchemy="arb-mainnet",
        ),
        Chain(
            11155111,
            "sepolia",
            "Sepolia (testnet)",
            "ETH",
            "https://sepolia.etherscan.io",
            ("https://ethereum-sepolia-rpc.publicnode.com",),
            confirmations=2,
            poll_seconds=12,
            max_range=25,
            alchemy="eth-sepolia",
        ),
    )
}

BY_ID: dict[int, Chain] = {chain.chain_id: chain for chain in CHAINS.values()}


def rpc_urls(
    chain: Chain, overrides: dict[str, list[str]], alchemy_key: str | None = None
) -> tuple[str, ...]:
    """RPC_URLS if given for this chain, else Alchemy (if a key is set) then the public ones."""
    if overrides.get(chain.key):
        return tuple(overrides[chain.key])
    if alchemy_key and chain.alchemy:
        return (f"https://{chain.alchemy}.g.alchemy.com/v2/{alchemy_key}", *chain.rpc_urls)
    return chain.rpc_urls
