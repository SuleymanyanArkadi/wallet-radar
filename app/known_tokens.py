"""Well-known tokens per chain, with the price source used to put a dollar value on them.

Addresses were checked against the chains (symbol() and decimals() read from each contract).
Anything not listed is "unrecognized": anyone can deploy a token with any name.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class KnownToken:
    symbol: str
    decimals: int
    price: str  # "usd" for dollar stablecoins, otherwise a CoinGecko id


USD = "usd"

KNOWN: dict[int, dict[str, KnownToken]] = {
    1: {
        "0xdac17f958d2ee523a2206206994597c13d831ec7": KnownToken("USDT", 6, USD),
        "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48": KnownToken("USDC", 6, USD),
        "0x6b175474e89094c44da98b954eedeac495271d0f": KnownToken("DAI", 18, USD),
        "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2": KnownToken("WETH", 18, "ethereum"),
    },
    8453: {
        "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913": KnownToken("USDC", 6, USD),
        "0x50c5725949a6f0c72e6c4a641f24049a917db0cb": KnownToken("DAI", 18, USD),
        "0x4200000000000000000000000000000000000006": KnownToken("WETH", 18, "ethereum"),
    },
    137: {
        "0x3c499c542cef5e3811e1192ce70d8cc03d5c3359": KnownToken("USDC", 6, USD),
        "0x2791bca1f2de4661ed88a30c99a7a9449aa84174": KnownToken("USDC.e", 6, USD),
        "0xc2132d05d31c914a87c6611c10748aeb04b58e8f": KnownToken("USDT", 6, USD),
        "0x8f3cf7ad23cd3cadbd9735aff958023239c6a063": KnownToken("DAI", 18, USD),
        "0x7ceb23fd6bc0add59e62ac25578270cff1b9f619": KnownToken("WETH", 18, "ethereum"),
    },
    56: {
        "0x55d398326f99059ff775485246999027b3197955": KnownToken("USDT", 18, USD),
        "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d": KnownToken("USDC", 18, USD),
        "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c": KnownToken("WBNB", 18, "binancecoin"),
    },
    42161: {
        "0xaf88d065e77c8cc2239327c5edb3a432268e5831": KnownToken("USDC", 6, USD),
        "0xff970a61a04b1ca14834a43f5de4533ebddb5cc8": KnownToken("USDC.e", 6, USD),
        "0xfd086bc7cd5c481dcc9c85ebe478a1c0b69fcbb9": KnownToken("USDT", 6, USD),
        "0xda10009cbd5d07dd0cecc66161fc93d7c9000da1": KnownToken("DAI", 18, USD),
        "0x82af49447d8a07e3bd95bd0d56f35241523fbab1": KnownToken("WETH", 18, "ethereum"),
    },
}


def known_token(chain_id: int, address: str | None) -> KnownToken | None:
    return KNOWN.get(chain_id, {}).get(address) if address else None
