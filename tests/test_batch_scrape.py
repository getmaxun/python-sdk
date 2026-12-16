"""Batch scrape (Maxun Cloud only): request payloads, paging through ``next``,
polling to completion, errors, cancel, gating, client-side validation, run
output (``batch_scrape_data``) and the webhook signature helper."""

import hashlib
import hmac
import json

import httpx
import pytest
import respx

from maxun import (
    BatchScrape, BatchScrapeWebhook, CloudOnlyError, Config, ConflictError, Maxun, MaxunError,
    MaxunSync, ScrapePageOptions, ValidationError, verify_webhook_signature,
)
from maxun.batch_scrape import parse_batch_scrape_next

BASE = "http://localhost:8080/api/sdk"
JOB = "0b9c2f7e-8a51-4c3a-9d55-1f0e0a6b7c11"
STATUS = f"/batch/scrape/{JOB}"


def doc(index):
    url = f"https://e.com/{index}"
    return {"markdown": f"# {index}", "metadata": {
        "url": url, "sourceURL": url, "statusCode": 200, "index": index,
        "scrapedAt": "2026-12-01T00:00:00Z", "title": f"P{index}"}}


def paged_status(docs, status=lambda: "completed"):
    """A status endpoint over ``docs`` that pages like the server (absolute ``next`` on another host)."""
    def handler(request):
        params = request.url.params
        skip = int(params.get("skip", 0))
        limit_given = "limit" in params
        limit = int(params.get("limit", 100))
        data = docs[skip:skip + limit]
        next_skip = skip + len(data)
        state = status()
        body = {
            "success": True, "status": state, "total": len(docs), "completed": len(docs),
            "creditsUsed": len(docs), "expiresAt": "2026-12-31T00:00:00Z", "createdAt": "2026-12-01T00:00:00Z",
            "data": data,
        }
        if state != "scraping":
            body["completedAt"] = "2026-12-01T00:05:00Z"
        if next_skip < len(docs) or state == "scraping":
            body["next"] = (f"https://app.maxun.dev/api/sdk/batch/scrape/{JOB}?skip={next_skip}"
                            + (f"&limit={limit}" if limit_given else ""))
        return httpx.Response(200, json=body)
    return handler


def sent(route, i=-1):
    return json.loads(route.calls[i].request.content)


@pytest.fixture
def mock():
    with respx.mock(base_url=BASE, assert_all_called=False) as m:
        yield m


@pytest.fixture
async def cloud():
    # BASE is localhost (self-hosted); mark the client as Cloud, as a maxun.dev base URL would.
    async with Maxun(api_key="k", base_url=BASE) as m:
        m.client.is_cloud = True
        yield m


@pytest.fixture
async def self_hosted():
    async with Maxun(api_key="k", base_url=BASE) as m:
        yield m


# ---------- start ----------

async def test_start_sends_every_option_as_the_server_reads_it(mock, cloud):
    route = mock.post("/batch/scrape").respond(200, json={
        "success": True, "id": JOB, "url": f"https://app.maxun.dev/api/sdk/batch/scrape/{JOB}",
        "robotId": "rb1", "invalidURLs": ["nope"]})
    started = await cloud.start_batch_scrape(
        ["https://a.com", "https://b.com", "nope"],
        formats=["markdown", "rawHtml", "summary", "screenshot-visible", "screenshot-fullpage"],
        scrape_options=ScrapePageOptions(mobile=True, only_main_content=False, wait_for=500, headers={"X-A": "1"}),
        max_concurrency=4,
        respect_robots=True,
        ignore_invalid_urls=True,
        name="  Prices  ",
        webhook=BatchScrapeWebhook(url="https://hooks.e.com/x", events=["page", "completed", "page"],
                                   secret="s" * 16, metadata={"a": 1}, headers={"X-T": "t"}),
    )
    assert started == {"success": True, "id": JOB, "url": f"https://app.maxun.dev/api/sdk/batch/scrape/{JOB}",
                       "robotId": "rb1", "invalidURLs": ["nope"]}
    assert route.calls[-1].request.headers["x-api-key"] == "k"
    assert sent(route) == {
        "urls": ["https://a.com", "https://b.com", "nope"],
        "formats": ["markdown", "rawHtml", "summary", "screenshot-visible", "screenshot-fullpage"],
        "scrapeOptions": {"mobile": True, "onlyMainContent": False, "waitFor": 500, "headers": {"X-A": "1"}},
        "concurrency": 4,
        "respectRobots": True,
        "ignoreInvalidURLs": True,
        "name": "Prices",
        "webhook": {"url": "https://hooks.e.com/x", "headers": {"X-T": "t"}, "metadata": {"a": 1},
                    "events": ["page", "completed"], "secret": "s" * 16},
    }


