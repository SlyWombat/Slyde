"""Minimal async Immich REST client.

Targets the documented Immich API (auth via the ``x-api-key`` header). Endpoints are kept in one
place so they are easy to adjust for a given Immich version; behaviour is covered by mocked tests.

READ-ONLY CONTRACT: this client only ever reads from Immich. Every request is an HTTP GET, except
``_search`` — Immich's metadata search, a read that it only offers as a POST. There are deliberately
no create/update/delete methods. Photos flow one way only — Immich -> frame. Enforced by
``tests/test_immich.py::test_immich_client_is_read_only``. Do not add mutating calls here; the frame
integration never needs them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

# Immich's own upper bound for one page of ``/api/search/metadata``.
SEARCH_PAGE_SIZE = 1000


@dataclass
class ImmichAlbum:
    id: str
    name: str
    asset_count: int


@dataclass
class ImmichAsset:
    id: str
    file_name: str
    type: str  # "IMAGE" | "VIDEO"


class ImmichError(RuntimeError):
    """Raised on a non-success (or self-contradictory) response from Immich."""


def _asset(a: dict[str, Any]) -> ImmichAsset:
    return ImmichAsset(
        id=a["id"],
        file_name=a.get("originalFileName", a.get("id", "")),
        type=a.get("type", "IMAGE"),
    )


class ImmichClient:
    """Async client for an Immich instance. Construct with the base URL and API key."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not base_url or not api_key:
            raise ValueError("Immich base URL and API key are required")
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"x-api-key": api_key, "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> ImmichClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def _get(self, path: str, **kwargs: object) -> httpx.Response:
        resp = await self._client.get(path, **kwargs)  # type: ignore[arg-type]
        if resp.status_code >= 400:
            raise ImmichError(f"Immich GET {path} -> {resp.status_code}: {resp.text[:200]}")
        return resp

    async def list_albums(self) -> list[ImmichAlbum]:
        data = (await self._get("/api/albums")).json()
        return [
            ImmichAlbum(
                id=a["id"],
                name=a.get("albumName", a.get("name", "")),
                asset_count=int(a.get("assetCount", 0)),
            )
            for a in data
        ]

    async def album_assets(self, album_id: str) -> list[ImmichAsset]:
        """Every asset in an album.

        Immich 3 dropped ``assets`` from the album response, leaving only ``assetCount``, so there
        the list comes from the metadata search instead. A non-empty album that yields no assets
        raises rather than returning ``[]``: callers mirror this list, and "the API changed" must
        never look like "the album was emptied" (#84).
        """
        data = (await self._get(f"/api/albums/{album_id}")).json()
        items = data["assets"] if "assets" in data else await self._search(albumIds=[album_id])
        expected = int(data.get("assetCount") or 0)
        if expected and not items:
            raise ImmichError(f"Immich album {album_id} has {expected} assets but returned none")
        return [_asset(a) for a in items]

    async def _search(self, **criteria: object) -> list[dict[str, Any]]:
        """All matches from Immich's metadata search — the one read Immich exposes as a POST."""
        path = "/api/search/metadata"
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            body = {**criteria, "page": page, "size": SEARCH_PAGE_SIZE}
            resp = await self._client.post(path, json=body)
            if resp.status_code >= 400:
                raise ImmichError(f"Immich search {path} -> {resp.status_code}: {resp.text[:200]}")
            found = resp.json()["assets"]
            items.extend(found["items"])
            following = int(found.get("nextPage") or 0)
            if following <= page:
                return items
            page = following

    async def get_asset(self, asset_id: str) -> ImmichAsset:
        return _asset((await self._get(f"/api/assets/{asset_id}")).json())

    async def asset_bytes(self, asset_id: str, size: str = "preview") -> bytes:
        """Fetch image bytes for an asset. ``size`` is an Immich thumbnail size or ``original``."""
        if size == "original":
            resp = await self._get(f"/api/assets/{asset_id}/original")
        else:
            resp = await self._get(f"/api/assets/{asset_id}/thumbnail", params={"size": size})
        return resp.content
