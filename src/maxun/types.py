"""Public configuration types, literals and errors for the Maxun SDK.

Every config dataclass here can also be passed as a plain dict. Dict keys may be
snake_case (``run_every``) or camelCase (``runEvery``); both are accepted.
"""

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional, TypedDict, Union

__all__ = [
    "RobotType", "RobotMode", "Format", "DocumentFormat", "RunStatus", "TimeUnit",
    "Weekday", "CrawlMode", "LLMProvider", "SearchMode", "SearchProvider",
    "SearchTimeRange", "PaginationType", "WebhookEvent",
    "Config", "ExtractFields", "Cookie", "PageOptions", "ScrapePageOptions",
    "ExtractionNotice", "ExtractionNoticeAction", "ExtractionStopReason",
    "RunErrorCode", "RunError", "PageMetadata", "JsonSchema", "JsonOptions", "PageResult", "PageErrorCode",
    "JSON_PROMPT_MAX_LENGTH", "JSON_SCHEMA_MAX_BYTES", "MAX_PDF_PAGES_MIN", "MAX_PDF_PAGES_MAX",
    "Workflow", "WorkflowFile", "RobotData", "Run", "ApiResponse",
    "ListLimitUpdate",
    "MaxunError", "AuthenticationError", "NotFoundError", "ConflictError",
    "ValidationError", "RunFailedError", "CloudOnlyError", "CrawlPageChange",
    "DEFAULT_BASE_URL", "WEBHOOK_EVENTS", "CLOUD_HOST_SUFFIX", "is_cloud_url",
    "BatchScrapeStatus", "BatchScrapeWebhookEvent", "BatchScrapeWebhook", "BatchScrapeStartResult",
    "BatchScrapeDocument", "BatchScrapeStatusPage", "BatchScrapeJob", "BatchScrapeError",
    "BatchScrapeErrors", "BatchScrapeCancelResult", "BatchScrapeData", "BATCH_SCRAPE_WEBHOOK_EVENTS",
    "BATCH_SCRAPE_MAX_URLS",
]

# Older option classes. Every method now takes plain keyword arguments; these
# still import from ``maxun`` (with a DeprecationWarning) so old code runs.
DEPRECATED_CLASSES = (
    "ScheduleConfig", "WebhookConfig", "ExecutionOptions", "PaginationConfig",
    "ExtractListConfig", "CrawlConfig", "CrawlOptions", "SearchConfig", "SearchOptions",
)

# ======================
# Literals
# ======================

# ``batch-scrape`` robots are made by ``maxun.start_batch_scrape()`` (one robot per call) or the dashboard.
RobotType = Literal["extract", "scrape", "crawl", "search", "doc-extract", "doc-parse", "batch-scrape"]
RobotMode = Literal["normal", "bulk"]
# "json" (Maxun Cloud only) returns structured data shaped by ``json_options``.
Format = Literal[
    "markdown", "html", "rawHtml", "text", "links", "summary", "json", "screenshot-visible", "screenshot-fullpage"
]
DocumentFormat = Literal["markdown", "html", "links", "summary"]
RunStatus = Literal["running", "queued", "success", "failed", "aborting", "aborted"]
TimeUnit = Literal["MINUTES", "HOURS", "DAYS", "WEEKS", "MONTHS"]
Weekday = Literal["SUNDAY", "MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"]
CrawlMode = Literal["domain", "subdomain", "path"]
LLMProvider = Literal["anthropic", "openai", "ollama"]
SearchMode = Literal["discover", "scrape"]
SearchProvider = Literal["duckduckgo"]
SearchTimeRange = Literal["day", "week", "month", "year"]
PaginationType = Literal["scrollDown", "scrollUp", "clickNext", "clickLoadMore", "none"]
WebhookEvent = Literal["run_completed", "run_failed"]
ExtractionNoticeAction = Literal["scrapeList", "crawl", "search", "scrape"]
ExtractionStopReason = Literal[
    "limit_reached", "no_more_pages", "max_iterations", "time_limit", "no_progress", "error",
    "page_limit_default_applied",
    # The page answered with HTTP status 400 or higher; whatever it returned is kept.
    "http_error",
    # The content was too long for the model, which saw a shortened copy.
    "context_truncated",
    # Maxun Cloud: the json format failed on some pages (their json is None, with a warning).
    "json_extraction_failed",
    # Maxun Cloud: a PDF had more pages than max_pdf_pages (or the OCR limit); only the first were parsed.
    "pdf_truncated",
]
# Why a crawl page or search result has no content. The PDF codes are Maxun
# Cloud only; NOT_A_PAGE is a skipped file link (or a PDF with parse_pdf=False).
PageErrorCode = Literal[
    "PDF_TOO_LARGE", "PDF_DOWNLOAD_FAILED", "URL_NOT_ALLOWED", "NOT_A_PDF", "PDF_PARSE_FAILED",
    "PDF_ENCRYPTED", "NOT_A_PAGE", "ROBOTS_DISALLOWED",
]
RunErrorCode = Literal[
    "blocked", "captcha", "timeout", "dns", "navigation", "http_error", "credits", "aborted", "internal",
]

