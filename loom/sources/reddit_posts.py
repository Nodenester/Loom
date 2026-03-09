"""Reddit posts — top posts from key subreddits via Arctic Shift API (Pushshift replacement)."""

import time
import requests
from datetime import datetime, timezone

from .base import RawEvent, BaseSource
from . import register


SUBREDDITS = [
    "worldnews", "wallstreetbets", "cryptocurrency", "technology",
    "economics", "geopolitics", "sweden", "svenskpolitik",
]


@register("reddit")
class RedditSource(BaseSource):
    """Top Reddit posts (score>=100) from key subreddits."""

    ARCTIC_SHIFT_URL = "https://arctic-shift.photon-reddit.com/api/posts/search"
    PULLPUSH_URL = "https://api.pullpush.io/reddit/search/submission/"

    MAX_RETRIES = 3
    BACKOFF_BASE = 5  # seconds; retry waits = 5, 10, 20

    @property
    def name(self) -> str:
        return "reddit"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        for subreddit in SUBREDDITS:
            try:
                sub_events = self._fetch_subreddit(subreddit, start, end)
                events.extend(sub_events)
                if sub_events:
                    print(f"    r/{subreddit}: {len(sub_events)} posts")
            except Exception as e:
                print(f"    r/{subreddit} error: {e}")
            time.sleep(1.0)
        return events

    def _request_with_retry(self, url: str, params: dict, label: str) -> dict | None:
        """Make a GET request with retry logic and exponential backoff.

        Returns the parsed JSON dict on success, or None on total failure.
        """
        for attempt in range(self.MAX_RETRIES):
            try:
                resp = requests.get(url, params=params, timeout=30)
                if resp.status_code == 429:
                    wait = self.BACKOFF_BASE * (2 ** attempt)
                    print(f"      {label} rate limited (429), waiting {wait}s... (attempt {attempt + 1}/{self.MAX_RETRIES})")
                    time.sleep(wait)
                    continue
                if resp.status_code == 400:
                    print(f"      {label} bad request (400): {resp.text[:200]}")
                    return None
                resp.raise_for_status()
                return resp.json()
            except requests.exceptions.ConnectionError as e:
                wait = self.BACKOFF_BASE * (2 ** attempt)
                print(f"      {label} connection error, retrying in {wait}s... (attempt {attempt + 1}/{self.MAX_RETRIES}): {e}")
                time.sleep(wait)
            except requests.exceptions.Timeout:
                wait = self.BACKOFF_BASE * (2 ** attempt)
                print(f"      {label} timeout, retrying in {wait}s... (attempt {attempt + 1}/{self.MAX_RETRIES})")
                time.sleep(wait)
            except Exception as e:
                print(f"      {label} error: {e}")
                if attempt < self.MAX_RETRIES - 1:
                    time.sleep(self.BACKOFF_BASE * (2 ** attempt))
                else:
                    return None
        return None

    def _fetch_page(self, subreddit: str, after_iso: str, before_iso: str) -> dict | None:
        """Fetch a single page, trying PullPush first (supports score filter), Arctic Shift as fallback."""

        # PullPush uses unix timestamps and 'size' instead of 'limit'
        try:
            after_ts = int(datetime.fromisoformat(after_iso).replace(tzinfo=timezone.utc).timestamp())
            before_ts = int(datetime.fromisoformat(before_iso).replace(tzinfo=timezone.utc).timestamp())
        except Exception:
            after_ts = 0
            before_ts = int(time.time())

        # --- Primary: PullPush (supports score filter) ---
        pullpush_params = {
            "subreddit": subreddit,
            "after": after_ts,
            "before": before_ts,
            "sort": "created_utc",
            "order": "asc",
            "size": 100,
            "score": ">100",
        }
        result = self._request_with_retry(self.PULLPUSH_URL, pullpush_params, "PullPush")
        if result is not None and "data" in result:
            return result

        # --- Fallback: Arctic Shift (no score filter, filter client-side) ---
        print(f"      PullPush failed for r/{subreddit}, trying Arctic Shift fallback...")
        arctic_params = {
            "subreddit": subreddit,
            "after": after_iso,
            "before": before_iso,
            "sort": "asc",
            "limit": 100,
        }
        result = self._request_with_retry(self.ARCTIC_SHIFT_URL, arctic_params, "ArcticShift")
        if result is not None and "data" in result:
            return result

        print(f"      Both APIs failed for r/{subreddit}, skipping page.")
        return {"data": []}

    def _fetch_subreddit(self, subreddit: str, start: datetime, end: datetime) -> list[RawEvent]:
        events = []

        # Arctic Shift uses ISO 8601 date strings
        after_iso = start.strftime("%Y-%m-%dT%H:%M:%S")
        before_iso = end.strftime("%Y-%m-%dT%H:%M:%S")

        while True:
            data = self._fetch_page(subreddit, after_iso, before_iso)
            posts = data.get("data", []) if data else []
            if not posts:
                break

            for post in posts:
                created = post.get("created_utc", 0)
                try:
                    ts = datetime.utcfromtimestamp(created) if created else None
                except (OSError, ValueError, OverflowError):
                    ts = None
                if not ts:
                    continue

                title = post.get("title", "").strip()
                if not title:
                    continue

                try:
                    score = int(post.get("score", 0))
                except (ValueError, TypeError):
                    score = 0

                # Extra safety: skip posts below 100 in case API filter was ignored
                if score < 100:
                    continue

                try:
                    num_comments = int(post.get("num_comments", 0))
                except (ValueError, TypeError):
                    num_comments = 0
                selftext = (post.get("selftext") or "")[:300].strip()

                text = f"[r/{subreddit}] '{title}'"
                if selftext and selftext not in ("[removed]", "[deleted]"):
                    text += f" \u2014 {selftext}"
                text += f" (Score: {score:,}, {num_comments} comments)"

                events.append(RawEvent(
                    timestamp=ts,
                    source=f"reddit:{subreddit}",
                    text=text,
                ))

            # Paginate: advance 'after' to 1 second past the last post
            last_ts = posts[-1].get("created_utc", 0)
            if not last_ts:
                break
            # Convert the last unix timestamp to ISO for the next Arctic Shift page
            try:
                next_after = datetime.utcfromtimestamp(last_ts + 1)
            except (OSError, ValueError, OverflowError):
                break
            new_after_iso = next_after.strftime("%Y-%m-%dT%H:%M:%S")
            if new_after_iso <= after_iso:
                break  # no progress, stop
            after_iso = new_after_iso

            time.sleep(2.0)

        return events
