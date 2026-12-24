"""Adapter registry & public interface for all hospital and aggregator scrapers."""
from __future__ import annotations

from typing import Any, Callable, Dict, List

from .aggregators import (
    _classify_aggregator_org,
    _extract_region,
    canonicalize_display_org,
    enrich_job_deadline,
    scrape_alio,
    scrape_incruit,
    scrape_jobkorea,
    scrape_medijob,
    scrape_nursejob,
    scrape_saramin,
    scrape_work24,
)
from .common import RawJob
from .hospitals import (
    scrape_amc,
    scrape_chamc,
    scrape_cmc,
    scrape_hallym,
    scrape_schmc,
    scrape_smc,
    scrape_uuh,
    scrape_yumc,
)
from .platforms import scrape_generic_html, scrape_hanheart, scrape_jesus, scrape_kdh, scrape_ninehire, scrape_recruiter

ADAPTERS: Dict[str, Callable[[Dict[str, Any]], List[RawJob]]] = {
    "recruiter": scrape_recruiter,
    "ninehire": scrape_ninehire,
    "yumc": scrape_yumc,
    "cmc": scrape_cmc,
    "hallym": scrape_hallym,
    "smc": scrape_smc,
    "amc": scrape_amc,
    "schmc": scrape_schmc,
    "uuh": scrape_uuh,
    "chamc": scrape_chamc,
    "generic_html": scrape_generic_html,
    "kdh": scrape_kdh,
    "jesus": scrape_jesus,
    "hanheart": scrape_hanheart,
    "alio": scrape_alio,
    "jobkorea": scrape_jobkorea,
    "incruit": scrape_incruit,
    "saramin": scrape_saramin,
    "medijob": scrape_medijob,
    "work24": scrape_work24,
    "nursejob": scrape_nursejob,
}


def scrape_portal(portal: Dict[str, Any]) -> List[RawJob]:
    adapter_name = portal.get("adapter", "generic_html")
    fn = ADAPTERS.get(adapter_name, scrape_generic_html)
    return fn(portal)


__all__ = ["RawJob", "ADAPTERS", "scrape_portal", "enrich_job_deadline", "_classify_aggregator_org", "_extract_region", "canonicalize_display_org"]
