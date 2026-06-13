from abc import ABC, abstractmethod
from models.job import Job


class BaseScraper(ABC):
    source_name: str = "unknown"

    @abstractmethod
    def fetch_jobs(self, job_titles: list[str], location: str, hours_back: int) -> list[Job]:
        """Fetch jobs posted within the last `hours_back` hours."""
        ...
