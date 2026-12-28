"""The ``network`` format: scrape robots on Maxun Cloud only, with page_options.network_urls."""

import json

import pytest
import respx

from maxun import CloudOnlyError, Maxun, ScrapePageOptions

BASE = "http://localhost:8080/api/sdk"
ROBOT = {"id": "db", "recording_meta": {"id": "r1", "name": "R", "type": "scrape"}, "recording": {"workflow": []}}
RESPONSE = {"url": "https://e.com/api/p", "status": 200, "contentType": "application/json", "body": "{}", "encoding": "utf8"}


@pytest.fixture
def mock():
    with respx.mock(base_url=BASE, assert_all_called=False) as m:
        yield m


@pytest.fixture
async def maxun():
    async with Maxun(api_key="k", base_url=BASE) as m:
        m.client.is_cloud = True
        yield m


async def test_payload(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": ROBOT})
    for options in (ScrapePageOptions(network_urls=["*/api/*"], network_scrolls=3, wait_for=5),
                    {"networkUrls": ["*/api/*"], "networkScrolls": 3, "waitFor": 5}):
        await maxun.scrape("S", "https://e.com", formats=["network"], page_options=options)
        meta = json.loads(route.calls[-1].request.content)["meta"]
        assert meta["formats"] == ["network"]
        assert meta["scrapeOptions"] == {"waitFor": 5, "networkScrolls": 3, "networkUrls": ["*/api/*"]}


async def test_network_urls_optional(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": ROBOT})
    await maxun.scrape("S", "https://e.com", formats=["network"])
    meta = json.loads(route.calls[-1].request.content)["meta"]
    assert meta["formats"] == ["network"] and "scrapeOptions" not in meta


@pytest.mark.parametrize("formats, options, err, match", [
    (["markdown"], {"network_urls": ["*"]}, ValueError, "only applies with"),
    (["markdown"], {"network_scrolls": 2}, ValueError, "network_scrolls only applies with"),
    (["network"], {"network_scrolls": 51}, ValueError, "between 0 and 50"),
    (["network"], {"network_scrolls": "2"}, TypeError, "integer"),
    (["network"], {"network_urls": ["*"] * 11}, ValueError, "at most 10"),
    (["network"], {"network_urls": [" "]}, ValueError, "empty"),
    (["network"], {"network_urls": ["x" * 2049]}, ValueError, "2048"),
    (["network"], {"network_urls": [1]}, TypeError, "must be a string"),
])
async def test_validation(maxun, formats, options, err, match):
    with pytest.raises(err, match=match):
        await maxun.scrape("S", "https://e.com", formats=formats, page_options=options)


async def test_scrape_robots_only(maxun):
    with pytest.raises(ValueError, match="Invalid formats: network"):
        await maxun.crawl("C", "https://e.com", formats=["network"])
    with pytest.raises(ValueError, match="Invalid formats: network"):
        await maxun.search("S", "q", mode="scrape", formats=["network"])
    with pytest.raises(ValueError, match="network_urls only applies to scrape"):
        await maxun.crawl("C", "https://e.com", page_options={"network_urls": ["*"]})


async def test_cloud_only(mock, maxun):
    route = mock.post("robots").respond(201, json={"data": ROBOT})
    maxun.client.is_cloud = False
    with pytest.raises(CloudOnlyError):
        await maxun.scrape("S", "https://e.com", formats=["network"], page_options={"network_urls": ["*"]})
    assert not route.called


async def test_results(mock, maxun):
    mock.get("robots/r1").respond(json={"data": ROBOT})
    robot = await maxun.robots.get("r1")

    async def run(data):
        mock.post("robots/r1/execute").respond(json={"data": {
            "runId": "r", "status": "success", "data": {"metadata": {"statusCode": 200}, **data}}})
        return await robot.run()

    found = await run({"network": [RESPONSE]})
    assert found.network == found["network"] == [RESPONSE]
    assert dict(await run({"network": []}))["network"] == []
    without = await run({"markdown": "m"})
    assert without.network == [] and "network" not in dict(without)


async def test_stored_runs(mock, maxun):
    mock.get("robots/r1").respond(json={"data": ROBOT})
    mock.get("robots/r1/runs").respond(json={"data": [
        {"id": "1", "runId": "a", "status": "success", "startedAt": "2026-01-02T00:00:00Z",
         "serializableOutput": {"scrape": {"network": [RESPONSE]}}}]})
    run = (await (await maxun.robots.get("r1")).get_runs())[0]
    assert run.result.network == [RESPONSE]