async def test_minimal_start_and_string_webhook(mock, cloud):
    route = mock.post("/batch/scrape").respond(200, json={"success": True, "id": JOB, "url": "u", "robotId": "rb1"})
    started = await cloud.start_batch_scrape(["https://a.com"])
    assert sent(route) == {"urls": ["https://a.com"]}
    assert started["invalidURLs"] == []
    await cloud.batch.start_batch_scrape(["https://a.com"], webhook="https://hooks.e.com/x", concurrency=2,
                                         scrape_options={"blockAds": True})
    assert sent(route) == {"urls": ["https://a.com"], "scrapeOptions": {"blockAds": True}, "concurrency": 2,
                           "webhook": "https://hooks.e.com/x"}


async def test_server_errors_keep_their_fields(mock, cloud):
    route = mock.post("/batch/scrape")
    route.respond(400, json={"success": False, "error": "Unknown key(s): foo", "allowedKeys": ["urls"], "field": "urls"})
    with pytest.raises(ValidationError) as e:
        await cloud.start_batch_scrape(["https://a.com"])
    assert e.value.details["allowedKeys"] == ["urls"]
    route.respond(429, json={"success": False, "error": "Rate limit exceeded", "category": "free", "limit": 5, "retryAfter": 30})
    with pytest.raises(MaxunError) as e:
        await cloud.start_batch_scrape(["https://a.com"])
    assert e.value.status_code == 429 and e.value.details["retryAfter"] == 30
    route.respond(402, json={"success": False, "error": "Insufficient credits"})
    with pytest.raises(MaxunError, match="Insufficient credits"):
        await cloud.start_batch_scrape(["https://a.com"])


# ---------- validation ----------

