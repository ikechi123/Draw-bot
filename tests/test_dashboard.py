"""Local HTTP functional checks use explicitly synthetic unit records only."""
from datetime import datetime,timedelta,timezone
import http.client
import json
from threading import Thread

import pytest

import drawbot.dashboard as dashboard
from drawbot.dashboard import make_server
from drawbot.storage import PredictionStore


@pytest.fixture
def running_server(tmp_path,monkeypatch):
    reports=tmp_path/'reports'; reports.mkdir()
    (reports/'evaluation.json').write_text(json.dumps({'selected_model':'baseline','final_test':{'n':10,'brier':.2},
                                                     'partitions':{'test_n':10}}))
    (reports/'coverage.json').write_text(json.dumps([{'league':'EN2','name':'Unit competition','completed_matches':10,'training_ready':True,'seasons':['unit']}]))
    monkeypatch.setattr(dashboard,'REPORT_DIR',reports)
    db=tmp_path/'history.sqlite'
    now=datetime.now(timezone.utc)
    PredictionStore(db).save(dict(fixture_id='unit-http',league='EN2',home='<script>alert(1)</script>',away='Unit away',
        kickoff=(now+timedelta(days=1)).isoformat(),generated_at=(now-timedelta(minutes=1)).isoformat(),
        probability=.35,model_version='unit',status='RESEARCH',reliability='research'))
    server=make_server(db,port=0)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    yield server,db
    server.shutdown();server.server_close();thread.join(timeout=3)


def request(server,path='/',method='GET',payload=None,headers=None):
    connection=http.client.HTTPConnection('127.0.0.1',server.server_address[1],timeout=5)
    h={} if headers is None else headers
    body=json.dumps(payload) if payload is not None else None
    if body is not None and 'Content-Type' not in h:h['Content-Type']='application/json'
    connection.request(method,path,body,h)
    response=connection.getresponse()
    data=response.read(); status=response.status;response_headers=dict(response.getheaders());connection.close()
    return status,data,response_headers


def test_dashboard_page_and_private_headers(running_server):
    server,_=running_server
    status,body,headers=request(server)
    assert status == 200
    assert b'Most Likely Draws' in body and b'Best Estimated Value' in body
    assert b'Africa/Lagos' in body
    assert b'Historical research and league coverage' in body
    assert b'<script>alert(1)</script>' not in body
    assert b'n.textContent=text' in body
    assert headers['Cache-Control'] == 'no-store'
    assert headers['X-Frame-Options'] == 'DENY'
    assert 'default-src' in headers['Content-Security-Policy']


def test_dashboard_predictions_history_and_performance_endpoints(running_server):
    server,_=running_server
    status,raw,_=request(server,'/api/predictions')
    assert status == 200
    body=json.loads(raw)
    assert len(body['most_likely_draws']) == 1
    assert body['best_estimated_value'] == []
    assert json.loads(request(server,'/api/history')[1])[0]['revision'] == 1
    assert json.loads(request(server,'/api/performance')[1])['unique_fixtures'] == 1
    assert request(server,'/missing')[0] == 404


def test_dashboard_research_endpoint_reads_fixed_reports(running_server):
    server,_=running_server
    status,raw,_=request(server,'/api/research')
    data=json.loads(raw)
    assert status == 200
    assert data['evaluation']['selected_model'] == 'baseline'
    assert data['coverage'][0]['completed_matches'] == 10
    assert request(server,'/api/research?path=/etc/passwd')[1] == raw


def test_research_missing_and_malformed_reports(tmp_path,monkeypatch):
    monkeypatch.setattr(dashboard,'REPORT_DIR',tmp_path)
    summary=dashboard.research_summary()
    assert summary['evaluation'] is None
    assert len(summary['coverage']) == 9
    assert not any(c['training_ready'] for c in summary['coverage'])
    (tmp_path/'evaluation.json').write_text('broken json')
    assert dashboard.research_summary()['errors'] == ['evaluation.json could not be read: JSONDecodeError']


@pytest.mark.parametrize('text',['[]', '{"brier":NaN}'])
def test_research_invalid_report_structure_is_reported(tmp_path,monkeypatch,text):
    monkeypatch.setattr(dashboard,'REPORT_DIR',tmp_path)
    (tmp_path/'evaluation.json').write_text(text)
    result=dashboard.research_summary()
    assert result['evaluation'] is None
    assert result['errors'] == ['evaluation.json could not be read: ValueError']


def test_manual_odds_post_saves_revision(running_server):
    server,db=running_server
    timestamp=(datetime.now(timezone.utc)-timedelta(seconds=10)).isoformat()
    status,raw,_=request(server,'/api/odds','POST',dict(fixture_id='unit-http',odds_draw=4,bookmaker='Unit Book',odds_timestamp=timestamp))
    assert status == 201
    p=json.loads(raw)
    assert p['revision'] == 2 and p['probability'] == .35
    assert len(PredictionStore(db).list_predictions(latest=False)) == 2
    assert len(json.loads(request(server,'/api/predictions')[1])['best_estimated_value']) == 1


@pytest.mark.parametrize('headers',[{'Host':'attacker.example'}, {'Host':'localhost@attacker.example'},
                                    {'Host':'attacker@localhost'}, {'Host':'['},
                                    {'Origin':'https://attacker.example'}, {'Host':'localhost:1'}])
def test_cross_origin_and_rebinding_requests_rejected(running_server,headers):
    server,_=running_server
    assert request(server,headers=headers)[0] == 403
    assert request(server,'/api/odds','POST',{},headers)[0] == 403


@pytest.mark.parametrize('payload',[{},[],4,None,{'fixture_id':'unknown','odds_draw':4,'bookmaker':'Unit','odds_timestamp':'invalid'}])
def test_invalid_odds_payload_rejected(running_server,payload):
    server,_=running_server
    assert request(server,'/api/odds','POST',payload)[0] == 400


def test_invalid_content_type_and_unknown_route(running_server):
    server,_=running_server
    assert request(server,'/api/odds','POST',{}, {'Content-Type':'text/plain'})[0] == 400
    assert request(server,'/missing','POST',{})[0] == 404


def test_private_server_rejects_public_bind(tmp_path):
    with pytest.raises(ValueError,match='localhost'):
        make_server(tmp_path/'private.sqlite',host='0.0.0.0',port=0)
