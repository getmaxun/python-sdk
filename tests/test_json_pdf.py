"""The "json" format (json_options) and PDF parsing page options (parse_pdf,
max_pdf_pages): request payloads, client-side checks against the server's
limits, pydantic conversion and result parsing. Both are Maxun Cloud only; the
self-hosted gating is in test_cloud.py."""

import json
from typing import List, Literal, Optional

import pytest
import respx

from maxun import JSON_PROMPT_MAX_LENGTH, Maxun, MaxunSync, PageOptions
from maxun._json_options import simplify_schema
from maxun.scrape import SCRAPE_FORMATS

BASE = "http://localhost:8080/api/sdk"
SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string"}, "price": {"type": "number"}},
    "required": ["name"],
}


def robot_record(robot_id="r1", type_="scrape", **meta):
    return {
        "id": "db-" + robot_id,
        "recording_meta": {"id": robot_id, "name": "Robot", "type": type_, **meta},
        "recording": {"workflow": []},
        "webhooks": None,
        "schedule": None,
    }


RUN_RESULT = {"runId": "run1", "status": "success", "hasChanges": False, "changedFormats": [], "data": {}, "screenshots": []}


def body(route, i=-1):
    return json.loads(route.calls[i].request.content)


@pytest.fixture
def mock():
    with respx.mock(base_url=BASE, assert_all_called=False) as m:
        yield m


@pytest.fixture
async def maxun():
    async with Maxun(api_key="k", base_url=BASE) as m:
        m.client.is_cloud = True  # as a maxun.dev base URL would
        yield m


# ---------- payloads ----------

async def test_scrape_sends_json_options_and_pdf_options(mock, maxun):
    assert "json" in SCRAPE_FORMATS
    route = mock.post("robots").respond(201, json={"data": robot_record()})
    await maxun.scrape(
        "Pricing", "https://e.com/pricing", formats=["markdown", "json"],
        json_options={"prompt": "  List every plan  ", "schema": SCHEMA},
        page_options={"parse_pdf": True, "max_pdf_pages": 20},
    )
    assert body(route)["meta"] == {
        "name": "Pricing", "type": "scrape", "url": "https://e.com/pricing", "formats": ["markdown", "json"],
        "jsonOptions": {"prompt": "List every plan", "schema": SCHEMA},
        "scrapeOptions": {"parsePdf": True, "maxPdfPages": 20},
    }
    await maxun.scrape.create("Schema only", "https://e.com", formats=["json"], json_options={"schema": SCHEMA},
                              page_options=PageOptions(max_pdf_pages=5))
    assert body(route)["meta"]["jsonOptions"] == {"schema": SCHEMA}
    assert body(route)["meta"]["scrapeOptions"] == {"maxPdfPages": 5}


async def test_crawl_sends_crawl_config_json_options(mock, maxun):
    route = mock.post("crawl").respond(201, json={"data": robot_record("c1", "crawl")})
    await maxun.crawl(
        "Docs", "https://docs.e.com", formats=["markdown", "json"], json_options={"prompt": "Title and author"},
        page_options={"parsePdf": True, "maxPdfPages": 10},
    )
    sent = body(route)
    assert sent["formats"] == ["markdown", "json"]
    assert sent["crawlConfig"]["outputFormats"] == ["markdown", "json"]
    assert sent["crawlConfig"]["jsonOptions"] == {"prompt": "Title and author"}
    assert sent["crawlConfig"]["scrapeOptions"] == {"parsePdf": True, "maxPdfPages": 10}
    assert "jsonOptions" not in sent
    await maxun.crawl.create("Docs 2", "https://docs.e.com", {"limit": 5}, formats=["json"], json_options={"schema": SCHEMA})
    assert body(route)["crawlConfig"]["jsonOptions"] == {"schema": SCHEMA}


