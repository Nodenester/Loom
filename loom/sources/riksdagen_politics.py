"""Riksdagen (Swedish Parliament) — political activity, votes, motions, debates.

API: https://data.riksdagen.se/
Free, no API key needed. REST API with JSON/XML output.
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# Swedish parties
PARTY_NAMES = {
    "S": "Socialdemokraterna (Social Democrats)",
    "M": "Moderaterna (Moderates)",
    "SD": "Sverigedemokraterna (Sweden Democrats)",
    "C": "Centerpartiet (Centre Party)",
    "V": "Vänsterpartiet (Left Party)",
    "KD": "Kristdemokraterna (Christian Democrats)",
    "L": "Liberalerna (Liberals)",
    "MP": "Miljöpartiet (Green Party)",
    "-": "Independent",
}

# Document types
DOC_TYPES = {
    "mot": "motion",
    "prop": "government bill (proposition)",
    "bet": "committee report (betänkande)",
    "ip": "interpellation",
    "fr": "written question (skriftlig fråga)",
    "prot": "parliamentary protocol",
    "rskr": "parliamentary communication",
    "skr": "government communication (skrivelse)",
    "sou": "government inquiry (SOU)",
    "ds": "ministry memorandum",
}


@register("riksdagen")
class RiksdagenSource(BaseSource):
    """Swedish parliamentary data from Riksdagen open data API."""

    BASE_URL = "https://data.riksdagen.se"

    @property
    def name(self) -> str:
        return "riksdagen"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []

        # Fetch votes (voteringar)
        events.extend(self._fetch_votes(start, end))
        time.sleep(1)

        # Fetch motions and bills
        events.extend(self._fetch_documents(start, end, "mot"))
        time.sleep(1)

        # Fetch government bills
        events.extend(self._fetch_documents(start, end, "prop"))
        time.sleep(1)

        # Fetch interpellations (debates)
        events.extend(self._fetch_documents(start, end, "ip"))
        time.sleep(1)

        # Fetch debates/speeches
        events.extend(self._fetch_debates(start, end))

        return events

    def _fetch_votes(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch parliamentary votes."""
        events = []
        page = 1
        max_pages = 50

        while page <= max_pages:
            url = f"{self.BASE_URL}/voteringlista/"
            params = {
                "rm": "",  # riksmöte (parliamentary year)
                "sz": 100,  # page size
                "p": page,
                "utformat": "json",
                "fran": start.strftime("%Y-%m-%d"),
                "tom": end.strftime("%Y-%m-%d"),
            }

            try:
                resp = requests.get(url, params=params, timeout=30)
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                print(f"  Riksdagen votes error page {page}: {e}")
                break

            voteringar = data.get("voteringlista", {})
            vote_list = voteringar.get("votering", [])
            if not vote_list:
                break
            if isinstance(vote_list, dict):
                vote_list = [vote_list]

            for vote in vote_list:
                try:
                    date_str = vote.get("datum", "")[:10]
                    ts = datetime.strptime(date_str, "%Y-%m-%d")

                    party = vote.get("parti", "")
                    party_name = PARTY_NAMES.get(party, party)
                    name = f"{vote.get('fornamn', '')} {vote.get('efternamn', '')}"
                    vote_result = vote.get("rost", "")
                    punkt = vote.get("punkt", "")
                    bet_id = vote.get("beteckning", "")

                    vote_map = {
                        "Ja": "voted Yes",
                        "Nej": "voted No",
                        "Avstår": "abstained",
                        "Frånvarande": "was absent",
                    }
                    vote_text = vote_map.get(vote_result, f"voted '{vote_result}'")

                    text = (
                        f"[Swedish Parliament] {name} ({party_name}) {vote_text} "
                        f"on point {punkt} of {bet_id}"
                    )

                    events.append(RawEvent(
                        timestamp=ts,
                        source="riksdagen:vote",
                        text=text,
                    ))
                except Exception:
                    continue

            # Check if more pages
            total = int(voteringar.get("@trapisar", 0) or 0)
            if page * 100 >= total:
                break
            page += 1
            time.sleep(0.5)

        # Aggregate votes per day/party instead of individual votes (too many)
        return self._aggregate_votes(events)

    def _aggregate_votes(self, raw_votes: list[RawEvent]) -> list[RawEvent]:
        """Aggregate individual votes into daily party summaries."""
        if not raw_votes:
            return []

        from collections import defaultdict
        daily = defaultdict(lambda: defaultdict(lambda: {"yes": 0, "no": 0, "abstain": 0, "absent": 0}))

        for ev in raw_votes:
            date_key = ev.timestamp.strftime("%Y-%m-%d")
            # Extract party from text
            for party_code, party_name in PARTY_NAMES.items():
                if party_name in ev.text:
                    if "voted Yes" in ev.text:
                        daily[date_key][party_code]["yes"] += 1
                    elif "voted No" in ev.text:
                        daily[date_key][party_code]["no"] += 1
                    elif "abstained" in ev.text:
                        daily[date_key][party_code]["abstain"] += 1
                    elif "was absent" in ev.text:
                        daily[date_key][party_code]["absent"] += 1
                    break

        events = []
        for date_str, parties in sorted(daily.items()):
            ts = datetime.strptime(date_str, "%Y-%m-%d")
            total_votes = sum(p["yes"] + p["no"] + p["abstain"] for p in parties.values())

            # Create one event per day with summary
            party_summaries = []
            for code in ["S", "M", "SD", "C", "V", "KD", "L", "MP"]:
                if code in parties:
                    p = parties[code]
                    total = p["yes"] + p["no"] + p["abstain"] + p["absent"]
                    if total > 0:
                        party_summaries.append(f"{code}: {p['yes']}Y/{p['no']}N/{p['abstain']}A")

            summary = ", ".join(party_summaries)
            text = (
                f"[Swedish Parliament] {total_votes} votes cast today. "
                f"Party breakdown: {summary}"
            )
            events.append(RawEvent(timestamp=ts, source="riksdagen:votes", text=text))

        return events

    def _fetch_documents(self, start: datetime, end: datetime, doc_type: str) -> list[RawEvent]:
        """Fetch parliamentary documents (motions, bills, etc.)."""
        events = []
        page = 1
        max_pages = 100
        doc_label = DOC_TYPES.get(doc_type, doc_type)

        while page <= max_pages:
            url = f"{self.BASE_URL}/dokumentlista/"
            params = {
                "doktyp": doc_type,
                "sz": 100,
                "p": page,
                "utformat": "json",
                "from": start.strftime("%Y-%m-%d"),
                "tom": end.strftime("%Y-%m-%d"),
                "sort": "datum",
                "sortorder": "asc",
            }

            try:
                resp = requests.get(url, params=params, timeout=30)
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                print(f"  Riksdagen {doc_type} error page {page}: {e}")
                break

            doc_list_wrapper = data.get("dokumentlista", {})
            doc_list = doc_list_wrapper.get("dokument", [])
            if not doc_list:
                break
            if isinstance(doc_list, dict):
                doc_list = [doc_list]

            for doc in doc_list:
                try:
                    date_str = doc.get("datum", doc.get("publicerad", ""))[:10]
                    if not date_str:
                        continue
                    ts = datetime.strptime(date_str, "%Y-%m-%d")

                    title = doc.get("titel", "").strip()
                    summary = doc.get("summary", doc.get("notis", "")).strip()
                    doc_id = doc.get("id", doc.get("beteckning", ""))

                    if not title:
                        continue

                    # Truncate summary
                    if summary and len(summary) > 300:
                        summary = summary[:297] + "..."

                    if summary:
                        text = f"[Swedish Parliament {doc_label}] '{title}' ({doc_id}). {summary}"
                    else:
                        text = f"[Swedish Parliament {doc_label}] '{title}' ({doc_id})"

                    events.append(RawEvent(
                        timestamp=ts,
                        source=f"riksdagen:{doc_type}",
                        text=text,
                    ))
                except Exception:
                    continue

            total = int(doc_list_wrapper.get("@trapisar", 0) or 0)
            if page * 100 >= total:
                break
            page += 1
            time.sleep(0.5)

        return events

    def _fetch_debates(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch debate/speech data from parliament protocols."""
        events = []
        page = 1
        max_pages = 50

        while page <= max_pages:
            url = f"{self.BASE_URL}/anforandelista/"
            params = {
                "sz": 100,
                "p": page,
                "utformat": "json",
                "from": start.strftime("%Y-%m-%d"),
                "tom": end.strftime("%Y-%m-%d"),
                "sort": "datum",
                "sortorder": "asc",
            }

            try:
                resp = requests.get(url, params=params, timeout=30)
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                print(f"  Riksdagen debates error page {page}: {e}")
                break

            speech_wrapper = data.get("anforandelista", {})
            speeches = speech_wrapper.get("anforande", [])
            if not speeches:
                break
            if isinstance(speeches, dict):
                speeches = [speeches]

            for speech in speeches:
                try:
                    date_str = speech.get("datum", "")[:10]
                    ts = datetime.strptime(date_str, "%Y-%m-%d")

                    speaker = speech.get("talare", "")
                    party = speech.get("parti", "")
                    party_name = PARTY_NAMES.get(party, party)
                    topic = speech.get("avsnittsrubrik", speech.get("kammaraktivitet", ""))
                    doc_id = speech.get("dok_id", "")

                    # Get speech snippet from anforandetext if available
                    speech_text = speech.get("anforandetext", "")
                    if speech_text:
                        # Strip HTML
                        import re
                        speech_text = re.sub(r'<[^>]+>', '', speech_text)
                        speech_text = speech_text.strip()
                        if len(speech_text) > 300:
                            speech_text = speech_text[:297] + "..."

                    if speech_text:
                        text = (
                            f"[Swedish Parliament debate] {speaker} ({party_name}) "
                            f"on '{topic}': {speech_text}"
                        )
                    else:
                        text = (
                            f"[Swedish Parliament debate] {speaker} ({party_name}) "
                            f"spoke on '{topic}' ({doc_id})"
                        )

                    events.append(RawEvent(
                        timestamp=ts,
                        source="riksdagen:debate",
                        text=text,
                    ))
                except Exception:
                    continue

            total = int(speech_wrapper.get("@trapisar", 0) or 0)
            if page * 100 >= total:
                break
            page += 1
            time.sleep(0.5)

        return events
