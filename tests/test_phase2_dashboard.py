"""Phase 2 dashboard tests use isolated, explicitly synthetic local-cache records."""
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import sys
from threading import Thread
import types

import pytest

from drawbot import dashboard
from drawbot import fixtures


def request(server, path, headers=None):
    connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=5)
    connection.request('GET', path, headers=headers or {})
    response = connection.getresponse()
    body = response.read()
    status = response.status
    connection.close()
    return status, body


@pytest.fixture
def server(tmp_path):
    instance = dashboard.make_server(tmp_path/'private.sqlite', port=0)
    thread = Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    yield instance
    instance.shutdown()
    instance.server_close()
    thread.join(timeout=3)


def put_cache(tmp_path, monkeypatch, stale=False):
    """Synthetic source bytes exist only in this temporary unit-test directory."""
    now = datetime.now(timezone.utc)
    day = (now+timedelta(days=2)).date().isoformat()
    raw = tmp_path/'fixture-source.csv'
    raw.write_bytes(b'Div,Date,Time,HomeTeam,AwayTeam\n')
    cache = tmp_path/'fixtures.json'
    body = {'downloaded_at': (now-timedelta(hours=25 if stale else 1)).isoformat(),
            'raw_path': str(raw), 'source_sha256': hashlib.sha256(raw.read_bytes()).hexdigest(),
            'source_timezone': None, 'fixtures': [
                {'fixture_id': 'unit-scheduled', 'league': 'EN2', 'season': '2026-27',
                 'date': day, 'home': '<script>unit fixture</script>', 'away': 'Unit away',
                 'source_time': '14:00', 'kickoff': None, 'status': 'PASS',
                 'reason': 'Kickoff timezone unverified; probability withheld'}]}
    cache.write_text(json.dumps(body), encoding='utf-8')
    monkeypatch.setattr(fixtures, 'CACHE_PATH', cache)
    return cache


def test_phase2_report_preferred_and_phase1_preserved(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, 'REPORT_DIR', tmp_path)
    first = {'selected_model': 'phase1-baseline', 'final_test': {'n': 10, 'brier': .2}}
    second = {'selected_model': 'unit-phase2', 'calibration_method': 'identity',
              'final_test': {'n': 20, 'brier': .19, 'log_loss': .5}}
    original = tmp_path/'evaluation.json'
    original.write_text(json.dumps(first), encoding='utf-8')
    (tmp_path/'phase2').mkdir()
    (tmp_path/'phase2/evaluation.json').write_text(json.dumps(second), encoding='utf-8')
    (tmp_path/'coverage.json').write_text(json.dumps([{'league': 'EN2', 'completed_matches': 10}]), encoding='utf-8')
    coverage = [{'league': 'EN2', 'training_ready': True, 'completed_matches': 100},
                {'league': 'IR1', 'training_ready': False, 'completed_matches': 0,
                 'historical_archive_count': 50, 'note': 'Season metadata unresolved'}]
    (tmp_path/'phase2/coverage.json').write_text(json.dumps(coverage), encoding='utf-8')
    before = original.read_bytes()
    result = dashboard.research_summary()
    assert result['phase'] == 2
    assert result['evaluation'] == second
    assert result['phase1_evaluation'] == first
    assert result['phase2_evaluation'] == second
    assert result['coverage'] == coverage
    assert original.read_bytes() == before


def test_phase2_bad_report_falls_back_to_phase1(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, 'REPORT_DIR', tmp_path)
    (tmp_path/'evaluation.json').write_text('{"selected_model":"baseline"}', encoding='utf-8')
    (tmp_path/'phase2').mkdir()
    (tmp_path/'phase2/evaluation.json').write_text('not json', encoding='utf-8')
    result = dashboard.research_summary()
    assert result['phase'] == 1
    assert result['evaluation']['selected_model'] == 'baseline'
    assert result['phase2_evaluation'] is None
    assert result['errors'] == ['phase2/evaluation.json could not be read: JSONDecodeError']


