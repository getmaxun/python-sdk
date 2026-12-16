"""Structured JSON from pages, crawls and searches, and PDF parsing.

Both are Maxun Cloud only: against a self-hosted server these calls raise
CloudOnlyError before anything is sent. The pydantic model is optional; a
plain JSON Schema dict works the same way.
"""
import asyncio
import json
from typing import List

from dotenv import load_dotenv
from maxun import Maxun

load_dotenv()

try:
    from pydantic import BaseModel

    class Company(BaseModel):
        name: str
        description: str

    class Companies(BaseModel):
        companies: List[Company]

    SCHEMA = Companies  # converted with model_json_schema()
except ImportError:
    SCHEMA = {
        "type": "object",
        "properties": {"companies": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "description": {"type": "string"}}}}},
    }


async def main():
    async with Maxun() as maxun:
        # Scrape: a prompt plus a schema fixes the shape of result.json.
        companies = await maxun.scrape(
            "YC companies (JSON)", "https://www.ycombinator.com/companies",
            formats=["markdown", "json"],
            json_options={"prompt": "The first five companies listed, with their one-line description", "schema": SCHEMA},
        )
        result = await companies.run()
        print(json.dumps(result.json, indent=2))  # None if extraction failed

        # Another question for one run only, without changing the robot.
        once = await companies.run(json_options={"prompt": "Just the company names"})
        print(once.json)

        # Crawl: a prompt alone; Maxun infers one schema so every page has the same keys.
        # parse_pdf=True also parses linked PDFs (crawls skip them by default).
        crawl = await maxun.crawl(
            "YC Blog (JSON)", "https://www.ycombinator.com/blog", mode="path", limit=5,
            formats=["json"], json_options={"prompt": "Post title, author and publication date"},
            page_options={"parse_pdf": True, "max_pdf_pages": 10},
        )
        crawled = await crawl.run()
        for page in crawled.crawl_data:
            metadata = page.get("metadata") or {}
            pdf = f" (PDF, {metadata.get('numPages')} pages)" if metadata.get("contentType") == "application/pdf" else ""
            print(page.get("url", "") + pdf, page.get("json") or page.get("warning") or page.get("errorCode"),
                  f"{metadata.get('creditsUsed', '?')} credits")

        # Scrape a PDF directly: markdown plus PDF metadata.
        report = await maxun.scrape(
            "Bitcoin whitepaper", "https://bitcoin.org/bitcoin.pdf", formats=["markdown"],
            page_options={"max_pdf_pages": 5},
        )
        parsed = await report.run()
        metadata = parsed.metadata or {}
        print(metadata.get("numPages"), "of", metadata.get("totalPages", metadata.get("numPages")), "pages parsed")
        print((parsed.markdown or "")[:500])

        for robot in (companies, crawl, report):
            await robot.delete()


asyncio.run(main())
