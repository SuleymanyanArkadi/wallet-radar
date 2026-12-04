import re

from Crypto.Hash import keccak

_HEX = re.compile(r"^0x[0-9a-fA-F]{40}$")
ZERO_ADDRESS = "0x" + "0" * 40


def checksummed(address: str) -> str:
    """The EIP-55 mixed-case form of a lowercase address."""
    digits = address[2:].lower()
    digest = keccak.new(digest_bits=256, data=digits.encode()).hexdigest()
    return "0x" + "".join(c.upper() if int(digest[i], 16) >= 8 else c for i, c in enumerate(digits))


def parse_address(text: str) -> str | None:
    """A lowercase address, or None if the text is not one.

    Mixed-case input must carry a valid checksum, which catches most typos.
    """
    text = text.strip()
    if not _HEX.match(text):
        return None
    body = text[2:]
    if body != body.lower() and body != body.upper() and checksummed(text) != text:
        return None
    address = text.lower()
    return None if address == ZERO_ADDRESS else address


def short(address: str) -> str:
    return f"{address[:6]}…{address[-4:]}"
