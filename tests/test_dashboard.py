"""Local HTTP functional checks use explicitly synthetic unit records only."""
from datetime import datetime,timedelta,timezone
import http.client
import json
import select
import socket
from threading import Event, Thread

import pytest

import drawbot.dashboard as dashboard
from drawbot.dashboard import make_server
from drawbot.storage import PredictionStore


@pytest.fixture
def running_server(tmp_path,monkeypatch):
    reports=tmp_path/'reports'; reports.mkdir()
    (reports/'evaluation.json').write_text(json.dumps({'selected_model':'baseline','final_test':{'n':10,'brier':.2},
                                                     'partitions':{'test_n':10}}), encoding='utf-8')
    (reports/'coverage.json').write_text(json.dumps([{'league':'EN2','name':'Unit competition','completed_matches':10,'training_ready':True,'seasons':['unit']}]), encoding='utf-8')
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
    (tmp_path/'evaluation.json').write_text('broken json', encoding='utf-8')
    assert dashboard.research_summary()['errors'] == ['evaluation.json could not be read: JSONDecodeError']


@pytest.mark.parametrize('text',['[]', '{"brier":NaN}'])
def test_research_invalid_report_structure_is_reported(tmp_path,monkeypatch,text):
    monkeypatch.setattr(dashboard,'REPORT_DIR',tmp_path)
    (tmp_path/'evaluation.json').write_text(text, encoding='utf-8')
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


@pytest.mark.parametrize('path,headers,expected',[
    ('/api/odds', {'Host': 'attacker.example'}, 403),
    ('/api/odds', {'Origin': 'https://attacker.example'}, 403),
    ('/api/odds', {'Content-Type': 'text/plain'}, 400),
    ('/missing', {}, 404),
])
def test_rejected_post_consumes_delayed_body_before_response(running_server, monkeypatch, path, headers, expected):
    server, db = running_server
    before = PredictionStore(db).list_predictions(latest=False)
    entered = Event()
    original = server.RequestHandlerClass.do_POST

    def observed_post(handler):
        entered.set()
        return original(handler)

    monkeypatch.setattr(server.RequestHandlerClass, 'do_POST', observed_post)
    connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=5)
    try:
        # Headers and body can arrive in separate TCP packets on Windows.
        connection.putrequest('POST', path, skip_host='Host' in headers)
        connection.putheader('Content-Length', '2')
        connection.putheader('Connection', 'keep-alive')
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders()
        assert entered.wait(2)
        assert not select.select([connection.sock], [], [], .1)[0]
        connection.send(b'{')
        assert not select.select([connection.sock], [], [], .1)[0]
        connection.send(b'}')
        response = connection.getresponse()
        body = response.read()
        assert response.status == expected
        assert response.getheader('Connection') == 'close'
        assert len(body) == int(response.getheader('Content-Length'))
        assert json.loads(body)['error']
    finally:
        connection.close()
    assert PredictionStore(db).list_predictions(latest=False) == before


def framed_post(server, headers, body=b'', truncate=False):
    connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=3)
    try:
        connection.putrequest('POST', '/api/odds')
        connection.putheader('Content-Type', 'application/json')
        for name, value in headers:
            connection.putheader(name, value)
        connection.endheaders(body)
        if truncate:
            connection.sock.shutdown(socket.SHUT_WR)
        response = connection.getresponse()
        raw = response.read()
        assert response.getheader('Connection') == 'close'
        assert len(raw) == int(response.getheader('Content-Length'))
        return response.status, json.loads(raw)
    finally:
        connection.close()


@pytest.mark.parametrize('headers',[
    [],
    [('Content-Length', 'abc')],
    [('Content-Length', '-1')],
    [('Content-Length', '+2')],
    [('Content-Length', '0')],
    [('Content-Length', '16385')],
    [('Content-Length', '2'), ('Content-Length', '2')],
    [('Content-Length', '2'), ('Content-Length', '3')],
    [('Content-Length', '2, 2')],
    [('Transfer-Encoding', 'chunked')],
    [('Transfer-Encoding', 'chunked'), ('Content-Length', '2')],
])
def test_invalid_post_framing_rejected_without_waiting_for_body(running_server, headers):
    server, db = running_server
    before = PredictionStore(db).list_predictions(latest=False)
    status, body = framed_post(server, headers)
    assert status == 400 and body['error']
    assert PredictionStore(db).list_predictions(latest=False) == before


@pytest.mark.parametrize('truncate,expected',[
    (True, 'Incomplete request body'),
    (False, 'Request body timed out'),
])
def test_incomplete_post_body_cannot_save_revision(running_server, monkeypatch, truncate, expected):
    server, db = running_server
    before = PredictionStore(db).list_predictions(latest=False)
    monkeypatch.setattr(dashboard, '_POST_BODY_TIMEOUT', .2)
    # This is valid odds JSON, but shorter than the advertised length.
    body = json.dumps(dict(fixture_id='unit-http', odds_draw=4, bookmaker='Unit',
        odds_timestamp=(datetime.now(timezone.utc)-timedelta(seconds=10)).isoformat())).encode('utf-8')
    status, result = framed_post(server, [('Content-Length', str(len(body)+1))], body, truncate)
    assert status == 400 and result['error'] == expected
    assert PredictionStore(db).list_predictions(latest=False) == before


@pytest.mark.parametrize('name', ['Host', 'Origin'])
@pytest.mark.parametrize('attacker_first', [False, True])
def test_duplicate_host_or_origin_rejected(running_server, name, attacker_first):
    server, db = running_server
    before = PredictionStore(db).list_predictions(latest=False)
    host = f'127.0.0.1:{server.server_address[1]}'
    values = [host, 'attacker.example'] if name == 'Host' else ['http://'+host, 'https://attacker.example']
    if attacker_first:
        values.reverse()
    for method in ['GET', 'POST']:
        connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=3)
        try:
            connection.putrequest(method, '/api/odds', skip_host=name == 'Host')
            for value in values:
                connection.putheader(name, value)
            if method == 'POST':
                connection.putheader('Content-Length', '2')
            connection.endheaders(b'{}' if method == 'POST' else None)
            response = connection.getresponse()
            assert response.status == 403
            assert json.loads(response.read())['error']
        finally:
            connection.close()
    assert PredictionStore(db).list_predictions(latest=False) == before
