"""Security incidents — CISA advisories and cybersecurity alerts.

Sources:
  1. CISA cybersecurity advisories (RSS): https://www.cisa.gov/cybersecurity-advisories/all.xml
  2. CISA ICS advisories: https://www.cisa.gov/cybersecurity-advisories/ics-advisories.xml
  3. CISA alerts (KEV — Known Exploited Vulnerabilities): JSON API
  4. US-CERT National Cyber Awareness System

All free, no API key needed. Complements the existing CVE source with
higher-level advisories and actively exploited vulnerability alerts.

For terrorism/conflict data, see acled_conflicts.py and reliefweb_crises.py.
"""

import re
import time
import requests
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

from .base import RawEvent, BaseSource
from . import register


# CISA RSS/Atom feeds — all free, no auth
CISA_FEEDS = {
    "cisa_advisories": {
        "name": "CISA Advisory",
        "url": "https://www.cisa.gov/cybersecurity-advisories/all.xml",
    },
    "cisa_ics": {
        "name": "CISA ICS Advisory",
        "url": "https://www.cisa.gov/cybersecurity-advisories/ics-advisories.xml",
    },
}

# CISA KEV (Known Exploited Vulnerabilities) — JSON catalog
CISA_KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"


def _clean_html(text: str) -> str:
    """Strip HTML tags from text."""
    return re.sub(r'<[^>]+>', '', text).strip()


def _extract_severity(text: str) -> str:
    """Try to extract severity level from advisory text."""
    text_lower = text.lower()
    if "critical" in text_lower:
        return "Critical"
    elif "high" in text_lower:
        return "High"
    elif "medium" in text_lower or "moderate" in text_lower:
        return "Medium"
    elif "low" in text_lower:
        return "Low"
    return ""