# A JSON Schema (draft-07 subset) for LLM extraction, as a plain dict. The server
# accepts type, properties, items, required, enum, description, title, format,
# additionalProperties (boolean) and $schema; $ref, combinators and conditionals
# are rejected. At most 32 KB, 6 levels deep and 200 properties.
JsonSchema = Dict[str, Any]

#: Server limits for ``json_options``: prompt length and schema size.
JSON_PROMPT_MAX_LENGTH = 5000
JSON_SCHEMA_MAX_BYTES = 32 * 1024
#: Server range for ``max_pdf_pages`` (default 50).
MAX_PDF_PAGES_MIN = 1
MAX_PDF_PAGES_MAX = 500


class JsonOptions(TypedDict, total=False):
    """Maxun Cloud only. What the ``"json"`` format extracts from each page:
    a ``prompt``, a ``schema``, or both.

    - ``prompt``: what to extract, in plain English (at most 5,000 characters).
    - ``schema``: a JSON Schema dict whose top level is an object (see
      :data:`JsonSchema`; at most 32 KB), or a pydantic model class, converted
      with ``model_json_schema()``.

    With only a prompt, Maxun infers one schema per run so every crawl or
    search page returns the same keys. Each page with a ``json`` result costs 4
    credits on top of the page itself.
    """

    prompt: str
    schema: Any

DEFAULT_BASE_URL = "https://app.maxun.dev/api/sdk/"
#: Hosts treated as Maxun Cloud: ``maxun.dev`` and its subdomains.
CLOUD_HOST_SUFFIX = "maxun.dev"


def is_cloud_url(base_url: str) -> bool:
    """True when ``base_url`` is on Maxun Cloud's domain (``maxun.dev`` or a subdomain)."""
    from urllib.parse import urlparse

    try:
        host = (urlparse(base_url).hostname or "").lower()
    except ValueError:
        return False
    return host == CLOUD_HOST_SUFFIX or host.endswith("." + CLOUD_HOST_SUFFIX)
WEBHOOK_EVENTS = ("run_completed", "run_failed")


# ======================
# Client configuration
# ======================