async def test_search_sends_search_config_json_options(mock, maxun):
    route = mock.post("search").respond(201, json={"data": robot_record("s1", "search")})
    await maxun.search(
        "Reports", "annual report pdf", mode="scrape", formats=["json"],
        json_options={"prompt": "Company and year"}, page_options={"max_pdf_pages": 5},
    )
    sent = body(route)
    assert sent["searchConfig"]["outputFormats"] == ["json"]
    assert sent["searchConfig"]["jsonOptions"] == {"prompt": "Company and year"}
    assert sent["searchConfig"]["scrapeOptions"] == {"maxPdfPages": 5}
    with pytest.raises(ValueError, match='only works in mode="scrape"'):
        await maxun.search("D", "q", formats=["json"], json_options={"prompt": "x"})
    assert route.call_count == 1


async def test_run_time_json_options(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record("r1", "scrape", formats=["json"])})
    execute = mock.post("robots/r1/execute").respond(
        json={"data": {**RUN_RESULT, "data": {"json": {"a": 1}, "metadata": []}}}
    )
    robot = await maxun.robots.get("r1")
    await robot.run(formats=["json"], json_options={"prompt": " Only the price "})
    assert body(execute) == {"formats": ["json"], "jsonOptions": {"prompt": "Only the price"}}
    with pytest.raises(ValueError, match="needs a prompt, a schema or both"):
        await robot.run(json_options={})


async def test_set_json_options_and_pdf_page_options(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record("r1", "scrape")})
    put = mock.put("robots/r1").respond(json={"data": robot_record("r1", "scrape")})
    robot = await maxun.robots.get("r1")
    await robot.set_json_options({"schema": SCHEMA}, formats=["markdown", "json"])
    assert body(put) == {"meta": {"jsonOptions": {"schema": SCHEMA}, "formats": ["markdown", "json"]}}
    await robot.set_page_options({"max_pdf_pages": 3})
    assert body(put) == {"meta": {"scrapeOptions": {"maxPdfPages": 3}}}
    mock.get("robots/c1").respond(json={"data": robot_record("c1", "crawl")})
    with pytest.raises(ValueError, match="only be changed on scrape robots"):
        await (await maxun.robots.get("c1")).set_json_options({"prompt": "x"})


# ---------- client-side checks ----------

async def test_json_and_json_options_come_together(mock, maxun):
    routes = [mock.post(p).respond(201, json={"data": robot_record()}) for p in ("robots", "crawl", "search")]
    with pytest.raises(ValueError, match='"json" format needs json_options'):
        await maxun.scrape("P", "https://e.com", formats=["json"])
    with pytest.raises(ValueError, match='add "json" to formats'):
        await maxun.scrape("P", "https://e.com", json_options={"prompt": "x"})
    with pytest.raises(ValueError, match='"json" format needs json_options'):
        await maxun.crawl("C", "https://e.com", formats=["json"])
    with pytest.raises(ValueError, match='add "json" to formats'):
        await maxun.search("S", "q", mode="scrape", formats=["markdown"], json_options={"prompt": "x"})
    assert not any(r.called for r in routes)


@pytest.mark.parametrize("options, error, match", [
    ({}, ValueError, "needs a prompt, a schema or both"),
    ({"prompt": "   "}, ValueError, "needs a prompt, a schema or both"),
    ({"prompt": 5}, TypeError, "prompt must be a string"),
    ({"prompt": "x" * (JSON_PROMPT_MAX_LENGTH + 1)}, ValueError, "at most 5000 characters"),
    ({"prompt": "x", "system_prompt": "y"}, ValueError, "Unknown json_options key"),
    ("extract prices", TypeError, "must be a dict"),
    ({"schema": []}, TypeError, "JSON Schema dict"),
    ({"schema": {"type": "array", "items": {"type": "string"}}}, ValueError, '"type": "object" at the top level'),
    ({"schema": {"type": "object", "properties": {}}}, ValueError, "at least one property"),
    ({"schema": {"type": "object", "properties": {f"f{i}": {"type": "string"} for i in range(2000)}}}, ValueError, "at most 32 KB"),
])
async def test_json_options_shape_and_limits(mock, maxun, options, error, match):
    route = mock.post("robots").respond(201, json={"data": robot_record()})
    with pytest.raises(error, match=match):
        await maxun.scrape("P", "https://e.com", formats=["json"], json_options=options)
    assert not route.called


async def test_object_format_entries_get_a_hint(maxun):
    with pytest.raises(ValueError, match=r'formats=\["json"\] with json_options'):
        await maxun.scrape("P", "https://e.com", formats=[{"type": "json", "prompt": "x"}])


