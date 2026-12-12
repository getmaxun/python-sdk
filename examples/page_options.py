"""Control how pages are loaded and cleaned, and check whether a run stopped early."""
import asyncio

from dotenv import load_dotenv
from maxun import Cookie, Maxun, PageOptions, ScrapePageOptions

load_dotenv()


async def main():
    async with Maxun() as maxun:
        # Scrape: wait for the content, keep only the article, send a cookie, use a phone viewport.
        robot = await maxun.scrape(
            "Example article (mobile)",
            "https://example.com",
            formats=["markdown", "rawHtml"],      # rawHtml = the full page HTML, uncleaned
            page_options=ScrapePageOptions(
                wait_for_selector="main",
                wait_for=1000,                   # extra ms after the page is ready
                include_tags=["main", "article"],
                exclude_tags=[".newsletter-signup"],
                headers={"Accept-Language": "en-US"},
                cookies=[Cookie("consent", "yes")],
                mobile=True,
                block_ads=True,
            ),
        )
        result = await robot.run()
        print(result.markdown[:500] if result.markdown else "(no markdown)")
        print(len(result.raw_html or ""), "characters of raw HTML")

        # Change them later (None clears them).
        await robot.set_page_options({"only_main_content": False})

        # Crawl: the same options (without mobile) apply to every page.
        robot = await maxun.crawl(
            "Example docs crawl",
            "https://example.com",
            limit=10,
            page_options=PageOptions(exclude_tags=["nav", "footer"], timeout=20000),
        )
        result = await robot.run()
        for page in result.crawl_data:
            print((page.get("metadata") or {}).get("url") or page.get("url"))

        # Search in German results from Germany, scraping each result.
        robot = await maxun.search(
            "German AI news",
            "KI Nachrichten",
            mode="scrape",
            limit=5,
            country="de",  # country and lang: Maxun Cloud only
            lang="de",
            page_options={"only_main_content": True, "block_ads": True},
        )
        result = await robot.run()

        # Did any step stop before it ran out of data (other than your own limit)?
        if result.is_truncated:
            for notice in result.notices:
                print(f"{notice.get('action')} stopped early: {notice.get('stopReason')} "
                      f"after {notice.get('itemsCollected')} items")


asyncio.run(main())
