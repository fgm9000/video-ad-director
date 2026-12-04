"""Pexels portrait stock video search client and deterministic offline fake."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from video_ad_director.exceptions import StockMediaError

PEXELS_SEARCH_URL = "https://api.pexels.com/v1/videos/search"
PEXELS_TOP_CANDIDATES = 3
DEFAULT_PEXELS_TIMEOUT_SECONDS = 15.0


@dataclass(frozen=True)
class StockClipCandidate:
    """Normalized portrait stock clip candidate returned by a stock provider."""

    clip_id: str
    media_url: str
    preview_image_url: str | None
    duration_seconds: int
    attribution: str


class StockVideoClient(Protocol):
    """Protocol for searching portrait stock video candidates."""

    async def search_portrait(
        self,
        query: str,
        fallback_query: str | None = None,
        *,
        limit: int = PEXELS_TOP_CANDIDATES,
    ) -> list[StockClipCandidate]:
        """Search for portrait stock clips matching query or fallback_query."""


class _PexelsBase(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _PexelsVideoFile(_PexelsBase):
    link: str | None = None
    file_type: str = ""
    width: int | None = None
    height: int | None = None


class _PexelsUser(_PexelsBase):
    name: str = ""


class _PexelsVideo(_PexelsBase):
    id: int
    duration: int | float = 0
    image: str | None = None
    user: _PexelsUser | None = None
    video_files: list[_PexelsVideoFile] = Field(default_factory=list)


class _PexelsSearchResponse(_PexelsBase):
    videos: list[_PexelsVideo] = Field(default_factory=list)


def _clip_file_rank(video_file: _PexelsVideoFile) -> tuple[int, int, int]:
    """Rank MP4 streams preferring portrait orientation and 720p-1080p width."""
    w, h = video_file.width or 0, video_file.height or 0
    return (int(0 < w <= h), int(720 <= w <= 1080), h)


def _to_candidate(video: _PexelsVideo) -> StockClipCandidate | None:
    """Convert one Pexels video entry into a StockClipCandidate if usable."""
    mp4_files = [item for item in video.video_files if item.link and item.file_type == "video/mp4"]
    if not mp4_files:
        return None
    if not (best_url := max(mp4_files, key=_clip_file_rank).link):
        return None
    creator_name = (video.user.name.strip() if video.user else "") or "Pexels Creator"
    return StockClipCandidate(
        clip_id=str(video.id),
        media_url=best_url,
        preview_image_url=video.image,
        duration_seconds=max(0, int(round(video.duration))),
        attribution=f"Stock video by {creator_name} via Pexels",
    )


class PexelsStockClient:
    """Async HTTP client for Pexels portrait stock video searches."""

    def __init__(
        self,
        api_key: str,
        *,
        timeout_seconds: float = DEFAULT_PEXELS_TIMEOUT_SECONDS,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    async def search_portrait(
        self,
        query: str,
        fallback_query: str | None = None,
        *,
        limit: int = PEXELS_TOP_CANDIDATES,
    ) -> list[StockClipCandidate]:
        """Search Pexels for portrait MP4 clips, falling back when needed."""
        if not self._api_key or limit < 1:
            raise StockMediaError("Valid Pexels API key and limit >= 1 are required.")
        for raw_query in (query, fallback_query):
            if not (cleaned := (raw_query or "").strip()):
                continue
            if candidates := await self._fetch_query(cleaned, limit):
                return candidates[:limit]
        raise StockMediaError(f"No usable portrait Pexels clips found for query '{query}'.")

    async def _fetch_query(self, query: str, limit: int) -> list[StockClipCandidate]:
        """Execute a single Pexels search request and parse usable candidates."""
        if self._http_client is not None:
            return await self._request_with_client(self._http_client, query, limit)
        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            return await self._request_with_client(client, query, limit)

    async def _request_with_client(
        self, client: httpx.AsyncClient, query: str, limit: int
    ) -> list[StockClipCandidate]:
        """Perform HTTP GET against Pexels and validate the JSON payload."""
        try:
            response = await client.get(
                PEXELS_SEARCH_URL,
                params={"query": query, "orientation": "portrait", "per_page": limit},
                headers={"Authorization": self._api_key},
                timeout=self._timeout_seconds,
            )
            response.raise_for_status()
            payload = _PexelsSearchResponse.model_validate(response.json())
        except (httpx.HTTPError, ValueError, ValidationError) as exc:
            raise StockMediaError(f"Pexels search failed for '{query}': {exc}") from exc
        return [cand for video in payload.videos if (cand := _to_candidate(video)) is not None]


class FakeStockClient:
    """Deterministic offline stock client for tests and zero-cost dry runs."""

    def __init__(
        self,
        *,
        candidates: list[StockClipCandidate] | None = None,
        should_fail: bool = False,
        empty_queries: Iterable[str] | None = None,
    ) -> None:
        self._candidates = list(candidates) if candidates is not None else None
        self._should_fail = should_fail
        self._empty_queries = frozenset(item.strip().lower() for item in (empty_queries or ()))

    async def search_portrait(
        self,
        query: str,
        fallback_query: str | None = None,
        *,
        limit: int = PEXELS_TOP_CANDIDATES,
    ) -> list[StockClipCandidate]:
        """Return deterministic candidates or raise StockMediaError when configured."""
        if self._should_fail or limit < 1:
            raise StockMediaError("Stock video search failed or invalid limit.")
        queries = [raw.strip() for raw in (query, fallback_query) if raw and raw.strip()]
        effective = next((q for q in queries if q.lower() not in self._empty_queries), None)
        if effective is None:
            raise StockMediaError(f"No stock clips found for query '{query}'.")
        if self._candidates is not None:
            if not self._candidates:
                raise StockMediaError("Configured candidate list is empty.")
            return self._candidates[:limit]
        slug = "-".join(effective.lower().split()) or "clip"
        return [
            StockClipCandidate(
                clip_id=f"fake-{slug}-{idx}",
                media_url=f"https://example.invalid/stock/{slug}-{idx}.mp4",
                preview_image_url=f"https://example.invalid/stock/{slug}-{idx}.jpg",
                duration_seconds=7 + idx,
                attribution=f"Stock video by Synthetic Creator {idx} via Pexels",
            )
            for idx in range(1, min(limit, PEXELS_TOP_CANDIDATES) + 1)
        ]
