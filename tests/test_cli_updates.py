"""Isolated scheduler unit tests: no source requests or fabricated demonstrations."""
from threading import Event
from drawbot import cli, dashboard


def test_optional_refresh_only_runs_with_server_process(monkeypatch,tmp_path):
    ran=Event();calls=[];writes=[]
    def update(raw,reports,db,retrain=False):
        calls.append((raw,reports,db,retrain));ran.set();return {'status':'unit-refresh'}
    def serving(db,port):
        assert ran.wait(3),'Optional updater never ran'
    monkeypatch.setattr(cli,'run_update',update)
    monkeypatch.setattr(cli,'write_json',lambda path,value:writes.append(value))
    monkeypatch.setattr(dashboard,'serve',serving)
    assert cli.main(['--db',str(tmp_path/'private.sqlite'),'serve','--refresh-hours','6'])==0
    assert len(calls)==1 and calls[0][-1] is True


def test_default_server_does_not_fetch_sources(monkeypatch):
    monkeypatch.setattr(cli,'run_update',lambda *a,**k:(_ for _ in ()).throw(AssertionError('Unexpected source access')))
    monkeypatch.setattr(dashboard,'serve',lambda *a,**k:None)
    assert cli.main(['serve'])==0


def test_bad_refresh_intervals_fail_before_start(monkeypatch):
    monkeypatch.setattr(dashboard,'serve',lambda *a,**k:(_ for _ in ()).throw(AssertionError('Should not start')))
    for value in ['nan','inf','-1']:
        assert cli.main(['serve','--refresh-hours',value])==1