@register("security_incidents")
class SecurityIncidentsSource(BaseSource):
    """Security incidents from CISA advisories and known exploited vulnerabilities.

    Provides cybersecurity threat intelligence from US government sources:
    - CISA cybersecurity advisories (general + ICS/SCADA)
    - Known Exploited Vulnerabilities (KEV) catalog
    """

    @property
    def name(self) -> str:
        return "security_incidents"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch security incidents from all sources."""
        events = []

        # 1. CISA RSS advisories
        for feed_key, feed_info in CISA_FEEDS.items():
            try:
                feed_events = self._fetch_rss_feed(
                    feed_key, feed_info["name"], feed_info["url"], start, end
                )
                events.extend(feed_events)
                print(f"  {feed_info['name']}: {len(feed_events)} advisories")
            except Exception as e:
                print(f"  {feed_info['name']}: ERROR — {e}")
            time.sleep(1.0)

        # 2. CISA Known Exploited Vulnerabilities catalog
        try:
            kev_events = self._fetch_kev(start, end)
            events.extend(kev_events)
            print(f"  CISA KEV: {len(kev_events)} exploited vulnerabilities")
        except Exception as e:
            print(f"  CISA KEV: ERROR — {e}")

        return events

    def _fetch_rss_feed(
        self, feed_key: str, feed_name: str, feed_url: str,
        start: datetime, end: datetime,
    ) -> list[RawEvent]:
        """Fetch and parse a CISA RSS/Atom feed."""
        events = []

        resp = requests.get(
            feed_url,
            timeout=30,
            headers={"User-Agent": "Loom/1.0 (research project)"},
        )
        resp.raise_for_status()

        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError as e:
            raise ValueError(f"XML parse error: {e}")

        # Try RSS 2.0 items first
        items = root.findall(".//item")

        # Fallback to Atom entries
        if not items:
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            items = root.findall(".//atom:entry", ns)

        for item in items:
            try:
                event = self._parse_rss_item(item, feed_key, feed_name, start, end)
                if event:
                    events.append(event)
            except Exception:
                continue

        return events

    def _parse_rss_item(
        self, item, feed_key: str, feed_name: str,
        start: datetime, end: datetime,
    ) -> RawEvent | None:
        """Parse a single RSS item into a RawEvent."""
        atom_ns = "http://www.w3.org/2005/Atom"

        # Title
        title_el = item.find("title")
        if title_el is None:
            title_el = item.find(f"{{{atom_ns}}}title")
        title = title_el.text.strip() if title_el is not None and title_el.text else ""
        if not title:
            return None

        # Description
        desc_el = item.find("description")
        if desc_el is None:
            desc_el = item.find(f"{{{atom_ns}}}summary")
            if desc_el is None:
                desc_el = item.find(f"{{{atom_ns}}}content")
        description = ""
        if desc_el is not None and desc_el.text:
            description = _clean_html(desc_el.text)
            if len(description) > 400:
                description = description[:397] + "..."

        # Publication date
        pub_el = item.find("pubDate")
        if pub_el is None:
            pub_el = item.find(f"{{{atom_ns}}}published")
            if pub_el is None:
                pub_el = item.find(f"{{{atom_ns}}}updated")

        if pub_el is None or not pub_el.text:
            return None

        ts = self._parse_date(pub_el.text.strip())
        if ts is None:
            return None

        if ts < start or ts >= end:
            return None

        # Link
        link_el = item.find("link")
        link = ""
        if link_el is not None:
            if link_el.text:
                link = link_el.text.strip()
            elif link_el.get("href"):
                link = link_el.get("href", "")
        if not link:
            link_el = item.find(f"{{{atom_ns}}}link")
            if link_el is not None:
                link = link_el.get("href", "")

        # Determine severity from title/description
        severity = _extract_severity(title + " " + description)
        sev_str = f" Severity: {severity}." if severity else ""

        # Build narrative
        if description:
            text = (
                f"[Security incident] {feed_name}: {title}. "
                f"{description}{sev_str}"
            )
        else:
            text = f"[Security incident] {feed_name}: {title}.{sev_str}"

        return RawEvent(
            timestamp=ts,
            source=f"security:{feed_key}",
            text=text,
        )

    def _fetch_kev(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch CISA Known Exploited Vulnerabilities catalog.

        This is a JSON file containing all known exploited vulnerabilities
        with dates when they were added to the catalog.
        """
        events = []

        resp = requests.get(
            CISA_KEV_URL,
            timeout=60,
            headers={"User-Agent": "Loom/1.0 (research project)"},
        )
        resp.raise_for_status()
        data = resp.json()

        vulnerabilities = data.get("vulnerabilities", [])
        for vuln in vulnerabilities:
            try:
                event = self._parse_kev_entry(vuln, start, end)
                if event:
                    events.append(event)
            except Exception:
                continue

        return events

    def _parse_kev_entry(
        self, vuln: dict, start: datetime, end: datetime,
    ) -> RawEvent | None:
        """Parse a single KEV entry into a RawEvent."""
        cve_id = vuln.get("cveID", "")
        vendor = vuln.get("vendorProject", "")
        product = vuln.get("product", "")
        vuln_name = vuln.get("vulnerabilityName", "")
        description = vuln.get("shortDescription", "")
        date_added = vuln.get("dateAdded", "")
        due_date = vuln.get("dueDate", "")
        known_ransomware = vuln.get("knownRansomwareCampaignUse", "")
        notes = vuln.get("notes", "")

        if not date_added or not cve_id:
            return None

        try:
            ts = datetime.strptime(date_added, "%Y-%m-%d")
        except ValueError:
            return None

        if ts < start or ts >= end:
            return None

        # Truncate description
        if description and len(description) > 400:
            description = description[:397] + "..."

        # Build product string
        product_str = ""
        if vendor and product:
            product_str = f" Affects {vendor} {product}."
        elif vendor:
            product_str = f" Affects {vendor} products."

        # Ransomware flag
        ransom_str = ""
        if known_ransomware and known_ransomware.lower() == "known":
            ransom_str = " USED IN RANSOMWARE CAMPAIGNS."

        # Due date for remediation
        due_str = ""
        if due_date:
            due_str = f" Remediation due: {due_date}."

        # Description
        desc_str = f" {description}" if description else ""

        text = (
            f"[Security incident] CISA KEV: {cve_id} — {vuln_name}."
            f"{product_str}{ransom_str}{due_str}{desc_str}"
        )

        return RawEvent(
            timestamp=ts,
            source="security:cisa_kev",
            text=text,
        )

    def _parse_date(self, date_str: str) -> datetime | None:
        """Parse various date formats."""
        # RFC 2822 (RSS pubDate)
        try:
            ts = parsedate_to_datetime(date_str)
            return ts.replace(tzinfo=None)
        except Exception:
            pass

        # ISO 8601
        try:
            return datetime.strptime(date_str[:19], "%Y-%m-%dT%H:%M:%S")
        except Exception:
            pass

        # Simple date
        try:
            return datetime.strptime(date_str[:10], "%Y-%m-%d")
        except Exception:
            pass

        return None
