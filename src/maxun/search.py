import dataclasses
from typing import Any, Dict, List, Optional, Union

from ._naming import check_name, check_no_extra
from ._json_options import check_json_for_cloud
from ._page_options import build_page_options, pop_page_options, require_pdf_cloud
from ._resource import Resource
from ._utils import check_concurrency, to_payload, warn
from .llm_options import build_llm_payload
from .robot import Robot
from .scrape import check_formats
from .types import Format, JsonOptions, LLMProvider, PageOptions, SearchConfig, SearchMode, SearchTimeRange


def _check_code(value: Any, name: str, example: str) -> Optional[str]:
    """Country and language codes are two letters, sent lowercase."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a two-letter code string, e.g. {example!r}.")
    code = value.strip().lower()
    if len(code) != 2 or not code.isascii() or not code.isalpha():
        raise ValueError(f"{name} must be a two-letter code, e.g. {example!r}; got {value!r}.")
    return code


class Search(Resource):
    """Search the web (DuckDuckGo) and optionally scrape every result."""

    robot_types = ("search",)

    async def create(
        self,
        name: str,
        search_config: Union[SearchConfig, Dict[str, Any], str],
        formats: Optional[List[Format]] = None,
        llm_provider: Optional[LLMProvider] = None,
        llm_model: Optional[str] = None,
        llm_api_key: Optional[str] = None,
        llm_base_url: Optional[str] = None,
        page_options: Optional[Union[PageOptions, Dict[str, Any]]] = None,
        monitor: Optional[bool] = None,
        json_options: Optional[Union[JsonOptions, Dict[str, Any]]] = None,
    ) -> Robot:
        """Create a search robot. Run it with ``await robot.run()`` and read
        ``result.search_data``.

        :param search_config: A :class:`SearchConfig`, a dict, or just the query
            string. ``mode="discover"`` (default) returns titles/URLs/snippets only;
            ``mode="scrape"`` also scrapes each result.
        :param formats: What to capture from each result in scrape mode.
            Defaults to ["markdown"].
        :param llm_*: Self-hosted Maxun only, needed for the ``summary`` format.
        :param page_options: A :class:`PageOptions` or dict applied to every
            scraped result (scrape mode). Overrides ``search_config.page_options``.
        :param monitor: Maxun Cloud only. Compare every run with the previous
            one; read ``result.changed_pages``.
        :param json_options: Maxun Cloud only, scrape mode. With ``"json"`` in
            ``formats``: ``{"prompt": ..., "schema": ...}`` saying what to
            extract from each result. Sent as ``searchConfig.jsonOptions``.

        ``country``, ``lang`` and ``concurrency`` are Maxun Cloud only.
        """
        if isinstance(search_config, str):
            search_config = SearchConfig(query=search_config)
        if not search_config:
            raise ValueError("search_config is required")

        if isinstance(search_config, dict):
            config = dict(search_config)
        else:
            config = {f.name: getattr(search_config, f.name) for f in dataclasses.fields(search_config)}
        config_page_options = pop_page_options(config)
        defaults = to_payload(SearchConfig(query=""))
        payload = {**defaults, **to_payload(config)}
        if not payload.get("query"):
            raise ValueError("A search query is required")
        if payload.get("mode") not in ("discover", "scrape"):
            raise ValueError('mode must be "discover" or "scrape"')

        filters = dict(payload.get("filters") or {})
        time_range = payload.pop("timeRange", None)
        if time_range:
            filters["timeRange"] = time_range
        for key, example in (("country", "us"), ("lang", "en")):
            value = payload.pop(key, None)
            if value is None:
                value = filters.get(key)
            code = _check_code(value, key, example)
            if code:
                filters[key] = code
            else:
                filters.pop(key, None)
        if filters:
            payload["filters"] = filters
        else:
            payload.pop("filters", None)

        scrape_options = build_page_options(
            page_options if page_options is not None else config_page_options, allow_mobile=False
        )
        if scrape_options:
            payload["scrapeOptions"] = scrape_options
        require_pdf_cloud(self.client, scrape_options)

        if payload["mode"] == "discover" and ((formats and "json" in formats) or json_options is not None):
            raise ValueError('The "json" format only works in mode="scrape"; a discover search does not open the results.')
        checked_formats = check_formats(formats)
        checked_json = check_json_for_cloud(self.client, checked_formats, json_options)
        if checked_json:
            payload["jsonOptions"] = checked_json

        check_concurrency(payload.get("concurrency"))
        if payload.get("concurrency") is not None and payload["mode"] == "discover":
            warn('concurrency only applies in mode="scrape"; a discover search does not open the results.')
        if formats and payload["mode"] == "discover":
            warn('formats only apply in mode="scrape"; a discover search returns result links only. Pass mode="scrape" to scrape each result.')
        if scrape_options and payload["mode"] == "discover":
            warn('page_options only apply in mode="scrape"; a discover search does not open the results. Pass mode="scrape" to scrape each result.')

        robot_data = await self.client.create_search_robot(
            {
                "name": name,
                "searchConfig": payload,
                **({"formats": checked_formats} if checked_formats else {}),
                **({"monitor": bool(monitor)} if monitor is not None else {}),
                **build_llm_payload(llm_provider, llm_model, llm_api_key, llm_base_url),
            }
        )
        return Robot(self.client, robot_data)

    async def __call__(
        self,
        name: str,
        query: Optional[str] = None,
        *args: Any,
        mode: SearchMode = "discover",
        limit: int = 10,
        time_range: Optional[SearchTimeRange] = None,
        country: Optional[str] = None,
        lang: Optional[str] = None,
        formats: Optional[List[Format]] = None,
        llm_provider: Optional[LLMProvider] = None,
        llm_model: Optional[str] = None,
        llm_api_key: Optional[str] = None,
        llm_base_url: Optional[str] = None,
        page_options: Optional[Union[PageOptions, Dict[str, Any]]] = None,
        concurrency: Optional[int] = None,
        monitor: Optional[bool] = None,
        json_options: Optional[Union[JsonOptions, Dict[str, Any]]] = None,
    ) -> Robot:
        """Create a search robot::

            robot = await maxun.search("AI news", "AI model releases", mode="discover", time_range="week")

        :param name: Robot name, as shown in Maxun.
        :param query: What to search for.
        :param mode: ``"discover"`` (default) returns titles, URLs and snippets;
            ``"scrape"`` also opens and scrapes every result.
        :param limit: Number of results.
        :param time_range: ``"day"``, ``"week"``, ``"month"`` or ``"year"``.
        :param country: Maxun Cloud only. Search region, an ISO 3166-1 alpha-2 code such as ``"us"`` or ``"de"``.
        :param lang: Maxun Cloud only. Search language, an ISO 639-1 code such as ``"en"``.
        :param formats: What to capture from each result in scrape mode. Defaults to ["markdown"].
        :param llm_*: Self-hosted Maxun only, needed for the ``summary`` format.
        :param page_options: A :class:`PageOptions` or dict applied to every
            scraped result (scrape mode only).
        :param concurrency: Scrape mode: results scraped in parallel, 1-10
            (server default 3). Runs use at most your plan's limit (None 1,
            Trial 2, Pay as you go 3, Starter 3, Growth 5, Pro 8, Elite 10);
            higher values are lowered, not rejected. Maxun Cloud only.
        :param monitor: Maxun Cloud only. Compare every run with the previous one.
        :param json_options: Maxun Cloud only, scrape mode. With ``"json"`` in
            ``formats``: ``{"prompt": ..., "schema": ...}`` saying what to extract.
        """
        call = "maxun.search(name, query, ...)"
        check_no_extra(args, call)
        name = check_name(name, call)
        if not isinstance(query, str) or not query.strip():
            raise ValueError("maxun.search(name, query, ...) needs a search query, e.g. maxun.search('AI news', 'AI model releases').")
        config = SearchConfig(
            query=query.strip(), mode=mode, limit=limit, time_range=time_range, country=country, lang=lang,
            concurrency=check_concurrency(concurrency),
        )
        return await self.create(
            name, config, formats=formats, llm_provider=llm_provider, llm_model=llm_model,
            llm_api_key=llm_api_key, llm_base_url=llm_base_url, page_options=page_options, monitor=monitor,
            json_options=json_options,
        )
