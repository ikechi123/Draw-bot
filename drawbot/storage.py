"""Private SQLite prediction ledger; forecasts are immutable, results are separate."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import math
import sqlite3

from .odds import decimal_odds, metrics, utc_timestamp, price_is_fresh, forecast_is_fresh
from .leagues import require_league


class PredictionStore:
    def __init__(self, path: str | Path = ".drawbot/history.sqlite"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS predictions (
                    id INTEGER PRIMARY KEY, fixture_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    generated_at TEXT NOT NULL, kickoff TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    payload TEXT NOT NULL, UNIQUE(fixture_id, revision), UNIQUE(fixture_id, fingerprint)
                );
                CREATE INDEX IF NOT EXISTS fixture_history ON predictions(fixture_id, revision);
                CREATE TABLE IF NOT EXISTS settlements (
                    fixture_id TEXT PRIMARY KEY, status TEXT NOT NULL,
                    hg INTEGER, ag INTEGER, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settlement_events (
                    id INTEGER PRIMARY KEY, fixture_id TEXT NOT NULL, status TEXT NOT NULL,
                    hg INTEGER, ag INTEGER, updated_at TEXT NOT NULL
                );
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _validate(prediction: dict) -> dict:
        p = dict(prediction)
        for key in ("fixture_id", "league", "home", "away", "kickoff", "generated_at", "model_version", "probability"):
            if key not in p or p[key] is None or str(p[key]).strip() == "":
                raise ValueError(f"Missing required prediction field: {key}")
        if p["home"] == p["away"]:
            raise ValueError("Home and away teams must differ")
        for key in ("fixture_id", "league", "home", "away", "model_version"):
            if not isinstance(p[key], str) or len(p[key]) > 500:
                raise ValueError(f"Invalid prediction field: {key}")
            p[key] = p[key].strip()
        require_league(p["league"], active=True)
        if p["home"].casefold() == p["away"].casefold():
            raise ValueError("Home and away teams must differ")
        if isinstance(p["probability"], bool):
            raise ValueError("Probability must lie between 0 and 1")
        p["probability"] = float(p["probability"])
        if not math.isfinite(p["probability"]) or not 0 <= p["probability"] <= 1:
            raise ValueError("Probability must lie between 0 and 1")
        kickoff, generated = utc_timestamp(p["kickoff"]), utc_timestamp(p["generated_at"])
        if generated >= kickoff:
            raise ValueError("Predictions must be generated before kickoff")
        original = utc_timestamp(p.get("probability_generated_at", generated))
        if original > generated:
            raise ValueError("Model probability timestamp cannot follow its revision")
        p["probability_generated_at"] = original.isoformat()
        p["kickoff"], p["generated_at"] = kickoff.isoformat(), generated.isoformat()
        p.setdefault("status", "RESEARCH")
        if p["status"] not in {"RESEARCH", "PASS"}:
            raise ValueError("Only RESEARCH and PASS prediction statuses are supported")
        if p.get("odds_draw") is not None:
            p["odds_draw"] = decimal_odds(p["odds_draw"])
            if not isinstance(p.get("bookmaker"), str) or not p["bookmaker"].strip() or not p.get("odds_timestamp"):
                raise ValueError("Odds require bookmaker and collection timestamp")
            p["bookmaker"] = p["bookmaker"].strip()
            if len(p["bookmaker"]) > 100:
                raise ValueError("Bookmaker name is too long")
            collected = utc_timestamp(p["odds_timestamp"])
            if collected > generated or collected >= kickoff:
                raise ValueError("Odds must have been collected no later than prediction generation and before kickoff")
            p["odds_timestamp"] = collected.isoformat()
            p.update(metrics(p["probability"], p["odds_draw"]))
        else:
            p["odds_draw"] = None
            p.update({"break_even_probability": None, "edge": None, "expected_return": None})
        for internal in ("id", "revision", "settlement_status", "hg", "ag", "profit_loss", "settled_at"):
            p.pop(internal, None)
        return p

    def save(self, prediction: dict) -> dict:
        p = self._validate(prediction)
        payload = json.dumps(p, sort_keys=True, ensure_ascii=False, allow_nan=False)
        fingerprint = hashlib.sha256(payload.encode()).hexdigest()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT id FROM predictions WHERE fixture_id=? AND fingerprint=?", (p["fixture_id"], fingerprint)).fetchone()
            if existing:
                row_id = existing["id"]
            else:
                now = datetime.now(timezone.utc)
                if utc_timestamp(p["kickoff"]) <= now:
                    raise ValueError("New forecasts and revisions must be saved before kickoff")
                if utc_timestamp(p["generated_at"]) > now:
                    raise ValueError("Prediction generation cannot be in the future")
                previous = db.execute("SELECT payload FROM predictions WHERE fixture_id=? ORDER BY revision DESC LIMIT 1", (p["fixture_id"],)).fetchone()
                if previous:
                    old = json.loads(previous["payload"])
                    if any(p[key] != old[key] for key in ("league", "home", "away", "kickoff")):
                        raise ValueError("A fixture identifier cannot be reused for a different fixture")
                    if utc_timestamp(p["generated_at"]) < utc_timestamp(old["generated_at"]):
                        raise ValueError("Prediction revisions must follow generation order")
                if db.execute("SELECT 1 FROM settlements WHERE fixture_id=?", (p["fixture_id"],)).fetchone():
                    raise ValueError("Settled forecasts cannot receive revisions")
                revision = db.execute("SELECT COALESCE(MAX(revision), 0)+1 FROM predictions WHERE fixture_id=?", (p["fixture_id"],)).fetchone()[0]
                row_id = db.execute("INSERT INTO predictions(fixture_id,revision,generated_at,kickoff,fingerprint,payload) VALUES(?,?,?,?,?,?)",
                                    (p["fixture_id"], revision, p["generated_at"], p["kickoff"], fingerprint, payload)).lastrowid
        return next(row for row in self.list_predictions(latest=False) if row["id"] == row_id)

    def list_predictions(self, latest: bool = True) -> list[dict]:
        where = "WHERE p.revision=(SELECT MAX(q.revision) FROM predictions q WHERE q.fixture_id=p.fixture_id)" if latest else ""
        with self._connect() as db:
            rows = db.execute(f"SELECT p.*, s.status AS result_status,s.hg,s.ag,s.updated_at FROM predictions p LEFT JOIN settlements s USING(fixture_id) {where} ORDER BY p.kickoff,p.fixture_id,p.revision").fetchall()
        result = []
        for row in rows:
            p = json.loads(row["payload"])
            p.update({"id": row["id"], "revision": row["revision"], "settlement_status": row["result_status"] or "PENDING",
                      "hg": row["hg"], "ag": row["ag"], "settled_at": row["updated_at"]})
            p["profit_loss"] = None
            if p["settlement_status"] == "VOID":
                p["profit_loss"] = 0.0
            elif p["settlement_status"] == "SETTLED" and p.get("odds_draw") is not None:
                p["profit_loss"] = p["odds_draw"] - 1 if p["hg"] == p["ag"] else -1.0
            result.append(p)
        return result

    def settle(self, fixture_id: str, hg: int | None = None, ag: int | None = None, status: str = "SETTLED") -> dict:
        if status not in {"SETTLED", "VOID"}:
            raise ValueError("Settlement status must be SETTLED or VOID")
        if status == "SETTLED":
            if any(isinstance(x, bool) or not isinstance(x, int) or x < 0 for x in (hg, ag)):
                raise ValueError("Settled matches need nonnegative integer regulation-time scores")
        else:
            hg = ag = None
        now = datetime.now(timezone.utc)
        with self._connect() as db:
            fixture = db.execute("SELECT kickoff FROM predictions WHERE fixture_id=? ORDER BY revision DESC LIMIT 1", (fixture_id,)).fetchone()
            if fixture is None:
                raise ValueError("Unknown fixture identifier")
            if utc_timestamp(fixture["kickoff"]) > now:
                raise ValueError("Cannot settle a fixture before kickoff")
            values = (fixture_id, status, hg, ag, now.isoformat())
            db.execute("INSERT INTO settlements VALUES(?,?,?,?,?) ON CONFLICT(fixture_id) DO UPDATE SET status=excluded.status,hg=excluded.hg,ag=excluded.ag,updated_at=excluded.updated_at", values)
            db.execute("INSERT INTO settlement_events(fixture_id,status,hg,ag,updated_at) VALUES(?,?,?,?,?)", values)
        return next(p for p in self.list_predictions() if p["fixture_id"] == fixture_id)

    def add_odds(self, fixture_id: str, odds_draw, bookmaker: str, odds_timestamp: str) -> dict:
        p = next((p for p in self.list_predictions() if p["fixture_id"] == fixture_id), None)
        if p is None:
            raise ValueError("Unknown fixture identifier")
        now = datetime.now(timezone.utc)
        if utc_timestamp(p["kickoff"]) <= now or p["settlement_status"] != "PENDING":
            raise ValueError("Odds can only be added to an upcoming unsettled fixture")
        if not isinstance(bookmaker, str) or not bookmaker.strip():
            raise ValueError("Odds require a bookmaker name")
        p.setdefault("probability_generated_at", p["generated_at"])
        p["generated_at"] = now.isoformat()
        p.update({"odds_draw": odds_draw, "bookmaker": str(bookmaker).strip(), "odds_timestamp": odds_timestamp,
                  "revision_reason": "Manual odds entry; original model probability retained"})
        return self.save(p)

    def performance(self) -> dict:
        rows = self.list_predictions()
        settled = [p for p in rows if p["settlement_status"] == "SETTLED"]
        void = [p for p in rows if p["settlement_status"] == "VOID"]
        research = [p for p in settled if p["status"] == "RESEARCH"]
        # Historical prices must have been fresh at forecast generation, never at today's date.
        priced = [p for p in research if price_is_fresh(p, utc_timestamp(p["generated_at"]))
                  and forecast_is_fresh(p, utc_timestamp(p["generated_at"]))]
        wins = sum(p["hg"] == p["ag"] for p in research)
        profit = sum(p["profit_loss"] for p in priced)
        balance = peak = max_drawdown = 0.0
        streak = longest = 0
        for p in sorted(priced, key=lambda x: (x["kickoff"], x["fixture_id"])):
            balance += p["profit_loss"]
            peak = max(peak, balance)
            max_drawdown = max(max_drawdown, peak - balance)
            streak = 0 if p["hg"] == p["ag"] else streak + 1
            longest = max(longest, streak)

        def subgroup(selected):
            usable = [p for p in selected if p in priced]
            return {"n": len(selected), "draws": sum(p["hg"] == p["ag"] for p in selected),
                    "draw_rate": sum(p["hg"] == p["ag"] for p in selected) / len(selected) if selected else None,
                    "mean_probability": sum(p["probability"] for p in selected) / len(selected) if selected else None,
                    "priced_n": len(usable),
                    "flat_stake_profit_loss": sum(p["profit_loss"] for p in usable) if usable else None,
                    "yield": sum(p["profit_loss"] for p in usable) / len(usable) if usable else None}

        by_league = {league: subgroup([p for p in research if p["league"] == league])
                     for league in sorted({p["league"] for p in research})}
        by_season = {season: subgroup([p for p in research if str(p.get("season", "unknown")) == season])
                     for season in sorted({str(p.get("season", "unknown")) for p in research})}
        by_odds_range = {}
        for label, low, high in (("1–<3", 1, 3), ("3–<4", 3, 4), ("4+", 4, math.inf)):
            subset = [p for p in priced if low <= p["odds_draw"] < high]
            if subset:
                by_odds_range[label] = subgroup(subset)
        return {"record_type": "Saved research forecasts; hypothetical one-unit returns, not actual bets",
                "unique_fixtures": len(rows), "settled_count": len(settled), "void_count": len(void),
                "pending_count": len(rows) - len(settled) - len(void), "research_settled": len(research),
                "draws": wins, "draw_hit_rate": wins / len(research) if research else None,
                "selection_frequency": len(research) / len(settled) if settled else None,
                "average_predicted_probability": sum(p["probability"] for p in research) / len(research) if research else None,
                "priced_settled": len(priced), "flat_stake_profit_loss": profit if priced else None,
                "yield": profit / len(priced) if priced else None,
                "maximum_drawdown": max_drawdown if priced else None,
                "longest_losing_streak": longest if priced else None,
                "by_league": by_league, "by_season": by_season, "by_odds_range": by_odds_range}