@pytest.mark.parametrize("urls,options,error,message", [
    ([], {}, TypeError, "non-empty list"),
    ("https://a.com", {}, TypeError, "non-empty list"),
    ([f"https://e.com/{i}" for i in range(1001)], {}, ValueError, "at most 1000 URLs"),
    (["https://a.com"], {"concurrency": 0}, ValueError, "between 1 and 10"),
    (["https://a.com"], {"concurrency": 11}, ValueError, "between 1 and 10"),
    (["https://a.com"], {"max_concurrency": 2.5}, TypeError, "max_concurrency"),
    (["https://a.com"], {"concurrency": True}, TypeError, "concurrency"),
    (["https://a.com"], {"concurrency": 2, "max_concurrency": 3}, ValueError, "disagree"),
    (["https://a.com"], {"respect_robots": "yes"}, TypeError, "respect_robots must be True or False"),
    (["https://a.com"], {"ignore_invalid_urls": 1}, TypeError, "ignore_invalid_urls must be True or False"),
    (["https://a.com"], {"name": "x" * 201}, ValueError, "at most 200 characters"),
    (["https://a.com"], {"formats": ["pdf"]}, ValueError, "Invalid formats: pdf"),
    (["https://a.com"], {"scrape_options": {"wait_for": 999999}}, ValueError, "scrape_options.wait_for"),
    (["https://a.com"], {"scrape_options": {"bogus": True}}, ValueError, "Unknown scrape_options"),
    (["https://a.com"], {"webhook": {"events": ["page"]}}, ValueError, "webhook.url is required"),
    (["https://a.com"], {"webhook": "ftp://x"}, ValueError, r"http\(s\) URL"),
    (["https://a.com"], {"webhook": {"url": "https://h.com", "events": []}}, ValueError, "non-empty subset of: started, page, completed, failed"),
    (["https://a.com"], {"webhook": {"url": "https://h.com", "events": ["run_completed"]}}, ValueError, "non-empty subset"),
    (["https://a.com"], {"webhook": {"url": "https://h.com", "events": "page"}}, ValueError, "non-empty subset"),
    (["https://a.com"], {"webhook": {"url": "https://h.com", "secret": "short"}}, ValueError, "16 to 256 characters"),
    (["https://a.com"], {"webhook": {"url": "https://h.com", "secret": "x" * 257}}, ValueError, "16 to 256 characters"),
    (["https://a.com"], {"webhook": {"url": "https://h.com", "metadata": {"big": "x" * 10001}}}, ValueError, "too large"),
    (["https://a.com"], {"webhook": {"url": "https://h.com", "metadata": [1]}}, TypeError, "metadata must be a dict"),
    (["https://a.com"], {"webhook": {"url": "https://h.com", "headers": {"X-Maxun-Signature": "x"}}}, ValueError, "cannot set X-Maxun-Signature"),
    (["https://a.com"], {"webhook": {"url": "https://h.com", "retries": 3}}, ValueError, r"unknown key\(s\): retries"),
    (["https://a.com"], {"webhook": 42}, TypeError, "URL string"),
])
async def test_validation_fails_before_sending(mock, cloud, urls, options, error, message):
    route = mock.post("/batch/scrape").respond(200, json={"id": JOB})
    with pytest.raises(error, match=message):
        await cloud.start_batch_scrape(urls, **options)
    assert not route.called


async def test_1000_unique_urls_and_matching_alias_are_fine(mock, cloud):
    route = mock.post("/batch/scrape").respond(200, json={"success": True, "id": JOB, "url": "u", "robotId": "r"})
    urls = [f"https://e.com/{i}" for i in range(1000)] + ["https://e.com/0"]
    await cloud.start_batch_scrape(urls, concurrency=10, max_concurrency=10)
    assert sent(route)["concurrency"] == 10


async def test_unknown_keyword_is_a_type_error(cloud):
    with pytest.raises(TypeError):
        await cloud.start_batch_scrape(["https://a.com"], limit=5)


async def test_paging_and_wait_options_are_checked(mock, cloud):
    route = mock.get(STATUS).respond(200, json={})
    with pytest.raises(ValueError, match="limit must be"):
        await cloud.get_batch_scrape_status(JOB, limit=0)
    with pytest.raises(ValueError, match="limit must be"):
        await cloud.get_batch_scrape_status(JOB, limit=1001)
    with pytest.raises(ValueError, match="skip must be"):
        await cloud.get_batch_scrape_status(JOB, skip=-1)
    with pytest.raises(TypeError, match="needs the job id"):
        await cloud.get_batch_scrape_status("")
    with pytest.raises(ValueError, match="poll_interval"):
        await cloud.batch_scrape(["https://a.com"], poll_interval=0)
    assert not route.called


# ---------- status, paging, errors ----------

async def test_status_sends_skip_and_limit(mock, cloud):
    route = mock.get(STATUS).mock(side_effect=paged_status([doc(i) for i in range(5)]))
    page = await cloud.get_batch_scrape_status(JOB, skip=1, limit=2)
    params = route.calls[-1].request.url.params
    assert (params["skip"], params["limit"]) == ("1", "2")
    assert [d["metadata"]["index"] for d in page["data"]] == [1, 2]
    assert page["status"] == "completed" and page["creditsUsed"] == 5
    assert "skip=3&limit=2" in page["next"]


