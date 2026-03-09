"""CVE (Common Vulnerabilities and Exposures) — cybersecurity threat data.

API: https://services.nvd.nist.gov/rest/json/cves/2.0
Free, no key needed (but key recommended for higher rate limits).
Rate limit: 5 req/30s without key, 50 req/30s with key.

Tracks: critical/high severity vulnerabilities, major product impacts,
exploit availability, CVSS scores.
"""

import time
import os
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


@register("cve")
class CVESource(BaseSource):
    """Cybersecurity vulnerability data from NVD (National Vulnerability Database)."""

    BASE_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"

    @property
    def name(self) -> str:
        return "cve"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch CVEs published in the date range. Only HIGH and CRITICAL severity."""
        events = []
        api_key = os.environ.get("NVD_API_KEY", "")

        # Process in 30-day chunks (API limit: 120 days per request)
        current = start
        while current < end:
            chunk_end = min(current + timedelta(days=30), end)
            try:
                chunk_events = self._fetch_chunk(current, chunk_end, api_key)
                events.extend(chunk_events)
                print(f"  CVE {current.strftime('%Y-%m')}: {len(chunk_events)} high/critical vulns")
            except Exception as e:
                print(f"  CVE error {current.strftime('%Y-%m')}: {e}")

            # Rate limiting
            if api_key:
                time.sleep(1)
            else:
                time.sleep(8)

            current = chunk_end

        return events

    def _fetch_chunk(self, start: datetime, end: datetime, api_key: str) -> list[RawEvent]:
        """Fetch one chunk of CVEs from NVD API 2.0."""
        events = []
        start_idx = 0
        results_per_page = 500

        while True:
            params = {
                "pubStartDate": start.strftime("%Y-%m-%dT00:00:00.000"),
                "pubEndDate": end.strftime("%Y-%m-%dT23:59:59.999"),
                "cvssV3Severity": "HIGH",  # HIGH and CRITICAL
                "resultsPerPage": results_per_page,
                "startIndex": start_idx,
            }
            headers = {}
            if api_key:
                headers["apiKey"] = api_key

            resp = requests.get(self.BASE_URL, params=params, headers=headers, timeout=60)

            if resp.status_code == 403:
                # Rate limited — wait and retry
                print("  NVD rate limited, waiting 30s...")
                time.sleep(30)
                resp = requests.get(self.BASE_URL, params=params, headers=headers, timeout=60)

            resp.raise_for_status()
            data = resp.json()

            vulns = data.get("vulnerabilities", [])
            if not vulns:
                break

            for vuln_wrapper in vulns:
                cve = vuln_wrapper.get("cve", {})
                event = self._parse_cve(cve)
                if event:
                    events.append(event)

            total_results = data.get("totalResults", 0)
            start_idx += results_per_page
            if start_idx >= total_results:
                break

            if api_key:
                time.sleep(0.7)
            else:
                time.sleep(8)

        # Also get CRITICAL separately
        start_idx = 0
        while True:
            params = {
                "pubStartDate": start.strftime("%Y-%m-%dT00:00:00.000"),
                "pubEndDate": end.strftime("%Y-%m-%dT23:59:59.999"),
                "cvssV3Severity": "CRITICAL",
                "resultsPerPage": results_per_page,
                "startIndex": start_idx,
            }
            headers = {}
            if api_key:
                headers["apiKey"] = api_key

            resp = requests.get(self.BASE_URL, params=params, headers=headers, timeout=60)
            if resp.status_code == 403:
                time.sleep(30)
                resp = requests.get(self.BASE_URL, params=params, headers=headers, timeout=60)
            resp.raise_for_status()
            data = resp.json()

            vulns = data.get("vulnerabilities", [])
            if not vulns:
                break

            for vuln_wrapper in vulns:
                cve = vuln_wrapper.get("cve", {})
                event = self._parse_cve(cve)
                if event:
                    events.append(event)

            total_results = data.get("totalResults", 0)
            start_idx += results_per_page
            if start_idx >= total_results:
                break

            if api_key:
                time.sleep(0.7)
            else:
                time.sleep(8)

        return events

    def _parse_cve(self, cve: dict) -> RawEvent | None:
        """Parse a single CVE into a RawEvent."""
        cve_id = cve.get("id", "")
        published = cve.get("published", "")
        descriptions = cve.get("descriptions", [])
        metrics = cve.get("metrics", {})

        # Get English description
        desc = ""
        for d in descriptions:
            if d.get("lang") == "en":
                desc = d.get("value", "")
                break
        if not desc:
            return None

        # Truncate long descriptions
        if len(desc) > 500:
            desc = desc[:497] + "..."

        # Get CVSS score
        cvss_score = None
        severity = None

        # Try CVSS 3.1 first, then 3.0
        for version in ["cvssMetricV31", "cvssMetricV30"]:
            if version in metrics:
                for metric in metrics[version]:
                    cvss_data = metric.get("cvssData", {})
                    cvss_score = cvss_data.get("baseScore")
                    severity = cvss_data.get("baseSeverity", "").upper()
                    break
                if cvss_score:
                    break

        if not severity or severity not in ("HIGH", "CRITICAL"):
            return None

        # Parse timestamp
        try:
            ts = datetime.strptime(published[:19], "%Y-%m-%dT%H:%M:%S")
        except (ValueError, IndexError):
            return None

        # Extract affected products from configurations
        products = self._extract_products(cve)
        product_str = f" Affects: {', '.join(products[:5])}." if products else ""

        # Check for known exploited
        exploited = ""
        if cve.get("cisaExploitAdd"):
            exploited = " KNOWN EXPLOITED IN THE WILD."

        text = (
            f"[Cybersecurity] {cve_id}: {severity} vulnerability "
            f"(CVSS {cvss_score}).{exploited}{product_str} {desc}"
        )

        return RawEvent(
            timestamp=ts,
            source=f"cve:{severity.lower()}",
            text=text,
        )

    def _extract_products(self, cve: dict) -> list[str]:
        """Extract affected product names from CVE configurations."""
        products = set()
        configs = cve.get("configurations", [])
        for config in configs:
            for node in config.get("nodes", []):
                for match in node.get("cpeMatch", []):
                    criteria = match.get("criteria", "")
                    # CPE format: cpe:2.3:a:vendor:product:version:...
                    parts = criteria.split(":")
                    if len(parts) >= 5:
                        vendor = parts[3]
                        product = parts[4]
                        if vendor != "*" and product != "*":
                            products.add(f"{vendor}/{product}")
        return sorted(products)[:10]
