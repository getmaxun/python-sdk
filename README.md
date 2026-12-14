# [Maxun Python SDK](https://docs.maxun.dev/sdk/python-sdk/sdk-overview)
> ⚠️ Please upgrade to the latest version 0.0.13 for the best experience.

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

Or start a job and check on it yourself:

```python
started = await maxun.start_batch_scrape(urls, formats=["markdown"])
job_id = started["id"]                                            # started["invalidURLs"] lists dropped URLs
page = await maxun.get_batch_scrape_status(job_id, skip=0, limit=100)  # one page; page["next"] is the next one
everything = await maxun.get_all_batch_scrape_data(job_id)       # follows next for you
failed = await maxun.get_batch_scrape_errors(job_id)             # {"errors": [...], "robotsBlocked": [...]}
await maxun.cancel_batch_scrape(job_id)                          # ConflictError if it already ended
```

`MaxunSync` has the same methods without `await`, and `maxun.batch` (or `BatchScrape(Config(...))` on its own) has them too. `status` is `scraping`, `completed`, `failed` or `cancelled`. Each document has the requested formats (`markdown`, `html`, `rawHtml`, `text`, `links`, `summary`, `screenshot`, `screenshotFullPage`) and `metadata` (`url`, `sourceURL`, `statusCode`, `index`, `scrapedAt`, `title`, ...). A page is billed 1 credit only when it loaded; errors, skipped and robots.txt URLs, HTTP errors and bot walls are free. The SDK checks the request before sending it (at most 1000 unique URLs, `concurrency` 1-10, webhook `events` a subset of `started`, `page`, `completed`, `failed`, `secret` 16-256 characters). A batch scrape robot's `robot.run()` result has the same documents in `result.batch_scrape_data` (`{"data", "errors", "robotsBlocked"}`).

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

`stopReason` is one of `limit_reached`, `no_more_pages`, `max_iterations`, `time_limit`, `no_progress`, `error`, `page_limit_default_applied`, `http_error` (a page answered with HTTP 400 or higher) or `context_truncated` (the content was too long for the model, which saw a shortened copy).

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