async def test_get_all_follows_next_on_our_own_base_url(mock, cloud):
    route = mock.get(STATUS).mock(side_effect=paged_status([doc(i) for i in range(7)]))
    job = await cloud.get_all_batch_scrape_data(JOB, limit=3)
    assert [d["metadata"]["index"] for d in job["data"]] == list(range(7))
    assert job["id"] == JOB and job["status"] == "completed" and "next" not in job
    assert [(c.request.url.params.get("skip"), c.request.url.params.get("limit")) for c in route.calls] == [
        (None, "3"), ("3", "3"), ("6", "3")]
    assert all(c.request.url.host == "localhost" for c in route.calls)


async def test_get_all_stops_at_the_last_document_of_a_running_job(mock, cloud):
    route = mock.get(STATUS).mock(side_effect=paged_status([doc(0), doc(1)], status=lambda: "scraping"))
    job = await cloud.get_all_batch_scrape_data(JOB)
    assert job["status"] == "scraping" and len(job["data"]) == 2
    assert route.call_count == 2


def test_parse_next():
    assert parse_batch_scrape_next(f"https://h/api/sdk/batch/scrape/{JOB}?skip=100") == {"skip": 100}
    assert parse_batch_scrape_next("https://h/x?skip=5&limit=10") == {"skip": 5, "limit": 10}
    assert parse_batch_scrape_next("https://h/x") is None


async def test_errors_and_missing_job(mock, cloud):
    errors = [{"index": 2, "url": "https://e.com/2", "error": "Timeout", "errorCode": "timeout",
               "statusCode": None, "timestamp": None, "timedOut": True}]
    mock.get(f"{STATUS}/errors").respond(200, json={"success": True, "errors": errors, "robotsBlocked": ["https://e.com/p"]})
    assert await cloud.get_batch_scrape_errors(JOB) == {"success": True, "errors": errors, "robotsBlocked": ["https://e.com/p"]}
    mock.get("/batch/scrape/nope").respond(404, json={"success": False, "error": "Batch scrape job not found"})
    with pytest.raises(MaxunError, match="Batch scrape job not found"):
        await cloud.get_batch_scrape_status("nope")


# ---------- cancel ----------

async def test_cancel_and_conflict(mock, cloud):
    route = mock.delete(STATUS)
    route.respond(200, json={"success": True, "status": "cancelled"})
    assert await cloud.cancel_batch_scrape(JOB) == {"success": True, "status": "cancelled"}
    route.respond(409, json={"success": False, "error": "Batch scrape already completed", "status": "completed"})
    with pytest.raises(ConflictError) as e:
        await cloud.cancel_batch_scrape(JOB)
    assert e.value.details["status"] == "completed"


# ---------- batch_scrape (start + poll) ----------

async def test_batch_scrape_polls_until_completed(mock, cloud):
    docs = [doc(i) for i in range(3)]
    polls = {"n": 0}
    mock.post("/batch/scrape").respond(200, json={"success": True, "id": JOB, "url": "u", "robotId": "rb1", "invalidURLs": ["bad"]})
    status = paged_status(docs, status=lambda: "completed" if polls["n"] >= 3 else "scraping")

    def handler(request):
        if request.url.params.get("limit") == "1":
            polls["n"] += 1
        return status(request)

    mock.get(STATUS).mock(side_effect=handler)
    job = await cloud.batch_scrape(["https://e.com/0", "https://e.com/1", "https://e.com/2", "bad"],
                                   formats=["markdown"], poll_interval=0.01)
    assert polls["n"] == 3
    assert job["status"] == "completed" and job["id"] == JOB
    assert job["robotId"] == "rb1" and job["invalidURLs"] == ["bad"]
    assert [d["markdown"] for d in job["data"]] == ["# 0", "# 1", "# 2"]


