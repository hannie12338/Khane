"""Adapter registry & public interface for all hospital and aggregator scrapers."""
from __future__ import annotations

import re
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
from .platforms import (
    scrape_generic_html,
    scrape_greeting,
    scrape_hanheart,
    scrape_jesus,
    scrape_kdh,
    scrape_ninehire,
    scrape_recruiter,
    scrape_seoulboard,
)

ADAPTERS: Dict[str, Callable[[Dict[str, Any]], List[RawJob]]] = {
    "recruiter": scrape_recruiter,
    "ninehire": scrape_ninehire,
    "greeting": scrape_greeting,
    "seoulboard": scrape_seoulboard,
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
    jobs = fn(portal)
    if portal.get("branch_region"):  # 전국 지부가 한 게시판에 올리는 기관: 지부 이름으로 지역을 정한다
        for j in jobs:
            m = re.search(r"([가-힣·]{2,12}지부)", j.extra_text or "")
            hay = f"{m.group(1) if m else ''} {j.title}"
            if m and m.group(1) not in j.title:
                j.title = f"[{m.group(1)}] {j.title}"
            r = re.search(r"서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주", hay)
            if r:
                j.region_override = j.place_override = r.group(0)
    return jobs


__all__ = ["RawJob", "ADAPTERS", "scrape_portal", "enrich_job_deadline", "_classify_aggregator_org", "_extract_region", "canonicalize_display_org"]
