"""CWC Brain: GPT-6 Luna via Responses API. Standard library only."""
import json, os, sqlite3, time, urllib.request, urllib.error, hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from hmac import compare_digest
from refresh_store import issue_refresh, rotate_refresh, RefreshUnavailable, storage_status
import budget_wallet
import studio_web
import video_mcp
from personality import VLADIR_INSTRUCTIONS

MODEL = os.environ.get("CWC_MODEL", "gpt-4.1-mini")
OAUTH_STARTUP_STATUS = {"oauth_refresh_storage":"unchecked","oauth_refresh_ready":False}
def database():
    db = sqlite3.connect(os.environ.get("CWC_BRAIN_DB", "brain.sqlite3"), timeout=15)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS turns
       (project_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
        request_id TEXT NOT NULL, request_hash TEXT NOT NULL,
        question TEXT NOT NULL, answer TEXT NOT NULL, model TEXT NOT NULL,
        usage TEXT NOT NULL, created_at INTEGER NOT NULL,
        PRIMARY KEY(project_id,conversation_id,request_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS oauth_refresh
        (token_hash TEXT PRIMARY KEY, client_id TEXT NOT NULL, expires REAL NOT NULL)""")
    return db

# An owner-controlled, short-lived Render management grant; never accepted from MCP callers.
PAID_LOCK=__import__("threading").RLock()
PAID_USED=set()
# Luna uses the live official application's core; no copied persona.
LUNA_PROJECT="incluia-luna"
LUNA_URL="https://sisincluia.lovable.app/api/luna-mcp"
def luna_context(payload):
    if MODEL!="gpt-6-luna": raise ValueError("luna_model_mismatch")
    try:
        intent=json.loads(payload["message"])
        if not isinstance(intent,dict) or set(intent)!={"operation","message"} or intent["operation"] not in ("chat","design_vocational_assessment","evaluate_vocational_responses") or not isinstance(intent["message"],str) or not intent["message"].strip(): raise ValueError()
        raw=json.dumps(intent,ensure_ascii=False,separators=(",",":")).encode()
        digest=hashlib.sha256(raw).hexdigest()
        delegation=seal({"kind":"luna_delegate","exp":time.time()+60,"aud":LUNA_URL,"sha256":digest})
        req=urllib.request.Request(LUNA_URL,data=raw,headers={"Authorization":"Bearer "+delegation,"Content-Type":"application/json","Accept":"application/json","User-Agent":"CWC-Luna-MCP/1.0"},method="POST")
        # Do not forward a credential to another origin.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs): return None
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=30) as res:
            official=json.loads(res.read(250001))
        checks={"origin":official.get("origin")=="IncluIA Original","hash":official.get("request_sha256")==digest,"model":official.get("model")==MODEL,"operation":official.get("operation")==intent["operation"],"core":bool(official.get("core_version")),"scope":official.get("student_records") is False,"input":official.get("input")==intent["message"],"instructions":isinstance(official.get("instructions"),str)}
        if not all(checks.values()): raise ValueError("official_luna_contract_"+ "_".join(k for k,v in checks.items() if not v))
    except urllib.error.HTTPError as exc:
        raise ValueError("official_luna_http_"+str(exc.code)) from None
    except ValueError as exc:
        code=str(exc)
        raise ValueError(code if code.startswith("official_luna_contract_") else "official_luna_invalid_response") from None
    except Exception as exc:
        print("Luna transport failure",type(exc).__name__,flush=True)
        raise ValueError("official_luna_context_unavailable") from None
    body={"model":MODEL,"store":False,"instructions":official["instructions"],"input":intent["message"],"max_output_tokens":6000,"reasoning":{"effort":"low"}}
    data=json.dumps(body,ensure_ascii=False,separators=(",",":")).encode()
    grant={"project_id":payload["project_id"],"conversation_id":payload["conversation_id"],"request_id":payload["request_id"],"context_sha256":hashlib.sha256(data).hexdigest(),"model":MODEL,"max_output_tokens":6000,"luna_core_version":official["core_version"]}
    return data,grant

def verify_luna_delegation(handler):
    try:
        n=int(handler.headers.get("Content-Length","0"))
        if not 0<n<=5000:raise ValueError()
        payload=json.loads(handler.rfile.read(n))
        d=unseal(payload.get("token",""),"luna_delegate")
        valid=bool(d and d.get("aud")==LUNA_URL and isinstance(payload.get("sha256"),str) and compare_digest(d.get("sha256",""),payload["sha256"]))
    except Exception:valid=False
    return handler.send_json(200 if valid else 401,{"valid":valid})

def context_request(payload):
    for key in ("project_id","conversation_id","request_id","message"):
        if not isinstance(payload.get(key),str) or not payload[key].strip():
            raise ValueError("invalid_"+key)
    if len(payload["message"])>12000 or any(len(payload[k])>256 for k in ("project_id","conversation_id","request_id")):
        raise ValueError("request_too_long")
    project,conv,req=(payload[k] for k in ("project_id","conversation_id","request_id"))
    if project==LUNA_PROJECT:return luna_context(payload)
    with database() as db:
        history=db.execute("SELECT question,answer FROM turns WHERE project_id=? AND conversation_id=? ORDER BY created_at DESC LIMIT 8",(project,conv)).fetchall()
    messages=[]
    for q,a in reversed(history):messages.extend([{"role":"user","content":q},{"role":"assistant","content":a}])
    messages.append({"role":"user","content":payload["message"]})
    body={"model":MODEL,"store":False,"instructions":VLADIR_INSTRUCTIONS,"input":messages,"max_output_tokens":6000}
    # Reserve more of the fixed approved token budget for visible output.
    # Luna supports low reasoning effort; do not change other models.
    if MODEL == "gpt-6-luna":
        body["reasoning"]={"effort":"low"}
    data=json.dumps(body,ensure_ascii=False,separators=(",",":")).encode()
    grant={"project_id":project,"conversation_id":conv,"request_id":req,"context_sha256":hashlib.sha256(data).hexdigest(),"model":MODEL,"max_output_tokens":6000}
    return data,grant
def prepare_reasoning(payload):
    try:
        data,grant=context_request(payload)
        # Conservative byte bound plus protocol overhead; no provider calls for estimates.
        return {"grant_spec":grant,"input_token_upper_estimate":len(data)+256,"max_output_tokens":6000,"provider":"OpenAI Responses API","paid_call_requires_fresh_confirmation":True,**({"origin":LUNA_URL,"core_version":grant["luna_core_version"],"model_inference_performed":False} if grant.get("luna_core_version") else {})}
    except ValueError as e:return {"error":str(e)}
def claim_grant(spec):
    try:
        permit=json.loads(os.environ.get("CWC_PAID_GRANT","{}"))
        now=time.time(); exp=permit.get("expires_at",0)
        if not isinstance(exp,(int,float)) or not now<exp<=now+300:return False
        if any(permit.get(k)!=v for k,v in spec.items()):return False
        fingerprint=spec["context_sha256"]+":"+spec["request_id"]
        with PAID_LOCK:
            if fingerprint in PAID_USED:return False
            PAID_USED.add(fingerprint)
        return True
    except (ValueError,TypeError,AttributeError):return False

def respond(payload):
    if os.environ.get("CWC_BRAIN_ENABLED") != "1":
        return 503, {"error":"brain_disabled"}
    if not os.environ.get("OPENAI_API_KEY"):
        return 503, {"error":"model_unavailable"}
    for key in ("project_id","conversation_id","request_id","message"):
        if not isinstance(payload.get(key),str) or not payload[key].strip():
            return 400, {"error":"invalid_"+key}
    if len(payload["message"])>12000:
        return 413, {"error":"message_too_long"}
    project, conv, req = (payload[k] for k in ("project_id","conversation_id","request_id"))
    try:data,approved_spec=context_request(payload)
    except ValueError as e:return 400,{"error":str(e)}
    fingerprint=hashlib.sha256(payload["message"].encode()).hexdigest()
    with database() as db:
        old=db.execute("SELECT request_hash,answer,model,usage FROM turns WHERE project_id=? AND conversation_id=? AND request_id=?", (project,conv,req)).fetchone()
        if old:
            if project==LUNA_PROJECT:return 409,{"error":"luna_request_already_attempted_no_retained_text","retry_automatically":False}
            if old[0]!=fingerprint: return 409, {"error":"request_conflict"}
            return 200, {"answer":old[1],"model_id":old[2],"usage":json.loads(old[3]),"replayed":True}
        wallet_mode=bool(os.environ.get("CWC_BUDGET_GRANT"))
        if not wallet_mode and not claim_grant(approved_spec):return 403,{"error":"owner_one_time_grant_required"}
        reservation=None
        if wallet_mode:
            try:
                reservation=budget_wallet.reserve(project+":"+conv+":"+req,len(data)+256,6000)
            except budget_wallet.BudgetUnavailable as e:
                return 403,{"error":str(e)}
        if project==LUNA_PROJECT:
            try:
                db.execute("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?)",(project,conv,req,fingerprint,"","",MODEL,"{}",int(time.time())))
                db.commit()
            except sqlite3.IntegrityError:return 409,{"error":"luna_request_already_attempted_no_retained_text","retry_automatically":False}
        request=urllib.request.Request("https://api.openai.com/v1/responses",data=data,
          headers={"Authorization":"Bearer "+os.environ["OPENAI_API_KEY"],"Content-Type":"application/json"},method="POST")
        try:
            with urllib.request.urlopen(request,timeout=40) as r:
                response=json.load(r)
        except urllib.error.HTTPError as e:
            return 502, {"error":"openai_http_error","status":e.code}
        except Exception:
            return 503, {"error":"openai_unavailable"}
        usage=response.get("usage",{})
        if reservation:
            budget_wallet.settle(reservation[0],project+":"+conv+":"+req,usage)
        # Responses can include a fragment even when the reasoning budget is
        # exhausted. Do not report or cache that fragment as a completed turn.
        if response.get("status") != "completed":
            details=response.get("incomplete_details") or {}
            reason=details.get("reason") if isinstance(details,dict) else None
            reason=reason if reason in ("max_output_tokens","content_filter") else "not_completed"
            return 502, {"error":"incomplete_model_response","reason":reason,
                         "model_id":MODEL,"usage":usage,"replayed":False,"retry_automatically":False}
        answer="\n".join(part.get("text","") for item in response.get("output",[]) if item.get("type")=="message" for part in item.get("content",[]) if part.get("type")=="output_text")
        if not answer.strip(): return 502, {"error":"empty_model_response","model_id":MODEL,"usage":usage,"replayed":False,"retry_automatically":False}
        if project==LUNA_PROJECT:
            db.execute("UPDATE turns SET usage=? WHERE project_id=? AND conversation_id=? AND request_id=?",(json.dumps(usage),project,conv,req))
            return 200,{"answer":answer,"author":"Luna — IncluIA","origin":LUNA_URL,"core_version":approved_spec["luna_core_version"],"response_id":response.get("id"),"model_id":MODEL,"usage":usage,"replayed":False,"persisted_text":False}
        db.execute("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?)",(project,conv,req,fingerprint,payload["message"],answer,MODEL,json.dumps(usage),int(time.time())))
        return 200, {"answer":answer,"model_id":MODEL,"usage":usage,"replayed":False}

# Single-owner OAuth bridge for ChatGPT; no external identity provider or paid calls.
import base64, hmac, html, re, secrets, threading
from urllib.parse import urlsplit, parse_qs, urlencode
ISSUER = "https://cwc-brain-luna.onrender.com"
RESOURCE = ISSUER + "/mcp"
REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
SCOPE = "cwc:connect"
LOCK = threading.RLock()
PENDING = {}
CODES = {}
FAILURES = []
B64 = lambda v: base64.urlsafe_b64encode(v).rstrip(b"=").decode("ascii")
def secret_key():
    value=os.environ.get("CWC_BRAIN_TOKEN","")
    return hashlib.sha256(("cwc-oauth-v1:"+value).encode()).digest() if value else None
def seal(data):
    key=secret_key()
    if not key: raise ValueError("unconfigured")
    raw=B64(json.dumps(data,separators=(",",":")).encode())
    return raw+"."+B64(hmac.new(key,raw.encode(),hashlib.sha256).digest())
def unseal(value,kind):
    try:
        key=secret_key()
        a,b=value.split(".")
        if not key or len(value)>3500 or not compare_digest(b,B64(hmac.new(key,a.encode(),hashlib.sha256).digest())): return None
        d=json.loads(base64.urlsafe_b64decode(a+"="*(-len(a)%4)))
        if d.get("kind")!=kind or d.get("exp",0)<=time.time(): return None
        return d
    except (ValueError,TypeError,AttributeError,UnicodeError): return None
def oauth_token_ok(header):
    token=header[7:] if header.startswith("Bearer ") else ""
    d=unseal(token,"access")
    return bool(d and d.get("aud")==RESOURCE and d.get("iss")==ISSUER and d.get("scope")==SCOPE)
def valid_redirect(uri):
    return uri==REDIRECT or bool(re.fullmatch(r"https://chatgpt\.com/connector/oauth/[A-Za-z0-9_-]{8,128}",uri or ""))
def oauth_client(cid):
    return unseal(cid,"client")
def clean_expired():
    now=time.time()
    for store in (PENDING,CODES):
        for k in list(store):
            if store[k]["expires"]<=now: del store[k]
    while FAILURES and FAILURES[0] < now-60: FAILURES.pop(0)
def one_params(text):
    parsed=parse_qs(text,keep_blank_values=True,max_num_fields=30)
    if any(len(v)!=1 for v in parsed.values()): raise ValueError("duplicate")
    return {k:v[0] for k,v in parsed.items()}
def client_secret(cid):
    return B64(hmac.new(secret_key(),("client-secret:"+cid).encode(),hashlib.sha256).digest())
def token_result(cid,refresh=None):
    access=seal({"kind":"access","exp":time.time()+3600,"iss":ISSUER,"aud":RESOURCE,"scope":SCOPE,"nonce":secrets.token_urlsafe(16)})
    result={"access_token":access,"token_type":"Bearer","expires_in":3600,"scope":SCOPE}
    if refresh:result["refresh_token"]=refresh
    return result
def oauth_get(handler,path,query):
    if path in ("/.well-known/oauth-protected-resource","/.well-known/oauth-protected-resource/mcp"):
        handler.send_json(200,{"resource":RESOURCE,"authorization_servers":[ISSUER],"scopes_supported":[SCOPE],"bearer_methods_supported":["header"]}); return True
    if path=="/.well-known/oauth-authorization-server":
        handler.send_json(200,{"issuer":ISSUER,"authorization_endpoint":ISSUER+"/authorize","token_endpoint":ISSUER+"/token","registration_endpoint":ISSUER+"/register","response_types_supported":["code"],"grant_types_supported":["authorization_code","refresh_token"],"token_endpoint_auth_methods_supported":["none","client_secret_post","client_secret_basic"],"code_challenge_methods_supported":["S256"],"authorization_response_iss_parameter_supported":True,"scopes_supported":[SCOPE]}); return True
    if path!="/authorize": return False
    try:
        q=one_params(query); cid=q.get("client_id",""); client=oauth_client(cid)
        if not (client and q.get("redirect_uri")==client.get("redirect",REDIRECT) and q.get("response_type")=="code" and q.get("resource",RESOURCE)==RESOURCE and q.get("scope",SCOPE)==SCOPE and q.get("code_challenge_method")=="S256" and re.fullmatch(r"[A-Za-z0-9_-]{43}",q.get("code_challenge","")) and q.get("state") and len(q["state"])<=512):
            handler.send_json(400,{"error":"invalid_request"}); return True
        nonce=secrets.token_urlsafe(32)
        with LOCK:
            clean_expired()
            if len(PENDING)>=128: handler.send_json(429,{"error":"temporarily_unavailable"}); return True
            PENDING[nonce]={"expires":time.time()+600,"client_id":cid,"challenge":q["code_challenge"],"state":q["state"],"redirect":q["redirect_uri"]}
        body=("<!doctype html><html lang='pt-BR'><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'><title>Conectar CWC</title><h1>Conectar CWC ao ChatGPT</h1><p>Insira o token privado do CWC, não a chave OpenAI. A conexão não autoriza gastos.</p><form method='post' action='/authorize'><input type='hidden' name='nonce' value='"+html.escape(nonce,quote=True)+"'><label>Token CWC <input type='password' name='token' required autocomplete='current-password' maxlength='512'></label><button type='submit'>Autorizar conexão</button></form></html>").encode()
        handler.send_response(200);handler.send_header("Content-Type","text/html; charset=utf-8");handler.send_header("Cache-Control","no-store");handler.send_header("Content-Security-Policy","default-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'");handler.send_header("Referrer-Policy","no-referrer");handler.send_header("Content-Length",str(len(body)));handler.end_headers();handler.wfile.write(body)
    except (ValueError,TypeError): handler.send_json(400,{"error":"invalid_request"})
    return True
def oauth_post(handler,path):
    if path not in ("/authorize","/token","/register"): return False
    try:
        size=int(handler.headers.get("Content-Length","0"))
        if not 0<size<=14000: raise ValueError("size")
        raw=handler.rfile.read(size)
        if not secret_key(): handler.send_json(503,{"error":"temporarily_unavailable"});return True
        if path=="/register":
            d=json.loads(raw)
            if not isinstance(d,dict) or not isinstance(d.get("redirect_uris"),list) or len(d["redirect_uris"])!=1 or not valid_redirect(d["redirect_uris"][0]) or d.get("token_endpoint_auth_method","none") not in ("none","client_secret_post","client_secret_basic") or "authorization_code" not in d.get("grant_types",["authorization_code"]) or d.get("response_types",["code"])!=["code"]:
                handler.send_json(400,{"error":"invalid_client_metadata"});return True
            method=d.get("token_endpoint_auth_method","none"); redirect=d["redirect_uris"][0]
            cid=seal({"kind":"client","exp":time.time()+365*86400,"nonce":secrets.token_urlsafe(16),"method":method,"redirect":redirect})
            result={"client_id":cid,"redirect_uris":[redirect],"token_endpoint_auth_method":method,"grant_types":["authorization_code","refresh_token"],"response_types":["code"],"client_id_issued_at":int(time.time())}
            if method!="none":result.update(client_secret=client_secret(cid),client_secret_expires_at=0)
            handler.send_json(201,result); return True
        q=one_params(raw.decode())
        if path=="/authorize":
            # Nonce is a one-time server-side transaction; no credential stored or logged.
            with LOCK:
                clean_expired()
                pending=PENDING.get(q.get("nonce",""))
                token=os.environ.get("CWC_BRAIN_TOKEN","")
                if len(FAILURES)>=10:handler.send_json(429,{"error":"temporarily_unavailable"});return True
                if not pending or not token or not compare_digest(q.get("token","").encode(),token.encode()):
                    FAILURES.append(time.time());handler.send_json(401,{"error":"invalid_token_or_expired_transaction"});return True
                del PENDING[q["nonce"]]
                code=secrets.token_urlsafe(32)
                CODES[code]={"expires":time.time()+120,"client_id":pending["client_id"],"challenge":pending["challenge"]}
            target=pending["redirect"]+"?"+urlencode({"code":code,"state":pending["state"],"iss":ISSUER})
            # Explicit GET continuation avoids browsers blocking cross-origin redirects from a password form.
            body=("<!doctype html><html lang='pt-BR'><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'><title>Token autorizado</title><h1>Token autorizado</h1><p>Conclua a conexão no ChatGPT.</p><a rel='noreferrer' href='"+html.escape(target,quote=True)+"'>Continuar para o ChatGPT</a></html>").encode()
            handler.send_response(200);handler.send_header("Content-Type","text/html; charset=utf-8");handler.send_header("Cache-Control","no-store");handler.send_header("Content-Security-Policy","default-src 'none'; frame-ancestors 'none'; base-uri 'none'");handler.send_header("Referrer-Policy","no-referrer");handler.send_header("Content-Length",str(len(body)));handler.end_headers();handler.wfile.write(body);return True
        cid=q.get("client_id",""); supplied=q.get("client_secret","")
        auth=handler.headers.get("Authorization","")
        if auth.startswith("Basic "):
            from urllib.parse import unquote_plus
            raw_id,raw_secret=base64.b64decode(auth[6:],validate=True).decode().split(":",1)
            cid,supplied=unquote_plus(raw_id),unquote_plus(raw_secret)
        client=oauth_client(cid)
        if not client or (client["method"]!="none" and not compare_digest(supplied,client_secret(cid))) or (client["method"]=="client_secret_basic" and not auth.startswith("Basic ")) or (client["method"]=="client_secret_post" and auth.startswith("Basic ")):
            handler.send_json(401,{"error":"invalid_client"});return True
        if q.get("grant_type")=="refresh_token":
            refresh=q.get("refresh_token","")
            if not refresh or q.get("resource",RESOURCE)!=RESOURCE or q.get("scope",SCOPE)!=SCOPE:
                handler.send_json(400,{"error":"invalid_grant"});return True
            updated=rotate_refresh(refresh,cid)
            if not updated:
                handler.send_json(400,{"error":"invalid_grant"});return True
            handler.send_json(200,token_result(cid,updated));return True
        verifier=q.get("code_verifier","")
        if not (q.get("grant_type")=="authorization_code" and q.get("redirect_uri")==client.get("redirect",REDIRECT) and q.get("resource",RESOURCE)==RESOURCE and re.fullmatch(r"[A-Za-z0-9_.~-]{43,128}",verifier)):
            handler.send_json(400,{"error":"invalid_request"});return True
        with LOCK:
            clean_expired(); code=CODES.get(q.get("code",""))
            if not code or code["client_id"]!=cid or not compare_digest(code["challenge"],B64(hashlib.sha256(verifier.encode()).digest())):
                handler.send_json(400,{"error":"invalid_grant"});return True
            refresh=issue_refresh(cid)
            del CODES[q["code"]]
        handler.send_json(200,token_result(cid,refresh));return True
    except RefreshUnavailable:
        handler.send_json(503,{"error":"temporarily_unavailable"});return True
    except (ValueError,TypeError,AttributeError,UnicodeError,KeyError):
        handler.send_json(400,{"error":"invalid_request"});return True


class Handler(BaseHTTPRequestHandler):
    def mcp(self, p):
        method=p.get("method")
        rid=p.get("id")
        if method=="initialize":
            return {"jsonrpc":"2.0","id":rid,"result":{"protocolVersion":"2025-03-26","capabilities":{"tools":{}},"serverInfo":{"name":"cwc-brain","version":"0.2"}}}
        if method=="ping":
            return {"jsonrpc":"2.0","id":rid,"result":{}}
        if method=="tools/list":
            schema={"type":"object","properties":{k:{"type":"string"} for k in ("project_id","conversation_id","request_id","message")}}
            schema["properties"]["cost_authorized"]={"type":"boolean"}
            schema["required"]=["project_id","conversation_id","request_id","message","cost_authorized"]
            result = {"jsonrpc":"2.0","id":rid,"result":{"tools":[{"name":"connection_status","description":"Free read-only connectivity check; never calls OpenAI.","inputSchema":{"type":"object","properties":{},"additionalProperties":False},"annotations":{"readOnlyHint":True,"openWorldHint":False},"securitySchemes":[{"type":"oauth2","scopes":[SCOPE]}],"_meta":{"securitySchemes":[{"type":"oauth2","scopes":[SCOPE]}]}},{"name":"budget_status","description":"Read-only cumulative budget balance in USD; never calls OpenAI. Returns unavailable when grant or durable storage cannot be verified.","inputSchema":{"type":"object","properties":{},"additionalProperties":False},"annotations":{"readOnlyHint":True,"openWorldHint":False},"securitySchemes":[{"type":"oauth2","scopes":[SCOPE]}],"_meta":{"securitySchemes":[{"type":"oauth2","scopes":[SCOPE]}]}},{"name":"prepare_reasoning","description":"Free preparation: calculates context hash and conservative token bound; never calls OpenAI. Use before requesting specific paid authorization.","inputSchema":{"type":"object","properties":{k:{"type":"string"} for k in ("project_id","conversation_id","request_id","message")},"required":["project_id","conversation_id","request_id","message"],"additionalProperties":False},"annotations":{"readOnlyHint":True,"openWorldHint":False},"securitySchemes":[{"type":"oauth2","scopes":[SCOPE]}],"_meta":{"securitySchemes":[{"type":"oauth2","scopes":[SCOPE]}]}},{"name":"think_deeply","description":"Paid OpenAI Responses API call. First use prepare_reasoning, show estimated maximum cost, obtain explicit specific approval, then arm exactly one matching CWC_PAID_GRANT via authorized Render management connector. In wallet mode the owner has provisioned a cumulative budget on the server; calls reserve against it automatically. Without wallet mode, specific owner authorization is required. Never retry ambiguous paid execution automatically.","inputSchema":schema,"securitySchemes":[{"type":"oauth2","scopes":[SCOPE]}],"_meta":{"securitySchemes":[{"type":"oauth2","scopes":[SCOPE]}]}}]}}
            for tool in [*studio_web.mcp_tools(), *video_mcp.tools()]:
                tool["securitySchemes"]=[{"type":"oauth2","scopes":[SCOPE]}]
                tool["_meta"]={"securitySchemes":tool["securitySchemes"]}
                result["result"]["tools"].append(tool)
            return result
        if method=="tools/call" and (p.get("params") or {}).get("name") in ("studio_list_jobs","studio_update_job"):
            params=p.get("params") or {}
            result=studio_web.mcp_call(params["name"],params.get("arguments") or {})
            return {"jsonrpc":"2.0","id":rid,"result":{"isError":"error" in result,"content":[{"type":"text","text":json.dumps(result,ensure_ascii=False)}]}}
        if method=="tools/call" and (p.get("params") or {}).get("name") in ("video_capabilities", "render_video"):
            params=p["params"]
            result=video_mcp.call(params["name"],params.get("arguments",{}),ISSUER,seal)
            return {"jsonrpc":"2.0","id":rid,"result":{"isError":"error" in result,
                "content":[{"type":"text","text":json.dumps(result,ensure_ascii=False)}]}}
        if method=="tools/call" and (p.get("params") or {}).get("name")=="connection_status":
            return {"jsonrpc":"2.0","id":rid,"result":{"content":[{"type":"text","text":json.dumps({"status":"connected","model_calls_enabled":os.environ.get("CWC_PAID_CALLS_ENABLED")=="1","memory_durable":False,"model_id":MODEL,"one_time_owner_grant_required":not bool(os.environ.get("CWC_BUDGET_GRANT")),"grant_present":bool(os.environ.get("CWC_PAID_GRANT")),"oauth_refresh_supported":True,"video":video_mcp.capabilities(),**storage_status()})}]}}
        if method=="tools/call" and (p.get("params") or {}).get("name")=="budget_status":
            try:
                result=budget_wallet.status()
                result["available_for_paid_calls"]=os.environ.get("CWC_PAID_CALLS_ENABLED")=="1" and os.environ.get("CWC_BRAIN_ENABLED")=="1" and float(result["available_usd"])>0
            except budget_wallet.BudgetUnavailable as exc:
                result={"error":str(exc),"available_for_paid_calls":False}
            return {"jsonrpc":"2.0","id":rid,"result":{"isError":"error" in result,"content":[{"type":"text","text":json.dumps(result,ensure_ascii=False)}]}}
        if method=="tools/call" and (p.get("params") or {}).get("name")=="prepare_reasoning":
            result=prepare_reasoning((p.get("params") or {}).get("arguments") or {})
            return {"jsonrpc":"2.0","id":rid,"result":{"isError":"error" in result,"content":[{"type":"text","text":json.dumps(result,ensure_ascii=False)}]}}
        if method=="tools/call" and (p.get("params") or {}).get("name")=="think_deeply":
            args=(p.get("params") or {}).get("arguments") or {}
            if os.environ.get("CWC_PAID_CALLS_ENABLED") != "1":
                result={"error":"paid_calls_disabled_on_server"}
                status=403
            elif args.get("cost_authorized") is not True and not os.environ.get("CWC_BUDGET_GRANT"):
                result={"error":"specific_paid_call_authorization_required"}
                status=403
            else:
                status,result=respond(args)
            return {"jsonrpc":"2.0","id":rid,"result":{"isError":status!=200,"content":[{"type":"text","text":json.dumps(result,ensure_ascii=False)}]}}
        return {"jsonrpc":"2.0","id":rid,"error":{"code":-32601,"message":"method_not_found"}}
    def do_GET(self):
        if studio_web.handle(self,"GET",seal,unseal,MODEL): return
        request=urlsplit(self.path)
        if request.path == video_mcp.OUTPUT_PATH:
            return video_mcp.serve_download(self,request.query,unseal)
        if oauth_get(self,request.path,request.query): return
        if self.path == "/mcp":
            auth=self.headers.get("Authorization",""); secret=os.environ.get("CWC_BRAIN_TOKEN","")
            if not (secret and compare_digest(auth.encode(),("Bearer "+secret).encode())) and not oauth_token_ok(auth): return self.send_json(401,{"error":"unauthorized"})
            return self.send_json(405, {"error":"method_not_allowed","message":"Use POST for JSON-RPC MCP"})
        if self.path == "/healthz":
            return self.send_json(200, {"status":"ok","enabled":os.environ.get("CWC_BRAIN_ENABLED")=="1","video":video_mcp.capabilities(),**OAUTH_STARTUP_STATUS})
        return self.send_json(404, {"error":"not_found"})
    def do_OPTIONS(self):
        if not studio_web.handle(self,"OPTIONS",seal,unseal,MODEL): self.send_json(404,{"error":"not_found"})
    def do_POST(self):
        if self.path=="/luna/verify":return verify_luna_delegation(self)
        if studio_web.handle(self,"POST",seal,unseal,MODEL): return
        if oauth_post(self,urlsplit(self.path).path): return
        if self.path not in ("/v1/brain/turn","/mcp"):
            return self.send_json(404,{"error":"not_found"})
        token=os.environ.get("CWC_BRAIN_TOKEN","")
        auth=self.headers.get("Authorization","")
        if not (token and compare_digest(auth.encode(),("Bearer "+token).encode())) and not (self.path=="/mcp" and oauth_token_ok(auth)):
            return self.send_json(401,{"error":"unauthorized"})
        try:
            length=int(self.headers.get("Content-Length","0"))
            if length<1 or length>20000: return self.send_json(413,{"error":"invalid_length"})
            payload=json.loads(self.rfile.read(length))
            if not isinstance(payload,dict): raise ValueError()
        except (ValueError,TypeError):
            return self.send_json(400,{"error":"invalid_json"})
        if self.path=="/mcp":
            if payload.get("method")=="notifications/initialized":
                self.send_response(202)
                self.send_header("Content-Length","0")
                self.end_headers()
                return
            return self.send_json(200,self.mcp(payload))
        if os.environ.get("CWC_PAID_CALLS_ENABLED") != "1":
            return self.send_json(403, {"error":"paid_calls_disabled_on_server"})
        if payload.get("cost_authorized") is not True and not os.environ.get("CWC_BUDGET_GRANT"):
            return self.send_json(403, {"error":"specific_paid_call_authorization_required"})
        status, result=respond(payload)
        self.send_json(status,result)
    def send_json(self,status,data):
        body=json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        self.send_header("Cache-Control","no-store")
        if status==405 and self.path=="/mcp": self.send_header("Allow","POST")
        if status==401 and self.path=="/mcp":
            self.send_header("WWW-Authenticate",'Bearer resource_metadata="'+ISSUER+'/.well-known/oauth-protected-resource", scope="'+SCOPE+'"')
        if self.path == "/mcp":
            self.send_header("MCP-Protocol-Version","2025-03-26")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self,format,*args):
        if len(args)>=2:
            route=urlsplit(self.path).path
            if route in ("/mcp","/register","/authorize","/token","/.well-known/oauth-authorization-server","/.well-known/oauth-protected-resource","/.well-known/oauth-protected-resource/mcp"):
                print("MCP HTTP",self.command,route,"status",args[1],flush=True)

if __name__=="__main__":
    OAUTH_STARTUP_STATUS=storage_status()
    print("OAuth refresh storage ready:", OAUTH_STARTUP_STATUS["oauth_refresh_ready"], OAUTH_STARTUP_STATUS["oauth_refresh_storage"], flush=True)
    ThreadingHTTPServer(("0.0.0.0",int(os.environ.get("PORT","8080"))),Handler).serve_forever()



