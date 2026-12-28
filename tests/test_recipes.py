import asyncio
import json

import httpx
import pytest

from maxun import CloudOnlyError, Maxun


def run(coro):
    return asyncio.run(coro)


def client(seen, base_url="https://app.maxun.dev/api/sdk/"):
    maxun = Maxun(api_key="k", base_url=base_url)

    def reply(request):
        seen.append(request)
        return httpx.Response(200, json={"success": True, "data": {"id": "j"}})

    maxun.client.client = httpx.AsyncClient(
        base_url=maxun.client.base_url, headers={"x-api-key": "k"}, transport=httpx.MockTransport(reply)
    )
    return maxun


def test_create_uses_v1_and_omits_what_was_not_given():
    seen = []
    maxun = client(seen)
    job = run(maxun.recipes.create("saas-pricing-watch", targets=[{"url": "https://example.com/pricing"}]))
    assert job["id"] == "j"
    assert str(seen[0].url) == "https://app.maxun.dev/api/v1/recipes/saas-pricing-watch/jobs"
    assert json.loads(seen[0].content) == {"targets": [{"url": "https://example.com/pricing"}]}
    run(maxun.recipes.create("saas-pricing-watch", use_seed_targets=True, schedule=None))
    assert json.loads(seen[1].content) == {"useSeedTargets": True, "schedule": None}


def test_changes_filters():
    seen = []
    run(client(seen).recipes.changes("j", since="2026-01-01", verified_only=True, limit=5))
    assert dict(seen[0].url.params) == {"since": "2026-01-01", "verified": "true", "limit": "5"}


def test_self_hosted_is_refused():
    seen = []
    with pytest.raises(CloudOnlyError):
        run(client(seen, "http://localhost:8080/api/sdk/").recipes.list())
    assert not seen