@dataclass
class Config:
    """Connection settings.

    Anything left out is read from the environment: ``MAXUN_API_KEY``,
    ``MAXUN_BASE_URL`` and ``MAXUN_TEAM_ID``. ``base_url`` falls back to Maxun
    Cloud; for self-hosted Maxun use ``http://localhost:8080/api/sdk/`` (or
    wherever your backend runs).

    ``timeout`` (seconds) applies to ordinary API calls. Running a robot waits
    for the run to finish and has no timeout unless you pass one to ``run()``.
    """

    api_key: Optional[str] = field(default=None, repr=False)
    base_url: Optional[str] = None
    team_id: Optional[str] = None
    timeout: float = 30.0

    def __post_init__(self) -> None:
        self.api_key = self.api_key or os.environ.get("MAXUN_API_KEY")
        self.base_url = self.base_url or os.environ.get("MAXUN_BASE_URL") or DEFAULT_BASE_URL
        self.team_id = self.team_id or os.environ.get("MAXUN_TEAM_ID") or None
        if not self.api_key:
            raise ValueError(
                "No API key. Pass api_key=... or set the MAXUN_API_KEY environment variable."
            )
        if not self.base_url.endswith("/"):
            self.base_url += "/"


# ======================
# Robot management
# ======================

@dataclass
class ScheduleConfig:
    """When a robot runs on its own.

    ``run_every`` + ``run_every_unit`` set the interval. ``at_time_start`` is the
    time of day (``"HH:MM"``) for DAYS/WEEKS/MONTHS schedules; ``start_from`` is
    the weekday for WEEKS schedules; ``day_of_month`` is for MONTHS schedules.

    ``cron_expression``, ``last_run_at`` and ``next_run_at`` are filled in by the
    server and are ignored when you send a schedule.
    """

    run_every: int
    run_every_unit: TimeUnit
    timezone: str = "UTC"
    start_from: Optional[Weekday] = None
    day_of_month: Optional[int] = None
    at_time_start: Optional[str] = None
    at_time_end: Optional[str] = None
    cron_expression: Optional[str] = None
    last_run_at: Optional[str] = None
    next_run_at: Optional[str] = None


@dataclass
class WebhookConfig:
    """A URL that Maxun POSTs to when a run finishes.

    ``events`` defaults to both ``"run_completed"`` and ``"run_failed"``.
    ``retry_attempts`` (default 3), ``retry_delay`` (seconds, default 5, doubled
    on each retry) and ``timeout`` (seconds, default 30) control delivery.
    """

    url: str
    events: Optional[List[WebhookEvent]] = None
    headers: Optional[Dict[str, str]] = None  # Not supported by the server; ignored with a warning.
    retry_attempts: Optional[int] = None
    retry_delay: Optional[int] = None
    timeout: Optional[int] = None


@dataclass
class ExecutionOptions:
    """Options for a single ``robot.run()``.

    ``formats`` overrides the robot's output formats for this run only.
    ``smart_queries`` asks the LLM a question about the scraped page for this
    run only (scrape robots). ``document_url`` runs a document robot on another
    document for this run only. ``timeout`` is in seconds; ``None`` waits until
    the run finishes.
    """

    # params, webhook and wait_for_completion are deprecated: the server never
    # used them. They stay (in their original positions) so old code still runs.
    params: Optional[Dict[str, Any]] = None
    webhook: Optional["WebhookConfig"] = None
    timeout: Optional[float] = None
    wait_for_completion: Optional[bool] = None
    formats: Optional[List[Format]] = None
    smart_queries: Optional[str] = None
    #: Document robots only: run on this public http(s) URL instead of the stored document.
    document_url: Optional[str] = None
    #: Maxun Cloud only: JSON extraction settings for this run only, replacing the robot's.
    json_options: Optional[Dict[str, Any]] = None


# ======================
# Page options
# ======================

@dataclass
class Cookie:
    """A cookie set before the page loads. ``domain`` defaults to the page's host."""

    name: str
    value: str
    domain: Optional[str] = None
    path: Optional[str] = None