async def test_unsupported_keywords_are_left_to_the_server(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": robot_record()})
    schema = {"type": "object", "properties": {"a": {"type": "string", "minLength": 2}}}
    await maxun.scrape("P", "https://e.com", formats=["json"], json_options={"schema": schema})
    assert body(route)["meta"]["jsonOptions"]["schema"] == schema


@pytest.mark.parametrize("options, error, match", [
    ({"parse_pdf": "yes"}, TypeError, "parse_pdf must be True or False"),
    ({"max_pdf_pages": 0}, ValueError, "between 1 and 500"),
    ({"max_pdf_pages": 501}, ValueError, "between 1 and 500"),
    ({"max_pdf_pages": 2.5}, TypeError, "integer number of pages"),
    ({"max_pdf_pages": True}, TypeError, "integer number of pages"),
])
async def test_pdf_options_are_checked(mock, maxun, options, error, match):
    route = mock.post("robots").respond(201, json={"data": robot_record()})
    with pytest.raises(error, match=match):
        await maxun.scrape("P", "https://e.com", page_options=options)
    assert not route.called


async def test_pdf_options_edges_are_accepted(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": robot_record()})
    await maxun.scrape("P", "https://e.com", page_options={"parse_pdf": False, "max_pdf_pages": 500})
    assert body(route)["meta"]["scrapeOptions"] == {"parsePdf": False, "maxPdfPages": 500}


# ---------- schema conversion ----------

def test_generated_schemas_are_reduced_to_the_server_subset():
    generated = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "name": {"type": "string", "minLength": 1, "title": "Name"},
            "price": {"anyOf": [{"type": "number"}, {"type": "null"}], "default": None},
            "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
            "seller": {"$ref": "#/$defs/Seller"},
            "kind": {"const": "product"},
            "id": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
        },
        "required": ["name", "missing"],
        "$defs": {"Seller": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    }
    assert simplify_schema(generated) == {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "name": {"type": "string", "title": "Name"},
            "price": {"type": ["number", "null"]},
            "tags": {"type": "array", "items": {"type": "string"}},
            "seller": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
            "kind": {"enum": ["product"]},
            "id": {"type": ["string", "integer"]},
        },
        "required": ["name"],
    }
    with pytest.raises(ValueError, match="union of different shapes"):
        simplify_schema({"type": "object", "properties": {"a": {"anyOf": [
            {"type": "object", "properties": {"x": {"type": "string"}}}, {"type": "string"}]}}})
    with pytest.raises(ValueError, match="recursive"):
        simplify_schema({"type": "object", "properties": {"a": {"$ref": "#/$defs/A"}},
                         "$defs": {"A": {"type": "object", "properties": {"a": {"$ref": "#/$defs/A"}}}}})


async def test_pydantic_model_schema(mock, maxun):
    pydantic = pytest.importorskip("pydantic")

    class Seller(pydantic.BaseModel):
        name: str

    class Product(pydantic.BaseModel):
        name: str
        price: Optional[float] = None
        tags: List[str] = []
        kind: Literal["new", "used"]
        seller: Seller

    route = mock.post("robots").respond(201, json={"data": robot_record()})
    await maxun.scrape("P", "https://e.com", formats=["json"], json_options={"schema": Product})
    assert body(route)["meta"]["jsonOptions"]["schema"] == {
        "type": "object",
        "title": "Product",
        "properties": {
            "name": {"type": "string", "title": "Name"},
            "price": {"type": ["number", "null"], "title": "Price"},
            "tags": {"type": "array", "items": {"type": "string"}, "title": "Tags"},
            "kind": {"type": "string", "enum": ["new", "used"], "title": "Kind"},
            "seller": {"type": "object", "title": "Seller", "properties": {"name": {"type": "string", "title": "Name"}},
                       "required": ["name"]},
        },
        "required": ["name", "kind", "seller"],
    }


# ---------- results ----------

