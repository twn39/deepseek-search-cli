from __future__ import annotations

import base64
import binascii
import concurrent.futures
import email.utils
import importlib.metadata
import ipaddress
import json
import random
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlsplit

import httpx

from deepseek_search_cli.config import (
    resolve_api_key,
    resolve_base_url,
)
from deepseek_search_cli.models import FetchResponse, ImageSearchResponse, SearchResponse

MAX_QUERY_LENGTH = 10_000
MAX_ORI_QUESTION_LENGTH = 10_000
MAX_URL_LENGTH = 8_192
MAX_IMAGE_BYTES = 32 * 1024 * 1024

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}

STATUS_CODE_MESSAGES: dict[int, str] = {
    400: "请求头或请求体不合法（例如 JSON 格式错误、参数越界、字段值无效或未通过内容安全审核）。",
    401: "API Key 缺失或无效，请检查 DEEPSEEK_API_KEY 是否正确。",
    402: "账号余额不足，请前往 DeepSeek 控制台充值后重试。",
    403: "Fetch 请求被目标站点或系统安全策略拒绝。",
    404: "Fetch 未能获取可用的网页内容（URL 不可用、被拦截、不受支持或无 Markdown 正文）。",
    408: "读取请求体超时，请稍后重试。",
    413: "请求体超过大小限制。",
    429: "超过 QPS 限制（Search 限制 100 QPS，Fetch 限制 25 QPS 或目标域名限速），请降低并发稍后重试。",
    500: "DeepSeek 服务器内部错误，请稍后重试。",
    503: "DeepSeek 服务暂时繁忙，请稍后重试。",
    504: "下游请求超时，请稍后重试。",
}


def _get_user_agent() -> str:
    try:
        pkg_version = importlib.metadata.version("deepseek-search-cli")
    except importlib.metadata.PackageNotFoundError:
        pkg_version = "dev"
    return f"deepseek-search-cli/{pkg_version}"


def _parse_retry_after(header_value: str) -> float | None:
    """Parse RFC 9110 Retry-After header (delta-seconds or HTTP-date)."""
    raw = header_value.strip()
    if not raw:
        return None
    try:
        seconds = float(raw)
        return max(0.0, seconds)
    except ValueError:
        pass
    try:
        retry_at = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=UTC)
    return max(0.0, (retry_at - datetime.now(UTC)).total_seconds())