@pytest.mark.parametrize("state", ["failed", "cancelled"])
async def test_failed_and_cancelled_end_the_wait(mock, cloud, state):
    mock.post("/batch/scrape").respond(200, json={"success": True, "id": JOB, "url": "u", "robotId": "rb1"})
    mock.get(STATUS).mock(side_effect=paged_status([doc(0)], status=lambda: state))
    job = await cloud.batch_scrape(["https://e.com/0"], poll_interval=0.01)
    assert job["status"] == state and len(job["data"]) == 1


async def test_timeout_leaves_the_job_running(mock, cloud):
    mock.post("/batch/scrape").respond(200, json={"success": True, "id": JOB, "url": "u", "robotId": "rb1"})
    mock.get(STATUS).mock(side_effect=paged_status([], status=lambda: "scraping"))
    cancel = mock.delete(STATUS).respond(200, json={})
    with pytest.raises(MaxunError, match="did not finish within 0.03s") as e:
        await cloud.batch_scrape(["https://e.com/0"], poll_interval=0.01, timeout=0.03)
    assert e.value.details["id"] == JOB
    assert not cancel.called


def test_sync_client_blocks(monkeypatch):
    with respx.mock(base_url=BASE, assert_all_called=False) as mock:
        mock.post("/batch/scrape").respond(200, json={"success": True, "id": JOB, "url": "u", "robotId": "rb1"})
        mock.get(STATUS).mock(side_effect=paged_status([doc(0), doc(1)]))
        mock.delete(STATUS).respond(200, json={"success": True, "status": "cancelled"})
        with MaxunSync(api_key="k", base_url=BASE) as maxun:
            maxun._async.client.is_cloud = True
            job = maxun.batch_scrape(["https://e.com/0", "https://e.com/1"], poll_interval=0.01)
            assert len(job["data"]) == 2
            assert maxun.get_batch_scrape_status(JOB)["status"] == "completed"
            assert maxun.batch.cancel_batch_scrape(JOB)["status"] == "cancelled"
        with MaxunSync(api_key="k", base_url=BASE) as maxun:
            with pytest.raises(CloudOnlyError):
                maxun.start_batch_scrape(["https://a.com"])


# ---------- gating ----------

def _is_batch_cloud_only(error):
    return isinstance(error.value, CloudOnlyError) and error.value.feature == "Batch scrape"


async def test_every_batch_method_is_cloud_only(mock, self_hosted):
    calls = [
        lambda: self_hosted.start_batch_scrape(["https://a.com"]),
        lambda: self_hosted.start_batch_scrape([]),  # gating comes before validation
        lambda: self_hosted.batch_scrape(["https://a.com"]),
        lambda: self_hosted.get_batch_scrape_status(JOB),
        lambda: self_hosted.get_all_batch_scrape_data(JOB),
        lambda: self_hosted.get_batch_scrape_errors(JOB),
        lambda: self_hosted.cancel_batch_scrape(JOB),
        lambda: self_hosted.wait_for_batch_scrape(JOB),
        lambda: self_hosted.batch.batch_scrape(["https://a.com"]),
        lambda: self_hosted.client.batch_scrape_request("GET", f"batch/scrape/{JOB}"),
    ]
    for call in calls:
        with pytest.raises(CloudOnlyError) as error:
            await call()
        assert _is_batch_cloud_only(error)
    async with BatchScrape(Config(api_key="k", base_url=BASE)) as standalone:
        with pytest.raises(CloudOnlyError):
            await standalone.start_batch_scrape(["https://a.com"])
    assert not mock.calls


async def test_default_base_url_is_cloud(monkeypatch):
    monkeypatch.delenv("MAXUN_BASE_URL", raising=False)
    async with BatchScrape(Config(api_key="k")) as standalone:
        assert standalone.client.is_cloud is True


# ---------- batch scrape robot runs ----------