@pytest.mark.parametrize('invalid', ['[1]', '[null]', '{"not":"list"}'])
def test_phase2_bad_coverage_preserves_safe_fallback(tmp_path, monkeypatch, invalid):
    monkeypatch.setattr(dashboard, 'REPORT_DIR', tmp_path)
    (tmp_path/'phase2').mkdir()
    (tmp_path/'phase2/coverage.json').write_text(invalid, encoding='utf-8')
    result = dashboard.research_summary()
    assert len(result['coverage']) == 9
    assert result['errors'] == ['phase2/coverage.json could not be read: ValueError']


def test_fixture_endpoint_reads_cache_without_network_or_writes(server, tmp_path, monkeypatch):
    cache = put_cache(tmp_path, monkeypatch)
    before = cache.read_bytes()
    monkeypatch.setattr('urllib.request.urlopen', lambda *a, **k: (_ for _ in ()).throw(AssertionError('Unexpected provider request')))
    status, raw = request(server, '/api/fixtures')
    result = json.loads(raw)
    assert status == 200
    assert result['status'] == 'cached'
    assert result['stale'] is False
    assert result['fixtures'][0]['kickoff'] is None
    assert result['fixtures'][0]['source_time'] == '14:00'
    assert result['fixtures'][0]['status'] == 'PASS'
    assert cache.read_bytes() == before
    assert request(server, '/api/history')[1] == b'[]'


def test_fixture_endpoint_reports_stale_pass(server, tmp_path, monkeypatch):
    put_cache(tmp_path, monkeypatch, stale=True)
    status, raw = request(server, '/api/fixtures')
    result = json.loads(raw)
    assert status == 200 and result['stale'] is True
    assert result['status'] == 'stale'
    assert result['fixtures'][0]['status'] == 'PASS'
    assert 'older than 24 hours' in result['fixtures'][0]['reason']


def test_fixture_cache_unavailable_and_corrupt_do_not_break_api(server, tmp_path, monkeypatch):
    missing = tmp_path/'missing.json'
    monkeypatch.setattr(fixtures, 'CACHE_PATH', missing)
    assert json.loads(request(server, '/api/fixtures')[1])['status'] == 'unavailable'
    missing.write_text('not json', encoding='utf-8')
    status, raw = request(server, '/api/fixtures')
    assert status == 200 and json.loads(raw)['status'] == 'error'
    assert json.loads(raw)['fixtures'] == []


@pytest.mark.parametrize('invalid', [{}, {'fixtures': None}, {'fixtures': [1]}, {'fixtures': [], 'value': float('nan')}])
def test_unexpected_fixture_reader_structure_safe(invalid, monkeypatch):
    monkeypatch.setattr(fixtures, 'load_fixture_cache', lambda: invalid)
    result = dashboard.fixture_summary()
    assert result['status'] == 'error' and result['fixtures'] == []


def test_fixture_reader_exception_safe(monkeypatch):
    monkeypatch.setattr(fixtures, 'load_fixture_cache', lambda: (_ for _ in ()).throw(OSError('unreadable')))
    result = dashboard.fixture_summary()
    assert result['status'] == 'error' and result['fixtures'] == []
    assert result['note'].endswith('OSError')


def test_fixture_endpoint_obeys_existing_local_security(server):
    assert request(server, '/api/fixtures', {'Host': 'attacker.example'})[0] == 403
    assert request(server, '/api/fixtures', {'Origin': 'https://attacker.example'})[0] == 403


def test_fixture_ui_has_explicit_timing_and_archive_labels(server):
    status, page = request(server, '/')
    assert status == 200
    for label in [b'Scheduled fixtures', b'Kickoff timezone is unverified', b'without conversion',
                  b'ARCHIVE ONLY', b'historical_archive_count', b'Refresh local records',
                  b'Phase 1 reports remain preserved', b'Confirm the source timezone before generating a forecast']:
        assert label in page
    assert b'Six competitions stay pending' not in page
    assert b'n.textContent=text' in page
    assert b'innerHTML' not in page
