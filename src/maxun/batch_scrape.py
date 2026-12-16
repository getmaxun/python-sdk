"""Batch scrape (Maxun Cloud only): scrape up to 1000 URLs in one job.

::

    job = await maxun.batch_scrape(["https://a.com", "https://b.com"], formats=["markdown"])
    for doc in job["data"]:
        print(doc["metadata"]["url"], doc.get("markdown"))

Every method raises :class:`CloudOnlyError` before sending anything when the
client points at a self-hosted server.
"""

import asyncio
import dataclasses
import hashlib
import hmac
import json
import re
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Union
from urllib.parse import parse_qs, quote, urlparse

from ._json_options import check_json_format
from ._page_options import build_page_options
from .client import Client
from .scrape import check_formats
from .types import (
    BATCH_SCRAPE_MAX_URLS,
    BATCH_SCRAPE_WEBHOOK_EVENTS,
    BatchScrapeCancelResult,
    BatchScrapeErrors,
    BatchScrapeJob,
    BatchScrapeStartResult,
    BatchScrapeStatusPage,
    BatchScrapeWebhook,
    Config,
    Format,
    JsonOptions,
    MaxunError,
    ScrapePageOptions,
)

FEATURE = "Batch scrape"
MIN_CONCURRENCY = 1
MAX_CONCURRENCY = 10
NAME_MAX_LENGTH = 200
PAGE_SIZE_MAX = 1000
WEBHOOK_URL_MAX_LENGTH = 2048
WEBHOOK_METADATA_MAX_LENGTH = 10000
WEBHOOK_SECRET_MIN_LENGTH = 16
WEBHOOK_SECRET_MAX_LENGTH = 256
WEBHOOK_HEADERS_MAX = 50
TERMINAL_STATUSES = ("completed", "failed", "cancelled")

_WEBHOOK_KEYS = ("url", "headers", "metadata", "events", "secret")
_RESERVED_WEBHOOK_HEADERS = re.compile(
    r"^(x-maxun-signature|x-maxun-event|x-maxun-delivery|content-type|content-length|host|transfer-encoding|connection)$",
    re.I,
)
_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_SIGNATURE = re.compile(r"^sha256=([0-9a-f]{64})$", re.I)

WebhookInput = Union[str, BatchScrapeWebhook, Mapping[str, Any]]


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _job_id(job_id: Any, call: str) -> str:
    if not isinstance(job_id, str) or not job_id.strip():
        raise TypeError(f"{call} needs the job id that start_batch_scrape() returned.")
    return job_id.strip()


def check_batch_scrape_webhook(webhook: Any) -> Union[str, Dict[str, Any], None]:
    """Check a batch scrape ``webhook`` the way the server does and return what to send."""
    if webhook is None or webhook == "":
        return None
    if isinstance(webhook, str):
        raw: Dict[str, Any] = {"url": webhook}
    elif dataclasses.is_dataclass(webhook) and not isinstance(webhook, type):
        raw = {f.name: getattr(webhook, f.name) for f in dataclasses.fields(webhook)}
    elif isinstance(webhook, Mapping):
        raw = dict(webhook)
    else:
        raise TypeError("webhook must be a URL string, a BatchScrapeWebhook or a dict with a url.")
    unknown = [key for key in raw if key not in _WEBHOOK_KEYS]
    if unknown:
        raise ValueError(f"webhook got unknown key(s): {', '.join(map(str, unknown))}. Allowed: {', '.join(_WEBHOOK_KEYS)}.")
    url = raw.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ValueError("webhook.url is required.")
    url = url.strip()
    if len(url) > WEBHOOK_URL_MAX_LENGTH:
        raise ValueError(f"webhook.url must be at most {WEBHOOK_URL_MAX_LENGTH} characters.")
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("webhook.url must be an http(s) URL.")

    headers = raw.get("headers")
    if headers is not None:
        if not isinstance(headers, Mapping):
            raise TypeError("webhook.headers must be a dict of header names to string values.")
        if len(headers) > WEBHOOK_HEADERS_MAX:
            raise ValueError(f"webhook.headers accepts at most {WEBHOOK_HEADERS_MAX} headers.")
        for name, value in headers.items():
            if not isinstance(name, str) or not _HEADER_NAME.match(name):
                raise ValueError(f'webhook.headers has an invalid header name "{name}".')
            if _RESERVED_WEBHOOK_HEADERS.match(name):
                raise ValueError(f"webhook.headers cannot set {name}.")
            if not isinstance(value, str):
                raise TypeError(f'webhook.headers["{name}"] must be a string.')
            if len(value) > 4096 or "\r" in value or "\n" in value:
                raise ValueError(f'webhook.headers["{name}"] must be a single-line string of at most 4096 characters.')
    metadata = raw.get("metadata")
    if metadata is not None:
        if not isinstance(metadata, Mapping):
            raise TypeError("webhook.metadata must be a dict.")
        if len(json.dumps(metadata, separators=(",", ":"), ensure_ascii=False)) > WEBHOOK_METADATA_MAX_LENGTH:
            raise ValueError("webhook.metadata is too large (at most 10KB as JSON).")
    events = raw.get("events")
    if events is not None:
        if (
            isinstance(events, (str, bytes))
            or not isinstance(events, (list, tuple))
            or not events
            or any(event not in BATCH_SCRAPE_WEBHOOK_EVENTS for event in events)
        ):
            raise ValueError(f"webhook.events must be a non-empty subset of: {', '.join(BATCH_SCRAPE_WEBHOOK_EVENTS)}.")
        events = list(dict.fromkeys(events))
    secret = raw.get("secret")
    if secret is not None:
        if not isinstance(secret, str):
            raise TypeError("webhook.secret must be a string.")
        if not WEBHOOK_SECRET_MIN_LENGTH <= len(secret) <= WEBHOOK_SECRET_MAX_LENGTH:
            raise ValueError(
                f"webhook.secret must be {WEBHOOK_SECRET_MIN_LENGTH} to {WEBHOOK_SECRET_MAX_LENGTH} characters."
            )
    if isinstance(webhook, str):
        return url
    out: Dict[str, Any] = {"url": url}
    for key, value in (("headers", headers), ("metadata", metadata), ("events", events), ("secret", secret)):
        if value is not None:
            out[key] = dict(value) if isinstance(value, Mapping) else value
    return out


