"""Recipes: ready-made monitors for a use case (vendor terms, SaaS pricing, hiring). Maxun Cloud only."""

from datetime import datetime
from typing import Any, Dict, List, Optional, Union
from urllib.parse import quote

from ._resource import Resource

_DAILY: Any = object()


class Recipes(Resource):
    """Watch pages with a recipe::

        job = await maxun.recipes.create("saas-pricing-watch", targets=[{"url": "https://linear.app/pricing"}])
        await maxun.recipes.run(job["id"])
        changes = await maxun.recipes.changes(job["id"])
    """

    async def list(self) -> List[dict]:  # type: ignore[override]
        """Every recipe, with its page kinds, record schemas and seed targets."""
        return await self.client.request_v1("GET", "recipes")

    async def create(
        self,
        recipe_id: str,
        *,
        targets: Optional[List[Dict[str, str]]] = None,
        use_seed_targets: Optional[bool] = None,
        name: Optional[str] = None,
        schedule: Optional[Dict[str, Any]] = _DAILY,
        alerts_enabled: Optional[bool] = None,
        alert_email: Optional[str] = None,
        objection_days: Optional[int] = None,
    ) -> dict:
        """Start watching pages with a recipe. The first run sets the baseline; later runs report changes.

        ``targets`` are dicts with ``url`` and optionally ``name`` and ``kind``. ``schedule`` takes the
        API's fields (``runEvery``, ``runEveryUnit``, ``timezone``...); it defaults to daily, and ``None``
        means no schedule. ``objection_days`` is for ``vendor-terms-watch`` only.
        """
        body: Dict[str, Any] = {
            "targets": targets,
            "useSeedTargets": use_seed_targets,
            "name": name,
            "alertsEnabled": alerts_enabled,
            "alertEmail": alert_email,
            "objectionDays": objection_days,
        }
        body = {key: value for key, value in body.items() if value is not None}
        if schedule is not _DAILY:
            body["schedule"] = schedule
        return await self.client.request_v1("POST", f"recipes/{quote(recipe_id, safe='')}/jobs", json=body)

    async def jobs(self) -> List[dict]:
        """Recipe jobs on your account."""
        return await self.client.request_v1("GET", "recipe-jobs")

    async def get(self, job_id: str) -> dict:  # type: ignore[override]
        """A recipe job with the health of every page it watches."""
        return await self.client.request_v1("GET", f"recipe-jobs/{quote(job_id, safe='')}")

    async def run(self, job_id: str) -> dict:
        """Start a run now. It finishes in the background."""
        return await self.client.request_v1("POST", f"robots/{quote(job_id, safe='')}/runs", json={})

    async def records(self, job_id: str) -> List[dict]:
        """Current records of every page, from its last validated read."""
        return await self.client.request_v1("GET", f"recipe-jobs/{quote(job_id, safe='')}/records")

    async def changes(
        self,
        job_id: str,
        *,
        since: Optional[Union[str, datetime]] = None,
        verified_only: bool = False,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[dict]:
        """What changed, newest first."""
        params: Dict[str, Any] = {
            "since": since.isoformat() if isinstance(since, datetime) else since,
            "verified": "true" if verified_only else None,
            "limit": limit,
            "offset": offset,
        }
        params = {key: value for key, value in params.items() if value is not None}
        return await self.client.request_v1("GET", f"recipe-jobs/{quote(job_id, safe='')}/changes", params=params)
