from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class SearchResult:
    """Represents a single search result from DeepSeek Search API."""

    rerank_score: float
    title: str
    url: str
    snippet: str
    summary: str
    content: str = ""
    site_name: str | None = None
    site_icon: str | None = None
    date: str | None = None
    authority: int = -1

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SearchResult:
        return cls(
            rerank_score=float(data.get("rerank_score", 0.0)),
            title=str(data.get("title", "")),
            url=str(data.get("url", "")),
            snippet=str(data.get("snippet", "")),
            summary=str(data.get("summary", "")),
            content=str(data.get("content", "") or ""),
            site_name=data.get("site_name"),
            site_icon=data.get("site_icon"),
            date=data.get("date"),
            authority=int(data.get("authority", -1)),
        )

    @property
    def is_high_quality(self) -> bool:
        """Score >= 1.5 indicates a high-quality result according to DeepSeek documentation."""
        return self.rerank_score >= 1.5

    @property
    def is_highly_authoritative(self) -> bool:
        """Authority >= 3 indicates an extremely authoritative source."""
        return self.authority >= 3

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SearchResponse:
    """Represents the response from DeepSeek Search API."""

    results: list[SearchResult]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SearchResponse:
        raw_results = data.get("results", [])
        return cls(results=[SearchResult.from_dict(item) for item in raw_results])

    def to_dict(self) -> dict[str, Any]:
        return {"results": [r.to_dict() for r in self.results]}


@dataclass
class FetchResponse:
    """Represents the response from DeepSeek Fetch API."""

    title: str
    content: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FetchResponse:
        return cls(
            title=str(data.get("title", "")),
            content=str(data.get("content", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ImageInfo:
    """Represents the best matching image metadata in an image search result."""

    originurl: str = ""
    image_alt: str = ""
    url: str | None = None
    thumbnail_url: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ImageInfo:
        return cls(
            originurl=str(data.get("originurl", "") or ""),
            image_alt=str(data.get("image_alt", "") or ""),
            url=data.get("url"),
            thumbnail_url=data.get("thumbnail_url"),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ImageContentSegment:
    """Represents a text or image segment inside image search page content."""

    type: str
    text: str = ""
    img_url: str = ""
    img_alt: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ImageContentSegment:
        return cls(
            type=str(data.get("type", "")),
            text=str(data.get("text", "") or ""),
            img_url=str(data.get("img_url", "") or ""),
            img_alt=str(data.get("img_alt", "") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        if self.type == "image":
            return {"type": "image", "img_url": self.img_url, "img_alt": self.img_alt}
        return {"type": self.type, "text": self.text}


@dataclass
class ImageSearchResult:
    """Represents a single result from DeepSeek image search (text_to_image / image_to_image)."""

    rerank_score: float
    title: str
    url: str
    snippet: str
    summary: str
    image: ImageInfo
    content: list[ImageContentSegment] = field(default_factory=list)
    site_name: str | None = None
    site_icon: str | None = None
    date: str | None = None
    authority: int = -1

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ImageSearchResult:
        raw_image = data.get("image")
        image_info = ImageInfo.from_dict(raw_image) if isinstance(raw_image, dict) else ImageInfo()
        raw_content = data.get("content", [])
        segments = (
            [ImageContentSegment.from_dict(seg) for seg in raw_content if isinstance(seg, dict)]
            if isinstance(raw_content, list)
            else []
        )
        return cls(
            rerank_score=float(data.get("rerank_score", 0.0)),
            title=str(data.get("title", "")),
            url=str(data.get("url", "")),
            snippet=str(data.get("snippet", "")),
            summary=str(data.get("summary", "")),
            image=image_info,
            content=segments,
            site_name=data.get("site_name"),
            site_icon=data.get("site_icon"),
            date=data.get("date"),
            authority=int(data.get("authority", -1)),
        )

    @property
    def is_high_quality(self) -> bool:
        return self.rerank_score >= 1.5

    @property
    def is_highly_authoritative(self) -> bool:
        return self.authority >= 3

    def to_dict(self) -> dict[str, Any]:
        return {
            "image": self.image.to_dict(),
            "rerank_score": self.rerank_score,
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "summary": self.summary,
            "content": [seg.to_dict() for seg in self.content],
            "site_name": self.site_name,
            "site_icon": self.site_icon,
            "date": self.date,
            "authority": self.authority,
        }


@dataclass
class ImageSearchResponse:
    """Represents the response from DeepSeek image search API."""

    type: str
    results: list[ImageSearchResult]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ImageSearchResponse:
        raw_results = data.get("results", [])
        return cls(
            type=str(data.get("type", "text_to_image")),
            results=[ImageSearchResult.from_dict(item) for item in raw_results],
        )

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "results": [r.to_dict() for r in self.results]}
