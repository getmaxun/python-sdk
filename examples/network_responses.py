"""Read the JSON responses a page loads instead of parsing its HTML (Maxun Cloud)."""
import asyncio
import json

from dotenv import load_dotenv
from maxun import Maxun

load_dotenv()  # reads MAXUN_API_KEY from ../.env


async def main():
    async with Maxun() as maxun:
        robot = await maxun.scrape(
            "Quotes API", "https://quotes.toscrape.com/scroll",
            formats=["network"],
            # page_options={"network_urls": ["*/api/quotes*"]},  # only these; found automatically otherwise
        )
        result = await robot.run()

        for response in result.network:
            print(response["status"], response["url"])
            print(len(json.loads(response["body"])["quotes"]), "quotes")


asyncio.run(main())
