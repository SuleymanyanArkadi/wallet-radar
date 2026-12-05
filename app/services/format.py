"""Message texts. Everything that comes from the chain or from users is escaped or sanitized."""

from decimal import Decimal, localcontext
from html import escape

from app.chains import BY_ID
from app.db.models import Event, Token, Watch
from app.known_tokens import known_token
from app.services.addresses import checksummed, short

NATIVE_DECIMALS = 18


def format_amount(raw: int | Decimal, decimals: int) -> str:
    with localcontext() as context:
        context.prec = 120  # spam tokens report amounts up to 2**256
        value = Decimal(int(raw)).scaleb(-decimals)
        if value == 0:
            return "0"
        if value < Decimal("0.000001"):
            return "under 0.000001"
        text = f"{value.quantize(Decimal('0.000001')):,f}".rstrip("0").rstrip(".")
    return text or "0"


def wallet_name(watch: Watch) -> str:
    address = short(checksummed(watch.address))
    return f"{escape(watch.label)} ({address})" if watch.label else address


UNLIMITED = 2**255  # wallets send 2**256 - 1 for "unlimited"


def _token_amount(event: Event, known, token: Token | None) -> str:
    if known:
        return f"{format_amount(event.amount, known.decimals)} {escape(known.symbol)}"
    if token and token.decimals is not None:
        return f"{format_amount(event.amount, token.decimals)} {escape(token.symbol or 'tokens')}"
    return f"{int(event.amount)} units of an unrecognized token"


def describe_approval(event: Event, watch: Watch, token: Token | None) -> str:
    chain = BY_ID[event.chain_id]
    known = known_token(event.chain_id, event.token_address)
    name = known.symbol if known else (token.symbol if token and token.symbol else None)
    token_address = checksummed(event.token_address)
    spender = checksummed(event.counterparty)
    token_text = escape(name or short(token_address))
    token_link = f'<a href="{chain.explorer}/token/{token_address}">{token_text}</a>'
    spender_link = f'<a href="{chain.explorer}/address/{spender}">{short(spender)}</a>'
    revoked = int(event.amount) == 0
    unlimited = int(event.amount) >= UNLIMITED

    if revoked:
        heading = "🔒 Approval revoked"
    elif unlimited:
        heading = "⚠️ Unlimited approval granted"
    else:
        heading = "🔓 Approval granted"
    lines = [
        f"<b>{heading}</b>",
        f"Wallet: {wallet_name(watch)}",
        f"Network: {escape(chain.name)}",
        f"Token: {token_link}",
        f"Spender: {spender_link}",
    ]
    if not revoked:
        allowance = "unlimited" if unlimited else _token_amount(event, known, token)
        lines.append(f"Allowance: {allowance}")
        if unlimited:
            lines.append(
                f"This contract can move all your {escape(name or 'tokens')} on this network "
                "until you revoke it. Make sure you meant to do this."
            )
        lines.append(
            f'<a href="https://revoke.cash/address/{checksummed(watch.address)}'
            f'?chainId={chain.chain_id}">Review or revoke approvals</a>'
        )
    if known is None:
        lines.append("⚠️ Not a well-known token: anyone can create a token with any name.")
    lines.append(f'<a href="{chain.explorer}/tx/{event.tx_hash}">View transaction</a>')
    return "\n".join(lines)


def describe(event: Event, watch: Watch, token: Token | None) -> str:
    if event.kind == "approval":
        return describe_approval(event, watch, token)
    chain = BY_ID[event.chain_id]
    known = known_token(event.chain_id, event.token_address)
    if event.kind == "native":
        amount = f"{format_amount(event.amount, NATIVE_DECIMALS)} {chain.symbol}"
    elif known:
        amount = f"{format_amount(event.amount, known.decimals)} {escape(known.symbol)}"
    elif token and token.decimals is not None:
        symbol = escape(token.symbol or "tokens")
        amount = f"{format_amount(event.amount, token.decimals)} {symbol}"
    else:
        amount = f"{int(event.amount)} units of an unrecognized token"
    unrecognized = event.kind == "erc20" and known is None

    heading = {
        "in": f"📥 Received {amount}",
        "out": f"📤 Sent {amount}",
        "self": f"🔁 Sent {amount} to itself",
    }[event.direction]
    lines = [
        f"<b>{heading}</b>",
        f"Wallet: {wallet_name(watch)}",
        f"Network: {escape(chain.name)}",
    ]
    if event.counterparty and event.direction != "self":
        label = "From" if event.direction == "in" else "To"
        other = checksummed(event.counterparty)
        lines.append(f'{label}: <a href="{chain.explorer}/address/{other}">{short(other)}</a>')
    if event.token_address:
        token_address = checksummed(event.token_address)
        lines.append(
            f'Token contract: <a href="{chain.explorer}/token/{token_address}">'
            f"{short(token_address)}</a>"
        )
        if unrecognized:
            lines.append("⚠️ Not a well-known token: anyone can create a token with any name.")
    lines.append(f'<a href="{chain.explorer}/tx/{event.tx_hash}">View transaction</a>')
    return "\n".join(lines)
