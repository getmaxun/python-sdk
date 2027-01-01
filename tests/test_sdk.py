"""Checks every public method sends the right request to the Maxun SDK API.

The expected endpoints, bodies and response shapes come from the server's
routes (server/src/api/sdk.ts in getmaxun/maxun).
"""

import json
import re
import warnings

import httpx
import pytest
import respx

from maxun import (
    Config, ConflictError, Crawl, Extract, Maxun, MaxunSync, NotFoundError,
    RunFailedError, Scrape, ValidationError, CloudOnlyError,
)
# Older option classes: still work, no longer exported from ``maxun``.
from maxun.types import CrawlConfig, ScheduleConfig, SearchConfig, WebhookConfig

BASE = "http://localhost:8080/api/sdk"


def robot_record(robot_id="r1", type_="scrape", **meta):
    return {
        "id": "db-" + robot_id,
        "recording_meta": {"id": robot_id, "name": meta.pop("name", "Robot"), "type": type_, **meta},
        "recording": {"workflow": meta.pop("workflow", [])},
        "webhooks": None,
        "schedule": None,
    }


RUN_RESULT = {
    "runId": "run1", "status": "success", "hasChanges": False, "changedFormats": [],
    "data": {"textData": {"Title": "Hi"}, "listData": [{"a": 1}], "crawlData": [], "searchData": {},
             "markdown": "# Hi", "html": None, "text": None, "summary": None, "promptResult": "42"},
    "screenshots": [],
}


def body(route, i=-1):
    return json.loads(route.calls[i].request.content)


@pytest.fixture
def mock():
    with respx.mock(base_url=BASE, assert_all_called=False) as m:
        yield m


@pytest.fixture
async def cloud_maxun():
    # BASE is localhost (self-hosted); mark the client as Cloud, as a maxun.dev base URL would.
    async with Maxun(api_key="k", base_url=BASE) as m:
        m.client.is_cloud = True
        yield m


@pytest.fixture
async def maxun():
    async with Maxun(api_key="k", base_url=BASE) as m:
        yield m


# ---------- configuration ----------

def test_config_reads_env(monkeypatch):
    monkeypatch.setenv("MAXUN_API_KEY", "env-key")
    monkeypatch.setenv("MAXUN_BASE_URL", "http://localhost:8080/api/sdk")
    monkeypatch.setenv("MAXUN_TEAM_ID", "team")
    c = Config()
    assert (c.api_key, c.base_url, c.team_id) == ("env-key", "http://localhost:8080/api/sdk/", "team")


def test_config_requires_key(monkeypatch):
    monkeypatch.delenv("MAXUN_API_KEY", raising=False)
    with pytest.raises(ValueError, match="MAXUN_API_KEY"):
        Config()


async def test_headers(mock):
    route = mock.get("status").respond(json={"email": "a@b.c"})
    async with Maxun(api_key="k", base_url=BASE, team_id="t") as m:
        assert (await m.status())["email"] == "a@b.c"
    assert route.calls[0].request.headers["x-api-key"] == "k"
    assert route.calls[0].request.headers["x-team-id"] == "t"


# ---------- scrape / crawl / search / extract creation ----------

