# [Maxun Python SDK](https://docs.maxun.dev/sdk/python-sdk/sdk-overview)
> ⚠️ Please upgrade to the latest version for the best experience.

The Maxun Python SDK turns websites and documents into structured data from your Python code. You create data scraping robots and run them whenever you need fresh data.

```python
import asyncio
from maxun import Maxun

async def main():
    async with Maxun(api_key="your-api-key") as maxun:
        robot = await maxun.scrape("Maxun", "https://maxun.dev", formats=["markdown"])
        result = await robot.run()
        print(result.markdown)


asyncio.run(main())
```

## Installation

```bash
pip install maxun
```

## Requirements

- Python 3.8+
- A Maxun Cloud account or a self-hosted Maxun instance
- An API key from the [Maxun Dashboard](https://docs.maxun.dev/api/api)

## Configuration

Pass your API key directly:

```python
from maxun import Maxun

maxun = Maxun(api_key="your-api-key")
```

Or set it in the environment and create `Maxun()` with no arguments:

```bash
MAXUN_API_KEY=your-api-key
MAXUN_TEAM_ID=your-team-uuid                      # optional, Maxun Cloud teams
MAXUN_BASE_URL=http://localhost:8080/api/sdk/     # only for self-hosted Maxun
```

```python
from dotenv import load_dotenv
from maxun import Maxun

load_dotenv()          # only needed if your variables are in a .env file
maxun = Maxun()
```

The SDK connects to Maxun Cloud by default. For a self-hosted instance, set `MAXUN_BASE_URL` or pass `base_url`:

```python
maxun = Maxun(api_key="your-api-key", base_url="http://localhost:8080/api/sdk/")
```

A few features exist only on Maxun Cloud (see [Cloud-only features](#cloud-only-features)). On a self-hosted server a cloud-only feature raises `CloudOnlyError` (a `MaxunError`, with `.feature` naming it) before any request is sent, instead of the server silently ignoring it.

`Maxun` keeps one connection open. Use it with `async with` (as above), or call `await maxun.close()` when you are done.

## Everything starts from `maxun`

Each call takes the **robot name** first, then **what to work on** (a URL, a search query or a file), then any settings as keyword arguments. It returns a [`Robot`](https://docs.maxun.dev/sdk/python-sdk/sdk-robot) saved on your account.

| Call | What the robot does | Read the result from |
|---|---|---|
| `maxun.scrape(name, url)`| Turns a page into Markdown, HTML, text, links, a summary or screenshots | `result.markdown`, `result.html`, ... |
| `maxun.extract(name, url, prompt=...)` | Extracts structured data, described in plain English or with selectors | `result.list_data`, `result.text_data` |
| `maxun.crawl(name, url)` | Visits many pages of a website | `result.crawl_data` |
| `maxun.search(name, query)` | Searches the web and optionally scrapes the results | `result.search_data` |
| `maxun.documents.extract(name, file, prompt)` | Extracts data from a PDF, DOCX, XLSX, CSV, JPG or PNG | `result.document_data` |
| `maxun.documents.parse(name, file)` | Converts a document to Markdown, HTML, links or a summary | `result.markdown`, ... |
| `maxun.robots` | Lists, finds and deletes robots of any type | |

`file` can be a path, bytes (pass `file_name=`) or, on Maxun Cloud, a public `http(s)://` URL, which Maxun downloads for you. On Maxun Cloud a document robot can also run on a different document for one run, or have its stored document replaced:

```python
robot = await maxun.documents.extract("Invoice", "https://example.com/invoice.pdf", "Total and due date")
await robot.run(document_url="https://example.com/another-invoice.pdf")  # this run only
await robot.replace_document("new-invoice.pdf")  # or bytes, or an http(s) URL
```

The name is required. It is how the robot appears in the Maxun dashboard.

## Without `async`

Prefer plain function calls? `MaxunSync` has exactly the same methods, without `await`. It also works in Jupyter notebooks.

```python
from maxun import MaxunSync

with MaxunSync(api_key="your-api-key") as maxun:
    robot = maxun.scrape("Example", "https://example.com")
    result = robot.run()
    print(result.markdown)
```
The examples in these docs use `await`, so they need to run inside an `async` function like the one at the top of this page. With `MaxunSync`, drop the `await`.

## Page options

`maxun.scrape`, `maxun.crawl` and `maxun.search` take `page_options` to control how each page is loaded and cleaned. Pass a `PageOptions` (crawl and search) or `ScrapePageOptions` (scrape), or a plain dict with snake_case or camelCase keys. Anything you leave out keeps Maxun's default behaviour.

```python
from maxun import Cookie, PageOptions, ScrapePageOptions

robot = await maxun.scrape(
    "Pricing (mobile)", "https://example.com/pricing",
    formats=["markdown", "rawHtml"],
    page_options=ScrapePageOptions(
        wait_for_selector=".price", wait_for=1000, exclude_tags=["nav", "footer"],
        headers={"Accept-Language": "en-US"}, cookies=[Cookie("consent", "yes")],
        mobile=True, block_ads=True,
    ),
)
await robot.set_page_options({"only_main_content": False})   # change later; None clears

robot = await maxun.crawl("Docs", "https://docs.example.com", limit=20,
                          page_options=PageOptions(include_tags=["article"], timeout=20000))
```

| Option | Meaning | Limits |
|---|---|---|
| `only_main_content` | Keep only the main content (default `True`) | |
| `wait_for` | Extra milliseconds to wait once the page is ready | 0 to 60000 |
| `wait_for_selector` | CSS selector to wait for | up to 500 characters |
| `timeout` | Navigation timeout in milliseconds (default 30000) | 1000 to 120000 |
| `include_tags` / `exclude_tags` | CSS selectors to keep only / remove before `html` and `markdown` are built | up to 50 each, 500 characters each |
| `headers` | Extra HTTP headers, sent exactly as written | up to 50, values up to 4096 characters; not `Host`, `Content-Length` or `Cookie` |
| `cookies` | `Cookie(name, value, domain=None, path=None)` objects or dicts; `domain` defaults to the page's host | up to 100 |
| `block_ads` | Block requests to common ad and tracker hosts | |
| `mobile` | Phone viewport and user agent (scrape only) | |
| `parse_pdf` | Maxun Cloud only. Parse PDFs instead of skipping them (see [PDF parsing](#pdf-parsing)) | |
| `max_pdf_pages` | Maxun Cloud only. Parse at most this many pages of each PDF (default 50) | 1 to 500 |

The SDK checks these before sending anything: a wrong type raises `TypeError`, a value out of range or an unknown option raises `ValueError`. For search robots, page options only apply with `mode="scrape"`.

The `rawHtml` format returns the page's full HTML with no cleaning, as `result.raw_html` (scrape) or `page["rawHtml"]` (each crawl or search page).

## Search country and language

```python
robot = await maxun.search("German AI news", "KI Nachrichten", country="de", lang="de", time_range="week")
```

Maxun Cloud only. `country` is a two-letter ISO 3166-1 code (`"us"`, `"de"`, `"gb"`) and `lang` a two-letter ISO 639-1 code (`"en"`, `"de"`).

## Crawl and search options

```python
robot = await maxun.crawl(
    "Docs", "https://docs.example.com", limit=100,
    allow_external_links=False,     # also follow links to other domains (default False)
    ignore_query_parameters=True,   # /a?x=1 and /a?x=2 count as one page (default False)
    concurrency=5,                  # pages loaded in parallel, 1-10 (default 3)
)
robot = await maxun.search("AI news", "AI model releases", mode="scrape", concurrency=5)
```

`concurrency` must be a whole number of at least 1 (otherwise `ValueError`). Runs use at most your plan's limit (None 1, Trial 2, Pay as you go 3, Starter 3, Growth 5, Pro 8, Elite 10): a higher value is lowered, not rejected. For search it only applies with `mode="scrape"` and is Maxun Cloud only, as is search monitoring (`maxun.search(..., monitor=True)`, then `result.changed_pages`). External links are still bounded by `limit`, `max_depth` and robots.txt.

## Batch scrape

Maxun Cloud only. Scrape up to 1000 URLs in one job and wait for every page:

```python
job = await maxun.batch_scrape(
    ["https://example.com/a", "https://example.com/b"],
    formats=["markdown", "links"],        # also html, rawHtml, text, summary, screenshot-visible, screenshot-fullpage
    scrape_options={"only_main_content": True, "mobile": False, "wait_for": 500},
    concurrency=5,                        # 1-10 (alias max_concurrency), lowered to your plan's limit
    respect_robots=True,                  # skip URLs robots.txt disallows (default False)
    ignore_invalid_urls=True,             # drop bad URLs and report them in invalidURLs (default True)
    name="Product pages",
    webhook={"url": "https://example.com/hooks/maxun", "events": ["page", "completed"], "secret": HOOK_SECRET},
    poll_interval=2,                      # seconds between status checks
    timeout=600,                          # optional; by default waits until the job ends
)
print(job["status"], job["completed"], "/", job["total"], "credits:", job["creditsUsed"])
for doc in job["data"]:
    print(doc["metadata"]["url"], doc["metadata"]["statusCode"], len(doc.get("markdown") or ""))
```

Structured data from every page, and PDFs:

```python
priced = await maxun.batch_scrape(
    urls,
    formats=["json"],
    json_options={"prompt": "Product name and price"},   # or "schema": a JSON Schema dict / pydantic model
    scrape_options={"max_pdf_pages": 20},                  # PDFs are parsed by default; parse_pdf=False skips them
)
for doc in priced["data"]:
    print(doc["metadata"]["url"], doc.get("json"), doc["metadata"].get("numPages"), doc["metadata"]["creditsUsed"])
```

Or start a job and check on it yourself:

```python
started = await maxun.start_batch_scrape(urls, formats=["markdown"])
job_id = started["id"]                                            # started["invalidURLs"] lists dropped URLs
page = await maxun.get_batch_scrape_status(job_id, skip=0, limit=100)  # one page; page["next"] is the next one
everything = await maxun.get_all_batch_scrape_data(job_id)       # follows next for you
failed = await maxun.get_batch_scrape_errors(job_id)             # {"errors": [...], "robotsBlocked": [...]}
await maxun.cancel_batch_scrape(job_id)                          # ConflictError if it already ended
```

`MaxunSync` has the same methods without `await`, and `maxun.batch` (or `BatchScrape(Config(...))` on its own) has them too. `status` is `scraping`, `completed`, `failed` or `cancelled`. Each document has the requested formats (`markdown`, `html`, `rawHtml`, `text`, `links`, `summary`, `screenshot`, `screenshotFullPage`) and `metadata` (`url`, `sourceURL`, `statusCode`, `index`, `scrapedAt`, `title`, ...). Add `"json"` to `formats` with `json_options={"prompt": ..., "schema": ...}` (schema may be a pydantic model class) to get a `json` result per page (`None` with a `warning` when extraction failed). PDFs are downloaded and parsed by default (`parse_pdf`, `max_pdf_pages` 1-500, default 50, in `scrape_options`); their metadata has `contentType: "application/pdf"`, `numPages`, `totalPages` (when truncated) and `pdfOcr`, and PDFs that can't be read are errors with a PDF `errorCode` (`PDF_ENCRYPTED`, `PDF_TOO_LARGE`, ...). A page is billed only when it loaded: 1 credit for a web page, 1 per parsed PDF page, plus 4 when it got a `json` result; `metadata["creditsUsed"]` says what each page cost. Errors, skipped and robots.txt URLs, HTTP errors and bot walls are free. The SDK checks the request before sending it (at most 1000 unique URLs, `concurrency` 1-10, webhook `events` a subset of `started`, `page`, `completed`, `failed`, `secret` 16-256 characters). A batch scrape robot's `robot.run()` result has the same documents in `result.batch_scrape_data` (`{"data", "errors", "robotsBlocked"}`).

Webhook deliveries (`batch_scrape.started`, `.page`, `.completed`, `.failed`) are signed with `X-Maxun-Signature: sha256=<hex>`, an HMAC-SHA256 of the raw body keyed by the webhook `secret` (or your API key when no secret is set). Check it against the raw body, before parsing:

```python
from maxun import verify_webhook_signature

@app.post("/hooks/maxun")
async def maxun_hook(request: Request):
    body = await request.body()
    if not verify_webhook_signature(body, request.headers.get("X-Maxun-Signature"), HOOK_SECRET):
        raise HTTPException(status_code=401)
    event = json.loads(body)
    print(event["type"], event["id"])
```

## Page metadata

Scrape results have `result.metadata`, and every crawl page and scraped search result has `page["metadata"]`, with what the browser saw: `{"statusCode", "finalUrl", "title", "description", "language"}` (all but `finalUrl` may be `None`). A page that answers with HTTP 400 or higher keeps whatever content it returned and adds a notice with `stopReason` `"http_error"`.

```python
result = await robot.run()
for page in result.crawl_data:
    print(page["metadata"]["finalUrl"], page["metadata"]["statusCode"])
```

## JSON format

Maxun Cloud only. Add `"json"` to `formats` and say what to extract in `json_options`: a `prompt`, a JSON `schema`, or both. Works for scrape, crawl and search (`mode="scrape"`) robots.

```python
schema = {
    "type": "object",
    "properties": {
        "plans": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "monthly_price": {"type": "number"}}}},
    },
}
robot = await maxun.scrape(
    "Pricing", "https://example.com/pricing", formats=["markdown", "json"],
    json_options={"prompt": "Every plan with its monthly price", "schema": schema},
)
result = await robot.run()
print(result.json)   # {"plans": [{"name": "Pro", "monthly_price": 29}, ...]}, or None if extraction failed

docs = await maxun.crawl("Docs", "https://docs.example.com", limit=20, formats=["markdown", "json"],
                         json_options={"prompt": "Page title, author and last-updated date"})
for page in (await docs.run()).crawl_data:
    print(page["url"], page.get("json"), page.get("warning"))
```

- `prompt` is at most 5,000 characters. `schema` must have `"type": "object"` at the top level and follows the same subset as below (at most 32 KB). With only a prompt, Maxun infers one schema per run, so every page returns the same keys.
- `schema` may also be a pydantic model class. It is converted with `model_json_schema()`: `$ref`s are inlined, `Optional` fields become `"type": [..., "null"]`, and keywords the server does not accept (`default`, `minLength`, ...) are dropped.
- `"json"` needs `json_options`, and `json_options` needs `"json"` in `formats`; both are checked before anything is sent. A discover search cannot use `"json"`.
- When extraction fails on a page, its `json` is `None`, crawl and search pages get a `warning`, and `notices` has a `json_extraction_failed` entry.
- Override the options for one run with `robot.run(json_options=...)`, or change a scrape robot's with `robot.set_json_options(...)`.
- Each page with a `json` result costs 4 credits on top of the page (5 for an HTML page). Crawl and search pages report what they cost in `page["metadata"]["creditsUsed"]`.

## PDF parsing

Maxun Cloud only. When a scraped URL turns out to be a PDF (by URL, Content-Type or a download), Maxun downloads and parses it into the requested formats (`markdown`, `html`, `text`, `links`, `summary`, `json`) instead of skipping it. Two page options control it:

```python
await maxun.scrape("Report", "https://example.com/annual-report.pdf", formats=["markdown", "json"],
                   json_options={"prompt": "Company, fiscal year and revenue"},
                   page_options={"max_pdf_pages": 20})       # 1-500, default 50
await maxun.crawl("Papers", "https://example.com/papers",
                  page_options={"parse_pdf": True})          # crawls skip PDFs unless you turn this on
```

- `parse_pdf` is on by default for scrape and search, and off by default for crawls (so existing crawls do not start billing linked PDFs). `parse_pdf=False` skips PDFs (`errorCode` `"NOT_A_PAGE"`).
- Parsed PDFs add `contentType` (`"application/pdf"`), `numPages` (pages parsed), `totalPages` (only when the document had more than `max_pdf_pages`) and `pdfOcr` (scanned PDFs read with OCR) to `metadata`. A cut-off PDF also gets a `pdf_truncated` notice.
- A parsed PDF costs 1 credit per parsed page instead of 1 for the URL, plus 4 for `json` (per document, not per page).
- A PDF that cannot be parsed has an `errorCode` on its crawl or search page (a failed scrape run says why): `PDF_TOO_LARGE` (over 20 MB), `PDF_DOWNLOAD_FAILED`, `URL_NOT_ALLOWED`, `NOT_A_PDF`, `PDF_PARSE_FAILED` or `PDF_ENCRYPTED`.

## JSON Schema extraction

Maxun Cloud only. Give prompt and document extraction a JSON Schema (a dict) to get data in exactly that shape, keys kept as written, instead of a schema inferred from the prompt. Every run's output is checked against it.

```python
schema = {
    "type": "object",
    "properties": {"name": {"type": "string"}, "unit_price": {"type": "number"}},
    "required": ["name", "unit_price"],
}
robot = await maxun.extract("Products", "https://example.com/shop", prompt="All products", schema=schema)
robot = await maxun.documents.extract("Invoice", "invoice.pdf", "Totals", schema=schema)  # root must be an object
```

The server accepts a draft-07 subset: `type`, `properties`, `items`, `required`, `enum`, `description`, `title`, `format`, `additionalProperties` (boolean) and `$schema`. `$ref`, `oneOf`/`anyOf`/`allOf` and conditionals are rejected with a `ValidationError`, as are schemas over 32 KB, deeper than 6 levels or with more than 200 properties.

## Truncated runs

Every result has `is_truncated` and `notices`. `is_truncated` is `True` when a list, crawl or search step stopped before the source ran out for a reason other than your own limit (for example a time limit). `notices` says why each step stopped:

```python
result = await robot.run()
if result.is_truncated:
    for notice in result.notices:
        print(notice["action"], notice["stopReason"], notice["itemsCollected"])
```

`stopReason` is one of `limit_reached`, `no_more_pages`, `max_iterations`, `time_limit`, `no_progress`, `error`, `page_limit_default_applied`, `http_error` (a page answered with HTTP 400 or higher), `context_truncated` (the content was too long for the model, which saw a shortened copy), or on Maxun Cloud `json_extraction_failed` or `pdf_truncated`.

They default to `False` and `[]`, and also work on stored runs (`run.is_truncated`, `run.notices`).

## Cloud-only features

Everything else in this README works on both Maxun Cloud and self-hosted Maxun (`rawHtml`, page options, crawl `allow_external_links`/`ignore_query_parameters`/`concurrency` and robots.txt handling need a self-hosted server recent enough to include them; older servers ignore them). These raise `CloudOnlyError` on a self-hosted server:

| Feature | SDK |
|---|---|
| Search country and language filters | `maxun.search(name, query, country=..., lang=...)` |
| Search concurrency | `maxun.search(name, query, mode="scrape", concurrency=...)` |
| Search monitoring | `maxun.search(name, query, monitor=True)`, `robot.set_monitoring()` on a search robot |
| Documents from a URL | `maxun.documents.extract/parse(name, "https://...")`, `robot.run(document_url=...)` |
| Replacing a robot's document | `robot.replace_document(file)` |
| Custom JSON Schema | `schema=` in `maxun.extract(...)` and `maxun.documents.extract(...)` |
| Batch scrape | `maxun.batch_scrape()`, `start_batch_scrape()`, `get_batch_scrape_status()`, `get_all_batch_scrape_data()`, `get_batch_scrape_errors()`, `cancel_batch_scrape()`, `wait_for_batch_scrape()` |
| JSON format | `formats=["json"]` and `json_options=` on scrape, crawl and search; `robot.run(json_options=...)`; `robot.set_json_options(...)` |
| PDF parsing options | `parse_pdf` and `max_pdf_pages` in `page_options` |

Some results are only filled in by Maxun Cloud and stay empty on self-hosted servers: `notices`/`is_truncated`, run error codes, `result.metadata` and `page["metadata"]`, and `result.crawl_changes` (per-page changes of monitored crawl and search robots; crawl `changed_pages` is computed by the SDK when the server does not compare crawls). Maxun Cloud does not apply `smart_queries` passed to `robot.run()` (the SDK warns); set them on the robot instead.

## Errors

Every API error is a `MaxunError` with `.status_code` and `.details`. More specific errors:

| Error | When |
|---|---|
| `AuthenticationError` | The API key is missing or invalid |
| `NotFoundError` | The robot or run does not exist |
| `ConflictError` | A robot with that name already exists with different settings, or a batch scrape job to cancel already ended |
| `ValidationError` | Maxun rejected the input |
| `RunFailedError` | A run failed or was aborted; `.code` says why |
| `CloudOnlyError` | A Maxun Cloud only feature was used against a self-hosted server (nothing was sent) |

A failed run has an error code: `blocked`, `captcha`, `timeout`, `dns`, `navigation`, `http_error`, `credits`, `aborted` or `internal`. `robot.run()` raises `RunFailedError` with `.code` and `.run` (`{"runId", "status", "error": {"code", "message"}}`); stored runs have `run.error` (`{"code", "message"}`) and `run.error_code`, as does `run.result`.

```python
try:
    await robot.run()
except RunFailedError as error:
    if error.code == "timeout":
        await robot.run()  # try again
```

```python
from maxun import ConflictError, MaxunError

try:
    robot = await maxun.scrape("Pricing page", "https://example.com/pricing")
except ConflictError:
    robot = await maxun.robots.find("Pricing page")
except MaxunError as error:
    print(error.status_code, error)
```

## What's next

- [Scrape](https://docs.maxun.dev/sdk/python-sdk/sdk-scrape): turn pages into clean content
- [Extract](https://docs.maxun.dev/sdk/python-sdk/sdk-extract): pull structured data out of pages
- [Crawl](https://docs.maxun.dev/sdk/python-sdk/sdk-crawl): collect content from a whole website
- [Search](https://docs.maxun.dev/sdk/python-sdk/sdk-search): search the web
- [Document](https://docs.maxun.dev/sdk/python-sdk/sdk-document): extract data from and convert documents
- [Monitoring](https://docs.maxun.dev/sdk/python-sdk/sdk-monitoring): get notified when a page changes
- [Robot Management](https://docs.maxun.dev/sdk/python-sdk/sdk-robot): run, schedule and manage robots