@dataclass
class PageOptions:
    """How each page is loaded and cleaned. Every field is optional; anything
    left as ``None`` keeps Maxun's default behaviour.

    - ``only_main_content``: keep only the main content (default True). False
      keeps navigation, headers and footers.
    - ``wait_for``: extra milliseconds to wait once the page is ready (0-60000).
    - ``wait_for_selector``: CSS selector to wait for before capturing.
    - ``timeout``: navigation timeout in milliseconds (1000-120000, default 30000).
    - ``include_tags`` / ``exclude_tags``: CSS selectors to keep only / remove
      before the html and markdown formats are built (at most 50 each).
    - ``headers``: extra HTTP headers (at most 50; not Host, Content-Length or
      Cookie). Header names are sent exactly as written.
    - ``cookies``: :class:`Cookie` objects or dicts (at most 100).
    - ``block_ads``: block requests to common ad and tracker hosts.
    - ``parse_pdf``: Maxun Cloud only. Parse a URL that turns out to be a PDF
      into the requested formats instead of skipping it. On by default for
      scrape and search; off by default for crawls. 1 credit per parsed page.
    - ``max_pdf_pages``: Maxun Cloud only. Parse at most this many pages of
      each PDF (1-500, default 50).

    Used for crawl and search pages; scrape robots take :class:`ScrapePageOptions`.
    A plain dict with snake_case or camelCase keys works too.
    """

    only_main_content: Optional[bool] = None
    wait_for: Optional[int] = None
    wait_for_selector: Optional[str] = None
    timeout: Optional[int] = None
    include_tags: Optional[List[str]] = None
    exclude_tags: Optional[List[str]] = None
    headers: Optional[Dict[str, str]] = None
    cookies: Optional[List[Union[Cookie, Dict[str, Any]]]] = None
    block_ads: Optional[bool] = None
    parse_pdf: Optional[bool] = None
    max_pdf_pages: Optional[int] = None


@dataclass
class ScrapePageOptions(PageOptions):
    """:class:`PageOptions` for scrape robots, plus ``mobile`` (a 390x844
    viewport with a mobile user agent)."""

    mobile: Optional[bool] = None


class ExtractionNotice(TypedDict, total=False):
    """Why an extraction step stopped, as reported in ``result.notices``.

    ``truncated`` is True when the step stopped before the source was exhausted
    for a reason other than your own limit (e.g. a time limit).
    """

    action: ExtractionNoticeAction
    stopReason: ExtractionStopReason
    truncated: bool
    itemsCollected: int
    listKey: str
    detail: str
    #: Maxun Cloud: the page error code when a scrape failed (e.g. ``"PDF_TOO_LARGE"``).
    errorCode: str


class RunError(TypedDict):
    """Why a run failed or was cancelled: ``{"code": "timeout", "message": "..."}``."""

    code: RunErrorCode
    message: str


class _BasePageMetadata(TypedDict):
    statusCode: Optional[int]
    finalUrl: str
    title: Optional[str]
    description: Optional[str]
    language: Optional[str]


class PageMetadata(_BasePageMetadata, total=False):
    """What the browser saw when it loaded a page. On scrape results
    (``result.metadata``) and on every crawl page and scraped search result
    (``page["metadata"]``).

    Maxun Cloud adds, for parsed PDFs, ``contentType`` (``"application/pdf"``),
    ``numPages`` (pages parsed and billed), ``totalPages`` (only when the PDF
    was cut off by ``max_pdf_pages``), ``pdfOcr`` (read with OCR) and
    ``author``, ``warning`` on a scrape that degraded, and on
    crawl pages and search results ``creditsUsed`` (what the page cost)."""

    contentType: str
    numPages: int
    totalPages: int
    pdfOcr: bool
    author: str
    warning: str
    creditsUsed: int


class PageResult(TypedDict, total=False):
    """One crawled page or scraped search result: the requested formats plus
    ``metadata``. Maxun Cloud adds ``json`` (the extracted data, or ``None``
    when extraction failed) and ``warning`` (something degraded but content was
    kept). Pages without content have ``error`` and ``errorCode``."""

    url: str
    markdown: str
    html: str
    rawHtml: str
    text: str
    links: List[str]
    summary: str
    json: Any
    warning: str
    metadata: PageMetadata
    error: str
    errorCode: str