async def test_scrape_create(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": robot_record(formats=["markdown", "text"])})
    robot = await maxun.scrape.create(
        "S", "https://e.com", formats=["markdown", "text"], smart_queries=" price? ", monitor=True
    )
    meta = body(route)["meta"]
    assert meta == {"name": "S", "type": "scrape", "url": "https://e.com", "formats": ["markdown", "text"],
                    "promptInstructions": "price?", "compareRuns": True}
    assert body(route)["workflow"] == []
    assert robot.id == "r1" and robot.type == "scrape"


async def test_scrape_rejects_bad_format(maxun):
    with pytest.raises(ValueError, match="Invalid formats"):
        await maxun.scrape.create("S", "https://e.com", formats=["pdf"])


async def test_crawl_defaults(mock, maxun):
    route = mock.post("crawl").respond(201, json={"data": robot_record(type_="crawl")})
    await maxun.crawl.create("C", "https://e.com")
    sent = body(route)
    assert sent["url"] == "https://e.com"
    assert sent["crawlConfig"] == {"mode": "domain", "limit": 50, "maxDepth": 3, "respectRobots": True,
                                   "useSitemap": True, "followLinks": True, "outputFormats": ["markdown"]}
    assert sent["formats"] == ["markdown"]


async def test_crawl_partial_dict_and_monitor(mock, maxun):
    create = mock.post("crawl").respond(201, json={"data": robot_record(type_="crawl")})
    update = mock.put("robots/r1").respond(json={"data": robot_record(type_="crawl", compareRuns=True)})
    robot = await maxun.crawl.create("C", "https://e.com", {"limit": 5, "include_paths": ["/blog"]}, monitor=True)
    cfg = body(create)["crawlConfig"]
    assert cfg["limit"] == 5 and cfg["includePaths"] == ["/blog"] and cfg["maxDepth"] == 3
    assert body(update) == {"meta": {"compareRuns": True}}
    assert robot.is_monitoring


async def test_search_create(mock, maxun):
    route = mock.post("search").respond(201, json={"data": robot_record(type_="search")})
    await maxun.search.create("Q", SearchConfig(query="ai", mode="discover", time_range="week", limit=5))
    assert body(route)["searchConfig"] == {"query": "ai", "mode": "discover", "limit": 5,
                                           "filters": {"timeRange": "week"}}
    await maxun.search.create("Q2", "just a query")
    assert body(route)["searchConfig"]["query"] == "just a query"
    assert body(route)["searchConfig"]["mode"] == "discover"


async def test_extract_builder(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": robot_record(type_="extract")})
    robot = await (
        maxun.extract.create("E")
        .navigate("https://e.com")
        .capture_text({"Title": "h1"})
        .capture_list("li", max_items=5, pagination={"type": "none"})
        .scroll(2)
        .build()
    )
    sent = body(route)
    assert sent["meta"] == {"name": "E", "type": "extract"}
    main, blank = sent["workflow"]
    assert blank["where"]["url"] == "about:blank" and blank["what"][0] == {"action": "goto", "args": ["https://e.com"]}
    actions = [a["action"] for a in main["what"]]
    assert actions == ["scrapeSchema", "scrapeList", "scroll"]
    assert main["what"][1]["args"][0] == {"itemSelector": "li", "maxItems": 5,
                                          "pagination": {"type": "none", "selector": None}}
    assert main["what"][2]["args"] == [2]
    assert robot.type == "extract"


async def test_extract_builder_await_still_works(mock, maxun):
    mock.post("robots").respond(201, json={"data": robot_record(type_="extract")})
    robot = await maxun.extract.create("E").navigate("https://e.com").capture_text({"T": "h1"})
    assert robot.id == "r1"


def test_builder_requires_navigate():
    with pytest.raises(ValueError, match="navigate"):
        Extract(Config(api_key="k", base_url=BASE)).create("E").capture_text({"T": "h1"})


async def test_extract_from_prompt(mock, maxun):
    llm = mock.post("extract/llm").respond(json={"success": True, "data": {"robotId": "r9"}})
    mock.get("robots/r9").respond(json={"data": robot_record("r9", type_="extract")})
    robot = await maxun.extract.from_prompt("get prices", url="https://e.com", name="P")
    assert body(llm) == {"prompt": "get prices", "url": "https://e.com", "robotName": "P"}
    assert robot.id == "r9"
    # old name, self-hosted LLM settings
    await maxun.extract.extract("get prices", llm_provider="ollama", robot_name="P")
    assert body(llm) == {"prompt": "get prices", "robotName": "P", "llmProvider": "ollama"}


async def test_llm_settings_validated(maxun):
    with pytest.raises(ValueError, match="llm_api_key"):
        await maxun.extract.from_prompt("x", llm_provider="openai")


# ---------- documents ----------

@pytest.mark.parametrize("name,mime", [
    ("a.pdf", "application/pdf"),
    ("a.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ("a.png", "image/png"),
    ("a.JPG", "image/jpeg"),
    ("a.csv", "text/csv"),
])
async def test_document_extract_mime(mock, maxun, name, mime):
    route = mock.post("robots/document").respond(201, json={"success": True, "data": robot_record(type_="doc-extract")})
    robot = await maxun.documents.extract("D", b"bytes", "totals", file_name=name)
    content = route.calls[-1].request.content
    assert f"Content-Type: {mime}".encode() in content
    assert b'name="prompt"' in content and b'name="robotName"' in content
    assert robot.type == "doc-extract"


async def test_document_parse_formats(mock, maxun, tmp_path):
    f = tmp_path / "report.xlsx"
    f.write_bytes(b"x")
    route = mock.post("robots/document-parse").respond(201, json={"data": robot_record(type_="doc-parse")})
    await maxun.documents.parse("P", f, formats=["markdown", "links"])
    content = route.calls[-1].request.content
    assert content.count(b'name="outputFormats[]"') == 2
    await maxun.documents.parse("P", str(f))  # default: server uses all formats
    assert b"outputFormats" not in route.calls[-1].request.content
    with pytest.raises(ValueError, match="Invalid document formats"):
        await maxun.documents.parse("P", f, formats=["text"])


async def test_document_unsupported_type(maxun):
    with pytest.raises(ValueError, match="Unsupported document type"):
        await maxun.documents.parse("P", b"x", file_name="a.txt")


async def test_document_create_from_url(mock, cloud_maxun):
    maxun = cloud_maxun
    route = mock.post("robots/document").respond(201, json={"data": robot_record(type_="doc-extract")})
    await maxun.documents.extract("D", "https://example.com/invoice.pdf", "totals")
    content = route.calls[-1].request.content.decode()
    assert 'name="documentUrl"' in content and "https://example.com/invoice.pdf" in content
    assert 'name="file"' not in content
    route = mock.post("robots/document-parse").respond(201, json={"data": robot_record(type_="doc-parse")})
    await maxun.documents.parse("P", "http://example.com/r.docx", formats=["markdown"])
    content = route.calls[-1].request.content.decode()
    assert 'name="documentUrl"' in content and 'name="file"' not in content


async def test_document_run_with_url(mock, cloud_maxun):
    maxun = cloud_maxun
    mock.get("robots/d1").respond(json={"data": robot_record("d1", type_="doc-parse")})
    route = mock.post("robots/d1/execute").respond(json={"data": RUN_RESULT})
    await (await maxun.robots.get("d1")).run(document_url="https://example.com/b.pdf")
    assert body(route)["documentUrl"] == "https://example.com/b.pdf"


async def test_document_replace(mock, cloud_maxun):
    maxun = cloud_maxun
    mock.get("robots/d1").respond(json={"data": robot_record("d1", type_="doc-extract")})
    route = mock.put("robots/d1/document").respond(json={"message": "ok", "documentFileName": "new.pdf"})
    robot = await maxun.robots.get("d1")
    res = await robot.replace_document(b"bytes", file_name="new.pdf")
    assert res["documentFileName"] == "new.pdf"
    content = route.calls[-1].request.content.decode()
    assert 'name="file"; filename="new.pdf"' in content and "documentUrl" not in content
    await robot.replace_document("https://example.com/new.pdf")
    content = route.calls[-1].request.content.decode()
    assert 'name="documentUrl"' in content and 'name="file"' not in content


async def test_document_error_is_maxun_error(mock, maxun):
    mock.post("robots/document").respond(409, json={"error": "A robot named \"D\" already exists."})
    with pytest.raises(ConflictError):
        await maxun.documents.extract("D", b"x", "p", file_name="a.pdf")


# ---------- robot management ----------

async def test_list_filters_by_type(mock, maxun):
    mock.get("robots").respond(json={"data": [robot_record("a", "scrape"), robot_record("b", "extract"),
                                              robot_record("c", "doc-parse")]})
    assert [r.id for r in await maxun.extract.list()] == ["b"]
    assert [r.id for r in await maxun.extract.get_robots()] == ["b"]
    assert [r.id for r in await maxun.documents.list()] == ["c"]
    assert len(await maxun.robots.list()) == 3
    assert [r.id for r in await maxun.robots.list(type="scrape")] == ["a"]


async def test_find_by_name(mock, maxun):
    mock.get("robots").respond(json={"data": [robot_record("a", name="Alpha")]})
    assert (await maxun.robots.find("Alpha")).id == "a"
    with pytest.raises(NotFoundError):
        await maxun.robots.find("Beta")


async def test_run(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record()})
    route = mock.post("robots/r1/execute").respond(json={"data": RUN_RESULT})
    robot = await maxun.robots.get("r1")
    result = await robot.run(formats=["markdown"], smart_queries="price?")
    assert body(route) == {"formats": ["markdown"], "promptInstructions": "price?"}
    assert result.markdown == "# Hi" and result.text_data == {"Title": "Hi"}
    assert result.list_data == [{"a": 1}] and result.smart_query_result == "42"
    assert result["data"]["listData"] == [{"a": 1}]  # dict access still works
    assert result.run_id == "run1"


async def test_run_legacy_options_warn(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record()})
    route = mock.post("robots/r1/execute").respond(json={"data": RUN_RESULT})
    robot = await maxun.robots.get("r1")
    with pytest.warns(UserWarning, match="ignored"):
        await robot.run({"params": {"a": 1}, "timeout": 60})
    assert body(route) == {}


async def test_run_failure(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record()})
    mock.post("robots/r1/execute").respond(500, json={"error": "Failed to execute robot", "message": "Run failed"})
    robot = await maxun.robots.get("r1")
    with pytest.raises(RunFailedError, match="Run failed"):
        await robot.run()


async def test_runs_diff_abort_duplicate_delete(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record()})
    mock.get("robots/r1/runs").respond(json={"data": [{"runId": "old", "startedAt": "2026-01-01"},
                                                      {"runId": "new", "startedAt": "2026-02-01"}]})
    diff = mock.get("robots/r1/runs/new/diff").respond(json={"data": {"runId": "new", "diffs": []}})
    abort = mock.post("robots/r1/runs/new/abort").respond(json={"data": {}})
    dup = mock.post("robots/r1/duplicate").respond(201, json={"data": robot_record("r2")})
    delete = mock.delete("robots/r1").respond(json={"message": "ok"})

    robot = await maxun.robots.get("r1")
    assert (await robot.get_latest_run())["runId"] == "new"
    await robot.get_run_diff("new", format="markdown")
    assert diff.calls[0].request.url.params["format"] == "markdown"
    await robot.abort("new")
    assert abort.called
    copy = await robot.duplicate("https://other.com")
    assert body(dup) == {"targetUrl": "https://other.com"} and copy.id == "r2"
    await robot.delete()
    assert delete.called


async def test_schedule_forms(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record()})
    saved = {"runEvery": 6, "runEveryUnit": "HOURS", "timezone": "UTC", "cronExpression": "0 */6 * * *"}
    route = mock.put("robots/r1").respond(json={"data": {**robot_record(), "schedule": saved}})
    robot = await maxun.robots.get("r1")

    await robot.schedule(ScheduleConfig(run_every=6, run_every_unit="HOURS", cron_expression="ignored"))
    assert body(route) == {"schedule": {"runEvery": 6, "runEveryUnit": "HOURS", "timezone": "UTC"}}
    await robot.schedule({"runEvery": 1, "runEveryUnit": "days", "timezone": "Asia/Kolkata", "atTimeStart": "09:00"})
    assert body(route)["schedule"] == {"runEvery": 1, "runEveryUnit": "DAYS", "timezone": "Asia/Kolkata",
                                       "atTimeStart": "09:00"}
    result = await robot.schedule(run_every=2, run_every_unit="WEEKS", start_from="monday")
    assert body(route)["schedule"]["startFrom"] == "MONDAY"
    assert result["cronExpression"] == "0 */6 * * *"
    with pytest.raises(TypeError, match="keyword arguments"):
        await robot.schedule({"runEvery": 1, "runEveryUnit": "DAYS"}, timezone="UTC")
    await robot.unschedule()
    assert body(route) == {"schedule": None}


