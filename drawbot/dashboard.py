"""A small private, local-browser dashboard with no third-party web dependencies."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import socket
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from .odds import rank_predictions
from .storage import PredictionStore
from .leagues import LEAGUES

REPORT_DIR = Path(__file__).resolve().parents[1] / "reports"
_MAX_POST_BYTES = 16_384
_POST_BODY_TIMEOUT = 5.0


def _report(path: Path, expected, errors: list, label: str):
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, expected) or (expected is list and not all(isinstance(row, dict) for row in value)):
            raise ValueError("Unexpected report structure")
        json.dumps(value, allow_nan=False)
        return value
    except (OSError, ValueError) as exc:
        errors.append(f"{label} could not be read: {type(exc).__name__}")
        return None


def research_summary() -> dict:
    """Read fixed public reports; prefer Phase 2 without modifying Phase 1."""
    errors = []
    phase1 = _report(REPORT_DIR / "evaluation.json", dict, errors, "evaluation.json")
    phase1_coverage = _report(REPORT_DIR / "coverage.json", list, errors, "coverage.json")
    phase2 = _report(REPORT_DIR / "phase2/evaluation.json", dict, errors, "phase2/evaluation.json")
    phase2_coverage = _report(REPORT_DIR / "phase2/coverage.json", list, errors, "phase2/coverage.json")
    result = {"evaluation": phase2 if phase2 is not None else phase1,
              "phase1_evaluation": phase1, "phase2_evaluation": phase2,
              "phase": 2 if phase2 is not None else 1,
              "coverage": phase2_coverage or phase1_coverage or [], "errors": errors}
    if not result["coverage"]:
        result["coverage"] = [{"league": league, "name": meta["name"], "training_ready": False,
                               "completed_matches": 0, "historical_archive_count": 0,
                               "seasons": [], "note": "Coverage report not generated"}
                              for league, meta in LEAGUES.items()]
    return result


def fixture_summary() -> dict:
    """Read the private schedule cache only; HTTP reads never request provider data."""
    try:
        from .fixtures import load_fixture_cache
        result = load_fixture_cache()
        if not isinstance(result, dict) or not isinstance(result.get("fixtures"), list):
            raise ValueError("Unexpected fixture-cache structure")
        if not all(isinstance(row, dict) for row in result["fixtures"]):
            raise ValueError("Unexpected fixture-cache rows")
        json.dumps(result, allow_nan=False)
        return result
    except ImportError:
        return {"status": "unavailable", "fixtures": [], "stale": True,
                "note": "No fixture cache is available. Run python -m drawbot fixtures --refresh to check the permitted source."}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return {"status": "error", "fixtures": [], "stale": True,
                "note": f"Fixture cache could not be read: {type(exc).__name__}"}

PAGE = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DrawBot · research desk</title><style>
:root{color-scheme:light;--ink:#15352d;--muted:#62736c;--green:#16704a;--line:#dbe6df;--paper:#f4f7f3}*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.5 system-ui,sans-serif}header,main{max-width:1150px;margin:auto;padding:24px}header{display:flex;align-items:center;justify-content:space-between;gap:20px}h1{font-size:27px;margin:0;letter-spacing:-1px}h2{font-size:19px;margin:0 0 12px}.muted,small{color:var(--muted)}.tag{background:#dfede4;border-radius:5px;font-size:11px;padding:4px 8px;font-weight:700;letter-spacing:1px}.notice{border-left:3px solid var(--green);padding:10px 14px;background:#e8f0e8;font-size:13px}.toolbar{display:flex;flex-wrap:wrap;gap:14px;align-items:end;margin:24px 0}label{display:flex;flex-direction:column;font-size:12px;color:var(--muted);gap:5px}input,select,button{font:inherit;padding:9px 12px;border-radius:6px;border:1px solid var(--line);background:white;color:var(--ink)}button{background:var(--green);color:white;cursor:pointer}.tabs{display:flex;gap:7px;flex-wrap:wrap;margin:20px 0}.tabs button{background:white;color:var(--ink)}.tabs button.active{background:var(--green);color:white}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(275px,1fr));gap:14px}.card,section.panel{background:white;border:1px solid var(--line);border-radius:10px;padding:18px}.card h3{font-size:17px;margin:12px 0}.row{display:flex;justify-content:space-between;align-items:baseline;gap:14px}.big{font-size:30px;font-weight:700;letter-spacing:-1px}.stats{display:grid;grid-template-columns:1fr 1fr;gap:9px;border-top:1px solid var(--line);padding-top:12px;margin-top:12px}.stats span{font-size:11px;color:var(--muted)}.stats strong{display:block;font-size:15px;font-weight:600}.warning{font-size:12px;color:#8d5d20;margin:9px 0}details{margin-top:14px;font-size:12px}summary{cursor:pointer;color:var(--green)}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.5 system-ui}section.panel{margin-top:18px}.empty{padding:28px;background:white;border:1px dashed var(--line);border-radius:8px;color:var(--muted)}#odds-form{display:flex;gap:10px;flex-wrap:wrap;align-items:end}#message{font-size:13px}table{width:100%;border-collapse:collapse;font-size:12px}td,th{padding:10px 8px;border-bottom:1px solid var(--line);text-align:left}.scroll{overflow-x:auto}.hidden{display:none}footer{margin-top:28px;font-size:12px;color:var(--muted)}@media(max-width:600px){header,main{padding:16px}header{align-items:start}.grid{grid-template-columns:1fr}header p{display:none}.toolbar>*{flex:1}}
</style></head><body><header><div><h1>DrawBot<span style="color:#419969">.</span></h1><small>A personal football research desk</small></div><div><span class="tag">RESEARCH ONLY</span><p class="muted" style="font-size:12px;margin:5px 0">Times shown in Africa/Lagos</p></div></header><main><div class="notice">Probability estimates carry uncertainty. A positive estimated return is not evidence of a profitable bet. DrawBot issues RESEARCH or PASS; no automatic betting.</div><section class="panel"><h2>Historical research and league coverage</h2><p id="research-summary" class="muted">Loading measured research…</p><div class="scroll"><table><thead><tr><th>Competition</th><th>Completed history</th><th>Unmapped-season archive</th><th>Seasons</th><th>Coverage</th></tr></thead><tbody id="coverage-rows"></tbody></table></div><p class="muted" style="font-size:12px">Empirical calibration is measured in the research reports; no calibrated-confidence or BET claim is made. Archived results remain excluded from training when season or stage metadata is unresolved. Historical coverage alone does not establish live forecast readiness.</p></section><div class="toolbar"><label>Competition<select id="league"><option value="">All competitions</option></select></label><label>Fixture date<input type="date" id="date"></label><label>Sort<select id="sort"><option value="probability">Draw probability</option><option value="expected_return">Estimated return</option></select></label><button id="refresh">Refresh local records</button></div><div class="tabs"><button class="active" data-tab="likely">Most Likely Draws</button><button data-tab="value">Best Estimated Value</button><button data-tab="fixtures">Scheduled fixtures</button><button data-tab="history">Prediction history</button><button data-tab="performance">Saved results</button></div><div id="description" class="muted" style="margin-bottom:15px"></div><div id="cards" class="grid"></div><section id="scheduled" class="panel hidden"><h2>Scheduled fixtures</h2><p id="fixture-summary" class="muted"></p><div id="fixture-cards" class="grid"></div></section><section id="history" class="panel hidden"><h2>Prediction history</h2><p class="muted">Original forecasts and every revision are preserved. Results are recorded separately.</p><div class="scroll"><table><thead><tr><th>Fixture</th><th>Generated · Lagos</th><th>Revision</th><th>Probability</th><th>Status</th><th>Result</th></tr></thead><tbody id="history-rows"></tbody></table></div></section><section id="performance" class="panel hidden"><h2>Saved research results</h2><p class="muted">One latest forecast per fixture. VOID matches are excluded from settled hit rate and yield. Returns use hypothetical flat one-unit stakes, never actual betting records.</p><div id="performance-stats" class="stats"></div></section><section class="panel"><h2>Record bookmaker odds</h2><p class="muted" style="font-size:13px">Enter an observed decimal draw price for an upcoming fixture. Use the actual collection time, including timezone. Prices older than 24 hours are excluded from the value ranking. This saves a revision and retains the original model probability.</p><form id="odds-form"><label>Fixture<select id="fixture" required></select></label><label>Draw odds<input id="price" type="number" min="1.001" step="any" required placeholder="Decimal price"></label><label>Bookmaker<input id="bookmaker" maxlength="100" required></label><label>Collected at<input id="collected" required placeholder="2026-10-23T12:00:00Z"></label><button>Save odds revision</button></form><p id="message" role="status"></p></section><footer>Import real upcoming fixtures with <code>python -m drawbot predict --help</code>. Settle saved forecasts with the CLI result command. Updates happen only when DrawBot or a separately configured scheduler runs; refresh here reads local records. No fixtures or prices are invented.</footer></main><script>
let state={most_likely_draws:[],best_estimated_value:[]},history=[],performance={},research={},schedule={fixtures:[],stale:true},tab='likely';
const el=id=>document.getElementById(id),pct=x=>x==null?'—':(100*x).toFixed(1)+'%',num=x=>x==null?'—':Number(x).toFixed(2),dt=x=>x?new Intl.DateTimeFormat('en-GB',{timeZone:'Africa/Lagos',dateStyle:'medium',timeStyle:'short'}).format(new Date(x)):'—';
function node(tag,text,cls){let n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n}
function dateKey(x){let d=new Date(x);return new Intl.DateTimeFormat('en-CA',{timeZone:'Africa/Lagos',year:'numeric',month:'2-digit',day:'2-digit'}).format(d)}
function stat(parent,label,value){let n=node('div');n.append(node('span',label),node('strong',value));parent.append(n)}
function render(){let show=tab==='likely'||tab==='value';el('cards').classList.toggle('hidden',!show);el('scheduled').classList.toggle('hidden',tab!=='fixtures');renderFixtures();el('history').classList.toggle('hidden',tab!=='history');el('performance').classList.toggle('hidden',tab!=='performance');el('description').textContent=tab==='likely'?'Upcoming saved forecasts, ranked by estimated full-time draw probability.':tab==='value'?'Positive estimated returns using fresh, timestamped prices and sufficient model coverage. All remain research observations.':'';el('cards').replaceChildren();let source=tab==='value'?state.best_estimated_value:state.most_likely_draws;let rows=source.filter(p=>(!el('league').value||p.league===el('league').value)&&(!el('date').value||dateKey(p.kickoff)===el('date').value));rows.sort((a,b)=>(b[el('sort').value]??-Infinity)-(a[el('sort').value]??-Infinity));for(let p of rows){let c=node('article',null,'card'),top=node('div',null,'row');top.append(node('small',p.league+' · '+dt(p.kickoff)),node('span',p.status,'tag'));c.append(top,node('h3',p.home+'  /  '+p.away));let prob=node('div',null,'row');prob.append(node('span',pct(p.probability),'big'),node('small','Full-time draw'));c.append(prob);let s=node('div',null,'stats');stat(s,'Draw odds',num(p.odds_draw));stat(s,'Break-even',pct(p.break_even_probability));stat(s,'Probability edge',pct(p.edge));stat(s,'Expected return / unit',num(p.expected_return));c.append(s,node('p',(p.reliability||'Unknown reliability')+' · '+(p.odds_draw?(p.odds_fresh?'Fresh price':'Price stale or timing unverified'):'No recorded odds'),'warning'));if(!p.probability_fresh)c.append(node('p','Model probability is older than 24 hours; refresh the forecast before considering estimated value.','warning'));if(p.odds_timestamp)c.append(node('small',(p.bookmaker||'Bookmaker unknown')+' · collected '+dt(p.odds_timestamp)));let details=node('details'),summary=node('summary','Supporting information');details.append(summary,node('pre',[(Array.isArray(p.reasoning)?p.reasoning.join(' · '):(p.reasoning||'See the historical evaluation report for model reliability.')), ...(p.warnings||[]), 'Model: '+p.model_version+' · estimated '+dt(p.probability_generated_at||p.generated_at)].join('\n')));c.append(details);el('cards').append(c)}if(show&&!rows.length)el('cards').append(node('div',tab==='value'?'No eligible estimated-value opportunities. PASS is a valid outcome.':'No upcoming saved fixtures match these filters. Import verified fixtures to begin.','empty'));el('history-rows').replaceChildren();for(let p of history){let tr=node('tr');for(let v of [p.home+' / '+p.away,dt(p.generated_at),p.revision,pct(p.probability),p.status,p.settlement_status==='SETTLED'?p.hg+'–'+p.ag:p.settlement_status])tr.append(node('td',String(v)));el('history-rows').append(tr)}el('performance-stats').replaceChildren();for(let [key,label,format] of [['unique_fixtures','Unique fixtures',String],['settled_count','Settled fixtures',String],['void_count','VOID fixtures',String],['research_settled','Settled RESEARCH forecasts',String],['draw_hit_rate','Observed draw frequency',pct],['average_predicted_probability','Average predicted probability',pct],['priced_settled','Settled with usable prices',String],['flat_stake_profit_loss','Hypothetical profit / loss',num],['yield','Hypothetical yield',pct],['maximum_drawdown','Maximum drawdown · units',num],['longest_losing_streak','Longest losing streak',String]])stat(el('performance-stats'),label,performance[key]==null?'—':format(performance[key]));}
function metric(x){return typeof x==='number'&&Number.isFinite(x)?x.toFixed(4):'not available'}
function renderResearch(){let ev=research.evaluation;let final=ev&&(ev.final_test||ev.new_test||ev.test),base=ev&&ev.final_test_candidates&&ev.final_test_candidates.baseline;el('research-summary').textContent=ev?'Phase '+(research.phase||1)+' · selected on chronological validation: '+(ev.selected_model||'not available')+'. Test: '+((final&&final.n)??(ev.partitions&&ev.partitions.test_n)??'not available')+' fixtures; Brier '+metric(final&&final.brier)+' (league baseline '+metric(base&&base.brier)+'); log loss '+metric(final&&final.log_loss)+'. '+(ev.calibration_method?'Calibration: '+ev.calibration_method+'. ':'')+'Historical research; no established betting advantage. Phase 1 reports remain preserved.':'No historical evaluation report is available yet. Run the evaluation command to produce measured results.';el('coverage-rows').replaceChildren();for(let c of research.coverage||[]){let archived=c.historical_archive_count??c.archive_count??0,status=c.training_ready?'Verified training history':archived>0?'ARCHIVE ONLY · '+(c.note||'season/stage verification pending'):(c.completed_matches||0)>0?'HISTORICAL ONLY · '+(c.note||'insufficient training coverage'):'PENDING · '+(c.note||'verified source unavailable'),row=node('tr');for(let text of [c.name||c.league,c.completed_matches??0,archived,(c.seasons||[]).join(', ')||'—',status])row.append(node('td',String(text)));el('coverage-rows').append(row)}}
function renderFixtures(){let timezone=schedule.source_timezone,stamp=schedule.downloaded_at||schedule.updated_at,note=schedule.note||schedule.error||'',summary=schedule.status==='unavailable'?'No verified fixture cache is available. ':schedule.status==='error'?'The fixture cache could not be verified. ':schedule.stale?'Cached schedule is stale; entries remain PASS. ':'Cached schedule; entries are not saved predictions. ';summary+=timezone?'Configured source timezone: '+timezone+'. Known kickoff times are shown in Africa/Lagos. ':'Kickoff timezone is unverified. Source dates and clock times are shown without conversion. ';if(stamp)summary+='Cache checked '+dt(stamp)+'. ';el('fixture-summary').textContent=summary+note+(schedule.errors&&schedule.errors.length?' Update warnings are recorded; check the latest fixture update result.':'');el('fixture-cards').replaceChildren();let rows=(schedule.fixtures||[]).filter(p=>(!el('league').value||p.league===el('league').value)&&(!el('date').value||(p.kickoff?dateKey(p.kickoff):String(p.date||'').slice(0,10))===el('date').value));for(let p of rows){let c=node('article',null,'card'),top=node('div',null,'row'),clock=p.kickoff?dt(p.kickoff):String(p.date||'Date unknown').slice(0,10)+(p.source_time?' · '+p.source_time:'')+' · source time, timezone unverified';top.append(node('small',(p.league||'Competition unknown')+' · '+clock),node('span','PASS','tag'));c.append(top,node('h3',(p.home||'Home unknown')+' / '+(p.away||'Away unknown')));c.append(node('p',schedule.stale?'Stale fixture cache; refresh before using the schedule.':p.reason||'Schedule only. Import a verified kickoff or generate a saved forecast when data checks pass.','warning'));if(!p.kickoff)c.append(node('p','Confirm the source timezone before generating a forecast.','warning'));c.append(node('small','No fresh, timestamped bookmaker quote is attached to this schedule entry.'));el('fixture-cards').append(c)}if(!rows.length)el('fixture-cards').append(node('div','No cached scheduled fixtures match these filters. Run python -m drawbot fixtures --refresh to check the permitted source.','empty'))}
async function load(){try{let r=await Promise.all(['/api/predictions','/api/history','/api/performance','/api/research','/api/fixtures'].map(async u=>{let response=await fetch(u);if(!response.ok)throw Error('Could not load local records');return response.json()}));[state,history,performance,research,schedule]=r;let chosen=el('league').value;el('league').replaceChildren(new Option('All competitions',''));let leagues=[...history.map(p=>p.league),...(schedule.fixtures||[]).map(p=>p.league),...(research.coverage||[]).map(p=>p.league)];for(let league of [...new Set(leagues)].sort())el('league').append(new Option(league,league));el('league').value=chosen;renderResearch();el('fixture').replaceChildren();for(let p of state.most_likely_draws)el('fixture').append(new Option(p.home+' / '+p.away,p.fixture_id));render()}catch(e){el('message').textContent=e.message}}
for(let b of document.querySelectorAll('[data-tab]'))b.onclick=()=>{tab=b.dataset.tab;for(let x of document.querySelectorAll('[data-tab]'))x.classList.toggle('active',x===b);if(tab==='value')el('sort').value='expected_return';if(tab==='likely')el('sort').value='probability';render()};for(let id of ['league','date','sort'])el(id).onchange=render;el('refresh').onclick=load;el('odds-form').onsubmit=async e=>{e.preventDefault();try{let response=await fetch('/api/odds',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fixture_id:el('fixture').value,odds_draw:el('price').value,bookmaker:el('bookmaker').value,odds_timestamp:el('collected').value})});let body=await response.json();if(!response.ok)throw Error(body.error||'Save failed');el('message').textContent='Odds revision saved. Original forecast preserved.';await load()}catch(err){el('message').textContent=err.message}};load();
</script></body></html>'''


def make_server(db_path, host="127.0.0.1", port=8765) -> ThreadingHTTPServer:
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("The private dashboard must bind to localhost")
    store = PredictionStore(db_path)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            # Avoid recording private fixture/odds payloads in request logs.
            return

        def _allowed(self) -> bool:
            try:
                if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                    return False
            except ValueError:
                return False
            hosts = self.headers.get_all("Host", [])
            origins = self.headers.get_all("Origin", [])
            if len(hosts) != 1 or len(origins) > 1:
                return False
            request_host = hosts[0]
            try:
                parsed = urlsplit("//" + request_host)
                if (parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
                        or parsed.username is not None or parsed.password is not None
                        or parsed.path or parsed.query or parsed.fragment
                        or (parsed.port or 80) != self.server.server_address[1]):
                    return False
                origin = self.headers.get("Origin")
                if origin is None:
                    return True
                parsed_origin = urlsplit(origin)
                return parsed_origin.scheme == "http" and parsed_origin.netloc == request_host
            except ValueError:
                return False

        def _send(self, payload, status=200, html=False):
            raw = payload.encode('utf-8') if html else json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
            self.close_connection = True
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8" if html else "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def _read_post_body(self):
            lengths = self.headers.get_all("Content-Length", [])
            if self.headers.get_all("Transfer-Encoding") or len(lengths) != 1:
                raise ValueError("Expected a single Content-Length without Transfer-Encoding")
            length = lengths[0].strip()
            if not length.isascii() or not length.isdecimal():
                raise ValueError("Invalid request size")
            size = int(length)
            if not 0 < size <= _MAX_POST_BYTES:
                raise ValueError("Invalid request size")
            body = bytearray()
            deadline = monotonic() + _POST_BODY_TIMEOUT
            previous_timeout = self.connection.gettimeout()
            try:
                while len(body) < size:
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise TimeoutError
                    self.connection.settimeout(remaining)
                    chunk = self.rfile.read1(size - len(body))
                    if not chunk:
                        raise ValueError("Incomplete request body")
                    body.extend(chunk)
            except TimeoutError as exc:
                raise ValueError("Request body timed out") from exc
            finally:
                self.connection.settimeout(previous_timeout)
            return body

        def do_GET(self):
            if not self._allowed():
                return self._send({"error": "Local requests only"}, 403)
            path = urlsplit(self.path).path
            if path == "/":
                return self._send(PAGE, html=True)
            if path == "/api/predictions":
                return self._send(rank_predictions(store.list_predictions()))
            if path == "/api/history":
                return self._send(store.list_predictions(latest=False))
            if path == "/api/performance":
                return self._send(store.performance())
            if path == "/api/research":
                return self._send(research_summary())
            if path == "/api/fixtures":
                return self._send(fixture_summary())
            return self._send({"error": "Not found"}, 404)

        def do_POST(self):
            allowed = self._allowed()
            body, body_error = None, None
            try:
                # Drain a bounded, framed body even when rejecting the request.
                # Closing with unread incoming bytes can abort Windows responses.
                body = self._read_post_body()
            except ValueError as exc:
                body_error = str(exc)
            if not allowed:
                return self._send({"error": "Local same-origin requests only"}, 403)
            try:
                if urlsplit(self.path).path != "/api/odds":
                    return self._send({"error": "Not found"}, 404)
                if body_error is not None:
                    raise ValueError(body_error)
                if self.headers.get_content_type() != "application/json":
                    raise ValueError("Expected application/json")
                data = json.loads(body)
                p = store.add_odds(data["fixture_id"], data["odds_draw"], data["bookmaker"], data["odds_timestamp"])
                return self._send(p, 201)
            except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
                return self._send({"error": str(exc)}, 400)

    class IPv6Server(ThreadingHTTPServer):
        address_family = socket.AF_INET6

    server_type = IPv6Server if host == "::1" else ThreadingHTTPServer
    return server_type((host, port), Handler)


def serve(db_path=".drawbot/history.sqlite", host="127.0.0.1", port=8765):
    server = make_server(db_path, host, port)
    print(f"DrawBot dashboard running locally on port {server.server_address[1]}. Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
