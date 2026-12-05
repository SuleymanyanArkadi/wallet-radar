import pytest
from aiohttp import web
from fakechain import encode_string

from app.rpc import RangeLimit, Reverted, Rpc, RpcError, RpcUnavailable, classify
from app.services.tokens import decode_decimals, decode_string


def test_classifies_provider_messages():
    # Messages seen from real public endpoints.
    assert isinstance(
        classify({"code": -32701, "message": "Please specify an address in..."}), RangeLimit
    )
    assert isinstance(
        classify({"code": -32602, "message": "query returned more than 10000 results"}), RangeLimit
    )
    assert isinstance(classify({"code": 3, "message": "execution reverted"}), Reverted)
    plain = classify({"code": -32011, "message": "request limit reached"})
    assert type(plain) is RpcError


def test_decodes_token_strings():
    assert decode_string(encode_string("USDC")) == "USDC"
    assert decode_string("0x" + b"MKR".ljust(32, b"\x00").hex()) == "MKR"  # bytes32 tokens
    assert decode_string("0x") is None
    # Junk and look-alike characters are stripped, and the length is capped.
    assert decode_string(encode_string("Visit https://scam.example now!!!!")) == "Visithttpssc"
    assert decode_decimals("0x" + "00" * 31 + "06") == 6
    assert decode_decimals("0x" + "ff" * 32) is None


@pytest.fixture
async def server():
    """Two local endpoints: one that is broken and one that works."""
    runners, urls = [], []

    async def start(handler):
        app = web.Application()
        app.router.add_post("/", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        runners.append(runner)
        urls.append(f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/")

    hits = {"broken": 0, "good": 0}

    async def broken(request):
        hits["broken"] += 1
        return web.Response(status=503, text="down")

    async def good(request):
        hits["good"] += 1
        body = await request.json()
        if body["method"] == "eth_getLogs":
            return web.json_response(
                {"error": {"code": -32701, "message": "block range too large"}}
            )
        return web.json_response({"jsonrpc": "2.0", "id": 1, "result": "0x10"})

    await start(broken)
    await start(good)
    yield urls, hits
    for runner in runners:
        await runner.cleanup()


async def test_fails_over_and_remembers_the_working_endpoint(server):
    urls, hits = server
    rpc = Rpc(urls)

    assert await rpc.block_number() == 16
    assert await rpc.block_number() == 16
    await rpc.close()

    assert hits == {"broken": 1, "good": 2}  # the broken one was tried once only


async def test_range_errors_reach_the_caller_instead_of_failing_over(server):
    urls, _ = server
    rpc = Rpc(urls[1:])

    with pytest.raises(RangeLimit):
        await rpc.get_logs(1, 100, [])
    await rpc.close()


async def test_reports_when_every_endpoint_is_down(server):
    urls, _ = server
    rpc = Rpc(urls[:1])

    with pytest.raises(RpcUnavailable):
        await rpc.block_number()
    await rpc.close()


async def test_an_api_key_in_the_url_never_reaches_the_error(server):
    urls, _ = server
    secret_url = urls[0] + "v2/SuperSecretKey"  # the broken endpoint, with a key-like path
    rpc = Rpc([secret_url])

    with pytest.raises(RpcUnavailable) as caught:
        await rpc.block_number()
    await rpc.close()

    shown = " ".join(repr(e) for e in (caught.value, caught.value.__cause__))
    assert "SuperSecretKey" not in shown
