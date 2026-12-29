"""Private browser-to-CWC bridge. No model or renderer is invoked here."""
import hashlib, hmac, html, json, os, re, secrets, threading, time, uuid
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

ORIGINS = frozenset(("https://spark-your-first-draft.lovable.app",
    "https://id-preview--b0ae001c-13ee-4a65-acc6-90096c499283.lovable.app"))
LOCK = threading.RLock()
PENDING = {}
FAILURES = []
JOBS = "public.cwc_studio_jobs"
STATES = {"queued", "claimed", "blocked", "finished", "cancelled"}
class StudioUnavailable(Exception): pass

@contextmanager
def connection():
    try:
        import psycopg, certifi
        with psycopg.connect(os.environ["CWC_OAUTH_DATABASE_URL"], connect_timeout=12,
                             sslmode="verify-full", sslrootcert=certifi.where()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS public.cwc_studio_jobs
                (id text PRIMARY KEY, kind text NOT NULL, body text NOT NULL,
                 state text NOT NULL, outcome text NOT NULL DEFAULT '',
                 created_at double precision NOT NULL, updated_at double precision NOT NULL)""")
            yield db
    except Exception:
        raise StudioUnavailable("studio_storage_unavailable") from None

def normalize_job(data):
    if not isinstance(data, dict) or set(data) != {"id","kind","body"}:
        raise ValueError("invalid_job")
    ident, kind, body = data["id"], data["kind"], data["body"]
    if not isinstance(ident,str) or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",ident):
        raise ValueError("invalid_id")
    if kind not in ("command","ugc") or not isinstance(body,str) or not 1 <= len(body.strip()) <= 50000:
        raise ValueError("invalid_job")
    if kind=="ugc":
        try: package=json.loads(body)
        except ValueError: raise ValueError("invalid_ugc") from None
        if not isinstance(package,dict) or not isinstance(package.get("cenas"),list) or not package["cenas"]:
            raise ValueError("invalid_ugc")
    return ident,kind,body.strip()

def submit(data):
    ident,kind,body=normalize_job(data); now=time.time()
    with connection() as db:
        db.execute("INSERT INTO "+JOBS+" (id,kind,body,state,created_at,updated_at) VALUES (%s,%s,%s,'queued',%s,%s) ON CONFLICT DO NOTHING",
                   (ident,kind,body,now,now))
        row=db.execute("SELECT kind,body,state FROM "+JOBS+" WHERE id=%s",(ident,)).fetchone()
        if not row or row[:2]!=(kind,body): raise ValueError("id_conflict")
    return {"id":ident,"state":row[2],"cost_usd":0}

def list_jobs():
    with connection() as db:
        rows=db.execute("SELECT id,kind,body,state,outcome,created_at,updated_at FROM "+JOBS+" ORDER BY created_at DESC LIMIT 100").fetchall()
    return {"jobs":[dict(zip(("id","kind","body","state","outcome","created_at","updated_at"),r)) for r in rows]}

def update_job(data):
    ident=data.get("id"); desired=data.get("state"); outcome=data.get("outcome","")
    if not isinstance(ident,str) or len(ident)>36 or desired not in STATES or not isinstance(outcome,str) or len(outcome)>8000:
        raise ValueError("invalid_update")
    transitions={"queued":("claimed","cancelled"),"claimed":("blocked","finished","queued"),"blocked":("claimed","cancelled")}
    with connection() as db:
        row=db.execute("SELECT state FROM "+JOBS+" WHERE id=%s FOR UPDATE",(ident,)).fetchone()
        if not row:return {"error":"not_found"}
        if desired not in transitions.get(row[0],()):return {"error":"invalid_transition","state":row[0]}
        if desired in ("finished","blocked") and not outcome.strip():return {"error":"outcome_required"}
        db.execute("UPDATE "+JOBS+" SET state=%s,outcome=%s,updated_at=%s WHERE id=%s",(desired,outcome,time.time(),ident))
    return {"id":ident,"state":desired}

def reply(handler,status,data,cors=False):
    body=json.dumps(data,ensure_ascii=False).encode()
    handler.send_response(status)
    handler.send_header("Content-Type","application/json; charset=utf-8")
    handler.send_header("Cache-Control","no-store")
    handler.send_header("X-Content-Type-Options","nosniff")
    if cors:
        handler.send_header("Access-Control-Allow-Origin",handler.headers.get("Origin"))
        handler.send_header("Vary","Origin")
    handler.send_header("Content-Length",str(len(body)));handler.end_headers();handler.wfile.write(body)

def page(handler,body,nonce=None):
    raw=("<!doctype html><html lang='pt-BR'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>CWC · Conectar</title><style>body{background:#101729;color:#eef2ff;font:16px system-ui;max-width:420px;margin:60px auto;padding:20px}input,button{box-sizing:border-box;width:100%;padding:14px;margin:10px 0;border:1px solid #818cf8;border-radius:12px}button{background:#6366f1;color:white;font-weight:bold}</style>"+body+"</html>").encode()
    handler.send_response(200);handler.send_header("Content-Type","text/html; charset=utf-8")
    handler.send_header("Cache-Control","no-store");handler.send_header("Referrer-Policy","no-referrer")
    script=("; script-src 'nonce-"+nonce+"'") if nonce else ""
    handler.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"+script)
    handler.send_header("Content-Length",str(len(raw)));handler.end_headers();handler.wfile.write(raw)

def prune():
    now=time.time()
    for k in list(PENDING):
        if PENDING[k]["exp"]<=now: del PENDING[k]
    FAILURES[:]=[v for v in FAILURES if v>now-60]

def handle(handler, method, seal, unseal, model):
    parsed=urlsplit(handler.path); path=parsed.path
    if not path.startswith("/studio/"):return False
    origin=handler.headers.get("Origin","")
    if path=="/studio/connect" and method=="GET":
        try:
            q=parse_qs(parsed.query,max_num_fields=3)
            target=q["origin"][0]; state=q["state"][0]
            if target not in ORIGINS or not re.fullmatch(r"[0-9a-f]{32}",state): raise ValueError()
            with LOCK:
                prune()
                if len(PENDING)>=128: return reply(handler,429,{"error":"busy"}) or True
                nonce=secrets.token_urlsafe(32);PENDING[nonce]={"origin":target,"state":state,"exp":time.time()+600}
            page(handler,"<h1>Conectar ao CWC</h1><p>Use o token privado já existente do CWC. Ele não é enviado ao Lovable. A sessão só permite consultar e registrar trabalho sem cobrança.</p><form method='post' action='/studio/connect'><input type='hidden' name='nonce' value='"+html.escape(nonce)+"'><label>Token CWC<input required type='password' name='token' autocomplete='current-password' maxlength='512'></label><button>Conectar</button></form>")
        except (ValueError,KeyError,IndexError):reply(handler,400,{"error":"invalid_request"})
        return True
    if path=="/studio/connect" and method=="POST":
        try:
            size=int(handler.headers.get("Content-Length","0"))
            if not 0<size<=4096:raise ValueError()
            q=parse_qs(handler.rfile.read(size).decode(),max_num_fields=2)
            with LOCK:
                prune(); n=q.get("nonce",[""])[0]; pending=PENDING.get(n); secret=os.environ.get("CWC_BRAIN_TOKEN","")
                if len(FAILURES)>=10:reply(handler,429,{"error":"try_later"});return True
                if not pending or not secret or not hmac.compare_digest(q.get("token",[""])[0].encode(),secret.encode()):
                    FAILURES.append(time.time());reply(handler,401,{"error":"invalid_credentials"});return True
                del PENDING[n]
            token=seal({"kind":"studio_access","aud":pending["origin"],"exp":time.time()+3600,"nonce":secrets.token_urlsafe(16)})
            payload=json.dumps({"type":"cwc-studio-connected","state":pending["state"],"token":token}).replace("<","\\u003c")
            target=json.dumps(pending["origin"]);script_nonce=secrets.token_urlsafe(18)
            page(handler,"<h1>CWC conectado</h1><p>Volte à janela do painel.</p><script nonce='"+script_nonce+"'>if(window.opener){window.opener.postMessage("+payload+","+target+");window.close();}</script>",script_nonce)
        except (ValueError,UnicodeError):reply(handler,400,{"error":"invalid_request"})
        return True
    if origin not in ORIGINS:reply(handler,403,{"error":"origin_not_allowed"});return True
    if method=="OPTIONS":
        if path not in ("/studio/v1/status","/studio/v1/jobs"):reply(handler,404,{"error":"not_found"},True);return True
        handler.send_response(204);handler.send_header("Access-Control-Allow-Origin",origin)
        handler.send_header("Vary","Origin");handler.send_header("Access-Control-Allow-Methods","GET, POST, OPTIONS")
        handler.send_header("Access-Control-Allow-Headers","Authorization, Content-Type");handler.send_header("Access-Control-Max-Age","300");handler.end_headers();return True
    auth=handler.headers.get("Authorization","")
    token=unseal(auth[7:],"studio_access") if auth.startswith("Bearer ") else None
    if not token or token.get("aud")!=origin:reply(handler,401,{"error":"session_expired"},True);return True
    try:
        if path=="/studio/v1/status" and method=="GET":
            with connection() as db: db.execute("SELECT 1").fetchone()
            reply(handler,200,{"connected":True,"model_id":model,"queue_durable":True,"paid_execution_from_web":False,"worker":"CWC MCP","video":"UGC job queue; renderer runs only in authorized executor"},True)
        elif path=="/studio/v1/jobs" and method=="GET":reply(handler,200,list_jobs(),True)
        elif path=="/studio/v1/jobs" and method=="POST":
            n=int(handler.headers.get("Content-Length","0"))
            if not 0<n<=200000:raise ValueError("invalid_length")
            reply(handler,200,submit(json.loads(handler.rfile.read(n))),True)
        else:reply(handler,404,{"error":"not_found"},True)
    except StudioUnavailable:reply(handler,503,{"error":"studio_storage_unavailable"},True)
    except (ValueError,TypeError,UnicodeError):reply(handler,400,{"error":"invalid_request"},True)
    return True

def mcp_tools():
    return [
        {"name":"studio_list_jobs","description":"List private jobs submitted by the owner in the CWC Lovable dashboard. No paid inference or execution. Pick a queued job only for the owner's requested task; no auto-spend.",
         "inputSchema":{"type":"object","properties":{},"additionalProperties":False},"annotations":{"readOnlyHint":True}},
        {"name":"studio_update_job","description":"Record the actual CWC job state (claimed, blocked, finished, queued, cancelled). Finished requires evidence/result; never mark a render finished without an actual output. This only updates records, never runs a model or renderer.",
         "inputSchema":{"type":"object","properties":{"id":{"type":"string"},"state":{"type":"string","enum":sorted(STATES)},"outcome":{"type":"string"}},"required":["id","state"],"additionalProperties":False}}]
def mcp_call(name,args):
    try:
        if name=="studio_list_jobs":return list_jobs()
        if name=="studio_update_job":return update_job(args)
    except StudioUnavailable:return {"error":"studio_storage_unavailable"}
    except (ValueError,TypeError,AttributeError):return {"error":"invalid_request"}
    return {"error":"unknown_tool"}
