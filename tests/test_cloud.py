"""Maxun Cloud detection and cloud-only gating.

On a self-hosted server every cloud-only feature raises CloudOnlyError before
any request is sent; on Maxun Cloud the same calls go through. Also checks the
Cloud response fields (crawlChanges, scrape page metadata) and the crawl/search
format payload.
"""

import json
import warnings

import pytest
import respx

from maxun import Client, CloudOnlyError, Config, Maxun, MaxunError, is_cloud_url

BASE = "http://localhost:8080/api/sdk"
SCHEMA = {"type": "object", "properties": {"price": {"type": "number"}}}


def robot_record(robot_id="r1", type_="scrape", **meta):
    return {
        "id": "db-" + robot_id,
        "recording_meta": {"id": robot_id, "name": "Robot", "type": type_, **meta},
        "recording": {"workflow": []},
        "webhooks": None,
        "schedule": None,
    }


RUN_RESULT = {
    "runId": "run1", "status": "success", "hasChanges": False, "changedFormats": [],
    "data": {"textData": {}, "listData": [], "crawlData": [], "searchData": {}, "markdown": "# Hi"},
    "screenshots": [],
}


def body(route, i=-1):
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


# ---------- detection ----------

def test_default_and_maxun_dev_hosts_are_cloud(monkeypatch):
    monkeypatch.delenv("MAXUN_BASE_URL", raising=False)
    assert is_cloud_url(Config(api_key="k").base_url) is True
    assert is_cloud_url("https://eu.maxun.dev/api/sdk") is True
    assert is_cloud_url("http://localhost:8080/api/sdk") is False
    assert is_cloud_url("https://maxun.dev.evil.com/api/sdk") is False
    assert is_cloud_url("not a url") is False


async def test_base_url_decides():
    client = Client(Config(api_key="k", base_url=BASE))
    assert client.is_cloud is False
    assert repr(client) == f"Client(base_url={BASE + '/'!r})"
    await client.close()
    cloud_client = Client(Config(api_key="k", base_url="https://app.maxun.dev/api/sdk/"))
    assert cloud_client.is_cloud is True
    await cloud_client.close()


# ---------- cloud-only features on a self-hosted server ----------

async def test_search_cloud_only_options(mock, self_hosted):
    route = mock.post("search").respond(201, json={"data": robot_record("s1", "search")})
    for kwargs, feature in (
        ({"country": "us"}, "country"),
        ({"lang": "en"}, "language"),
        ({"mode": "scrape", "concurrency": 2}, "concurrency"),
        ({"monitor": True}, "Search monitoring"),
    ):
        with pytest.raises(CloudOnlyError) as info:
            await self_hosted.search("N", "q", **kwargs)
        assert feature in info.value.feature
        assert isinstance(info.value, MaxunError) and "Maxun Cloud only" in str(info.value)
    with pytest.raises(CloudOnlyError):
        await self_hosted.search.create("N", {"query": "q", "filters": {"country": "de"}})
    mock.get("robots/s1").respond(json={"data": robot_record("s1", "search")})
    put = mock.put("robots/s1").respond(json={"data": robot_record("s1", "search")})
    with pytest.raises(CloudOnlyError, match="Search monitoring"):
        await (await self_hosted.robots.get("s1")).set_monitoring(True)
    assert not route.called and not put.called


async def test_documents_from_url_and_replace(mock, self_hosted):
    doc = mock.post("robots/document").respond(201, json={"data": robot_record("d1", "doc-extract")})
    parse = mock.post("robots/document-parse").respond(201, json={"data": robot_record("d1", "doc-parse")})
    with pytest.raises(CloudOnlyError, match="Documents from a URL"):
        await self_hosted.documents.extract("D", "https://e.com/a.pdf", "totals")
    with pytest.raises(CloudOnlyError, match="Documents from a URL"):
        await self_hosted.documents.parse("D", "https://e.com/a.pdf")
    mock.get("robots/d1").respond(json={"data": robot_record("d1", "doc-extract")})
    execute = mock.post("robots/d1/execute").respond(json={"data": RUN_RESULT})
    replace = mock.put("robots/d1/document").respond(json={"message": "ok"})
    robot = await self_hosted.robots.get("d1")
    with pytest.raises(CloudOnlyError, match="document_url"):
        await robot.run(document_url="https://e.com/b.pdf")
    with pytest.raises(CloudOnlyError, match="replace_document"):
        await robot.replace_document(b"%PDF", file_name="a.pdf")
    assert not (doc.called or parse.called or execute.called or replace.called)


