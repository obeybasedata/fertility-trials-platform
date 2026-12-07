"""Combined Europe registry agent: current CTIS plus legacy EudraCT."""
from __future__ import annotations
import asyncio
import logging
from app.agents.base import RegistryAgent, FERTILITY_TERMS
from app.agents.ctis import CTISAgent
from app.agents.eudract import EudraCTAgent
from app.models import TrialRecord

logger = logging.getLogger(__name__)

class EuropeAgent(RegistryAgent):
    registry_name = "Europe (CTIS + EudraCT)"

    async def search(self, keywords: list[str] | None = None, start_year: int = 2015, limit: int = 1000) -> list[TrialRecord]:
        terms = keywords or FERTILITY_TERMS
        # Run both registries concurrently; one source outage must not discard the other.
        results = await asyncio.gather(
            CTISAgent().search(terms, start_year=start_year, limit=limit),
            EudraCTAgent().search(terms, start_year=start_year, limit=limit),
            return_exceptions=True,
        )
        records: list[TrialRecord] = []
        errors = []
        for label, result in zip(("CTIS", "EudraCT"), results):
            if isinstance(result, BaseException):
                errors.append(f"{label}: {type(result).__name__}: {result}")
                logger.error("Europe registry source failed: %s: %s", label, result)
            else:
                records.extend(result)
        if not records and errors:
            raise RuntimeError("Both Europe sources failed. " + " | ".join(errors))
        self.last_errors = errors
        return records