def build_batch_scrape_payload(
    urls: Sequence[str],
    *,
    formats: Optional[List[Format]] = None,
    json_options: Optional[Union[JsonOptions, Dict[str, Any]]] = None,
    scrape_options: Optional[Union[ScrapePageOptions, Dict[str, Any]]] = None,
    concurrency: Optional[int] = None,
    max_concurrency: Optional[int] = None,
    respect_robots: Optional[bool] = None,
    ignore_invalid_urls: Optional[bool] = None,
    name: Optional[str] = None,
    webhook: Optional[WebhookInput] = None,
) -> Dict[str, Any]:
    """Check the URLs and options against the server's limits and build the
    request body for ``POST batch/scrape``."""
    if isinstance(urls, (str, bytes)) or not isinstance(urls, (list, tuple)) or not urls:
        raise TypeError("start_batch_scrape(urls, ...) needs a non-empty list of URLs.")
    unique = {url.strip() if isinstance(url, str) else repr(url) for url in urls}
    if len(urls) > BATCH_SCRAPE_MAX_URLS * 10 or len(unique) > BATCH_SCRAPE_MAX_URLS:
        raise ValueError(f"A batch can contain at most {BATCH_SCRAPE_MAX_URLS} URLs (got {len(unique)}).")

    payload: Dict[str, Any] = {"urls": list(urls)}
    checked_formats = check_formats(formats)
    if checked_formats:
        payload["formats"] = checked_formats
    checked_json = check_json_format(checked_formats, json_options)
    if checked_json:
        payload["jsonOptions"] = checked_json
    options = build_page_options(scrape_options, allow_mobile=True, field="scrape_options")
    if options:
        payload["scrapeOptions"] = options

    chosen: Optional[int] = None
    for field_name, value in (("concurrency", concurrency), ("max_concurrency", max_concurrency)):
        if value is None:
            continue
        if not _is_int(value):
            raise TypeError(f"{field_name} must be a whole number between {MIN_CONCURRENCY} and {MAX_CONCURRENCY}.")
        if not MIN_CONCURRENCY <= value <= MAX_CONCURRENCY:
            raise ValueError(f"{field_name} must be between {MIN_CONCURRENCY} and {MAX_CONCURRENCY}, got {value}.")
        if chosen is not None and chosen != value:
            raise ValueError("concurrency and max_concurrency (its alias) disagree; pass only concurrency.")
        chosen = value
    if chosen is not None:
        payload["concurrency"] = chosen

    for field_name, key, value in (
        ("respect_robots", "respectRobots", respect_robots),
        ("ignore_invalid_urls", "ignoreInvalidURLs", ignore_invalid_urls),
    ):
        if value is None:
            continue
        if not isinstance(value, bool):
            raise TypeError(f"{field_name} must be True or False.")
        payload[key] = value

    if name is not None and name != "":
        if not isinstance(name, str):
            raise TypeError("name must be a string.")
        if len(name.strip()) > NAME_MAX_LENGTH:
            raise ValueError(f"name must be at most {NAME_MAX_LENGTH} characters.")
        if name.strip():
            payload["name"] = name.strip()

    checked_webhook = check_batch_scrape_webhook(webhook)
    if checked_webhook is not None:
        payload["webhook"] = checked_webhook
    return payload


