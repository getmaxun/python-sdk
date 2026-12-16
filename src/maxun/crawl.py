import dataclasses
from typing import Any, Dict, List, Optional, Union

from ._naming import check_name, check_no_extra, check_url
from ._json_options import check_json_for_cloud
from ._page_options import build_page_options, pop_page_options, require_pdf_cloud
from ._resource import Resource
from ._utils import check_concurrency, to_payload
from .llm_options import build_llm_payload
from .robot import Robot
from .scrape import check_formats
from .types import CrawlConfig, CrawlMode, Format, JsonOptions, LLMProvider, PageOptions


class Crawl(Resource):
    """Visit many pages of a site, starting from one URL, and scrape each one."""

    robot_types = ("crawl",)

    async def create(
        self,
        name: str,
        url: str,
        crawl_config: Optional[Union[CrawlConfig, Dict[str, Any]]] = None,
        formats: Optional[List[Format]] = None,
        llm_provider: Optional[LLMProvider] = None,
        llm_model: Optional[str] = None,
        llm_api_key: Optional[str] = None,
        llm_base_url: Optional[str] = None,
        monitor: Optional[bool] = None,
        page_options: Optional[Union[PageOptions, Dict[str, Any]]] = None,
        json_options: Optional[Union[JsonOptions, Dict[str, Any]]] = None,
    ) -> Robot:
        """Create a crawl robot. Run it with ``await robot.run()`` and read
        ``result.crawl_data`` (one entry per page).

        :param crawl_config: A :class:`CrawlConfig` or dict. Defaults to the same
            domain, up to 50 pages, 3 links deep, using the sitemap.
            ``allow_external_links``, ``ignore_query_parameters`` and
            ``concurrency`` (1-10, lowered to your plan's limit) are sent as given.
        :param formats: What to capture from each page. Defaults to ["markdown"].
        :param llm_*: Self-hosted Maxun only, needed for the ``summary`` format.
        :param monitor: Compare every run with the previous one.
        :param page_options: A :class:`PageOptions` or dict applied to every
            crawled page. Overrides ``crawl_config.page_options``. PDF links are
            skipped unless ``parse_pdf`` is True (Maxun Cloud only).
        :param json_options: Maxun Cloud only. With ``"json"`` in ``formats``:
            ``{"prompt": ..., "schema": ...}`` saying what to extract from each
            page. Sent as ``crawlConfig.jsonOptions``.
        """
        if not url:
            raise ValueError("url is required")

        config = crawl_config if crawl_config is not None else CrawlConfig()
        if isinstance(config, dict):
            config = dict(config)
            config_page_options = pop_page_options(config)
            # Fill in the same defaults as CrawlConfig so a partial dict still crawls.
            config = {**to_payload(CrawlConfig()), **to_payload(config)}
        else:
            config_page_options = getattr(config, "page_options", None)
            if dataclasses.is_dataclass(config):
                config = dataclasses.replace(config, page_options=None)
        payload = to_payload(config)
        check_concurrency(payload.get("concurrency"))
        scrape_options = build_page_options(
            page_options if page_options is not None else config_page_options, allow_mobile=False
        )
        if scrape_options:
            payload["scrapeOptions"] = scrape_options
        require_pdf_cloud(self.client, scrape_options)
        checked_formats = check_formats(formats)
        checked_json = check_json_for_cloud(self.client, checked_formats, json_options)
        if checked_json:
            payload["jsonOptions"] = checked_json

        robot_data = await self.client.create_crawl_robot(
            url,
            {
                "name": name,
                "crawlConfig": payload,
                **({"formats": checked_formats} if checked_formats else {}),
                **build_llm_payload(llm_provider, llm_model, llm_api_key, llm_base_url),
            },
        )
        return await self._after_create(robot_data, monitor)

    async def __call__(
        self,
        name: str,
        url: Optional[str] = None,
        *args: Any,
        mode: CrawlMode = "domain",
        limit: int = 50,
        max_depth: int = 3,
        include_paths: Optional[List[str]] = None,
        exclude_paths: Optional[List[str]] = None,
        use_sitemap: bool = True,
        follow_links: bool = True,
        respect_robots: bool = True,
        formats: Optional[List[Format]] = None,
        monitor: Optional[bool] = None,
        llm_provider: Optional[LLMProvider] = None,
        llm_model: Optional[str] = None,
        llm_api_key: Optional[str] = None,
        llm_base_url: Optional[str] = None,
        page_options: Optional[Union[PageOptions, Dict[str, Any]]] = None,
        allow_external_links: Optional[bool] = None,
        ignore_query_parameters: Optional[bool] = None,
        concurrency: Optional[int] = None,
        json_options: Optional[Union[JsonOptions, Dict[str, Any]]] = None,
    ) -> Robot:
        """Create a crawl robot::

            robot = await maxun.crawl("Docs", "https://docs.example.com", limit=20, formats=["markdown"])

        :param name: Robot name, as shown in Maxun.
        :param url: Where the crawl starts.
        :param mode: Stay on the same ``"domain"``, ``"subdomain"`` or URL ``"path"``.
        :param limit: Maximum number of pages.
        :param max_depth: How many links deep to follow.
        :param include_paths: URL patterns to keep, e.g. ``["/blog/*"]``.
        :param exclude_paths: URL patterns to skip.
        :param formats: What to capture from each page. Defaults to ["markdown"].
        :param monitor: Compare every run with the previous one.
        :param llm_*: Self-hosted Maxun only, needed for the ``summary`` format.
        :param page_options: A :class:`PageOptions` or dict applied to every page,
            e.g. ``{"exclude_tags": ["nav"], "block_ads": True}``.
        :param allow_external_links: Also follow links to other domains (still
            bounded by ``limit``, ``max_depth`` and robots.txt). Default False.
        :param ignore_query_parameters: Treat URLs that differ only in their
            query string as the same page. Default False.
        :param concurrency: Pages loaded in parallel, 1-10 (server default 3).
            Runs use at most your plan's limit (None 1, Trial 2, Pay as you go 3,
            Starter 3, Growth 5, Pro 8, Elite 10); higher values are lowered, not rejected.
        :param json_options: Maxun Cloud only. With ``"json"`` in ``formats``:
            ``{"prompt": ..., "schema": ...}`` saying what to extract from each page.
        """
        call = "maxun.crawl(name, url, ...)"
        check_no_extra(args, call)
        url = check_url(url, call, name)
        name = check_name(name, call)
        check_formats(formats)
        config = CrawlConfig(
            mode=mode, limit=limit, max_depth=max_depth, include_paths=include_paths,
            exclude_paths=exclude_paths, use_sitemap=use_sitemap, follow_links=follow_links,
            respect_robots=respect_robots, page_options=page_options,
            allow_external_links=allow_external_links, ignore_query_parameters=ignore_query_parameters,
            concurrency=check_concurrency(concurrency),
        )
        return await self.create(
            name, url, config, formats=formats, llm_provider=llm_provider, llm_model=llm_model,
            llm_api_key=llm_api_key, llm_base_url=llm_base_url, monitor=monitor, json_options=json_options,
        )
