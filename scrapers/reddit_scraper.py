import hashlib
import random
import time
from datetime import datetime

import praw
from prawcore.exceptions import RequestException, ServerError, TooManyRequests

from config import REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT
from .base import BaseScraper

# Politeness settings. Reddit allows about 100 requests/minute per OAuth app, shared by
# every process using these credentials, so pace ourselves well under that and back off
# hard when told to slow down.
MIN_INTERVAL = 1.0      # seconds between our own requests (plus up to 0.5s jitter)
MAX_ATTEMPTS = 6        # per API call, including the first try
BASE_DELAY = 2.0        # backoff ceiling doubles per retry: 4, 8, 16, 32, 64, 120...
MAX_DELAY = 120.0
MAX_SERVER_WAIT = 600.0  # honor Retry-After / rate-limit reset up to Reddit's 10-minute window

RETRYABLE = (TooManyRequests, ServerError, RequestException)


def _server_requested_wait(error) -> float:
    """Seconds Reddit asked us to wait (Retry-After, or time until the rate-limit window resets)."""
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    for name in ("retry-after", "x-ratelimit-reset"):
        try:
            return float(headers[name])
        except (KeyError, TypeError, ValueError):
            continue
    return 0.0


def backoff_delay(attempt: int, error=None) -> float:
    """Exponential backoff with "equal jitter": half the ceiling is fixed and half random, so
    a retry never fires immediately after a 429 (as "full jitter" can), while concurrent
    clients still spread out. Never shorter than what the server asked for."""
    ceiling = min(MAX_DELAY, BASE_DELAY * 2 ** attempt)
    delay = ceiling / 2 + random.uniform(0, ceiling / 2)
    server_wait = min(_server_requested_wait(error), MAX_SERVER_WAIT) if error is not None else 0.0
    if server_wait > delay:
        delay = server_wait + random.uniform(0, 1)
    return delay


class RedditScraper(BaseScraper):
    def __init__(self):
        self.reddit = praw.Reddit(
            client_id=REDDIT_CLIENT_ID,
            client_secret=REDDIT_CLIENT_SECRET,
            user_agent=REDDIT_USER_AGENT
        )
        self._next_request_at = 0.0
        self.skipped = []

    def _pace(self):
        wait = self._next_request_at - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._next_request_at = time.monotonic() + MIN_INTERVAL + random.uniform(0, 0.5)

    def _call(self, fn, what: str):
        """Make one Reddit API call politely: paced, and retried with exponential backoff and
        jitter on rate limits (429), server errors and network errors. Returns None if every
        attempt failed; the caller skips that item and a later re-run picks it up."""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._pace()
            try:
                return fn()
            except RETRYABLE as e:
                if attempt == MAX_ATTEMPTS:
                    print(f"⚠️ Giving up on {what} after {MAX_ATTEMPTS} attempts ({e}). Skipping it; a later re-run will retry.")
                    self.skipped.append(what)
                    return None
                delay = backoff_delay(attempt, e)
                print(f"⏳ {type(e).__name__} ({e}) on {what}. Waiting {delay:.1f}s before attempt {attempt + 1}/{MAX_ATTEMPTS}.")
                time.sleep(delay)
                # The backoff sleep already spaced this retry out; don't add a pacing gap on top.
                self._next_request_at = 0.0
        return None

    def scrape(self, company: str, limit: int = 10):
        target_subs = ["technepal", "Nepal", "NepalJobs", "careerguidance", "ITCareerQuestions"]
        review_keywords = ["experience", "review", "working at", "work at", "join", "intern at", "interview at", "salary"]

        results = []
        seen_hashes = set()
        searches = [(sub, keyword) for sub in target_subs for keyword in review_keywords]

        print(
            f"Running {len(searches)} Reddit searches (up to {limit} results each), about "
            f"{MIN_INTERVAL:.0f}s apart. Each new post costs one extra request for its comments."
        )
        for search_no, (sub, keyword) in enumerate(searches, 1):
            search_query = f"{company} {keyword}"
            found, fetched, relevant = self._scrape_search(company, sub, search_query, limit, seen_hashes, results)
            print(
                f"🔍 [{search_no}/{len(searches)}] r/{sub} \"{search_query}\": {found} results, "
                f"{fetched} new posts fetched, {relevant} mention {company} ({len(results)} so far)"
            )

        if self.skipped:
            print(f"⚠️ Skipped {len(self.skipped)} request(s) that kept failing; re-run later to fill them in.")
        return results

    def _scrape_search(self, company, sub, search_query, limit, seen_hashes, results):
        """One subreddit search. Returns (results found, new posts fetched, posts kept)."""
        # Materialize the listing inside _call so a 429 during the request is retried.
        submissions = self._call(
            lambda: list(self.reddit.subreddit(sub).search(search_query, sort="new", limit=limit)),
            f'search r/{sub} "{search_query}"',
        )
        if submissions is None:
            return 0, 0, 0

        fetched = relevant = 0
        for submission in submissions:
            post_text = f"{submission.title}\n\n{submission.selftext}"
            unique_string = f"{submission.title}-{submission.selftext}"
            post_hash = hashlib.md5(unique_string.encode('utf-8')).hexdigest()
            if post_hash in seen_hashes:
                continue
            seen_hashes.add(post_hash)
            fetched += 1

            mentions_company = company.lower() in post_text.lower()

            # Extract relevant comments that mention the company (one API request per post)
            def fetch_comments(submission=submission):
                submission.comments.replace_more(limit=0)
                return submission.comments.list()

            comments = self._call(fetch_comments, f"comments of {submission.permalink}") or []
            relevant_comments = [c.body for c in comments if company.lower() in c.body.lower()]

            if mentions_company or relevant_comments:
                relevant += 1
                results.append({
                    "source": f"r/{sub}",
                    "company": company,
                    "rating": None,
                    "review": post_text.strip(),
                    "comments": relevant_comments,
                    "date": datetime.utcfromtimestamp(submission.created_utc).isoformat(),
                    "role": None,
                    "post_url": f"https://reddit.com{submission.permalink}"
                })

        return len(submissions), fetched, relevant