def parse_batch_scrape_next(next_url: str) -> Optional[Dict[str, int]]:
    """The ``skip`` and ``limit`` of a status page's ``next`` URL."""
    try:
        query = parse_qs(urlparse(next_url).query)
        skip = int(query["skip"][0])
    except (KeyError, IndexError, ValueError, TypeError, AttributeError):
        return None
    if skip < 0:
        return None
    out = {"skip": skip}
    try:
        limit = int(query["limit"][0])
        if limit > 0:
            out["limit"] = limit
    except (KeyError, IndexError, ValueError):
        pass
    return out


def _check_paging(skip: Any, limit: Any) -> Optional[Dict[str, int]]:
    params: Dict[str, int] = {}
    if skip is not None:
        if not _is_int(skip):
            raise TypeError("skip must be a whole number.")
        if skip < 0:
            raise ValueError("skip must be at least 0.")
        params["skip"] = skip
    if limit is not None:
        if not _is_int(limit):
            raise TypeError("limit must be a whole number.")
        if not 1 <= limit <= PAGE_SIZE_MAX:
            raise ValueError(f"limit must be between 1 and {PAGE_SIZE_MAX}, got {limit}.")
        params["limit"] = limit
    return params or None


def _check_seconds(value: Any, name: str) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ValueError(f"{name} must be a positive number of seconds.")
    return float(value)


#: The batch scrape methods on :class:`maxun.Maxun` and :class:`BatchScrape`.
BATCH_SCRAPE_METHODS = (
    "start_batch_scrape", "get_batch_scrape_status", "get_all_batch_scrape_data",
    "get_batch_scrape_errors", "cancel_batch_scrape", "wait_for_batch_scrape", "batch_scrape",
)


