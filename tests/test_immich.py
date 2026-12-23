"""Immich client against a mocked transport."""

from __future__ import annotations

import asyncio
import contextlib
import json

import httpx
import pytest

from slyde_backend.immich import ImmichClient, ImmichError


def _handler(request: httpx.Request) -> httpx.Response:
    assert request.headers.get("x-api-key") == "secret"
    path = request.url.path
    if path == "/api/albums":
        return httpx.Response(200, json=[{"id": "a1", "albumName": "Trips", "assetCount": 2}])
    if path == "/api/albums/a1":
        return httpx.Response(
            200,
            json={
                "id": "a1",
                "assets": [
                    {"id": "x1", "originalFileName": "beach.jpg", "type": "IMAGE"},
                    {"id": "x2", "originalFileName": "clip.mov", "type": "VIDEO"},
                ],
            },
        )
    if path == "/api/assets/x1/thumbnail":
        return httpx.Response(200, content=b"JPEGBYTES")
    return httpx.Response(404)


def _client() -> ImmichClient:
    return ImmichClient("http://immich.test", "secret", transport=httpx.MockTransport(_handler))


def test_list_albums() -> None:
    async def run() -> None:
        async with _client() as c:
            albums = await c.list_albums()
        assert len(albums) == 1
        assert albums[0].name == "Trips" and albums[0].asset_count == 2

    asyncio.run(run())


def test_album_assets_and_bytes() -> None:
    async def run() -> None:
        async with _client() as c:
            assets = await c.album_assets("a1")
            data = await c.asset_bytes("x1", "preview")
        assert [a.type for a in assets] == ["IMAGE", "VIDEO"]
        assert data == b"JPEGBYTES"

    asyncio.run(run())


def _immich3(pages: list[list[str]], *, count: int) -> httpx.MockTransport:
    """Immich 3: the album carries only ``assetCount``; its assets come from the paged search."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/albums/a1":
            return httpx.Response(200, json={"id": "a1", "assetCount": count})
        assert (request.method, request.url.path) == ("POST", "/api/search/metadata")
        body = json.loads(request.content)
        assert body["albumIds"] == ["a1"]
        page = body["page"]
        items = [
            {"id": i, "originalFileName": f"{i}.jpg", "type": "IMAGE"} for i in pages[page - 1]
        ]
        following = str(page + 1) if page < len(pages) else None
        return httpx.Response(200, json={"assets": {"items": items, "nextPage": following}})

    return httpx.MockTransport(handler)


def _album_ids(transport: httpx.MockTransport) -> list[str]:
    async def run() -> list[str]:
        async with ImmichClient("http://immich.test", "secret", transport=transport) as c:
            return [a.id for a in await c.album_assets("a1")]

    return asyncio.run(run())


def test_album_assets_on_immich_3_reads_every_page() -> None:
    assert _album_ids(_immich3([["x1", "x2"], ["x3"]], count=3)) == ["x1", "x2", "x3"]


def test_album_assets_on_immich_3_allows_an_empty_album() -> None:
    assert _album_ids(_immich3([[]], count=0)) == []


def test_album_assets_never_reports_a_populated_album_as_empty() -> None:
    """Sync mirrors this list, so a silent [] would clear the folder's library rows (#84)."""
    with pytest.raises(ImmichError, match="has 76 assets but returned none"):
        _album_ids(_immich3([[]], count=76))


def test_immich_client_is_read_only() -> None:
    """Guarantee (README "Read-only & one-way"): the client NEVER mutates Immich.

    Exercise every public method, against old and new album responses, and assert every HTTP
    request is a GET or the metadata search (a read Immich only offers as a POST). This is the
    enforcement behind the one-way read-only contract; if someone adds a mutating call, this
    test fails.
    """
    requests_seen: set[tuple[str, str]] = set()

    def recording(request: httpx.Request) -> httpx.Response:
        requests_seen.add((request.method, request.url.path))
        if request.url.path == "/api/albums/v3":
            return httpx.Response(200, json={"id": "v3", "assetCount": 0})
        if request.url.path == "/api/search/metadata":
            return httpx.Response(200, json={"assets": {"items": [], "nextPage": None}})
        return _handler(request)

    async def run() -> None:
        client = ImmichClient(
            "http://immich.test", "secret", transport=httpx.MockTransport(recording)
        )
        async with client as c:
            await c.list_albums()
            await c.album_assets("a1")
            await c.album_assets("v3")
            await c.asset_bytes("x1", "preview")
            # get_asset / original paths aren't mocked (the 404 -> ImmichError is fine);
            # we only care that the verb issued was still a GET.
            with contextlib.suppress(ImmichError):
                await c.get_asset("x1")
            with contextlib.suppress(ImmichError):
                await c.asset_bytes("x1", "original")

    asyncio.run(run())
    assert requests_seen, "no requests were recorded"
    not_gets = {r for r in requests_seen if r[0] != "GET"}
    assert not_gets == {("POST", "/api/search/metadata")}, f"non-read request to Immich: {not_gets}"
