"""Daily, no-account fixture import from the open-matchday public CSV snapshot.

The source documents a fixed UTC+1 clock convention, not each league's local
timezone. We retain its date/clock for display but deliberately leave kickoff
as None so DrawBot cannot forecast or settle based on an assumed timezone.
"""
from __future__ import annotations

import csv
from datetime import datetime
import io
from pathlib import Path
import urllib.request

from .data import ROOT, atomic_bytes, fixture_id, sha256, write_json
from .fixtures import _now, _season
from .primary_data import canonical_primary_team

SOURCE_ROOT = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data"
SOURCES = {
    "EN2": "ENG_2_championship/fixtures_2627.csv",
    "FR2": "FRA_2_ligue-2/fixtures_2627.csv",
    "IT2": "ITA_2_serie-b/fixtures_2627.csv",
}
CACHE_PATH = ROOT / ".drawbot/fixtures.json"
RAW_ROOT = ROOT / "data/raw/phase2/fixtures/open-matchday"


def _parse_source_date(value: str):
    """Accept ISO dates and common day-first CSV dates without guessing."""
    value = (value or "").strip()
    for date_format in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(value, date_format).date()
        except ValueError:
            continue
    raise ValueError("Invalid fixture date")


def parse_open_matchday(content: bytes, league: str, known_teams, now=None):
    """Parse one league file; preserve unknown names as visible PASS rows."""
    if league not in SOURCES:
        raise ValueError(f"Unsupported open-matchday competition: {league}")
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    required = {"date", "time", "home", "away"}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError("open-matchday fixture CSV schema invalid")
    reference = _now(now)
    known = set(known_teams)
    rows, exclusions, seen = [], [], set()
    for number, item in enumerate(reader, 2):
        try:
            date = _parse_source_date(item["date"])
            if date < reference.date():
                continue
            clock = (item.get("time") or "").strip()
            if clock:
                clock = datetime.strptime(clock, "%H:%M").strftime("%H:%M")
            home_raw, away_raw = (item.get("home") or "").strip(), (item.get("away") or "").strip()
            if not home_raw or not away_raw:
                raise ValueError("Missing home or away team")
            home_candidate = canonical_primary_team(league, home_raw)
            away_candidate = canonical_primary_team(league, away_raw)
            home_known, away_known = home_candidate in known, away_candidate in known
            home = home_candidate if home_known else home_raw
            away = away_candidate if away_known else away_raw
            if home.casefold() == away.casefold():
                raise ValueError("Fixture has identical teams")
            key = fixture_id(league, date.isoformat(), home, away)
            if key in seen:
                raise ValueError("Duplicate fixture")
            seen.add(key)
            unknown = [name for name, ok in ((home_raw, home_known), (away_raw, away_known)) if not ok]
            warning = ["Source uses a fixed UTC+1 clock convention; league-specific kickoff timezone is not verified."]
            if unknown:
                warning.append("Team name not matched to verified historical team IDs: " + ", ".join(unknown))
            rows.append({
                "fixture_id": key, "match_id": key, "league": league,
                "season": _season(league, date), "date": date.isoformat(),
                "home": home, "away": away, "source_time": clock or None,
                "kickoff": None, "source_timezone": None,
                "kickoff_timezone_verified": False,
                "timezone_basis": "source fixed UTC+1 convention; league timezone not verified",
                "team_names_verified": bool(home_known and away_known),
                "status": "PASS",
                "reason": "Fixture imported for schedule testing only; kickoff timezone unverified",
                "odds_draw": None, "bookmaker": None, "odds_timestamp": None,
                "source": "open-matchday",
                "warnings": warning,
            })
        except (ValueError, TypeError, KeyError) as exc:
            exclusions.append({"row": number, "league": league, "reason": str(exc)})
    return rows, exclusions


def refresh_open_matchday_fixtures(cache_path=None, raw_root=None, now=None):
    """Download all three public CSVs and atomically replace the schedule cache."""
    reference = _now(now)
    cache_path = Path(cache_path or CACHE_PATH)
    raw_root = Path(raw_root or RAW_ROOT)
    from .phase2_data import load_phase2_matches
    matches = load_phase2_matches(ROOT / "data/raw", ROOT / "reports/phase2")
    payloads, rows, exclusions = {}, [], []
    headers = {"User-Agent": "DrawBot/0.2 personal non-commercial research"}
    for league, relative in SOURCES.items():
        url = f"{SOURCE_ROOT}/{relative}"
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=25) as response:
            body = response.read()
        payloads[league] = body
        part = matches.loc[matches.league == league]
        known = set(part.home.dropna()) | set(part.away.dropna())
        parsed, rejected = parse_open_matchday(body, league, known, reference)
        rows.extend(parsed)
        exclusions.extend(rejected)
    if not rows:
        raise ValueError("No future fixtures passed basic source validation; previous cache retained")
    bundle = b"".join(
        (f"\n--- {league} {SOURCES[league]} ---\n".encode("utf-8") + payloads[league])
        for league in SOURCES
    )
    digest = sha256(bundle)
    raw_root.mkdir(parents=True, exist_ok=True)
    raw_path = raw_root / f"{digest}.bundle"
    if not raw_path.exists():
        atomic_bytes(raw_path, bundle)
    elif sha256(raw_path.read_bytes()) != digest:
        raise ValueError("Immutable open-matchday snapshot was changed")
    try:
        relative_raw = str(raw_path.relative_to(ROOT))
    except ValueError:
        relative_raw = str(raw_path)
    manifest = raw_path.with_suffix(".manifest.json")
    if not manifest.exists():
        write_json(manifest, {
            "source": "open-matchday",
            "source_url": "https://github.com/oladeeayo/open-matchday",
            "downloaded_at": reference.isoformat(),
            "sha256": digest,
            "competitions": list(SOURCES),
            "clock_convention": "fixed UTC+1; not converted to UTC by DrawBot",
            "commercial_use": "non-commercial only",
            "odds_timestamp": None,
        })
    rows.sort(key=lambda r: (r["date"], r["source_time"] or "", r["league"], r["home"]))
    body = {
        "status": "updated", "stale": False,
        "downloaded_at": reference.isoformat(),
        "source_url": "https://github.com/oladeeayo/open-matchday",
        "source_sha256": digest, "raw_path": relative_raw,
        "etag": None, "source_timezone": None,
        "fixtures": rows, "exclusions": exclusions, "errors": [],
        "note": (
            "open-matchday schedule imported. Source times use a fixed UTC+1 convention; "
            "DrawBot shows source date/time but withholds UTC kickoff and probabilities until "
            "the correct league timezone is verified. No bookmaker odds are supplied. "
            "Informational, non-commercial use only; attribute open-matchday."
        ),
    }
    write_json(cache_path, body)
    return body