# ======================
# Extract
# ======================

ExtractFields = Dict[str, str]


@dataclass
class PaginationConfig:
    """How to reach more list items. Leave pagination out entirely to let Maxun
    auto-detect it; use ``type="none"`` to only read the first page."""

    type: PaginationType
    selector: Optional[str] = None


@dataclass
class ExtractListConfig:
    """A repeated element to capture as a list. Fields inside each item are
    detected automatically. ``max_items`` defaults to 100."""

    selector: str
    pagination: Optional[PaginationConfig] = None
    max_items: Optional[int] = None


# ======================
# Crawl
# ======================

@dataclass
class CrawlConfig:
    """Which pages a crawl robot visits.

    ``mode`` keeps the crawl on the same ``"domain"``, ``"subdomain"`` or URL
    ``"path"``. ``limit`` is the maximum number of pages; ``max_depth`` is how
    many links deep to follow. ``include_paths``/``exclude_paths`` are URL
    patterns. ``page_options`` (:class:`PageOptions`) applies to every page.
    ``allow_external_links`` also follows links to other domains;
    ``ignore_query_parameters`` treats URLs that differ only in their query
    string as one page; ``concurrency`` is how many pages load in parallel
    (1-10, server default 3, lowered to your plan's limit).
    """

    mode: CrawlMode = "domain"
    include_paths: Optional[List[str]] = None
    exclude_paths: Optional[List[str]] = None
    limit: int = 50
    max_depth: int = 3
    respect_robots: bool = True
    use_sitemap: bool = True
    follow_links: bool = True
    page_options: Optional[PageOptions] = None
    allow_external_links: Optional[bool] = None
    ignore_query_parameters: Optional[bool] = None
    concurrency: Optional[int] = None


@dataclass
class CrawlOptions:
    crawl_config: CrawlConfig
    name: Optional[str] = None


# ======================
# Search
# ======================

@dataclass
class SearchConfig:
    """A web search (DuckDuckGo).

    ``mode="discover"`` (the default) returns result titles, URLs and snippets only.
    ``mode="scrape"`` also opens every result and scrapes it in the
    robot's ``formats``. ``limit`` is the number of results (default 10).
    ``time_range`` restricts results to the past day/week/month/year.
    ``country`` (ISO 3166-1 alpha-2, e.g. ``"us"``) and ``lang`` (ISO 639-1,
    e.g. ``"en"``) set the search region and language. ``page_options``
    (:class:`PageOptions`) applies to every scraped result in scrape mode.
    ``concurrency`` (scrape mode) is how many results are scraped in parallel
    (1-10, server default 3, lowered to your plan's limit).
    """

    query: str
    mode: SearchMode = "discover"
    provider: Optional[SearchProvider] = None
    filters: Optional[Dict[str, Any]] = None
    limit: int = 10
    time_range: Optional[SearchTimeRange] = None
    country: Optional[str] = None
    lang: Optional[str] = None
    page_options: Optional[PageOptions] = None
    concurrency: Optional[int] = None


@dataclass
class SearchOptions:
    search_config: SearchConfig
    name: Optional[str] = None


# ======================
# Raw payload aliases
# ======================

Workflow = List[Dict[str, Any]]
WorkflowFile = Dict[str, Any]
RobotData = Dict[str, Any]
Run = Dict[str, Any]
RunResult = Dict[str, Any]  # raw shape; maxun.RunResult is the class in robot.py
ApiResponse = Dict[str, Any]


class ListLimitUpdate(TypedDict):
    pairIndex: int
    actionIndex: int
    argIndex: int
    limit: int


# ======================
# Errors
# ======================