def _detect_image_format(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _encode_local_image(path: Path) -> str:
    """Validate a local JPEG/PNG/GIF/WebP file (<= 32 MiB) and return standard base64."""
    if not path.is_file():
        raise ValueError(f"本地图片文件不存在: {path}")
    file_size = path.stat().st_size
    if file_size == 0:
        raise ValueError(f"图片文件为空: {path}")
    if file_size > MAX_IMAGE_BYTES:
        raise ValueError(f"图片文件大小超过 32 MiB 限制（当前 {file_size} 字节）。")
    raw = path.read_bytes()
    if _detect_image_format(raw) is None:
        raise ValueError("不支持的图片格式，仅支持 JPEG、PNG、GIF 和 WebP。")
    return base64.b64encode(raw).decode("ascii")


def _validate_image_region(region: dict[str, float]) -> dict[str, float]:
    allowed = {"x_min", "y_min", "x_max", "y_max"}
    unknown = set(region) - allowed
    if unknown:
        raise ValueError(f"region 包含不支持的字段: {', '.join(sorted(unknown))}")
    x_min = float(region.get("x_min", 0.0))
    y_min = float(region.get("y_min", 0.0))
    x_max = float(region.get("x_max", 1.0))
    y_max = float(region.get("y_max", 1.0))
    for name, val in (("x_min", x_min), ("y_min", y_min), ("x_max", x_max), ("y_max", y_max)):
        if not (0.0 <= val <= 1.0):
            raise ValueError(f"region.{name} 必须在 [0, 1] 范围内（当前值为 {val}）。")
    if not (x_max > x_min and y_max > y_min):
        raise ValueError("region 必须满足 x_max > x_min 且 y_max > y_min。")
    return {"x_min": x_min, "y_min": y_min, "x_max": x_max, "y_max": y_max}


class DeepSeekAPIError(Exception):
    """Raised when DeepSeek API returns an error response."""

    def __init__(
        self,
        status_code: int,
        message: str,
        error_type: str | None = None,
        error_code: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.message = message
        self.error_type = error_type
        self.error_code = error_code
        doc_hint = STATUS_CODE_MESSAGES.get(status_code, "请检查请求与服务状态。")
        super().__init__(f"[{status_code}] {message} ({doc_hint})")


def normalize_url(url: str) -> str:
    """Normalize and validate a URL for DeepSeek Fetch API.

    - Strips leading/trailing whitespace.
    - Prepends 'https://' only when no scheme delimiter ('://') is present.
    - Enforces length limit (<= 8192 chars) and HTTP/HTTPS host validity without user/password.
    """
    clean_url = url.strip()
    if not clean_url:
        raise ValueError("抓取网页 url 不能为空。")
    if any(ch.isspace() or ord(ch) < 32 for ch in clean_url):
        raise ValueError("url 不能包含空白字符或控制字符。")

    if "://" not in clean_url:
        clean_url = f"https://{clean_url}"

    if len(clean_url) > MAX_URL_LENGTH:
        raise ValueError(f"url 长度超过 {MAX_URL_LENGTH} 个字符（当前 {len(clean_url)} 个字符）。")

    try:
        parsed = urlsplit(clean_url)
        _ = parsed.port
    except ValueError as exc:
        raise ValueError(
            "url 必须为含 host 的合法 HTTP/HTTPS URL，且不能包含用户名或密码。"
        ) from exc

    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or "@" in parsed.netloc
    ):
        raise ValueError("url 必须为含 host 的合法 HTTP/HTTPS URL，且不能包含用户名或密码。")

    # Defend against non-IPv6 bracketed hosts across Python 3.11 patch levels (CVE-2024-11168).
    if "[" in parsed.netloc or "]" in parsed.netloc:
        try:
            ip = ipaddress.ip_address(parsed.hostname)
        except ValueError as exc:
            raise ValueError("url 中的方括号主机名必须为合法的 IPv6 地址。") from exc
        if not isinstance(ip, ipaddress.IPv6Address):
            raise ValueError("url 中的方括号主机名必须为合法的 IPv6 地址。")

    return clean_url


class DeepSeekClient:
    """Client for DeepSeek Search & Fetch APIs using httpx."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 2,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = resolve_api_key(api_key)
        self.base_url = resolve_base_url(base_url)
        self.timeout = timeout
        self.max_retries = max(0, max_retries)

        if not self.api_key:
            raise ValueError(
                "DeepSeek API Key 未提供。请设置环境变量 DEEPSEEK_API_KEY、使用 --api-key 参数，或运行 'deepseek-search config set --api-key <key>' 保存配置。"
            )

        self._default_headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": _get_user_agent(),
        }

        if client is not None:
            self._client = client
        else:
            self._client = httpx.Client(
                base_url=self.base_url,
                headers=self._default_headers,
                timeout=self.timeout,
            )
        self._owns_client = client is None

    @staticmethod
    def verify(api_key: str, base_url: str | None = None) -> tuple[bool, str]:
        """Verify if the API key is valid using a zero-billing probe query."""
        clean_key = api_key.strip()
        if not clean_key:
            return False, "API Key 为空。"
        target_url = resolve_base_url(base_url)
        headers = {
            "Authorization": f"Bearer {clean_key}",
            "Content-Type": "application/json",
            "User-Agent": _get_user_agent(),
        }
        # DeepSeek Search only bills HTTP 200 responses with non-empty results;
        # .invalid is reserved by RFC 2606 and yields an empty result set.
        probe_payload = {
            "query": '"__deepseek_cli_auth_probe__" site:invalid.invalid',
            "count": 1,
        }
        try:
            with httpx.Client(base_url=target_url, headers=headers, timeout=10.0) as client:
                resp = client.post("/v1/tools/search", json=probe_payload)
                if resp.status_code == 200:
                    return True, "API Key 校验成功，凭证有效！"
                elif resp.status_code == 402:
                    return True, "API Key 鉴权通过（但当前账号余额不足）。"
                elif resp.status_code == 401:
                    return False, "API Key 鉴权失败：密钥不存在或已失效。"
                else:
                    return False, f"API 返回状态码 HTTP {resp.status_code}：{resp.text}"
        except (httpx.HTTPError, OSError) as e:
            return False, f"连接 DeepSeek API 超时或出错：{e}"

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object,
    ) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _post_with_retry(self, path: str, json_payload: dict[str, Any]) -> httpx.Response:
        """Send POST request with lightweight exponential backoff for transient idempotent errors."""
        req_headers = (
            None
            if self._owns_client
            else {k: v for k, v in self._default_headers.items() if k not in self._client.headers}
        )
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            resp: httpx.Response | None = None
            try:
                resp = self._client.post(path, json=json_payload, headers=req_headers)
                if resp.status_code not in RETRYABLE_STATUS_CODES or attempt == self.max_retries:
                    return resp
            except (httpx.TimeoutException, httpx.NetworkError) as e:
                last_exc = e
                if attempt == self.max_retries:
                    raise

            # Exponential backoff with jitter (e.g. 0.5s -> 1.0s -> ...)
            backoff = (0.5 * (2**attempt)) + random.uniform(0.05, 0.25)
            if resp is not None and resp.status_code == 429:
                retry_after = resp.headers.get("retry-after")
                if retry_after:
                    parsed_delay = _parse_retry_after(retry_after)
                    if parsed_delay is not None:
                        backoff = max(parsed_delay, backoff)
            time.sleep(backoff)

        if last_exc:
            raise last_exc
        if resp is None:
            raise RuntimeError("请求未执行或未能获取响应。")
        return resp

    def _handle_response(self, response: httpx.Response) -> dict[str, Any]:
        """Parse response and handle API errors."""
        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError):
            data = None

        if response.is_error:
            msg = response.text
            err_type = None
            err_code = None
            if isinstance(data, dict) and "error" in data:
                err_info = data["error"]
                if isinstance(err_info, dict):
                    msg = err_info.get("message", msg)
                    err_type = err_info.get("type")
                    err_code = err_info.get("code")

            raise DeepSeekAPIError(
                status_code=response.status_code,
                message=msg,
                error_type=err_type,
                error_code=err_code,
            )

        if not isinstance(data, dict):
            raise DeepSeekAPIError(
                status_code=response.status_code,
                message="DeepSeek API 返回了非 JSON 对象数据。",
            )

        return data

    def search(
        self,
        query: str,
        *,
        count: int = 10,
        need_content: bool = False,
        ori_question: str | None = None,
        localization: str | None = None,
    ) -> SearchResponse:
        """Search web using DeepSeek Search API (POST /v1/tools/search).

        Args:
            query: 搜索词，1～10000 个 Unicode 字符，支持高级搜索语法
            count: 返回结果条数 (1～50，默认 10)
            need_content: 是否在 content 中返回网页正文 (默认 False)
            ori_question: 触发搜索的用户原始问题 (1～10000 个字符)
            localization: 本地化搜索 IP 地址
        """
        clean_query = query.strip()
        if not clean_query:
            raise ValueError("搜索关键词 query 不能为空或全为空白。")
        if len(clean_query) > MAX_QUERY_LENGTH:
            raise ValueError(
                f"搜索关键词 query 长度超过 {MAX_QUERY_LENGTH} 个字符（当前 {len(clean_query)} 个字符）。"
            )
        if not (1 <= count <= 50):
            raise ValueError(f"count 参数必须在 1 到 50 之间（当前值为 {count}）。")

        payload: dict[str, Any] = {
            "query": clean_query,
            "count": count,
            "need_content": need_content,
        }
        if ori_question is not None:
            clean_q = ori_question.strip()
            if clean_q:
                if len(clean_q) > MAX_ORI_QUESTION_LENGTH:
                    raise ValueError(
                        f"原始问题 ori_question 长度超过 {MAX_ORI_QUESTION_LENGTH} 个字符（当前 {len(clean_q)} 个字符）。"
                    )
                payload["ori_question"] = clean_q
            else:
                payload["ori_question"] = None

        if localization is not None and localization.strip():
            payload["localization"] = localization.strip()

        resp = self._post_with_retry("/v1/tools/search", json_payload=payload)
        data = self._handle_response(resp)
        return SearchResponse.from_dict(data)

    def search_images(
        self,
        query: str | None = None,
        *,
        image_url: str | None = None,
        image_path: str | Path | None = None,
        image_base64: str | None = None,
        region: dict[str, float] | None = None,
        count: int = 10,
        need_content: bool = False,
        ori_question: str | None = None,
        localization: str | None = None,
    ) -> ImageSearchResponse:
        """Search images using DeepSeek Search API (text_to_image or image_to_image)."""
        if not (1 <= count <= 50):
            raise ValueError(f"count 参数必须在 1 到 50 之间（当前值为 {count}）。")

        image_inputs = [x is not None for x in (image_url, image_path, image_base64)]
        if sum(image_inputs) > 1:
            raise ValueError("image_url、image_path 与 image_base64 最多只能提供一个。")

        payload: dict[str, Any] = {
            "count": count,
            "need_content": need_content,
        }

        if any(image_inputs):
            payload["type"] = "image_to_image"
            image_obj: dict[str, Any] = {}
            if image_url is not None:
                image_obj["url"] = normalize_url(image_url)
            elif image_path is not None:
                image_obj["base64"] = _encode_local_image(Path(image_path))
            elif image_base64 is not None:
                clean_b64 = image_base64.strip()
                if not clean_b64:
                    raise ValueError("image_base64 不能为空。")
                if clean_b64.lower().startswith("data:"):
                    raise ValueError("image_base64 必须为纯 Base64 字符串，不能包含 data: 前缀。")
                try:
                    decoded = base64.b64decode(clean_b64, validate=True)
                except binascii.Error as exc:
                    raise ValueError("image_base64 不是合法的标准 Base64 字符串。") from exc
                if not decoded:
                    raise ValueError("image_base64 解码后不能为空。")
                if len(decoded) > MAX_IMAGE_BYTES:
                    raise ValueError(
                        f"image_base64 解码后大小超过 32 MiB 限制（当前 {len(decoded)} 字节）。"
                    )
                if _detect_image_format(decoded) is None:
                    raise ValueError("不支持的图片格式，仅支持 JPEG、PNG、GIF 和 WebP。")
                image_obj["base64"] = clean_b64

            if region is not None:
                image_obj["region"] = _validate_image_region(region)
            payload["image"] = image_obj

            if query is not None:
                clean_query = query.strip()
                if not clean_query:
                    raise ValueError("辅助搜索关键词 query 若提供则不能为空白。")
                if len(clean_query) > MAX_QUERY_LENGTH:
                    raise ValueError(
                        f"搜索关键词 query 长度超过 {MAX_QUERY_LENGTH} 个字符（当前 {len(clean_query)} 个字符）。"
                    )
                payload["query"] = clean_query
        else:
            if region is not None:
                raise ValueError("region 参数仅在以图搜图时有效。")
            clean_query = (query or "").strip()
            if not clean_query:
                raise ValueError(
                    "以文搜图时搜索关键词 query 不能为空，或提供查询图片进行以图搜图。"
                )
            if len(clean_query) > MAX_QUERY_LENGTH:
                raise ValueError(
                    f"搜索关键词 query 长度超过 {MAX_QUERY_LENGTH} 个字符（当前 {len(clean_query)} 个字符）。"
                )
            payload["type"] = "text_to_image"
            payload["query"] = clean_query

        if ori_question is not None:
            clean_q = ori_question.strip()
            if clean_q:
                if len(clean_q) > MAX_ORI_QUESTION_LENGTH:
                    raise ValueError(
                        f"原始问题 ori_question 长度超过 {MAX_ORI_QUESTION_LENGTH} 个字符（当前 {len(clean_q)} 个字符）。"
                    )
                payload["ori_question"] = clean_q
            else:
                payload["ori_question"] = None

        if localization is not None and localization.strip():
            payload["localization"] = localization.strip()

        resp = self._post_with_retry("/v1/tools/search", json_payload=payload)
        data = self._handle_response(resp)
        return ImageSearchResponse.from_dict(data)

    def fetch(self, url: str) -> FetchResponse:
        """Fetch a webpage using DeepSeek Fetch API (POST /v1/tools/fetch).

        Args:
            url: 要抓取的网页地址，含 host 的 HTTP/HTTPS URL (若省略协议会自动补齐 https://)。
        """
        clean_url = normalize_url(url)
        payload = {"url": clean_url}
        resp = self._post_with_retry("/v1/tools/fetch", json_payload=payload)
        data = self._handle_response(resp)
        return FetchResponse.from_dict(data)

    def fetch_many(
        self,
        urls: Sequence[str],
        max_workers: int = 5,
    ) -> list[tuple[str, FetchResponse | Exception]]:
        """Fetch multiple webpages concurrently using a lightweight thread pool.

        Maintains the exact original order of URLs in the returned list.
        Each element is a tuple of (clean_url, FetchResponse or Exception).

        Args:
            urls: 要抓取的网页地址列表。
            max_workers: 最大并发抓取线程数 (默认 5，建议不超过 DeepSeek 25 QPS 阈值)。
        """
        if not urls:
            return []

        url_list = list(urls)
        placeholder_err = RuntimeError("未完成抓取")
        results: list[tuple[str, FetchResponse | Exception]] = [
            ("", placeholder_err) for _ in url_list
        ]

        def _worker(idx: int, target_url: str) -> None:
            clean = target_url.strip()
            try:
                normalized = normalize_url(clean)
                res = self.fetch(normalized)
                results[idx] = (normalized, res)
            except Exception as exc:  # noqa: BLE001
                results[idx] = (clean, exc)

        workers = min(max(1, max_workers), len(url_list))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(_worker, i, u) for i, u in enumerate(url_list)]
            concurrent.futures.wait(futures)

        return results