class BatchScrapeMethods:
    """The batch scrape calls, for any object with a ``client``
    (:class:`maxun.Maxun` and :class:`BatchScrape`)."""

    client: Client

    async def start_batch_scrape(
        self,
        urls: Sequence[str],
        *,
        formats: Optional[List[Format]] = None,
        json_options: Optional[Union[JsonOptions, Dict[str, Any]]] = None,
        scrape_options: Optional[Union[ScrapePageOptions, Dict[str, Any]]] = None,
        concurrency: Optional[int] = None,
        max_concurrency: Optional[int] = None,
        respect_robots: Optional[bool] = None,
        ignore_invalid_urls: Optional[bool] = None,
        name: Optional[str] = None,
        webhook: Optional[WebhookInput] = None,
    ) -> BatchScrapeStartResult:
        """Start scraping up to 1000 URLs and return at once with the job id.

        :param formats: Any of markdown, html, rawHtml, text, links, summary,
            json, screenshot-visible, screenshot-fullpage. Defaults to ["markdown"].
        :param json_options: With ``"json"`` in ``formats`` (and only then):
            ``{"prompt": ..., "schema": ...}`` saying what to extract from every
            page; ``schema`` may be a pydantic model class. A page with a json
            result costs 4 credits more.
        :param scrape_options: How every page is loaded and cleaned: a
            :class:`ScrapePageOptions` or dict (wait times, selectors, headers,
            cookies, mobile, block_ads, and ``parse_pdf`` (default on: PDFs are
            parsed at 1 credit per parsed page) / ``max_pdf_pages`` (1-500,
            default 50)).
        :param concurrency: Pages scraped in parallel, 1-10 (``max_concurrency``
            is an alias). Lowered to your plan's limit.
        :param respect_robots: Skip URLs robots.txt disallows (default False).
        :param ignore_invalid_urls: Drop invalid URLs and report them in
            ``invalidURLs`` (default True); False rejects the whole batch.
        :param name: Name of the job's robot (at most 200 characters).
        :param webhook: A URL, a :class:`BatchScrapeWebhook` or a dict with
            ``url``, ``headers``, ``metadata``, ``events`` and ``secret``.
        """
        self.client.require_cloud(FEATURE)
        payload = build_batch_scrape_payload(
            urls, formats=formats, json_options=json_options, scrape_options=scrape_options, concurrency=concurrency,
            max_concurrency=max_concurrency, respect_robots=respect_robots,
            ignore_invalid_urls=ignore_invalid_urls, name=name, webhook=webhook,
        )
        body = await self.client.batch_scrape_request("POST", "batch/scrape", json=payload, timeout=120)
        if not body.get("id"):
            raise MaxunError("Failed to start batch scrape", details=body)
        invalid = body.get("invalidURLs")
        return {
            "success": body.get("success") is not False,
            "id": body["id"],
            "url": body.get("url"),
            "robotId": body.get("robotId"),
            "invalidURLs": list(invalid) if isinstance(invalid, list) else [],
        }

    async def get_batch_scrape_status(
        self, job_id: str, skip: Optional[int] = None, limit: Optional[int] = None
    ) -> BatchScrapeStatusPage:
        """The job's status and one page of documents (``limit`` 1-1000, default
        100). ``next`` points at the following page."""
        self.client.require_cloud(FEATURE)
        job_id = _job_id(job_id, "get_batch_scrape_status(job_id)")
        params = _check_paging(skip, limit)
        body = await self.client.batch_scrape_request("GET", f"batch/scrape/{quote(job_id, safe='')}", params=params)
        data = body.get("data")
        return {**body, "data": list(data) if isinstance(data, list) else []}  # type: ignore[return-value]

    async def get_all_batch_scrape_data(self, job_id: str, limit: Optional[int] = None) -> BatchScrapeJob:
        """Every document of the job so far, following ``next`` page by page.
        Stops at the last page (or, for a job still scraping, at the last
        document so far). ``limit`` sets the page size."""
        self.client.require_cloud(FEATURE)
        job_id = _job_id(job_id, "get_all_batch_scrape_data(job_id)")
        page = await self.get_batch_scrape_status(job_id, limit=limit)
        data = list(page["data"])
        while page.get("next") and page["data"]:
            paging = parse_batch_scrape_next(page["next"]) or {"skip": len(data)}
            page = await self.get_batch_scrape_status(
                job_id, skip=paging["skip"], limit=paging.get("limit", limit)
            )
            data.extend(page["data"])
        job = {key: value for key, value in page.items() if key != "next"}
        job["id"] = job_id
        job["data"] = data
        return job  # type: ignore[return-value]

    async def get_batch_scrape_errors(self, job_id: str) -> BatchScrapeErrors:
        """URLs that could not be scraped (``errors``) and the URLs robots.txt
        refused (``robotsBlocked``)."""
        self.client.require_cloud(FEATURE)
        job_id = _job_id(job_id, "get_batch_scrape_errors(job_id)")
        body = await self.client.batch_scrape_request("GET", f"batch/scrape/{quote(job_id, safe='')}/errors")
        errors, blocked = body.get("errors"), body.get("robotsBlocked")
        return {
            "success": body.get("success") is not False,
            "errors": list(errors) if isinstance(errors, list) else [],
            "robotsBlocked": list(blocked) if isinstance(blocked, list) else [],
        }

    async def cancel_batch_scrape(self, job_id: str) -> BatchScrapeCancelResult:
        """Cancel a queued or running job. A job that already ended raises
        :class:`ConflictError` (409)."""
        self.client.require_cloud(FEATURE)
        job_id = _job_id(job_id, "cancel_batch_scrape(job_id)")
        body = await self.client.batch_scrape_request("DELETE", f"batch/scrape/{quote(job_id, safe='')}")
        return {"success": body.get("success") is not False, "status": body.get("status") or "cancelled"}

    async def wait_for_batch_scrape(
        self, job_id: str, poll_interval: float = 2.0, timeout: Optional[float] = None
    ) -> BatchScrapeJob:
        """Wait for a job to end (completed, failed or cancelled) and return
        every document. ``poll_interval`` and ``timeout`` are in seconds;
        :class:`MaxunError` is raised when ``timeout`` passes first (the job keeps running)."""
        self.client.require_cloud(FEATURE)
        job_id = _job_id(job_id, "wait_for_batch_scrape(job_id)")
        interval = _check_seconds(poll_interval, "poll_interval") or 2.0
        limit_s = _check_seconds(timeout, "timeout")
        deadline = time.monotonic() + limit_s if limit_s is not None else None
        while True:
            page = await self.get_batch_scrape_status(job_id, limit=1)
            if page.get("status") in TERMINAL_STATUSES:
                return await self.get_all_batch_scrape_data(job_id)
            if deadline is not None and time.monotonic() + interval > deadline:
                raise MaxunError(
                    f"Batch scrape {job_id} did not finish within {timeout}s "
                    f"({page.get('completed')}/{page.get('total')} URLs done). It is still running; check it with "
                    f"get_batch_scrape_status('{job_id}') or stop it with cancel_batch_scrape('{job_id}').",
                    details={"id": job_id, "status": page.get("status"),
                             "completed": page.get("completed"), "total": page.get("total")},
                )
            await asyncio.sleep(interval)

    async def batch_scrape(
        self,
        urls: Sequence[str],
        *,
        formats: Optional[List[Format]] = None,
        json_options: Optional[Union[JsonOptions, Dict[str, Any]]] = None,
        scrape_options: Optional[Union[ScrapePageOptions, Dict[str, Any]]] = None,
        concurrency: Optional[int] = None,
        max_concurrency: Optional[int] = None,
        respect_robots: Optional[bool] = None,
        ignore_invalid_urls: Optional[bool] = None,
        name: Optional[str] = None,
        webhook: Optional[WebhookInput] = None,
        poll_interval: float = 2.0,
        timeout: Optional[float] = None,
    ) -> BatchScrapeJob:
        """Start a batch scrape and wait until it is completed, failed or
        cancelled. Returns the job with every document, plus ``robotId`` and
        ``invalidURLs``. Options as in :meth:`start_batch_scrape`;
        ``poll_interval`` and ``timeout`` are in seconds::

            job = await maxun.batch_scrape(urls, formats=["markdown", "links"], poll_interval=5)
        """
        self.client.require_cloud(FEATURE)
        _check_seconds(poll_interval, "poll_interval")
        _check_seconds(timeout, "timeout")
        started = await self.start_batch_scrape(
            urls, formats=formats, json_options=json_options, scrape_options=scrape_options, concurrency=concurrency,
            max_concurrency=max_concurrency, respect_robots=respect_robots,
            ignore_invalid_urls=ignore_invalid_urls, name=name, webhook=webhook,
        )
        job = await self.wait_for_batch_scrape(started["id"], poll_interval=poll_interval, timeout=timeout)
        job["robotId"] = started["robotId"]
        job["invalidURLs"] = started["invalidURLs"]
        return job