def robot_record(robot_id, type_):
    return {"id": "db-" + robot_id, "recording_meta": {"id": robot_id, "name": "Robot", "type": type_},
            "recording": {"workflow": []}, "webhooks": None, "schedule": None}


RUN = {"runId": "run1", "status": "success", "hasChanges": False, "changedFormats": [],
       "data": {"textData": {}, "listData": [], "crawlData": [], "searchData": {}}, "screenshots": []}


async def test_run_result_batch_scrape_data(mock, cloud):
    data = {"data": [doc(0)], "errors": [{"index": 1, "url": "https://e.com/1", "error": "HTTP 500",
                                          "errorCode": "http_error", "statusCode": 500, "timestamp": None}],
            "robotsBlocked": ["https://e.com/2"]}
    mock.get("/robots/b1").respond(200, json={"data": robot_record("b1", "batch-scrape")})
    mock.post("/robots/b1/execute").respond(200, json={"data": {**RUN, "data": {**RUN["data"], "batchScrapeData": data}}})
    robot = await cloud.robots.get("b1")
    assert robot.type == "batch-scrape"
    result = await robot.run()
    assert result.batch_scrape_data == data
    assert result["batchScrapeData"] == data


async def test_other_runs_have_no_batch_scrape_data(mock, cloud):
    mock.get("/robots/r1").respond(200, json={"data": robot_record("r1", "scrape")})
    mock.post("/robots/r1/execute").respond(200, json={"data": {**RUN, "data": {**RUN["data"], "markdown": "# Hi"}}})
    mock.get("/robots/r1/runs/run1").respond(200, json={"data": {"runId": "run1", "status": "success", "serializableOutput": {}}})
    result = await (await cloud.robots.get("r1")).run()
    assert result.batch_scrape_data is None
    assert "batchScrapeData" not in result


# ---------- webhook signatures ----------

SECRET = "whsec_0123456789abcdef"
BODY = json.dumps({"success": True, "type": "batch_scrape.page", "id": JOB, "webhookId": "w",
                   "data": [doc(0)], "error": None, "metadata": None})


def sign(raw, key=SECRET):
    raw = raw.encode() if isinstance(raw, str) else raw
    return "sha256=" + hmac.new(key.encode(), raw, hashlib.sha256).hexdigest()


def test_signature_accepts_the_right_signature():
    assert verify_webhook_signature(BODY, sign(BODY), SECRET) is True
    assert verify_webhook_signature(BODY.encode(), sign(BODY), SECRET) is True
    assert verify_webhook_signature(bytearray(BODY.encode()), sign(BODY), SECRET) is True
    assert verify_webhook_signature(BODY, "sha256=" + sign(BODY)[7:].upper(), SECRET) is True
    assert verify_webhook_signature(BODY, f"  {sign(BODY)} ", SECRET) is True


def test_signature_rejects_wrong_key_changed_body_and_bad_headers():
    assert verify_webhook_signature(BODY, sign(BODY, "another-secret-value"), SECRET) is False
    assert verify_webhook_signature(BODY + " ", sign(BODY), SECRET) is False
    assert verify_webhook_signature(BODY, sign(BODY)[7:], SECRET) is False
    assert verify_webhook_signature(BODY, "sha256=abc", SECRET) is False
    assert verify_webhook_signature(BODY, None, SECRET) is False
    assert verify_webhook_signature(BODY, "", SECRET) is False


def test_signature_refuses_parsed_json_and_empty_secret():
    with pytest.raises(TypeError, match="raw request body"):
        verify_webhook_signature(json.loads(BODY), sign(BODY), SECRET)
    with pytest.raises(TypeError, match="secret"):
        verify_webhook_signature(BODY, sign(BODY), "")


# ---------- json format and PDF options ----------