async def test_json_schema(mock, self_hosted):
    llm = mock.post("extract/llm").respond(201, json={"data": robot_record()})
    doc = mock.post("robots/document").respond(201, json={"data": robot_record("d1", "doc-extract")})
    with pytest.raises(CloudOnlyError, match="JSON Schema"):
        await self_hosted.extract("P", "https://e.com", prompt="prices", schema=SCHEMA)
    with pytest.raises(CloudOnlyError, match="JSON Schema"):
        await self_hosted.documents.extract("D", b"%PDF", "totals", file_name="a.pdf", schema=SCHEMA)
    assert not llm.called and not doc.called


async def test_shared_features_are_not_gated(mock, self_hosted):
    crawl = mock.post("crawl").respond(201, json={"data": robot_record("c1", "crawl")})
    search = mock.post("search").respond(201, json={"data": robot_record("s1", "search")})
    scrape = mock.post("robots").respond(201, json={"data": robot_record("r1", "scrape")})
    await self_hosted.crawl(
        "Docs", "https://e.com", formats=["rawHtml"], allow_external_links=True,
        ignore_query_parameters=True, concurrency=4, page_options={"block_ads": True},
    )
    sent = body(crawl)
    assert sent["crawlConfig"]["concurrency"] == 4 and sent["crawlConfig"]["allowExternalLinks"] is True
    assert sent["crawlConfig"]["scrapeOptions"] == {"blockAds": True}
    await self_hosted.search("S", "q", mode="scrape", time_range="week", page_options={"wait_for": 100})
    assert body(search)["searchConfig"]["filters"] == {"timeRange": "week"}
    await self_hosted.scrape("Page", "https://e.com", formats=["rawHtml"], page_options={"mobile": True})
    assert body(scrape)["meta"]["scrapeOptions"] == {"mobile": True}


# ---------- cloud-only features on Maxun Cloud ----------

async def test_cloud_search_sends_cloud_only_fields(mock, cloud):
    route = mock.post("search").respond(201, json={"data": robot_record("s1", "search", compareRuns=True)})
    robot = await cloud.search("N", "q", mode="scrape", country="US", lang="en", concurrency=2, monitor=True)
    sent = body(route)
    assert sent["searchConfig"]["filters"] == {"country": "us", "lang": "en"}
    assert sent["searchConfig"]["concurrency"] == 2
    assert sent["compareRuns"] is True
    assert robot.is_monitoring


async def test_cloud_documents_and_document_url_runs(mock, cloud):
    route = mock.post("robots/document").respond(201, json={"data": robot_record("d1", "doc-extract")})
    await cloud.documents.extract("D", "https://e.com/a.pdf", "totals", schema={"type": "object"})
    content = route.calls[-1].request.content.decode()
    assert 'name="documentUrl"' in content and '{"type": "object"}' in content
    mock.get("robots/d1").respond(json={"data": robot_record("d1", "doc-extract")})
    execute = mock.post("robots/d1/execute").respond(json={"data": RUN_RESULT})
    mock.get("robots/d1/runs/run1").respond(json={"data": {"runId": "run1", "serializableOutput": {}}})
    robot = await cloud.robots.get("d1")
    await robot.run(document_url=" https://e.com/b.pdf ")
    assert body(execute) == {"documentUrl": "https://e.com/b.pdf"}
    with pytest.raises(ValueError, match="public http"):
        await robot.run(document_url="file:///etc/passwd")


async def test_cloud_warns_about_run_time_smart_queries(mock, cloud, self_hosted):
    mock.get("robots/r1").respond(json={"data": robot_record("r1", "scrape", formats=["markdown"])})
    execute = mock.post("robots/r1/execute").respond(
        json={"data": {**RUN_RESULT, "data": {**RUN_RESULT["data"], "metadata": []}}}
    )
    with pytest.warns(UserWarning, match="does not apply smart_queries"):
        await (await cloud.robots.get("r1")).run(smart_queries="price?")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        await (await self_hosted.robots.get("r1")).run(smart_queries="price?")
    assert body(execute)["promptInstructions"] == "price?"


# ---------- Cloud response fields ----------

async def test_crawl_changes_become_changed_pages(mock, cloud):
    changes = [
        {"group": "Crawl", "url": "https://e.com/new", "status": "added", "changedFields": []},
        {"group": "Crawl", "url": "https://e.com/old", "status": "removed", "changedFields": []},
        {"group": "Crawl", "url": "https://e.com/", "status": "modified", "changedFields": ["markdown"]},
    ]
    mock.get("robots/c1").respond(json={"data": robot_record("c1", "crawl", compareRuns=True)})
    mock.post("robots/c1/execute").respond(
        json={"data": {**RUN_RESULT, "hasChanges": True, "changedFormats": ["crawl-pages"], "crawlChanges": changes}}
    )
    runs = mock.get("robots/c1/runs").respond(json={"data": []})
    result = await (await cloud.robots.get("c1")).run()
    assert result.changed_pages == {"added": ["https://e.com/new"], "removed": ["https://e.com/old"], "changed": ["https://e.com/"]}
    assert result.crawl_changes == changes
    assert not runs.called


