"""De map `bronnen` is los van Home Assistant te testen."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "reistijd_afspraken"))

import json

import pytest


@pytest.fixture
async def aiohttp_server_fixture(monkeypatch):
    """Kleine lokale nep-TomTom: /403/... geeft 403, /ok/... een route."""
    from aiohttp import web

    from tests.test_bronnen import TT

    async def weiger(request):
        return web.Response(status=403, text="Developer Inactive")

    async def ok(request):
        assert "arriveAt" in request.query and "key" in request.query
        monkeypatch.vraag = request.query
        return web.Response(text=json.dumps(TT), content_type="application/json")

    async def html(request):
        return web.Response(text="<html>Inloggen bij wifi</html>", content_type="text/html")

    async def raar(request):
        return web.Response(text=json.dumps({"routes": [{"summary": {}}]}), content_type="application/json")

    app = web.Application()
    app.router.add_get("/html/{pad:.*}", html)
    app.router.add_get("/raar/{pad:.*}", raar)
    app.router.add_get("/403/{pad:.*}", weiger)
    app.router.add_get("/ok/{pad:.*}", ok)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    poort = site._server.sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{poort}", monkeypatch
    await runner.cleanup()
