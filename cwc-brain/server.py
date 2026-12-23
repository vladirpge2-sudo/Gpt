"""CWC Brain: GPT-6 Luna via Responses API. Standard library only."""
import json, os, sqlite3, time, urllib.request, urllib.error, hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from hmac import compare_digest

MODEL = os.environ.get("CWC_MODEL", "gpt-4.1-mini")
def database():
    db = sqlite3.connect(os.environ.get("CWC_BRAIN_DB", "brain.sqlite3"), timeout=15)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS turns
       (project_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
        request_id TEXT NOT NULL, request_hash TEXT NOT NULL,
        question TEXT NOT NULL, answer TEXT NOT NULL, model TEXT NOT NULL,
        usage TEXT NOT NULL, created_at INTEGER NOT NULL,
        PRIMARY KEY(project_id,conversation_id,request_id))""")
    return db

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
    fingerprint=hashlib.sha256(payload["message"].encode()).hexdigest()
    with database() as db:
        old=db.execute("SELECT request_hash,answer,model,usage FROM turns WHERE project_id=? AND conversation_id=? AND request_id=?", (project,conv,req)).fetchone()
        if old:
            if old[0]!=fingerprint: return 409, {"error":"request_conflict"}
            return 200, {"answer":old[1],"model_id":old[2],"usage":json.loads(old[3]),"replayed":True}
        history=db.execute("SELECT question,answer FROM turns WHERE project_id=? AND conversation_id=? ORDER BY created_at DESC LIMIT 8",(project,conv)).fetchall()
        messages=[]
        for q,a in reversed(history):
            messages.extend([{"role":"user","content":q},{"role":"assistant","content":a}])
        messages.append({"role":"user","content":payload["message"]})
        data=json.dumps({"model":MODEL,"store":False,"input":messages,"max_output_tokens":1200}).encode()
        request=urllib.request.Request("https://api.openai.com/v1/responses",data=data,
          headers={"Authorization":"Bearer "+os.environ["OPENAI_API_KEY"],"Content-Type":"application/json"},method="POST")
        try:
            with urllib.request.urlopen(request,timeout=40) as r:
                response=json.load(r)
        except urllib.error.HTTPError as e:
            return 502, {"error":"openai_http_error","status":e.code}
        except Exception:
            return 503, {"error":"openai_unavailable"}
        answer="\n".join(part.get("text","") for item in response.get("output",[]) if item.get("type")=="message" for part in item.get("content",[]) if part.get("type")=="output_text")
        if not answer.strip(): return 502, {"error":"empty_model_response"}
        usage=response.get("usage",{})
        db.execute("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?)",(project,conv,req,fingerprint,payload["message"],answer,MODEL,json.dumps(usage),int(time.time())))
        return 200, {"answer":answer,"model_id":MODEL,"usage":usage,"replayed":False}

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
            return {"jsonrpc":"2.0","id":rid,"result":{"tools":[{"name":"connection_status","description":"Free read-only connectivity check; never calls OpenAI.","inputSchema":{"type":"object","properties":{}}},{"name":"think_deeply","description":"Paid OpenAI call; server disabled unless separately enabled after explicit authorization.","inputSchema":schema}]}}
        if method=="tools/call" and (p.get("params") or {}).get("name")=="connection_status":
            return {"jsonrpc":"2.0","id":rid,"result":{"content":[{"type":"text","text":json.dumps({"status":"connected","model_calls_enabled":os.environ.get("CWC_PAID_CALLS_ENABLED")=="1","memory_durable":False})}]}}
        if method=="tools/call" and (p.get("params") or {}).get("name")=="think_deeply":
            args=(p.get("params") or {}).get("arguments") or {}
            if os.environ.get("CWC_PAID_CALLS_ENABLED") != "1":
                result={"error":"paid_calls_disabled_on_server"}
                status=403
            elif args.get("cost_authorized") is not True:
                result={"error":"specific_paid_call_authorization_required"}
                status=403
            else:
                status,result=respond(args)
            return {"jsonrpc":"2.0","id":rid,"result":{"isError":status!=200,"content":[{"type":"text","text":json.dumps(result,ensure_ascii=False)}]}}
        return {"jsonrpc":"2.0","id":rid,"error":{"code":-32601,"message":"method_not_found"}}
    def do_GET(self):
        if self.path == "/mcp":
            return self.send_json(405, {"error":"method_not_allowed","message":"Use POST for JSON-RPC MCP"})
        if self.path == "/healthz":
            return self.send_json(200, {"status":"ok","enabled":os.environ.get("CWC_BRAIN_ENABLED")=="1"})
        return self.send_json(404, {"error":"not_found"})
    def do_POST(self):
        if self.path not in ("/v1/brain/turn","/mcp"):
            return self.send_json(404,{"error":"not_found"})
        token=os.environ.get("CWC_BRAIN_TOKEN","")
        auth=self.headers.get("Authorization","")
        if not token or not compare_digest(auth,"Bearer "+token):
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
        if payload.get("cost_authorized") is not True:
            return self.send_json(403, {"error":"specific_paid_call_authorization_required"})
        status, result=respond(payload)
        self.send_json(status,result)
    def send_json(self,status,data):
        body=json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        if self.path == "/mcp":
            self.send_header("MCP-Protocol-Version","2025-03-26")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self,format,*args):
        pass

if __name__=="__main__":
    ThreadingHTTPServer(("0.0.0.0",int(os.environ.get("PORT","8080"))),Handler).serve_forever()