async def test_scrape_run_reads_page_metadata_from_stored_run(mock, cloud):
    metadata = {"statusCode": 200, "finalUrl": "https://e.com/", "title": "E", "description": None, "language": "en"}
    mock.get("robots/r1").respond(json={"data": robot_record("r1", "scrape", formats=["markdown"])})
    mock.post("robots/r1/execute").respond(json={"data": RUN_RESULT})
    mock.get("robots/r1/runs/run1").respond(
        json={"data": {"runId": "run1", "status": "success", "serializableOutput": {"scrape": {"metadata": [metadata]}}}}
    )
    result = await (await cloud.robots.get("r1")).run()
    assert result.metadata == metadata


async def test_formats_go_in_output_formats(mock, cloud):
    crawl = mock.post("crawl").respond(201, json={"data": robot_record("c1", "crawl")})
    search = mock.post("search").respond(201, json={"data": robot_record("s1", "search")})
    await cloud.crawl("Docs", "https://e.com", formats=["markdown", "rawHtml"])
    assert body(crawl)["crawlConfig"]["outputFormats"] == ["markdown", "rawHtml"]
    with pytest.warns(UserWarning):
        await cloud.search("D", "q", formats=["html"])
    assert body(search)["searchConfig"]["mode"] == "discover"
    assert "outputFormats" not in body(search)["searchConfig"]
    await cloud.search("S", "q", mode="scrape")
    assert body(search)["searchConfig"]["outputFormats"] == ["markdown"]
    assert body(search)["formats"] == ["markdown"]


# ---------- one-time runs (save_as_job) ----------


async def test_save_as_job_sent_only_when_given(mock, cloud):
    robots = mock.post("robots").respond(201, json={"data": robot_record("r1", "scrape", ephemeral=True)})
    crawl = mock.post("crawl").respond(201, json={"data": robot_record("c1", "crawl")})
    search = mock.post("search").respond(201, json={"data": robot_record("s1", "search")})
    llm = mock.post("extract/llm").respond(json={"data": {"robotId": "a1"}})
    mock.get("robots/a1").respond(json={"data": robot_record("a1", "extract")})
    doc = mock.post("robots/document").respond(201, json={"data": robot_record("d1", "doc-extract")})

    one_time = await cloud.scrape("Home", "https://e.com")
    assert "saveAsJob" not in body(robots) and "saveAsJob" not in body(robots)["meta"]
    assert one_time.is_saved is False

    await cloud.scrape("Home", "https://e.com", save_as_job=True)
    assert body(robots)["saveAsJob"] is True
    await cloud.crawl("Docs", "https://e.com", save_as_job=True)
    assert body(crawl)["saveAsJob"] is True
    await cloud.search("News", "q", save_as_job=False)
    assert body(search)["saveAsJob"] is False
    await cloud.extract("Agent", "https://e.com", prompt="Product names and prices", save_as_job=True)
    assert body(llm)["saveAsJob"] is True
    await cloud.extract("Builder", "https://e.com", save_as_job=True).capture_text({"title": "h1"}).build()
    assert body(robots)["saveAsJob"] is True
    await cloud.documents.extract("Invoice", b"%PDF", "Total", file_name="a.pdf", save_as_job=True)
    assert b'name="saveAsJob"\r\n\r\ntrue' in doc.calls[-1].request.content


async def test_robot_save_as_job(mock, cloud):
    mock.get("robots/r1").respond(json={"data": robot_record("r1", "scrape", ephemeral=True)})
    save = mock.post("robots/r1/save").respond(json={"data": robot_record("r1", "scrape", name="Kept")})
    robot = await cloud.robots.get("r1")
    assert robot.is_saved is False
    await robot.save_as_job("Kept")
    assert body(save) == {"name": "Kept"}
    assert robot.is_saved is True and robot.name == "Kept"
    await robot.save_as_job()
    assert save.call_count == 1  # already saved: no request


async def test_self_hosted_always_saves(mock, self_hosted):
    robots = mock.post("robots").respond(201, json={"data": robot_record("r1", "scrape")})
    await self_hosted.scrape("Home", "https://e.com", save_as_job=True)
    assert "saveAsJob" not in body(robots)
    with pytest.raises(CloudOnlyError, match="One-time runs"):
        await self_hosted.scrape("Home", "https://e.com", save_as_job=False)


async def test_save_as_job_must_be_bool(cloud):
    with pytest.raises(TypeError, match="save_as_job must be True or False"):
        await cloud.scrape("Home", "https://e.com", save_as_job="yes")