async def test_get_schedule_is_awaitable_with_or_without_schedule(mock, maxun):
    saved = {"runEvery": 6, "runEveryUnit": "HOURS", "timezone": "UTC", "nextRunAt": "2026-01-01T00:00:00Z"}
    state = {"schedule": None}
    mock.get("robots/r1").mock(side_effect=lambda r: httpx.Response(
        200, json={"data": {**robot_record(), "schedule": state["schedule"]}}))
    robot = await maxun.robots.get("r1")
    assert await robot.get_schedule() is None
    assert await robot.get_webhooks() == []
    state["schedule"] = saved  # e.g. scheduled from the UI meanwhile
    assert await robot.get_schedule() == saved


def test_option_classes_are_deprecated():
    import maxun
    assert "ScheduleConfig" not in maxun.__all__ and "WebhookConfig" not in maxun.__all__
    with pytest.warns(DeprecationWarning, match="keyword arguments"):
        from maxun import ScheduleConfig as _  # noqa: F401
    with pytest.raises(AttributeError):
        maxun.NoSuchThing


async def test_webhooks(mock, maxun):
    stored = {"webhooks": None}

    def put(request):
        payload = json.loads(request.content)
        stored["webhooks"] = payload.get("webhooks")
        return httpx.Response(200, json={"data": {**robot_record(), "webhooks": stored["webhooks"]}})

    mock.get("robots/r1").mock(side_effect=lambda r: httpx.Response(
        200, json={"data": {**robot_record(), "webhooks": stored["webhooks"]}}))
    mock.put("robots/r1").mock(side_effect=put)
    robot = await maxun.robots.get("r1")

    hook = await robot.add_webhook("https://hooks.test/a", retry_attempts=5)
    assert hook["events"] == ["run_completed", "run_failed"]
    assert hook["retryAttempts"] == 5 and hook["active"] is True

    with pytest.warns(UserWarning, match="run_completed"):
        await robot.add_webhook({"url": "https://hooks.test/b", "events": ["run.completed"]})
    assert stored["webhooks"][1]["events"] == ["run_completed"]

    # same URL again updates instead of duplicating
    await robot.add_webhook(WebhookConfig(url="https://hooks.test/a", events=["run_failed"]))
    assert len(stored["webhooks"]) == 2 and stored["webhooks"][0]["events"] == ["run_failed"]
    assert stored["webhooks"][0]["id"] == hook["id"]

    with pytest.raises(ValueError, match="Unknown webhook event"):
        await robot.add_webhook({"url": "https://hooks.test/c", "events": ["done"]})

    await robot.remove_webhook("https://hooks.test/b")
    assert [w["url"] for w in await robot.get_webhooks()] == ["https://hooks.test/a"]
    await robot.remove_webhooks()
    assert await robot.get_webhooks() == []


async def test_list_limit_and_rename(mock, maxun):
    workflow = [{"where": {}, "what": [{"action": "scrapeList", "args": [{"limit": 100}]}]}]
    mock.get("robots/r1").respond(json={"data": {**robot_record(), "recording": {"workflow": workflow}}})
    route = mock.put("robots/r1").respond(json={"data": robot_record(name="New")})
    robot = await maxun.robots.get("r1")
    await robot.set_list_limit(25)
    assert body(route) == {"limits": [{"pairIndex": 0, "actionIndex": 0, "argIndex": 0, "limit": 25}]}
    await robot.rename("New")
    assert body(route) == {"meta": {"name": "New"}} and robot.name == "New"


# ---------- errors ----------

@pytest.mark.parametrize("status,cls", [(404, NotFoundError), (409, ConflictError), (400, ValidationError)])
async def test_error_mapping(mock, maxun, status, cls):
    mock.get("robots/x").respond(status, json={"error": "nope", "details": "why"})
    with pytest.raises(cls) as info:
        await maxun.robots.get("x")
    assert info.value.status_code == status and "nope" in str(info.value)


async def test_non_json_error_and_body(mock, maxun):
    mock.get("robots/x").respond(502, text="<html>Bad gateway</html>")
    with pytest.raises(Exception) as info:
        await maxun.robots.get("x")
    assert "Bad gateway" in str(info.value)
    mock.get("robots").respond(200, text="<html>app</html>")
    with pytest.raises(Exception, match="non-JSON"):
        await maxun.robots.list()


# ---------- legacy entry points & sync ----------

async def test_legacy_classes(mock):
    route = mock.post("robots").respond(201, json={"data": robot_record()})
    scraper = Scrape(Config(api_key="k", base_url=BASE))
    robot = await scraper.create("S", "https://e.com")
    assert robot.id == "r1" and body(route)["meta"]["formats"] == ["markdown"]
    await scraper.close()
    crawler = Crawl(Config(api_key="k", base_url=BASE))
    c = mock.post("crawl").respond(201, json={"data": robot_record(type_="crawl")})
    await crawler.create("C", "https://e.com", CrawlConfig(mode="path", limit=3))
    assert body(c)["crawlConfig"]["mode"] == "path"
    await crawler.close()


def test_sync_client(mock):
    mock.post("robots").respond(201, json={"data": robot_record(type_="extract")})
    mock.post("robots/r1/execute").respond(json={"data": RUN_RESULT})
    mock.get("robots").respond(json={"data": [robot_record()]})
    with MaxunSync(api_key="k", base_url=BASE) as m:
        robot = m.extract.create("E").navigate("https://e.com").capture_text({"T": "h1"}).build()
        assert robot.id == "r1"
        assert robot.run().text_data == {"Title": "Hi"}
        assert [r.id for r in m.robots.list()] == ["r1"]
        mock.get("robots/r1").respond(json={"data": robot_record()})
        assert robot.get_schedule() is None and robot.get_webhooks() == []


def test_deprecated_builder_calls_warn():
    b = Extract(Config(api_key="k", base_url=BASE)).create("E").navigate("https://e.com")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        b.set_cookies([{"name": "a", "value": "b"}]).mode("bulk").scroll("down", 300)
    assert len(caught) == 3
    assert b.current_step["what"] == [{"action": "scroll", "args": [1]}]
    assert "cookies" not in b.current_step["where"]


async def test_run_fills_links_and_document_data(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record(formats=["markdown", "links"])})
    mock.post("robots/r1/execute").respond(json={"data": RUN_RESULT})
    mock.get("robots/r1/runs/run1").respond(json={"data": {"serializableOutput": {
        "links": [{"url": "https://a"}, {"url": "https://b"}]}}})
    robot = await maxun.robots.get("r1")
    assert (await robot.run()).links == ["https://a", "https://b"]

    mock.get("robots/d1").respond(json={"data": robot_record("d1", type_="doc-extract")})
    mock.post("robots/d1/execute").respond(json={"data": RUN_RESULT})
    mock.get("robots/d1/runs/run1").respond(json={"data": {"serializableOutput": {
        "scrapeDoc": {"data": {"total": 10}}}}})
    doc = await maxun.robots.get("d1")
    assert (await doc.run()).document_data == {"total": 10}


def test_runresult_export_is_the_class():
    import maxun
    from maxun.robot import RunResult
    assert maxun.RunResult is RunResult


async def test_doc_parse_links(mock, maxun):
    rec = robot_record("p1", type_="doc-parse")
    rec["recording"]["outputFormats"] = ["markdown", "links"]
    mock.get("robots/p1").respond(json={"data": rec})
    mock.post("robots/p1/execute").respond(json={"data": RUN_RESULT})
    mock.get("robots/p1/runs/run1").respond(json={"data": {"serializableOutput": {"links": ["https://x"]}}})
    robot = await maxun.robots.get("p1")
    assert robot.formats == ["markdown", "links"]
    assert (await robot.run()).links == ["https://x"]


async def test_existing_extract_robot_warns(mock, maxun):
    mock.post("robots").respond(200, json={"data": robot_record(type_="extract"), "existing": True})
    with pytest.warns(UserWarning, match="NOT saved"):
        await maxun.extract.create("E").navigate("https://e.com").capture_text({"T": "h1"}).build()


