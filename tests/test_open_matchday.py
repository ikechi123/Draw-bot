from datetime import datetime, timezone

from drawbot.open_matchday import parse_open_matchday

NOW = datetime(2026, 11, 18, 12, tzinfo=timezone.utc)
CSV = b"gw,date,time,home,away\n16,2026-11-21,13:30,Millwall,Queens Park Rangers\n17,2026-11-24,20:45,Unknown FC,Derby County\n15,2026-11-10,15:00,Millwall,Derby County\n"


def test_import_retains_schedule_but_withholds_unverified_kickoff():
    rows, excluded = parse_open_matchday(
        CSV, "EN2", {"Millwall FC", "Queens Park Rangers FC", "Derby County FC"}, NOW
    )
    assert len(rows) == 2
    assert not excluded
    assert rows[0]["home"] == "Millwall FC"
    assert rows[0]["away"] == "Queens Park Rangers FC"
    assert rows[0]["kickoff"] is None
    assert rows[0]["status"] == "PASS"
    assert rows[0]["team_names_verified"] is True
    assert rows[1]["team_names_verified"] is False
    assert "Unknown FC" in rows[1]["warnings"][1]
    assert rows[0]["odds_timestamp"] is None


def test_import_ignores_past_rows_and_rejects_unknown_competition():
    rows, excluded = parse_open_matchday(CSV, "EN2", set(), NOW)
    assert len(rows) == 2
    assert not excluded
    try:
        parse_open_matchday(CSV, "ZZ1", set(), NOW)
    except ValueError as exc:
        assert "Unsupported" in str(exc)
    else:
        raise AssertionError("unsupported league should fail")