async def test_scrape_result_has_json_and_pdf_metadata(mock, maxun):
    metadata = {
        "statusCode": 200, "finalUrl": "https://e.com/report.pdf", "title": "Annual report", "description": None,
        "language": None, "contentType": "application/pdf", "numPages": 50, "totalPages": 120, "pdfOcr": True,
    }
    mock.get("robots/r1").respond(json={"data": robot_record("r1", "scrape", formats=["markdown", "json"])})
    mock.post("robots/r1/execute").respond(
        json={"data": {**RUN_RESULT, "data": {"markdown": "# Report", "json": {"company": "Acme"}, "metadata": metadata}}}
    )
    stored = mock.get("robots/r1/runs/run1")
    result = await (await maxun.robots.get("r1")).run()
    assert result.json == {"company": "Acme"}
    assert result["json"] == {"company": "Acme"}
    assert result.metadata["numPages"] == 50 and result.metadata["totalPages"] == 120
    assert result.metadata["contentType"] == "application/pdf"
    assert not stored.called


async def test_json_missing_from_the_response_is_read_from_the_stored_run(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record("r1", "scrape", formats=["json"])})
    mock.post("robots/r1/execute").respond(json={"data": {**RUN_RESULT, "data": {"metadata": []}}})
    stored = mock.get("robots/r1/runs/run1").respond(json={"data": {
        "runId": "run1", "status": "success", "serializableOutput": {"json": [{"content": {"a": 1}}]}}})
    robot = await maxun.robots.get("r1")
    assert (await robot.run()).json == {"a": 1}

    stored.respond(json={"data": {
        "runId": "run1", "status": "success", "serializableOutput": {"scrape": {"json": [{"content": None}]}}}})
    failed = await robot.run()
    assert failed.json is None and "json" not in failed
    assert (await robot.get_run("run1")).result.json is None


async def test_stored_runs_expose_json(mock, maxun):
    mock.get("robots/r1").respond(json={"data": robot_record("r1", "scrape")})
    mock.get("robots/r1/runs").respond(json={"data": [{"id": "1", "runId": "run1", "status": "success", "serializableOutput": {
        "json": [{"content": {"plans": []}}], "markdown": [{"content": "# P"}]}}]})
    run = await (await maxun.robots.get("r1")).get_latest_run()
    assert run.result.json == {"plans": []}
    assert run.result.markdown == "# P"


async def test_crawl_pages_carry_json_warning_and_pdf_metadata(mock, maxun):
    crawl_data = [
        {"url": "https://e.com/", "json": {"title": "Home"}, "metadata": {"statusCode": 200, "creditsUsed": 5}},
        {"url": "https://e.com/a.pdf", "json": None, "warning": "JSON extraction failed: model returned no valid JSON",
         "metadata": {"statusCode": 200, "contentType": "application/pdf", "numPages": 12, "creditsUsed": 12}},
        {"url": "https://e.com/big.pdf", "error": "PDF is larger than 20 MB", "errorCode": "PDF_TOO_LARGE"},
    ]
    mock.get("robots/c1").respond(json={"data": robot_record("c1", "crawl")})
    mock.post("robots/c1/execute").respond(json={"data": {
        **RUN_RESULT, "data": {"crawlData": crawl_data},
        "notices": [{"action": "crawl", "stopReason": "json_extraction_failed", "truncated": False, "itemsCollected": 1}],
    }})
    result = await (await maxun.robots.get("c1")).run()
    home, pdf, big = result.crawl_data
    assert home["json"] == {"title": "Home"}
    assert pdf["json"] is None and "JSON extraction failed" in pdf["warning"]
    assert pdf["metadata"]["numPages"] == 12 and pdf["metadata"]["creditsUsed"] == 12
    assert big["errorCode"] == "PDF_TOO_LARGE"
    assert result.notices[0]["stopReason"] == "json_extraction_failed"
    assert result.is_truncated is False


def test_sync_client_passes_json_options():
    with respx.mock(base_url=BASE, assert_all_called=False) as mock:
        route = mock.post("robots").respond(201, json={"data": robot_record()})
        with MaxunSync(api_key="k", base_url=BASE) as maxun:
            maxun._async.client.is_cloud = True
            maxun.scrape("P", "https://e.com", formats=["json"], json_options={"prompt": "Prices"})
        assert body(route)["meta"]["jsonOptions"] == {"prompt": "Prices"}
