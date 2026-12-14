"""Batch scrape (Maxun Cloud only): scrape many URLs in one job.

Shows the one-call form (start + wait), starting a job and paging through its
documents yourself, the failed URLs, and checking a signed webhook.
"""
import asyncio
import hashlib
import hmac
import json

from dotenv import load_dotenv
from maxun import Maxun, verify_webhook_signature

load_dotenv()

URLS = [
    "https://example.com",
    "https://www.iana.org/help/example-domains",
    "not a url",  # dropped and reported in invalidURLs
]


async def main():
    async with Maxun() as maxun:
        # 1. Start and wait until the job is completed, failed or cancelled.
        job = await maxun.batch_scrape(
            URLS,
            formats=["markdown", "links"],
            scrape_options={"only_main_content": True},
            concurrency=2,
            poll_interval=2,
            timeout=600,
        )
        print(f"{job['status']}: {len(job['data'])} documents, {job['creditsUsed']} credits, "
              f"invalid: {', '.join(job['invalidURLs']) or 'none'}")
        for doc in job["data"]:
            print("-", doc["metadata"]["url"], doc["metadata"]["statusCode"], len(doc.get("markdown") or ""), "chars")

        # 2. Or start it and read it yourself.
        started = await maxun.start_batch_scrape(URLS, formats=["markdown"], respect_robots=True, name="Example batch")
        job_id = started["id"]
        first = await maxun.get_batch_scrape_status(job_id, limit=10)
        print(first["status"], f"{first['completed']}/{first['total']}", "more pages" if first.get("next") else "last page")
        finished = await maxun.wait_for_batch_scrape(job_id)
        print("Documents:", len(finished["data"]))
        failed = await maxun.get_batch_scrape_errors(job_id)
        for error in failed["errors"]:
            print("failed", error["url"], error["errorCode"], error["error"])
        for url in failed["robotsBlocked"]:
            print("robots.txt refused", url)

        # 3. Verifying a webhook delivery (normally in your HTTP handler, on the raw body).
        secret = "a-secret-of-16-plus-characters"
        raw_body = json.dumps({"success": True, "type": "batch_scrape.completed", "id": job_id,
                               "webhookId": "w1", "data": [], "error": None, "metadata": None}).encode()
        header = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        print("Signature valid:", verify_webhook_signature(raw_body, header, secret))


asyncio.run(main())
