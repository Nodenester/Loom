"""Base classes for all Loom data sources.

Every source converts raw data into RawEvent instances with natural-language text.
Text is the universal interface — everything gets embedded the same way.
"""

from dataclasses import dataclass
from datetime import datetime
from abc import ABC, abstractmethod
from typing import Optional


@dataclass
class RawEvent:
    """A single piece of information before embedding.

    Every data source produces these. The text field contains a natural-language
    narrative that will be embedded into the universal vector space.
    """
    timestamp: datetime
    source: str       # e.g. "yfinance", "usgs", "reddit:wallstreetbets"
    text: str         # natural language narrative for embedding

    def __post_init__(self):
        if not self.text or not self.text.strip():
            raise ValueError("RawEvent text cannot be empty")


class BaseSource(ABC):
    """Abstract base for all data sources."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Short identifier, e.g. 'yfinance', 'usgs'."""
        ...

    @abstractmethod
    def fetch_range(
        self,
        start: datetime,
        end: datetime,
    ) -> list[RawEvent]:
        """Fetch events in [start, end). Must handle pagination, rate limits, etc."""
        ...

    def fetch_day(self, date: datetime) -> list[RawEvent]:
        """Convenience: fetch a single day."""
        from datetime import timedelta
        start = datetime(date.year, date.month, date.day)
        end = start + timedelta(days=1)
        return self.fetch_range(start, end)