async def test_json_and_pdf_options_are_sent(mock, cloud):
    route = mock.post("/batch/scrape").respond(200, json={"success": True, "id": JOB, "url": "u", "robotId": "rb1"})
    schema = {"type": "object", "properties": {"title": {"type": "string"}}}
    await cloud.start_batch_scrape(
        ["https://a.com/r.pdf"], formats=["markdown", "json"],
        json_options={"prompt": "  Title  ", "schema": schema},
        scrape_options={"parse_pdf": True, "max_pdf_pages": 10},
    )
    assert sent(route) == {
        "urls": ["https://a.com/r.pdf"], "formats": ["markdown", "json"],
        "jsonOptions": {"prompt": "Title", "schema": schema},
        "scrapeOptions": {"parsePdf": True, "maxPdfPages": 10},
    }
    await cloud.start_batch_scrape(["https://a.com"], scrape_options=ScrapePageOptions(parse_pdf=False))
    assert sent(route)["scrapeOptions"] == {"parsePdf": False}


async def test_pydantic_schema_is_converted(mock, cloud):
    pydantic = pytest.importorskip("pydantic")

    class Product(pydantic.BaseModel):
        name: str
        price: float

    route = mock.post("/batch/scrape").respond(200, json={"success": True, "id": JOB, "url": "u", "robotId": "rb1"})
    await cloud.start_batch_scrape(["https://a.com"], formats=["json"], json_options={"schema": Product})
    schema = sent(route)["jsonOptions"]["schema"]
    assert schema["type"] == "object" and set(schema["properties"]) == {"name", "price"}


@pytest.mark.parametrize("kwargs, pattern", [
    ({"formats": ["json"]}, "needs json_options"),
    ({"formats": ["markdown"], "json_options": {"prompt": "x"}}, "only applies with the \"json\" format"),
    ({"formats": ["json"], "json_options": {}}, "prompt"),
    ({"formats": ["json"], "json_options": {"prompt": "x" * 5001}}, "5000"),
    ({"formats": [{"type": "json"}]}, "json"),
    ({"scrape_options": {"max_pdf_pages": 501}}, "max_pdf_pages"),
    ({"scrape_options": {"parse_pdf": "yes"}}, "parse_pdf"),
])
async def test_json_and_pdf_refusals_send_nothing(mock, cloud, kwargs, pattern):
    route = mock.post("/batch/scrape").respond(200, json={"success": True, "id": JOB, "url": "u", "robotId": "rb1"})
    with pytest.raises((TypeError, ValueError), match=pattern):
        await cloud.start_batch_scrape(["https://a.com"], **kwargs)
    assert not route.called


async def test_documents_and_errors_carry_json_and_pdf_fields(mock, cloud):
    pdf_doc = {
        "json": {"title": "Annual report"}, "warning": "PDF truncated: parsed 2 of 9 pages", "markdown": "# r",
        "metadata": {"url": "https://e.com/r.pdf", "sourceURL": "https://e.com/r.pdf", "statusCode": 200, "index": 0,
                     "scrapedAt": None, "contentType": "application/pdf", "numPages": 2, "totalPages": 9,
                     "pdfOcr": False, "creditsUsed": 6},
    }
    mock.get(STATUS).mock(side_effect=paged_status([pdf_doc]))
    job = await cloud.get_all_batch_scrape_data(JOB)
    d = job["data"][0]
    assert d["json"] == {"title": "Annual report"}
    assert d["warning"].startswith("PDF truncated")
    assert d["metadata"]["numPages"] == 2 and d["metadata"]["creditsUsed"] == 6
    mock.get(f"{STATUS}/errors").respond(200, json={"errors": [
        {"index": 1, "url": "https://e.com/x.pdf", "error": "encrypted", "errorCode": "PDF_ENCRYPTED",
         "statusCode": None, "timestamp": None}], "robotsBlocked": []})
    errs = await cloud.get_batch_scrape_errors(JOB)
    assert errs["errors"][0]["errorCode"] == "PDF_ENCRYPTED"
