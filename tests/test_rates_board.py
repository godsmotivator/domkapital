import httpx

from app.rates import RateService


def service(calls, crypto_status=200):
    def handler(request):
        calls.append(request.url.host)
        if "nbg" in request.url.host:
            return httpx.Response(200, json=[{"currencies": [{"code": "USD", "rate": 2.7, "quantity": 1},
                                                             {"code": "RUB", "rate": 3.0, "quantity": 100}]}])
        if "coingecko" in request.url.host:
            return httpx.Response(crypto_status, json={"solana": {"usd": 150, "usd_24h_change": -2.345}})
        return httpx.Response(200, json={"rates": {"EUR": 0.34}})

    return RateService("GEL", client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_board_asks_each_source_once_and_shares_the_price():
    calls = []
    s = service(calls)
    rows = {r["code"]: r for r in await s.board()}
    assert rows["USD"]["value"] == 2.7 and rows["RUB"]["value"] == 0.03 and round(rows["EUR"]["value"], 2) == 2.94
    assert rows["SOL"]["value"] == 405 and rows["SOL"]["change"] == -2.35 and "BTC" not in rows
    assert len(calls) == 3
    assert (await s.get("SOL"))[0] == 405 and len(calls) == 3        # the piggy bank reuses it


async def test_board_survives_a_failed_crypto_source():
    s = service([], crypto_status=429)
    assert "USD" in [r["code"] for r in await s.board()]