class MaxunError(Exception):
    """Base class for every error the SDK raises about an API call."""

    def __init__(self, message: str, status_code: Optional[int] = None, details: Any = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details

    def __str__(self) -> str:
        return f"[{self.status_code}] {self.message}" if self.status_code else self.message


class AuthenticationError(MaxunError):
    """The API key is missing, invalid or not allowed to do this (401/403)."""


class NotFoundError(MaxunError):
    """The robot or run does not exist (404)."""


class ConflictError(MaxunError):
    """A robot with this name already exists with a different configuration (409)."""


class ValidationError(MaxunError):
    """The server rejected the request's input (400)."""


class CloudOnlyError(MaxunError):
    """A Maxun Cloud only feature was used against a self-hosted server.

    Raised before any request is made; ``feature`` names it. The client uses
    Maxun Cloud when ``base_url`` is left at its default (or is any
    ``maxun.dev`` host).
    """

    def __init__(self, feature: str):
        super().__init__(
            f"{feature} is available on Maxun Cloud only, and this client points at a self-hosted server. "
            "Maxun Cloud is used when base_url is left unset (https://app.maxun.dev/api/sdk/)."
        )
        self.feature = feature


class CrawlPageChange(TypedDict, total=False):
    """One page (crawl) or result (search) that changed since the previous run,
    as Maxun Cloud reports it on monitored crawl and search runs."""

    group: str
    url: str
    status: Literal["added", "removed", "modified"]
    changedFields: List[str]


class RunFailedError(MaxunError):
    """The robot ran but the run failed or was aborted.

    ``code`` says why (``"blocked"``, ``"captcha"``, ``"timeout"``, ``"dns"``,
    ``"navigation"``, ``"http_error"``, ``"credits"``, ``"aborted"`` or
    ``"internal"``) when the server classified it; ``run`` is the ended run,
    ``{"runId", "status", "error": {"code", "message"}}``, when it was returned.
    """

    def __init__(self, message: str, status_code: Optional[int] = None, details: Any = None):
        super().__init__(message, status_code=status_code, details=details)
        run = details.get("run") if isinstance(details, dict) else None
        self.run: Optional[Dict[str, Any]] = run if isinstance(run, dict) else None
        code = details.get("code") if isinstance(details, dict) else None
        if not code and self.run and isinstance(self.run.get("error"), dict):
            code = self.run["error"].get("code")
        self.code: Optional[str] = code or None


# ======================
# Batch scrape (Maxun Cloud only)
# ======================

#: The state of a batch scrape job; ``scraping`` until it ends.
BatchScrapeStatus = Literal["scraping", "completed", "failed", "cancelled"]
#: Batch scrape webhook events (sent as ``batch_scrape.<event>``).
BatchScrapeWebhookEvent = Literal["started", "page", "completed", "failed"]
BATCH_SCRAPE_WEBHOOK_EVENTS = ("started", "page", "completed", "failed")
#: Most (unique) URLs in one batch.
BATCH_SCRAPE_MAX_URLS = 1000


@dataclass
class BatchScrapeWebhook:
    """Where Maxun POSTs batch scrape events.

    Body: ``{"success", "type": "batch_scrape.<event>", "id", "webhookId",
    "data", "error", "metadata"}``. Deliveries are signed with
    ``X-Maxun-Signature: sha256=<hex>``, an HMAC-SHA256 of the raw body keyed by
    ``secret`` (or by your API key when no secret is set); check it with
    :func:`maxun.verify_webhook_signature`.

    - ``headers``: extra headers sent with every delivery (not X-Maxun-*,
      Content-Type, Content-Length, Host, ...).
    - ``metadata``: echoed back in every delivery (at most 10KB as JSON).
    - ``events``: any of started, page, completed, failed (default all).
    - ``secret``: 16-256 characters.

    A plain URL string or a dict with the same keys works too.
    """

    url: str
    headers: Optional[Dict[str, str]] = None
    metadata: Optional[Dict[str, Any]] = None
    events: Optional[List[BatchScrapeWebhookEvent]] = None
    secret: Optional[str] = field(default=None, repr=False)


class BatchScrapeStartResult(TypedDict):
    """What ``start_batch_scrape()`` returns. ``id`` is the job id."""

    success: bool
    id: str
    url: str
    robotId: str
    invalidURLs: List[str]


class BatchScrapeDocument(TypedDict, total=False):
    """One scraped page: the requested formats plus ``metadata``:
    ``url`` (final URL), ``sourceURL`` (as submitted),
    ``finalUrl``, ``scrapeId``, ``statusCode``, ``contentType``, ``proxyUsed``
    (``basic`` or ``stealth``), ``cacheState`` (always ``miss``; no
    ``cachedAt``), ``creditsUsed`` (for this page), ``index``, ``scrapedAt``,
    ``blocked``, ``wordCount``, ``title``, ``description``, ``language``,
    ``favicon``, the og aliases ``ogTitle``/``ogDescription``/``ogUrl``/
    ``ogImage``/``ogSiteName``/``ogLocale``/..., and every ``<meta>`` tag of
    the page keyed as on the page (``og:title``, ``twitter:card``, ...).
    Parsed PDFs add ``contentType`` ``application/pdf``, ``numPages``,
    ``totalPages`` (only when truncated), ``pdfOcr`` and ``author``;
    ``creditsUsed`` is 1 for a web page or 1 per parsed PDF page, plus 4 with
    a ``json`` result. ``json`` is the json format's result (None when
    extraction failed, see ``warning``)."""

    markdown: str
    html: str
    rawHtml: str
    text: str
    links: List[str]
    summary: str
    json: Optional[Dict[str, Any]]
    warning: str
    screenshot: str
    screenshotFullPage: str
    metadata: Dict[str, Any]


class BatchScrapeStatusPage(TypedDict, total=False):
    """One page of a job's status, from ``get_batch_scrape_status()``.
    ``next`` is present while there are more documents or the job is still running;
    ``duration`` (seconds) once the job has ended."""

    success: bool
    status: BatchScrapeStatus
    total: int
    completed: int
    creditsUsed: int
    expiresAt: Optional[str]
    createdAt: Optional[str]
    completedAt: Optional[str]
    duration: float
    next: str
    data: List[BatchScrapeDocument]


class BatchScrapeJob(TypedDict, total=False):
    """A job with every document: what ``batch_scrape()`` and
    ``get_all_batch_scrape_data()`` return (``robotId`` and ``invalidURLs``
    only from ``batch_scrape()``)."""

    id: str
    success: bool
    status: BatchScrapeStatus
    total: int
    completed: int
    creditsUsed: int
    expiresAt: Optional[str]
    createdAt: Optional[str]
    completedAt: Optional[str]
    duration: float
    data: List[BatchScrapeDocument]
    robotId: str
    invalidURLs: List[str]


class BatchScrapeError(TypedDict, total=False):
    """A URL that could not be scraped. ``errorCode`` is a Chromium net code,
    PAGE_TIMEOUT, INVALID_URL, NOT_A_PAGE, ROBOTS_DISALLOWED or a PDF code
    (see :data:`PageErrorCode`)."""

    index: int
    url: str
    error: str
    errorCode: Optional[str]
    statusCode: Optional[int]
    timestamp: Optional[str]
    skipped: bool
    timedOut: bool
    robotsBlocked: bool


class BatchScrapeErrors(TypedDict):
    """What ``get_batch_scrape_errors()`` returns."""

    success: bool
    errors: List[BatchScrapeError]
    robotsBlocked: List[str]


class BatchScrapeCancelResult(TypedDict):
    """What ``cancel_batch_scrape()`` returns."""

    success: bool
    status: BatchScrapeStatus


class BatchScrapeData(TypedDict):
    """A batch scrape robot's run output, on ``result.batch_scrape_data``."""

    data: List[BatchScrapeDocument]
    errors: List[BatchScrapeError]
    robotsBlocked: List[str]