async def test_runs_sorted_by_real_time(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record()})
    mock.get("robots/r1/runs").respond(json={"data": [
        {"runId": "a", "startedAt": "9/30/2026, 9:00:00 AM"},
        {"runId": "b", "startedAt": "10/1/2026, 1:00:00 AM"},
        {"runId": "c", "startedAt": "9/30/2026, 11:00:00 PM"},
    ]})
    robot = await maxun.robots.get("r1")
    assert [r["runId"] for r in await robot.get_runs()] == ["b", "c", "a"]


def test_sync_init_failure_stops_thread(monkeypatch):
    import threading
    monkeypatch.delenv("MAXUN_API_KEY", raising=False)
    before = threading.active_count()
    with pytest.raises(ValueError):
        MaxunSync()
    assert threading.active_count() == before


# ---------- URL-first calls ----------

# ---------- clean output ----------

def test_robot_and_config_hide_internals():
    from maxun import Robot as RobotClass, Client
    config = Config(api_key="secret-key", base_url=BASE)
    assert "secret-key" not in repr(config)
    client = Client(config)
    assert "secret-key" not in repr(client)
    robot = RobotClass(client, robot_record("f48", type_="extract", name="Quotes"))
    expected = {"id": "f48", "name": "Quotes", "type": "extract"}
    assert robot == expected and robot.to_dict() == expected
    assert repr(robot) == repr(expected)
    assert repr([robot]) == "[{'id': 'f48', 'name': 'Quotes', 'type': 'extract'}]"
    assert json.loads(json.dumps([robot])) == [expected]
    assert "secret-key" not in repr(robot) and "recording" not in repr(robot)
    assert robot.client is client and robot.robot_data["recording_meta"]["id"] == "f48"
    assert robot.id == "f48" and robot.name == "Quotes" and robot.type == "extract"
    assert len({robot, robot}) == 1

from maxun.robot import Run as Run_


async def test_runs_are_summaries_with_results(mock, maxun):
    raw = {
        "id": "3faa", "runId": "bdae", "robotMetaId": "2c56", "robotId": "db-2c56", "name": "Example",
        "status": "success", "startedAt": "10/1/2026, 12:46:25 AM", "finishedAt": "10/1/2026, 12:47:14 AM",
        "log": "x" * 1000, "interpreterSettings": {"maxConcurrency": 1},
        "serializableOutput": {
            "scrapeSchema": {"Title": "Hi"},
            "scrapeList": {"List 1": [{"a": 1}]},
            "markdown": [{"content": "# Hi"}],
            "_comparison": {"changedFormats": ["markdown"]},
        },
        "binaryOutput": {"Screenshot 1": "https://s/1.png"},
        "hasChanges": True,
    }
    mock.get("robots/r1").respond(json={"data": robot_record()})
    mock.get("robots/r1/runs").respond(json={"data": [raw, {**raw, "runId": "old", "startedAt": "", "finishedAt": ""}]})
    narrow = Run_({**raw, "startedAt": "10/1/2026, 12:46:25\u202fPM"})
    assert narrow.started_at == "2026-10-01T12:46:25Z"
    mock.get("robots/r1/runs/bdae").respond(json={"data": raw})
    robot = await maxun.robots.get("r1")

    runs = await robot.get_runs()
    run = runs[0]
    summary = {
        "id": "3faa", "runId": "bdae", "robotId": "2c56", "name": "Example", "status": "success",
        "startedAt": "2026-10-01T00:46:25Z", "finishedAt": "2026-10-01T00:47:14Z",
    }
    assert run == summary and run.to_dict() == summary and repr(run) == repr(summary)
    assert "log" not in repr(runs) and "serializableOutput" not in repr(runs)
    assert runs[1].started_at is None
    assert run["runId"] == "bdae" and run.get("missing", 1) == 1  # dict-style access still works

    result = run.result
    assert result.text_data == {"Title": "Hi"} and result.list_data == [{"a": 1}]
    assert result.markdown == "# Hi" and result.screenshots == ["https://s/1.png"]
    assert result.has_changes and result.changed_formats == ["markdown"]

    assert (await robot.get_run("bdae")).run_id == "bdae"
    assert (await robot.get_latest_run()).run_id in ("bdae", "old")


# ---------- monitoring ----------

def crawl_run(run_id, started, pages, status="success", comparison=None):
    out = {"crawl": {"Crawl": pages}}
    if comparison is not None:
        out["_comparison"] = comparison
    return {"runId": run_id, "status": status, "startedAt": started, "serializableOutput": out}


PAGES_V1 = [{"metadata": {"url": "https://e.com/a"}, "markdown": "A one"},
            {"metadata": {"url": "https://e.com/b"}, "markdown": "B"}]
PAGES_V2 = [{"metadata": {"url": "https://e.com/a"}, "markdown": "A two"},
            {"metadata": {"url": "https://e.com/c"}, "markdown": "C"}]


async def test_crawl_monitoring_in_sdk(mock, maxun):
    mock.get("robots/c1").respond(json={"data": robot_record("c1", type_="crawl", compareRuns=True)})
    mock.post("robots/c1/execute").respond(json={"data": {**RUN_RESULT, "runId": "new",
                                                           "data": {"crawlData": PAGES_V2}}})
    mock.get("robots/c1/runs").respond(json={"data": [
        crawl_run("new", "2026-09-30T10:00:00Z", PAGES_V2),
        crawl_run("broken", "2026-09-30T09:00:00Z", [], status="failed"),
        crawl_run("old", "2026-09-29T10:00:00Z", PAGES_V1),
    ]})
    server_diff = mock.get("robots/c1/runs/new/diff")
    robot = await maxun.robots.get("c1")

    result = await robot.run()
    assert result.has_changes and result.changed_formats == ["markdown"]
    assert result.changed_pages == {"added": ["https://e.com/c"], "removed": ["https://e.com/b"],
                                    "changed": ["https://e.com/a"]}

    diff = await robot.get_run_diff("new")
    assert not server_diff.called
    assert diff["previousRunId"] == "old" and diff["changedFormats"] == ["markdown"]
    added = "".join(c["value"] for c in diff["diffs"][0]["changes"] if c["added"])
    removed = "".join(c["value"] for c in diff["diffs"][0]["changes"] if c["removed"])
    assert "A two" in added and "## https://e.com/c" in added
    assert "A one" in removed and "## https://e.com/b" in removed


async def test_crawl_first_run_and_unchanged(mock, maxun):
    mock.get("robots/c1").respond(json={"data": robot_record("c1", type_="crawl", compareRuns=True)})
    mock.post("robots/c1/execute").respond(json={"data": {**RUN_RESULT, "runId": "new"}})
    runs = mock.get("robots/c1/runs")
    robot = await maxun.robots.get("c1")

    runs.respond(json={"data": [crawl_run("new", "2026-09-30T10:00:00Z", PAGES_V1)]})
    assert not (await robot.run()).has_changes

    runs.respond(json={"data": [crawl_run("new", "2026-09-30T10:00:00Z", PAGES_V1),
                                crawl_run("old", "2026-09-29T10:00:00Z", PAGES_V1)]})
    result = await robot.run()
    assert not result.has_changes and result.changed_pages["changed"] == []


def page(path, content):
    return {"metadata": {"url": f"https://e.com/{path}"}, "markdown": content}


def failed_page(path):
    return {"metadata": {"url": f"https://e.com/{path}"}, "error": "page.goto: Timeout 30000ms exceeded."}


NO_PAGES = {"added": [], "removed": [], "changed": []}
A, B = page("a", "A"), page("b", "B")
A_FAILED, B_FAILED = failed_page("a"), failed_page("b")


