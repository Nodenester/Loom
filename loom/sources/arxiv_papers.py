"""arXiv papers — scientific research abstracts via OAI-PMH API.

Uses OAI-PMH (Open Archives Initiative Protocol for Metadata Harvesting)
which supports native date-range queries. The standard arXiv API does NOT
support submittedDate filtering.

Sets used: cs (computer science), q-fin (quantitative finance)
Client-side filter to: cs.AI, cs.LG, cs.CL, q-fin.* subcategories.

OAI-PMH rate limit: ~3 seconds between requests.
Returns up to 1000 records per page with resumption tokens for pagination.
"""

import time
import requests
import xml.etree.ElementTree as ET
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# Categories we want (matched against paper categories)
TARGET_CATEGORIES = {
    "cs.AI", "cs.LG", "cs.CL",
    "q-fin.ST", "q-fin.PM", "q-fin.RM", "q-fin.TR",
    "q-fin.CP", "q-fin.EC", "q-fin.GN",
}

# OAI-PMH sets to query (broad parent sets)
OAI_SETS = ["cs", "q-fin"]

OAI_NS = "{http://www.openarchives.org/OAI/2.0/}"
ARXIV_NS = "{http://arxiv.org/OAI/arXiv/}"


@register("arxiv")
class ArXivSource(BaseSource):
    """arXiv paper abstracts from AI/ML/NLP/finance categories via OAI-PMH."""

    OAI_URL = "https://export.arxiv.org/oai2"

    @property
    def name(self) -> str:
        return "arxiv"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        for oai_set in OAI_SETS:
            try:
                set_events = self._fetch_set(oai_set, start, end)
                events.extend(set_events)
                print(f"    arXiv set={oai_set}: {len(set_events)} papers")
            except Exception as e:
                print(f"    arXiv set={oai_set} error: {e}")
        return events

    def _fetch_set(self, oai_set, start, end):
        """Fetch all records from an OAI set within date range."""
        events = []
        params = {
            "verb": "ListRecords",
            "metadataPrefix": "arXiv",
            "set": oai_set,
            "from": start.strftime("%Y-%m-%d"),
            "until": end.strftime("%Y-%m-%d"),
        }

        resumption_token = None
        page = 0

        while True:
            if resumption_token:
                req_params = {
                    "verb": "ListRecords",
                    "resumptionToken": resumption_token,
                }
            else:
                req_params = params

            for attempt in range(3):
                try:
                    resp = requests.get(self.OAI_URL, params=req_params, timeout=120)
                    if resp.status_code == 503:
                        retry_after = int(resp.headers.get("Retry-After", 30))
                        print(f"      arXiv 503, retrying in {retry_after}s...")
                        time.sleep(retry_after)
                        continue
                    resp.raise_for_status()
                    break
                except requests.exceptions.ConnectionError as e:
                    wait = 10 * (attempt + 1)
                    print(f"      arXiv connection error, retrying in {wait}s: {e}")
                    time.sleep(wait)
                except requests.exceptions.Timeout:
                    wait = 10 * (attempt + 1)
                    print(f"      arXiv timeout, retrying in {wait}s...")
                    time.sleep(wait)
            else:
                print(f"      arXiv failed after 3 retries, stopping set={oai_set}")
                break

            try:
                root = ET.fromstring(resp.content)
            except ET.ParseError as e:
                print(f"      arXiv XML parse error: {e}")
                break

            # Check for OAI error
            error = root.find(f"{OAI_NS}error")
            if error is not None:
                code = error.get("code", "")
                if code == "noRecordsMatch":
                    break
                print(f"      arXiv OAI error: {code} - {error.text}")
                break

            list_records = root.find(f"{OAI_NS}ListRecords")
            if list_records is None:
                break

            records = list_records.findall(f"{OAI_NS}record")
            page_events = 0

            for record in records:
                header = record.find(f"{OAI_NS}header")
                if header is not None and header.get("status") == "deleted":
                    continue

                metadata = record.find(f"{OAI_NS}metadata")
                if metadata is None:
                    continue

                arxiv_el = metadata.find(f"{ARXIV_NS}arXiv")
                if arxiv_el is None:
                    continue

                event = self._parse_record(arxiv_el, oai_set)
                if event:
                    events.append(event)
                    page_events += 1

            page += 1
            if page % 5 == 0:
                print(f"      arXiv set={oai_set} page {page}: +{page_events}, total {len(events)}")

            # Check for resumption token
            token_el = list_records.find(f"{OAI_NS}resumptionToken")
            if token_el is not None and token_el.text:
                resumption_token = token_el.text.strip()
            else:
                break

            time.sleep(4.0)  # OAI-PMH rate limit

        return events

    def _parse_record(self, arxiv_el, oai_set):
        """Parse a single arXiv OAI record into a RawEvent."""
        # Get categories
        cats_el = arxiv_el.find(f"{ARXIV_NS}categories")
        if cats_el is None or not cats_el.text:
            return None
        categories = cats_el.text.strip().split()

        # For cs set, filter to our target categories
        if oai_set == "cs":
            if not any(cat in TARGET_CATEGORIES for cat in categories):
                return None

        # Get date
        created_el = arxiv_el.find(f"{ARXIV_NS}created")
        if created_el is None or not created_el.text:
            return None
        try:
            ts = datetime.strptime(created_el.text.strip(), "%Y-%m-%d")
        except ValueError:
            return None

        # Get title
        title_el = arxiv_el.find(f"{ARXIV_NS}title")
        if title_el is None or not title_el.text:
            return None
        title = title_el.text.strip().replace("\n", " ")

        # Get abstract
        abstract_el = arxiv_el.find(f"{ARXIV_NS}abstract")
        abstract = ""
        if abstract_el is not None and abstract_el.text:
            abstract = abstract_el.text.strip().replace("\n", " ")[:500]

        # Get authors
        authors_el = arxiv_el.find(f"{ARXIV_NS}authors")
        authors = []
        if authors_el is not None:
            for author_el in authors_el.findall(f"{ARXIV_NS}author"):
                forenames = author_el.find(f"{ARXIV_NS}forenames")
                keyname = author_el.find(f"{ARXIV_NS}keyname")
                name_parts = []
                if forenames is not None and forenames.text:
                    name_parts.append(forenames.text.strip())
                if keyname is not None and keyname.text:
                    name_parts.append(keyname.text.strip())
                if name_parts:
                    authors.append(" ".join(name_parts))

        author_str = ", ".join(authors[:3])
        if len(authors) > 3:
            author_str += f" et al. ({len(authors)} authors)"

        # Category string (show matching target categories first)
        matching_cats = [c for c in categories if c in TARGET_CATEGORIES]
        cat_str = ", ".join(matching_cats[:3]) if matching_cats else ", ".join(categories[:3])

        # Build text narrative
        text = f"[arXiv {cat_str}] '{title}'"
        if author_str:
            text += f" by {author_str}"
        if abstract:
            text += f" — {abstract}"

        return RawEvent(
            timestamp=ts,
            source=f"arxiv:{matching_cats[0] if matching_cats else categories[0]}",
            text=text,
        )