class BatchScrape(BatchScrapeMethods):
    """Batch scrape jobs on their own: ``BatchScrape(Config(api_key=...))``.
    The same methods are on :class:`maxun.Maxun` (``maxun.batch_scrape(...)``)."""

    def __init__(self, config: Optional[Config] = None, *, client: Optional[Client] = None):
        self.client = client or Client(config)

    async def close(self) -> None:
        """Close the HTTP connection. Not needed when using ``async with``."""
        await self.client.close()

    async def __aenter__(self) -> "BatchScrape":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()


def verify_webhook_signature(
    raw_body: Union[str, bytes, bytearray, memoryview],
    signature: Optional[str],
    secret: str,
) -> bool:
    """Check a webhook delivery's ``X-Maxun-Signature`` header
    (``sha256=<hex>``): an HMAC-SHA256 of the raw request body, keyed by the
    webhook's ``secret`` (or your API key when the job set none). Pass the
    body exactly as received (bytes or str, not parsed JSON). Compares in
    constant time::

        @app.post("/hook")
        async def hook(request: Request):
            body = await request.body()
            if not verify_webhook_signature(body, request.headers.get("X-Maxun-Signature"), SECRET):
                raise HTTPException(401)
    """
    if isinstance(raw_body, str):
        body = raw_body.encode("utf-8")
    elif isinstance(raw_body, (bytes, bytearray, memoryview)):
        body = bytes(raw_body)
    else:
        raise TypeError("verify_webhook_signature needs the raw request body (bytes or str), not parsed JSON.")
    if not isinstance(secret, str) or not secret:
        raise TypeError("verify_webhook_signature needs the webhook secret (or your API key).")
    if isinstance(signature, (list, tuple)):
        signature = signature[0] if signature else None
    if not isinstance(signature, str):
        return False
    match = _SIGNATURE.match(signature.strip())
    if not match:
        return False
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, match.group(1).lower())