@pytest.mark.parametrize("history, formats, pages", [
    # Oldest run first; the last one is compared.
    pytest.param([[A, B], [A, B_FAILED]], [], NO_PAGES, id="fails-now"),
    pytest.param([[A, B], [A, B_FAILED], [A, B]], [], NO_PAGES, id="loads-again"),
    pytest.param([[A, B], [A, B_FAILED], [A, B_FAILED], [A, B]], [], NO_PAGES, id="loads-again-after-two-failures"),
    pytest.param([[A, B_FAILED], [A, B]], [], NO_PAGES, id="never-loaded-before"),
    pytest.param([[A, B], [A, B_FAILED], [A, page("b", "B two")]], ["markdown"],
                 {**NO_PAGES, "changed": ["https://e.com/b"]}, id="changed-while-failing"),
    pytest.param([[A, B], [A, B_FAILED], [A]], ["markdown"],
                 {**NO_PAGES, "removed": ["https://e.com/b"]}, id="removed-while-failing"),
    pytest.param([[A_FAILED, B], [A]], ["markdown"],
                 {**NO_PAGES, "removed": ["https://e.com/b"]}, id="removed-while-other-loads-again"),
    pytest.param([[A], [A, B_FAILED], [A, B]], ["markdown"],
                 {**NO_PAGES, "added": ["https://e.com/b"]}, id="new-page-failed-first"),
    pytest.param([[A, B], [page("a", "A two"), B_FAILED]], ["markdown"],
                 {**NO_PAGES, "changed": ["https://e.com/a"]}, id="other-page-changed"),
])
async def test_crawl_monitoring_with_failed_pages(mock, maxun, history, formats, pages):
    mock.get("robots/c1").respond(json={"data": robot_record("c1", type_="crawl", compareRuns=True)})
    last = f"run{len(history) - 1}"
    mock.post("robots/c1/execute").respond(json={"data": {**RUN_RESULT, "runId": last}})
    mock.get("robots/c1/runs").respond(json={"data": [
        crawl_run(f"run{i}", f"2026-09-{i + 1:02}T10:00:00Z", crawled) for i, crawled in enumerate(history)]})
    robot = await maxun.robots.get("c1")

    result = await robot.run()
    assert result.changed_pages == pages
    assert result.changed_formats == formats and result.has_changes == bool(formats)

    diff = await robot.get_run_diff(last)
    assert diff["pages"] == pages
    assert diff["changedFormats"] == formats and diff["hasChanges"] == bool(formats)
    assert diff["previousRunId"] == f"run{len(history) - 2}"
    edited = "".join(c["value"] for d in diff["diffs"] for c in d["changes"] if c["added"] or c["removed"])
    for path in ("a", "b"):
        touched = any(f"https://e.com/{path}" in urls for urls in pages.values())
        assert touched or f"https://e.com/{path}" not in edited


async def test_crawl_defers_to_server_comparison(mock, maxun):
    mock.get("robots/c1").respond(json={"data": robot_record("c1", type_="crawl", compareRuns=True)})
    mock.post("robots/c1/execute").respond(json={"data": {**RUN_RESULT, "runId": "new", "hasChanges": True,
                                                           "changedFormats": ["text"]}})
    mock.get("robots/c1/runs").respond(json={"data": [
        crawl_run("new", "2026-09-30T10:00:00Z", PAGES_V2, comparison={"changedFormats": ["text"]}),
        crawl_run("old", "2026-09-29T10:00:00Z", PAGES_V1)]})
    server_diff = mock.get("robots/c1/runs/new/diff").respond(json={"data": {"runId": "new", "diffs": []}})
    robot = await maxun.robots.get("c1")
    assert (await robot.run()).changed_formats == ["text"]
    await robot.get_run_diff("new")
    assert server_diff.called


async def test_unmonitored_crawl_skips_comparison(mock, maxun):
    mock.get("robots/c1").respond(json={"data": robot_record("c1", type_="crawl")})
    mock.post("robots/c1/execute").respond(json={"data": RUN_RESULT})
    runs = mock.get("robots/c1/runs")
    robot = await maxun.robots.get("c1")
    await robot.run()
    assert not runs.called


async def test_monitoring_only_for_supported_types(mock, maxun):
    mock.get("robots/d1").respond(json={"data": robot_record("d1", type_="doc-parse")})
    robot = await maxun.robots.get("d1")
    with pytest.raises(ValueError, match="scrape, crawl, extract and search"):
        await robot.set_monitoring(True)
    # Search monitoring is Maxun Cloud only.
    mock.get("robots/s1").respond(json={"data": robot_record("s1", type_="search")})
    with pytest.raises(CloudOnlyError, match="Search monitoring"):
        await (await maxun.robots.get("s1")).set_monitoring(True)
    with pytest.raises(CloudOnlyError):
        await maxun.search.create("Q", "query", monitor=True)


# ---------- review follow-ups ----------

def test_runs_still_behave_like_dicts():
    from maxun.robot import Run as RunClass
    raw = {"id": "1", "runId": "r", "robotMetaId": "rb", "name": "Example", "status": "success",
           "startedAt": "2026-10-01T00:00:00Z", "finishedAt": "", "serializableOutput": {"x": 1}}
    run = RunClass(raw)
    summary = {"id": "1", "runId": "r", "robotId": "rb", "name": "Example", "status": "success",
               "startedAt": "2026-10-01T00:00:00Z", "finishedAt": None}
    assert run == summary and json.loads(json.dumps(run)) == summary
    assert repr(run) == repr(summary) and repr([run]) == repr([summary])
    # The raw record is still reachable.
    assert run["runId"] == "r" and "status" in run
    assert run["serializableOutput"] == {"x": 1} and run.get("serializableOutput") == {"x": 1}
    assert run.get("missing", 1) == 1 and run.get_data() == raw
    assert run.run_id == "r" and run.robot_id == "rb" and run.started_at == "2026-10-01T00:00:00Z"

# ---------- name-first calls ----------

