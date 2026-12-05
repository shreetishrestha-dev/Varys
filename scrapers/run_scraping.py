import fcntl
import os
from contextlib import contextmanager

from scrapers.reddit_scraper import RedditScraper

from utils.io import save_json

LOCK_PATH = "data/raw/.reddit_scrape.lock"  # data/raw/ is gitignored


@contextmanager
def reddit_scrape_lock():
    """Let only one pipeline scrape Reddit at a time on this machine.

    All pipelines share one Reddit app's rate limit, so two concurrent scrapes just trigger
    429s for each other. Others wait here instead. The OS releases the lock when the process
    exits, so a killed or crashed run can't leave it stuck.
    """
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    with open(LOCK_PATH, "w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("⏳ Another company's Reddit scrape is running (they share one API rate limit). Waiting for it to finish...")
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            print("✅ Got the Reddit scrape slot.")
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def run_scraping_for_company(company: str, limit: int = 10):
    print(f"🔍 Running scrapers for: {company}")

    with reddit_scrape_lock():
        print("Starting Reddit scraping...")
        reddit_scraper = RedditScraper()
        reddit_results = reddit_scraper.scrape(company=company, limit=limit)
    save_json(reddit_results, f"reddit_{company}.json")
    print(f"✅ Reddit scraping completed for {company}")

    print(f"✅ Scraping completed for {company}")
