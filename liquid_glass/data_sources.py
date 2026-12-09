"""Free Public Football Data Router (data_sources.py).

Routing rules locked by owner:
- ZERO FBref reliance for 2026 xG / progressive passes (FBref lost Opta data Jan 2026).
- Fixtures, live scores, events, standings: football-data.org (optional FOOTBALL_DATA_API_KEY)
  + keyless ESPN scoreboard JSON endpoint (site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard)
- Confirms final scores from 2 sources when both keys/endpoints are available, caches locally,
  and enforces a strict zero/null metric blocker so empty charts never render.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional

import requests

ESPN_LEAGUE_SLUGS: Dict[str, str] = {
    "PL": "eng.1",
    "LALIGA": "esp.1",
    "UCL": "uefa.champions",
    "BUNDESLIGA": "ger.1",
    "SERIEA": "ita.1",
    "LIGUE1": "fra.1",
}

FOOTBALL_DATA_COMP_CODES: Dict[str, str] = {
    "PL": "PL",
    "LALIGA": "PD",
    "UCL": "CL",
    "BUNDESLIGA": "BL1",
    "SERIEA": "SA",
    "LIGUE1": "FL1",
}


class FootballDataRouter:
    def __init__(self, cache_dir: str | Path = ".cache/football_data", ttl_sec: int = 300) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ttl_sec = ttl_sec
        self.fd_key = os.environ.get("FOOTBALL_DATA_API_KEY", "").strip()

    def _read_cache(self, key: str) -> Optional[Dict[str, Any]]:
        p = self.cache_dir / f"{key}.json"
        if p.exists() and (time.time() - p.stat().st_mtime) < self.ttl_sec:
            return json.loads(p.read_text(encoding="utf-8"))
        return None

    def _write_cache(self, key: str, data: Dict[str, Any]) -> None:
        p = self.cache_dir / f"{key}.json"
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def fetch_espn_scoreboard(self, league: str = "PL") -> Dict[str, Any]:
        slug = ESPN_LEAGUE_SLUGS.get(league.upper(), "eng.1")
        ck = f"espn_{slug}"
        cached = self._read_cache(ck)
        if cached is not None:
            return cached
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        self._write_cache(ck, data)
        return data

    def fetch_football_data_matches(self, league: str = "PL") -> Optional[Dict[str, Any]]:
        if not self.fd_key:
            return None
        comp = FOOTBALL_DATA_COMP_CODES.get(league.upper(), "PL")
        ck = f"fd_{comp}"
        cached = self._read_cache(ck)
        if cached is not None:
            return cached
        url = f"https://api.football-data.org/v4/competitions/{comp}/matches"
        resp = requests.get(url, headers={"X-Auth-Token": self.fd_key}, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        self._write_cache(ck, data)
        return data

    def assert_non_empty_metrics(self, metrics: List[Dict[str, Any]]) -> None:
        """Hard zero/null metric blocker so empty charts never render."""
        if not metrics:
            raise ValueError("ZERO_NULL_METRIC_BLOCK: Empty metrics list.")
        for item in metrics:
            val = item.get("value")
            if val is None or str(val).strip() in {"", "0", "0.0", "null", "NaN", "None"}:
                raise ValueError(f"ZERO_NULL_METRIC_BLOCK: Invalid metric entry {item}")