async def test_scrape_name_first(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": robot_record()})
    robot = await maxun.scrape("Maxun home", "https://maxun.dev", formats=["markdown", "html"], monitor=True)
    meta = body(route)["meta"]
    assert meta == {"name": "Maxun home", "type": "scrape", "url": "https://maxun.dev",
                    "formats": ["markdown", "html"], "compareRuns": True}
    assert robot.id == "r1"
    await maxun.scrape("Q&A", "https://e.com", smart_queries=" Price? ")
    assert body(route)["meta"]["promptInstructions"] == "Price?"


async def test_names_are_required_and_order_is_checked(maxun):
    with pytest.raises(TypeError, match="robot name first"):
        await maxun.scrape("https://maxun.dev")
    with pytest.raises(ValueError, match="needs a robot name"):
        await maxun.scrape("", "https://maxun.dev")
    with pytest.raises(ValueError, match="second argument"):
        await maxun.scrape("Home", "My robot")
    with pytest.raises(TypeError, match="keyword arguments"):
        await maxun.scrape("Home", "https://e.com", ["markdown"])
    with pytest.raises(TypeError, match="robot name first"):
        maxun.extract("https://e.com", prompt="prices")
    with pytest.raises(ValueError, match="needs a search query"):
        await maxun.search("AI news")
    with pytest.raises(ValueError, match="needs a robot name"):
        await maxun.documents.extract("", b"x", "totals", file_name="a.pdf")


async def test_crawl_name_first(mock, maxun):
    route = mock.post("crawl").respond(201, json={"data": robot_record(type_="crawl")})
    await maxun.crawl("Docs", "https://docs.e.com", limit=5, max_depth=2, include_paths=["/blog/*"], formats=["text"])
    sent = body(route)
    assert sent["name"] == "Docs" and sent["url"] == "https://docs.e.com" and sent["formats"] == ["text"]
    assert sent["crawlConfig"] == {
        "mode": "domain", "limit": 5, "maxDepth": 2, "includePaths": ["/blog/*"],
        "respectRobots": True, "useSitemap": True, "followLinks": True, "outputFormats": ["text"],
    }


async def test_search_name_first(mock, maxun):
    route = mock.post("search").respond(201, json={"data": robot_record(type_="search")})
    await maxun.search("AI news", "AI model releases", mode="discover", time_range="week", limit=5)
    sent = body(route)
    assert sent["name"] == "AI news"
    assert sent["searchConfig"] == {"query": "AI model releases", "mode": "discover", "limit": 5,
                                    "filters": {"timeRange": "week"}}


async def test_extract_name_first(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": robot_record(type_="extract")})
    await maxun.extract("Titles", "https://e.com", monitor=True).capture_text({"T": "h1"}).build()
    sent = body(route)
    assert sent["meta"] == {"name": "Titles", "type": "extract", "compareRuns": True}
    assert sent["workflow"][-1]["what"][0] == {"action": "goto", "args": ["https://e.com"]}

    llm = mock.post("extract/llm").respond(json={"data": {"robotId": "r1"}})
    mock.get("robots/r1").respond(json={"data": robot_record(type_="extract")})
    await maxun.extract("Prices", "https://e.com", prompt=" prices ", llm_provider="ollama")
    assert body(llm) == {"prompt": "prices", "url": "https://e.com", "robotName": "Prices", "llmProvider": "ollama"}
    await maxun.extract("YC", prompt="YC companies")
    assert body(llm) == {"prompt": "YC companies", "robotName": "YC"}

    with pytest.raises(TypeError):
        maxun.extract("Titles", "https://e.com", llm_provider="ollama")
    with pytest.raises(ValueError, match="needs a URL"):
        maxun.extract("Titles")


def test_sync_name_first(mock):
    mock.post("robots").respond(201, json={"data": robot_record()})
    mock.post("extract/llm").respond(json={"data": {"robotId": "r1"}})
    mock.get("robots/r1").respond(json={"data": robot_record(type_="extract")})
    with MaxunSync(api_key="k", base_url=BASE) as m:
        assert m.scrape("Home", "https://e.com").id == "r1"
        assert m.extract("Prices", "https://e.com", prompt="prices").type == "extract"
        assert m.extract("Titles", "https://e.com").capture_text({"T": "h1"}).build().id == "r1"


# ---------- run results ----------

async def test_run_result_shows_only_produced_outputs(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record()})
    raw = {
        "runId": "b05c", "status": "success", "hasChanges": False, "changedFormats": [],
        "data": {"textData": {}, "listData": [], "crawlData": [], "searchData": {},
                 "text": "abc", "markdown": "# Example", "promptResult": None},
        "screenshots": [],
    }
    mock.post("robots/r1/execute").respond(json={"data": raw})
    robot = await maxun.robots.get("r1")
    result = await robot.run()
    assert dict(result) == {"runId": "b05c", "status": "success", "text": "abc", "markdown": "# Example"}
    assert json.loads(json.dumps(result)) == dict(result)
    assert repr(result) == repr({"runId": "b05c", "status": "success", "text": "abc", "markdown": "# Example"})
    # Attributes and 0.0.x-style access still work.
    assert result.list_data == [] and result.text_data == {} and result.screenshots == []
    assert result.has_changes is False and result.smart_query_result is None
    assert result["data"]["listData"] == [] and result.get("data", {}).get("text") == "abc"
    assert result.get("screenshots") == [] and result.get("missing", 1) == 1

    raw["screenshots"] = ["https://s/1.png"]
    raw["data"]["listData"] = [{"a": 1}]
    raw["data"]["promptResult"] = "42"
    mock.post("robots/r1/execute").respond(json={"data": raw})
    result = await robot.run()
    assert result["screenshots"] == ["https://s/1.png"] and result["listData"] == [{"a": 1}]
    assert result["smartQueryResult"] == "42" and result.smart_query_result == "42"


async def test_monitoring_fields_only_when_monitoring_is_on(mock, maxun):
    raw = {"runId": "x", "status": "success", "hasChanges": False, "changedFormats": [], "data": {"markdown": "m"}}
    mock.get("robots/off").respond(json={"data": robot_record("off")})
    mock.get("robots/on").respond(json={"data": robot_record("on", compareRuns=True)})
    mock.post("robots/off/execute").respond(json={"data": raw})
    mock.post("robots/on/execute").respond(json={"data": raw})
    off = await (await maxun.robots.get("off")).run()
    on = await (await maxun.robots.get("on")).run()
    assert "hasChanges" not in off and "changedFormats" not in off
    assert on["hasChanges"] is False and on["changedFormats"] == []

    stored = {"runId": "x", "status": "success", "serializableOutput": {"markdown": [{"content": "m"}]}}
    mock.get("robots/off/runs").respond(json={"data": [stored]})
    mock.get("robots/on/runs").respond(json={"data": [stored]})
    assert "hasChanges" not in (await (await maxun.robots.get("off")).get_runs())[0].result
    assert "hasChanges" in (await (await maxun.robots.get("on")).get_runs())[0].result


def test_sync_robots_are_plain_dicts_too(mock):
    stored = {"name": "Home"}
    mock.post("robots").respond(201, json={"data": robot_record(name="Home")})
    mock.put("robots/r1").mock(side_effect=lambda r: httpx.Response(
        200, json={"data": robot_record(name=json.loads(r.content)["meta"]["name"])}))
    mock.get("robots").respond(json={"data": [robot_record(name="Home")]})
    with MaxunSync(api_key="k", base_url=BASE) as m:
        robot = m.scrape("Home", "https://e.com")
        assert robot == {"id": "r1", "name": "Home", "type": "scrape"}
        assert json.loads(json.dumps(m.robots.list())) == [{"id": "r1", "name": "Home", "type": "scrape"}]
        robot.rename("New")
        assert robot["name"] == "New" and robot.name == "New"


# ---------- page options, search filters, notices ----------

from maxun import Cookie, PageOptions, ScrapePageOptions


async def test_scrape_page_options_payload(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": robot_record()})
    await maxun.scrape(
        "S", "https://e.com", formats=["markdown", "rawHtml"],
        page_options=ScrapePageOptions(
            only_main_content=False, wait_for=1500, wait_for_selector=" #main ", timeout=45000,
            include_tags=["article"], exclude_tags=["nav", ".ads"],
            headers={"X_Custom_Header": "1", "Accept-Language": "de"},
            cookies=[Cookie("session", "abc"), {"name": "lang", "value": "de", "domain": "e.com", "path": "/"}],
            mobile=True, block_ads=True,
        ),
    )
    meta = body(route)["meta"]
    assert meta["formats"] == ["markdown", "rawHtml"]
    assert meta["scrapeOptions"] == {
        "onlyMainContent": False, "blockAds": True, "mobile": True, "waitFor": 1500, "timeout": 45000,
        "waitForSelector": "#main", "includeTags": ["article"], "excludeTags": ["nav", ".ads"],
        "headers": {"X_Custom_Header": "1", "Accept-Language": "de"},  # header names are not camelCased
        "cookies": [{"name": "session", "value": "abc"},
                    {"name": "lang", "value": "de", "domain": "e.com", "path": "/"}],
    }


async def test_scrape_page_options_dict_and_omitted(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": robot_record()})
    await maxun.scrape.create("S", "https://e.com", page_options={"waitFor": 100, "only_main_content": True})
    assert body(route)["meta"]["scrapeOptions"] == {"waitFor": 100, "onlyMainContent": True}
    await maxun.scrape.create("S", "https://e.com")
    assert "scrapeOptions" not in body(route)["meta"]
    await maxun.scrape.create("S", "https://e.com", page_options=ScrapePageOptions())
    assert "scrapeOptions" not in body(route)["meta"]


async def test_set_page_options(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record()})
    route = mock.put("robots/r1").respond(json={"data": robot_record()})
    robot = await maxun.robots.get("r1")
    await robot.set_page_options({"mobile": True, "exclude_tags": ["footer"]})
    assert body(route) == {"meta": {"scrapeOptions": {"mobile": True, "excludeTags": ["footer"]}}}
    await robot.set_page_options(None)
    assert body(route) == {"meta": {"scrapeOptions": None}}

    mock.get("robots/c1").respond(json={"data": robot_record("c1", type_="crawl")})
    crawl = await maxun.robots.get("c1")
    with pytest.raises(ValueError, match="scrape robots"):
        await crawl.set_page_options({"wait_for": 1})


async def test_crawl_page_options(mock, maxun):
    route = mock.post("crawl").respond(201, json={"data": robot_record(type_="crawl")})
    await maxun.crawl("C", "https://e.com", limit=5, formats=["rawHtml"],
                      page_options=PageOptions(exclude_tags=["nav"], headers={"x_token": "t"}, block_ads=True))
    sent = body(route)
    assert sent["formats"] == ["rawHtml"]
    assert sent["crawlConfig"]["scrapeOptions"] == {"blockAds": True, "excludeTags": ["nav"], "headers": {"x_token": "t"}}
    assert sent["crawlConfig"]["limit"] == 5 and "pageOptions" not in sent["crawlConfig"]

    await maxun.crawl.create("C", "https://e.com", CrawlConfig(limit=3, page_options=PageOptions(wait_for=10)))
    assert body(route)["crawlConfig"]["scrapeOptions"] == {"waitFor": 10}
    await maxun.crawl.create("C", "https://e.com", {"limit": 3, "pageOptions": {"timeout": 5000}})
    cfg = body(route)["crawlConfig"]
    assert cfg["scrapeOptions"] == {"timeout": 5000} and "pageOptions" not in cfg and cfg["maxDepth"] == 3
    await maxun.crawl.create("C", "https://e.com")
    assert "scrapeOptions" not in body(route)["crawlConfig"]


async def test_search_country_lang_and_page_options(mock, cloud_maxun):
    maxun = cloud_maxun
    route = mock.post("search").respond(201, json={"data": robot_record(type_="search")})
    await maxun.search("Q", "ai", mode="scrape", time_range="week", country="DE", lang=" en ",
                       formats=["markdown", "rawHtml"], page_options={"only_main_content": False})
    sent = body(route)
    assert sent["searchConfig"] == {
        "query": "ai", "mode": "scrape", "limit": 10,
        "filters": {"timeRange": "week", "country": "de", "lang": "en"},
        "scrapeOptions": {"onlyMainContent": False}, "outputFormats": ["markdown", "rawHtml"],
    }
    assert sent["formats"] == ["markdown", "rawHtml"]

    await maxun.search.create("Q", SearchConfig(query="ai", mode="scrape", country="gb", page_options=PageOptions(wait_for=5)))
    cfg = body(route)["searchConfig"]
    assert cfg["filters"] == {"country": "gb"} and cfg["scrapeOptions"] == {"waitFor": 5}
    assert "country" not in cfg and "pageOptions" not in cfg

    await maxun.search.create("Q", {"query": "ai", "filters": {"lang": "FR"}})
    assert body(route)["searchConfig"]["filters"] == {"lang": "fr"}
    await maxun.search("Q", "ai")
    assert "filters" not in body(route)["searchConfig"]


async def test_search_page_options_warn_in_discover_mode(mock, maxun):
    route = mock.post("search").respond(201, json={"data": robot_record(type_="search")})
    with pytest.warns(UserWarning, match='page_options only apply in mode="scrape"'):
        await maxun.search("Q", "ai", page_options={"wait_for": 100})
    assert body(route)["searchConfig"]["scrapeOptions"] == {"waitFor": 100}


@pytest.mark.parametrize("country, lang, err", [
    ("usa", None, ValueError), ("u1", None, ValueError), (None, "eng", ValueError),
    (1, None, TypeError), (None, ["en"], TypeError),
])
async def test_search_rejects_bad_country_lang(maxun, country, lang, err):
    with pytest.raises(err):
        await maxun.search("Q", "ai", country=country, lang=lang)


@pytest.mark.parametrize("options, err, match", [
    ({"wait_for": -1}, ValueError, "wait_for"),
    ({"wait_for": 60001}, ValueError, "wait_for"),
    ({"wait_for": True}, TypeError, "wait_for"),
    ({"timeout": 999}, ValueError, "timeout"),
    ({"timeout": 120001}, ValueError, "timeout"),
    ({"timeout": "5000"}, TypeError, "timeout"),
    ({"wait_for_selector": "x" * 501}, ValueError, "wait_for_selector"),
    ({"include_tags": ["a"] * 51}, ValueError, "at most 50"),
    ({"exclude_tags": ["x" * 501]}, ValueError, "500"),
    ({"exclude_tags": [""]}, ValueError, "empty"),
    ({"include_tags": [1]}, TypeError, "include_tags"),
    ({"headers": {f"h{i}": "v" for i in range(51)}}, ValueError, "at most 50"),
    ({"headers": {"X-A": "v" * 4097}}, ValueError, "4096"),
    ({"headers": {"X-A": "a\nb"}}, ValueError, "single-line"),
    ({"headers": {"Host": "e.com"}}, ValueError, "Host"),
    ({"headers": {"content-length": "1"}}, ValueError, "content-length"),
    ({"headers": {"Cookie": "a=b"}}, ValueError, "cookies"),
    ({"headers": {"bad header": "v"}}, ValueError, "invalid header name"),
    ({"headers": {"X-A": 1}}, TypeError, "X-A"),
    ({"headers": ["X-A"]}, TypeError, "headers"),
    ({"cookies": [{"name": "a", "value": "b"}] * 101}, ValueError, "at most 100"),
    ({"cookies": [{"name": 1, "value": "b"}]}, TypeError, "name"),
    ({"cookies": [{"name": "a", "value": None}]}, TypeError, "value"),
    ({"cookies": [{"name": " ", "value": "b"}]}, ValueError, "name"),
    ({"cookies": [{"name": "a", "value": "b", "secure": True}]}, ValueError, "Unknown"),
    ({"cookies": "a=b"}, TypeError, "cookies"),
    ({"block_ads": "yes"}, TypeError, "block_ads"),
    ({"onlyMainContent": 1}, TypeError, "only_main_content"),
    ({"waitUntil": "load"}, ValueError, "Unknown"),
    ("wait", TypeError, "page_options"),
])
async def test_page_options_validation(maxun, options, err, match):
    with pytest.raises(err, match=match):
        await maxun.scrape("S", "https://e.com", page_options=options)


async def test_mobile_only_for_scrape(maxun):
    with pytest.raises(ValueError, match="mobile only applies to scrape"):
        await maxun.crawl("C", "https://e.com", page_options={"mobile": True})
    with pytest.raises(ValueError, match="mobile only applies to scrape"):
        await maxun.search("Q", "ai", mode="scrape", page_options=ScrapePageOptions(mobile=False))


async def test_raw_html_format_accepted_and_documents_unchanged(maxun):
    from maxun.scrape import SCRAPE_FORMATS
    from maxun.client import DOCUMENT_PARSE_FORMATS
    assert "rawHtml" in SCRAPE_FORMATS and "rawHtml" not in DOCUMENT_PARSE_FORMATS
    with pytest.raises(ValueError, match="Invalid formats"):
        await maxun.scrape("S", "https://e.com", formats=["raw_html"])


NOTICE = {"action": "crawl", "stopReason": "time_limit", "truncated": True, "itemsCollected": 12, "detail": "x"}


async def test_run_result_notices_and_raw_html(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record()})
    raw = {"runId": "x", "status": "success", "isTruncated": True, "notices": [NOTICE],
           "data": {"markdown": "m", "rawHtml": "<html><body>m</body></html>"}}
    mock.post("robots/r1/execute").respond(json={"data": raw})
    robot = await maxun.robots.get("r1")
    result = await robot.run(formats=["rawHtml"])
    assert result.raw_html == "<html><body>m</body></html>" and result["rawHtml"] == result.raw_html
    assert result.is_truncated is True and result.notices == [NOTICE]
    assert result["isTruncated"] is True and result["notices"] == [NOTICE]

    # Servers that send nothing (or no notices) give safe defaults and keep the dict unchanged.
    mock.post("robots/r1/execute").respond(json={"data": {"runId": "y", "status": "success",
                                                          "isTruncated": False, "notices": [],
                                                          "data": {"markdown": "m"}}})
    result = await robot.run()
    assert result.is_truncated is False and result.notices == [] and result.raw_html is None
    assert dict(result) == {"runId": "y", "status": "success", "markdown": "m"}
    mock.post("robots/r1/execute").respond(json={"data": {"runId": "z", "status": "success", "data": {}}})
    result = await robot.run()
    assert result.is_truncated is False and result.notices == []

    # A notice that is not a truncation is listed, but is_truncated stays False.
    done = {**NOTICE, "stopReason": "limit_reached", "truncated": False}
    mock.post("robots/r1/execute").respond(json={"data": {"runId": "w", "status": "success", "notices": [done]}})
    result = await robot.run()
    assert result.is_truncated is False and result.notices == [done] and result["isTruncated"] is False


async def test_stored_runs_notices_and_raw_html(mock, maxun):
    stored = {
        "runId": "a", "status": "success", "notices": [NOTICE],
        "serializableOutput": {"scrape": {"rawHtml": [{"content": "<html/>"}], "markdown": [{"content": "m"}]}},
    }
    legacy = {"runId": "b", "status": "success", "serializableOutput": {"_notices": [NOTICE]}}
    plain = {"runId": "c", "status": "success", "serializableOutput": {}}
    mock.get("robots/r1").respond(json={"data": robot_record()})
    mock.get("robots/r1/runs").respond(json={"data": [stored, legacy, plain]})
    robot = await maxun.robots.get("r1")
    a, b, c = await robot.get_runs()
    assert a.is_truncated and a.notices == [NOTICE] and "notices" not in a  # summary dict unchanged
    assert a.result.raw_html == "<html/>" and a.result.markdown == "m"
    assert a.result.is_truncated and a.result.notices == [NOTICE]
    assert b.is_truncated and b.result.notices == [NOTICE]
    assert c.is_truncated is False and c.notices == [] and c.result.notices == []
    assert "isTruncated" not in c.result and c.result.raw_html is None


def test_page_option_types_exported():
    import maxun
    for name in ("PageOptions", "ScrapePageOptions", "Cookie", "ExtractionNotice"):
        assert name in maxun.__all__ and hasattr(maxun, name)
    assert issubclass(ScrapePageOptions, PageOptions)


# ---------- crawl/search concurrency, JSON Schema, run errors and page metadata ----------

SCHEMA = {"type": "object", "properties": {"unit_price": {"type": "number"}, "name": {"type": "string"}},
          "required": ["unit_price"]}
METADATA = {"statusCode": 200, "finalUrl": "https://e.com/", "title": "E", "description": "An example",
            "language": "en"}


async def test_crawl_link_options_and_concurrency(mock, maxun):
    route = mock.post("crawl").respond(201, json={"data": robot_record(type_="crawl")})
    await maxun.crawl("Docs", "https://e.com", allow_external_links=True, ignore_query_parameters=True, concurrency=8)
    assert body(route)["crawlConfig"] == {
        "mode": "domain", "limit": 50, "maxDepth": 3, "respectRobots": True, "useSitemap": True,
        "followLinks": True, "allowExternalLinks": True, "ignoreQueryParameters": True, "concurrency": 8,
        "outputFormats": ["markdown"],
    }
    # The server lowers values above 10 or the plan's limit, so they are sent as given.
    await maxun.crawl.create("C", "https://e.com", {"concurrency": 20, "ignore_query_parameters": True})
    cfg = body(route)["crawlConfig"]
    assert cfg["concurrency"] == 20 and cfg["ignoreQueryParameters"] is True
    calls = len(route.calls)
    for bad in (0, -1, 2.5, "3", True):
        with pytest.raises(ValueError, match="concurrency"):
            await maxun.crawl("Docs", "https://e.com", concurrency=bad)
    with pytest.raises(ValueError, match="concurrency"):
        await maxun.crawl.create("C", "https://e.com", {"concurrency": 0})
    assert len(route.calls) == calls


async def test_search_concurrency(mock, cloud_maxun):
    maxun = cloud_maxun
    route = mock.post("search").respond(201, json={"data": robot_record(type_="search")})
    await maxun.search("AI", "AI news", mode="scrape", concurrency=5)
    assert body(route)["searchConfig"] == {"query": "AI news", "mode": "scrape", "limit": 10, "concurrency": 5,
                                            "outputFormats": ["markdown"]}
    with pytest.raises(ValueError, match="concurrency"):
        await maxun.search("AI", "AI news", mode="scrape", concurrency=0)
    with pytest.warns(UserWarning, match="concurrency only applies"):
        await maxun.search("AI", "AI news", concurrency=2)


async def test_llm_extract_sends_schema(mock, cloud_maxun):
    maxun = cloud_maxun
    route = mock.post("extract/llm").respond(json={"success": True, "data": {"robotId": "r9"}})
    mock.get("robots/r9").respond(json={"data": robot_record("r9", type_="extract")})
    await maxun.extract("Prices", "https://e.com", prompt="prices", schema=SCHEMA)
    # Sent exactly as written: snake_case property names are not camelCased.
    assert body(route) == {"prompt": "prices", "url": "https://e.com", "robotName": "Prices", "schema": SCHEMA}
    await maxun.extract.from_prompt("prices", name="P", schema=SCHEMA)
    assert body(route)["schema"] == SCHEMA
    with pytest.raises(TypeError, match="JSON Schema"):
        await maxun.extract("X", prompt="x", schema='{"type": "object"}')
    with pytest.raises(TypeError, match="schema goes with prompt"):
        maxun.extract("X", "https://e.com", schema=SCHEMA)


async def test_document_extract_sends_schema_as_json_text(mock, cloud_maxun):
    maxun = cloud_maxun
    route = mock.post("robots/document").respond(201, json={"data": robot_record("d1", type_="doc-extract")})
    await maxun.documents.extract("Invoice", b"bytes", "totals", file_name="a.pdf", schema=SCHEMA)
    content = route.calls[-1].request.content.decode()
    assert f'name="schema"\r\n\r\n{json.dumps(SCHEMA)}\r\n' in content
    await maxun.documents.extract("Invoice", b"bytes", "totals", file_name="a.pdf")
    assert 'name="schema"' not in route.calls[-1].request.content.decode()


async def test_run_error_code_and_page_metadata(mock, maxun):
    ok = {
        "id": "1", "runId": "ok", "status": "success", "robotMetaId": "r1", "error": None,
        "serializableOutput": {
            "scrape": {"markdown": [{"content": "# E"}], "metadata": [METADATA]},
            "crawl": [{"url": "https://e.com/a", "metadata": {**METADATA, "statusCode": 404}}],
            "_notices": [{"action": "scrape", "stopReason": "http_error", "truncated": False,
                          "itemsCollected": 1, "detail": "HTTP 404 for https://e.com/a"}],
        },
    }
    bad = {"id": "2", "runId": "bad", "status": "failed", "robotMetaId": "r1", "serializableOutput": {},
           "error": {"code": "captcha", "message": "The page showed a CAPTCHA"}}
    v1 = {"id": "3", "runId": "v1", "status": "failed", "error": "Timed out", "errorCode": "timeout"}
    mock.get("robots/r1").respond(json={"data": robot_record()})
    mock.get("robots/r1/runs").respond(json={"data": [ok, bad, v1]})
    robot = await maxun.robots.get("r1")
    a, b, c = await robot.get_runs()
    assert a.error is None and a.error_code is None
    assert a.result.metadata == METADATA and a.result["metadata"] == METADATA
    assert a.result.crawl_data[0]["metadata"]["statusCode"] == 404
    assert a.result.notices[0]["stopReason"] == "http_error"
    assert a.result.error_code is None and "error" not in a.result
    assert b.error_code == "captcha" and b.error == {"code": "captcha", "message": "The page showed a CAPTCHA"}
    assert b.result.error_code == "captcha" and b.result["error"]["code"] == "captcha"
    assert c.error == {"code": "timeout", "message": "Timed out"}


async def test_run_failure_has_error_code(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record()})
    mock.post("robots/r1/execute").respond(500, json={
        "error": "Failed to execute robot", "message": "Navigation timed out", "code": "timeout",
        "run": {"runId": "run1", "status": "failed", "error": {"code": "timeout", "message": "Navigation timed out"}},
    })
    robot = await maxun.robots.get("r1")
    with pytest.raises(RunFailedError) as info:
        await robot.run()
    assert info.value.code == "timeout" and info.value.run["runId"] == "run1"


def test_new_types_exported():
    import maxun
    from typing import get_args

    assert {"http_error", "context_truncated"} <= set(get_args(maxun.ExtractionStopReason))
    assert "captcha" in get_args(maxun.RunErrorCode)
    assert maxun.RunError and maxun.PageMetadata and maxun.JsonSchema
