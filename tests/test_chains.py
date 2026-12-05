from app.chains import CHAINS, rpc_urls
from app.rpc import redact

ETH = CHAINS["ethereum"]
SEPOLIA = CHAINS["sepolia"]


def test_public_endpoints_are_used_without_any_setting():
    assert rpc_urls(ETH, {}) == ETH.rpc_urls


def test_an_alchemy_key_comes_first_and_public_endpoints_stay_as_fallback():
    urls = rpc_urls(ETH, {}, "KEY123")

    assert urls[0] == "https://eth-mainnet.g.alchemy.com/v2/KEY123"
    assert urls[1:] == ETH.rpc_urls
    assert rpc_urls(SEPOLIA, {}, "KEY123")[0] == "https://eth-sepolia.g.alchemy.com/v2/KEY123"


def test_every_chain_has_an_alchemy_network():
    assert all(chain.alchemy for chain in CHAINS.values())


def test_explicit_urls_win_over_the_alchemy_key():
    mine = {"ethereum": ["https://node.example/rpc"]}

    assert rpc_urls(ETH, mine, "KEY123") == ("https://node.example/rpc",)
    assert rpc_urls(CHAINS["base"], mine, "KEY123")[0].startswith("https://base-mainnet")


def test_keys_are_hidden_in_error_text():
    text = "429, message='Too Many Requests', url='https://eth-mainnet.g.alchemy.com/v2/SeCrEt_k-1'"

    assert "SeCrEt" not in redact(text)
    assert "/v2/***" in redact(text)
    assert "apikey=***" in redact("https://x.example/rpc?apikey=abc123&y=1")
