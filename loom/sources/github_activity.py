"""GitHub Archive — trending repos, star surges, major releases."""

import gzip
import io
import json
import time
import requests
from datetime import datetime, timedelta
from collections import defaultdict

from .base import RawEvent, BaseSource
from . import register

# Only fetch hour 15 UTC (peak GitHub activity) instead of all 24 hours.
# Each hourly archive is 200-500MB compressed; fetching all 24 is catastrophic.
# We multiply counts by 24 to estimate daily totals.
SAMPLE_HOUR = 15
HOUR_SCALE_FACTOR = 24
MAX_CONTENT_LENGTH = 300 * 1024 * 1024  # 300 MB — skip files larger than this
MAX_RETRIES = 2
RETRY_DELAY = 10  # seconds
REQUEST_TIMEOUT = 180  # seconds


@register("github")
class GitHubActivitySource(BaseSource):
    """GitHub activity from gharchive.org — daily star/fork/release aggregates."""

    BASE_URL = "https://data.gharchive.org/{date}-{hour}.json.gz"

    @property
    def name(self) -> str:
        return "github"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        current = datetime(start.year, start.month, start.day)

        while current < end:
            try:
                day_events = self._fetch_day(current)
                events.extend(day_events)
                if day_events:
                    print(f"    GitHub {current.date()}: {len(day_events)} repos")
            except Exception as e:
                print(f"    GitHub error {current.date()}: {e}")

            current += timedelta(days=1)
            time.sleep(0.5)

        return events

    def _download_hour(self, url: str) -> requests.Response | None:
        """Download a single gharchive hour file with retry logic and size guard."""
        for attempt in range(1 + MAX_RETRIES):
            try:
                resp = requests.get(url, timeout=REQUEST_TIMEOUT, stream=True)
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()

                # Size guard — skip absurdly large files
                content_length = resp.headers.get("Content-Length")
                if content_length and int(content_length) > MAX_CONTENT_LENGTH:
                    print(f"    Skipping {url}: {int(content_length) / 1e6:.0f}MB exceeds limit")
                    return None

                return resp

            except Exception as e:
                if attempt < MAX_RETRIES:
                    print(f"    Retry {attempt + 1}/{MAX_RETRIES} for {url}: {e}")
                    time.sleep(RETRY_DELAY)
                else:
                    raise

        return None  # unreachable, but keeps type checkers happy

    def _fetch_day(self, date: datetime) -> list[RawEvent]:
        date_str = date.strftime("%Y-%m-%d")

        repo_stars: dict[str, int] = defaultdict(int)
        repo_forks: dict[str, int] = defaultdict(int)
        repo_releases: dict[str, int] = defaultdict(int)
        repo_issues: dict[str, int] = defaultdict(int)
        repo_meta: dict[str, dict] = {}

        url = self.BASE_URL.format(date=date_str, hour=SAMPLE_HOUR)
        resp = self._download_hour(url)
        if resp is None:
            return []

        # Stream-decompress line by line instead of loading everything into memory.
        # resp.content is the compressed bytes; we wrap in BytesIO so gzip can
        # read it as a file object, then iterate lines without holding the full
        # decompressed payload in RAM.
        raw_bytes = io.BytesIO(resp.content)
        with gzip.open(raw_bytes, mode="rt", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                    event_type = event.get("type", "")
                    repo = event.get("repo", {})
                    repo_name = repo.get("name", "")
                    if not repo_name:
                        continue

                    if event_type == "WatchEvent":
                        repo_stars[repo_name] += 1
                    elif event_type == "ForkEvent":
                        repo_forks[repo_name] += 1
                    elif event_type == "ReleaseEvent":
                        repo_releases[repo_name] += 1
                    elif event_type == "IssuesEvent":
                        repo_issues[repo_name] += 1

                    if repo_name not in repo_meta:
                        payload = event.get("payload", {})
                        if event_type == "ForkEvent":
                            forkee = payload.get("forkee", {})
                            repo_meta[repo_name] = {
                                "language": forkee.get("language", ""),
                                "description": (forkee.get("description") or "")[:200],
                            }
                        elif event_type == "CreateEvent" and payload.get("ref_type") == "repository":
                            repo_meta[repo_name] = {
                                "language": "",
                                "description": (payload.get("description") or "")[:200],
                            }
                except (json.JSONDecodeError, KeyError):
                    continue

        # Scale single-hour counts to estimated daily totals
        all_repos = set(repo_stars.keys()) | set(repo_forks.keys()) | set(repo_releases.keys())
        ranked = sorted(all_repos, key=lambda r: repo_stars.get(r, 0), reverse=True)[:50]

        events = []
        ts = datetime(date.year, date.month, date.day, 12, 0, 0)

        for repo_name in ranked:
            stars = repo_stars.get(repo_name, 0) * HOUR_SCALE_FACTOR
            if stars < 5:
                continue

            forks = repo_forks.get(repo_name, 0) * HOUR_SCALE_FACTOR
            issues = repo_issues.get(repo_name, 0) * HOUR_SCALE_FACTOR
            releases = repo_releases.get(repo_name, 0) * HOUR_SCALE_FACTOR
            meta = repo_meta.get(repo_name, {})
            language = meta.get("language", "")
            description = meta.get("description", "")

            parts = [f"[GitHub] {repo_name} gained {stars} stars today"]

            extras = []
            if forks > 0:
                extras.append(f"+{forks} forks")
            if issues > 0:
                extras.append(f"+{issues} issues")
            if releases > 0:
                extras.append(f"{releases} releases")
            if extras:
                parts.append(f"({', '.join(extras)})")

            if language:
                parts.append(f"{language}.")
            if description:
                parts.append(description)

            text = " ".join(parts)

            events.append(RawEvent(
                timestamp=ts,
                source="github",
                text=text,
            ))

        return events
