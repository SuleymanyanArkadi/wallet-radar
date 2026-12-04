"""An in-memory chain that answers the RPC calls the scanner makes."""

from app.rpc import RangeLimit, Reverted, RpcUnavailable, hex_to_int
from app.services.scanner import address_topic

APPROVAL = "0x8c5be1e5ebec7d5bd14f71427d1e84f3dd0314c0f7b2291e5b200ac8c7c3b925"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
ME = "0x" + "11" * 20
OTHER = "0x" + "22" * 20
STRANGER = "0x" + "33" * 20
USDC = "0x" + "aa" * 20


def encode_string(text: str) -> str:
    raw = text.encode()
    padded = raw.ljust(32, b"\x00")
    return "0x" + (32).to_bytes(32, "big").hex() + len(raw).to_bytes(32, "big").hex() + padded.hex()


class FakeChain:
    def __init__(self, head: int = 100, max_log_range: int | None = None) -> None:
        self.head = head
        self.max_log_range = max_log_range
        self.transactions: dict[int, list[dict]] = {}
        self.logs: list[dict] = []
        self.failed: set[str] = set()
        self.tokens: dict[str, tuple[str, int]] = {USDC: ("USDC", 6)}
        self.log_calls: list[tuple[int, int]] = []
        self.blocks_read: list[int] = []
        self.balances: dict[str, int] = {}  # native balances
        self.token_balances: dict[tuple[str, str], int] = {}  # (token, owner) -> amount
        self.broken = False

    def send(self, block: int, sender: str, to: str, wei: int, tx_hash: str) -> None:
        self.transactions.setdefault(block, []).append(
            {"hash": tx_hash, "from": sender, "to": to, "value": hex(wei)}
        )

    def transfer(self, block: int, token: str, sender: str, to: str, amount: int, tx: str, idx=0):
        self.logs.append(
            {
                "address": token,
                "topics": [TRANSFER, address_topic(sender), address_topic(to)],
                "data": hex(amount),
                "blockNumber": hex(block),
                "transactionHash": tx,
                "logIndex": hex(idx),
            }
        )

    def approve(self, block: int, token: str, owner: str, spender: str, value: int, tx: str, idx=0):
        self.logs.append(
            {
                "address": token,
                "topics": [APPROVAL, address_topic(owner), address_topic(spender)],
                "data": hex(value),
                "blockNumber": hex(block),
                "transactionHash": tx,
                "logIndex": hex(idx),
            }
        )

    async def block_number(self) -> int:
        return self.head

    async def get_block(self, number: int) -> dict | None:
        self.blocks_read.append(number)
        return {"transactions": self.transactions.get(number, [])}

    async def get_logs(self, from_block: int, to_block: int, topics: list) -> list[dict]:
        self.log_calls.append((from_block, to_block))
        if self.max_log_range and to_block - from_block + 1 > self.max_log_range:
            raise RangeLimit(-32701, "Please specify an address in your request")
        result = []
        for entry in self.logs:
            if not from_block <= hex_to_int(entry["blockNumber"]) <= to_block:
                continue
            if all(
                wanted is None
                or (
                    entry["topics"][i] in wanted
                    if isinstance(wanted, list)
                    else entry["topics"][i] == wanted
                )
                for i, wanted in enumerate(topics)
            ):
                result.append(entry)
        return result

    async def tx_succeeded(self, tx_hash: str) -> bool:
        return tx_hash not in self.failed

    async def get_balance(self, address: str) -> int:
        if self.broken:
            raise RpcUnavailable("down")
        return self.balances.get(address, 0)

    async def eth_call(self, to: str, data: str) -> str:
        if data.startswith("0x70a08231"):  # balanceOf(owner)
            owner = "0x" + data[-40:]
            return hex(self.token_balances.get((to, owner), 0))
        if to not in self.tokens:
            raise Reverted(3, "execution reverted")
        symbol, decimals = self.tokens[to]
        return encode_string(symbol) if data == "0x95d89b41" else hex(decimals)
