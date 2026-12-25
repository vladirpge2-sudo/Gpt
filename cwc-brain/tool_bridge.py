"""Durable CWC bridge job queue. Execution occurs only in an authorized ChatGPT/tool worker."""
import json, os, time, uuid
from contextlib import contextmanager

ALLOWED = frozenset(("cwc.project_get", "cwc.file_read", "cwc.file_list", "cwc.project_resume"))
class BridgeError(Exception): pass

@contextmanager
def connection():
    try:
        import psycopg, certifi
        with psycopg.connect(os.environ["CWC_OAUTH_DATABASE_URL"], connect_timeout=12,
            sslmode="verify-full", sslrootcert=certifi.where()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS public.cwc_bridge_jobs (
                job_id text PRIMARY KEY, project_id text NOT NULL,
                operation text NOT NULL, arguments jsonb NOT NULL,
                state text NOT NULL, result jsonb, created_at double precision NOT NULL,
                updated_at double precision NOT NULL)""")
            yield db
    except Exception as exc:
        raise BridgeError("bridge_storage_unavailable") from exc

def submit(payload):
    project=payload.get("project_id")
    operation=payload.get("operation")
    args=payload.get("arguments")
    if not isinstance(project,str) or not project or len(project)>128: raise BridgeError("invalid_project")
    if operation not in ALLOWED: raise BridgeError("operation_not_allowed")
    if not isinstance(args,dict) or len(json.dumps(args))>4000: raise BridgeError("invalid_arguments")
    if args.get("project_id")!=project: raise BridgeError("project_mismatch")
    if operation=="cwc.file_read":
        path=args.get("path")
        if not isinstance(path,str) or not path or len(path)>256 or any(x in path.lower() for x in (".env","secret","token","credential")): raise BridgeError("path_not_allowed")
        if set(args)!={"project_id","path"}: raise BridgeError("invalid_arguments")
    elif set(args)!={"project_id"}: raise BridgeError("invalid_arguments")
    job_id=str(uuid.uuid4()); now=time.time()
    with connection() as db:
        db.execute("INSERT INTO public.cwc_bridge_jobs VALUES (%s,%s,%s,%s,'pending',NULL,%s,%s)",
                   (job_id,project,operation,json.dumps(args),now,now))
    return {"job_id":job_id,"state":"pending","operation":operation,"requires_authorized_worker":True}

def pending(payload):
    project=payload.get("project_id")
    if not isinstance(project,str) or not project or len(project)>128: raise BridgeError("invalid_project")
    with connection() as db:
        rows=db.execute("""SELECT job_id,operation,arguments FROM public.cwc_bridge_jobs
            WHERE project_id=%s AND state='pending' ORDER BY created_at LIMIT 10""",(project,)).fetchall()
    return {"jobs":[{"job_id":j,"operation":o,"arguments":a} for j,o,a in rows]}

def complete(payload):
    job_id=payload.get("job_id")
    project=payload.get("project_id")
    result=payload.get("result")
    if not isinstance(job_id,str) or len(job_id)>128 or not isinstance(project,str) or len(project)>128: raise BridgeError("invalid_id")
    if not isinstance(result,dict) or len(json.dumps(result))>12000: raise BridgeError("invalid_result")
    if result.get("status") not in ("success","error"): raise BridgeError("invalid_status")
    with connection() as db:
        row=db.execute("""UPDATE public.cwc_bridge_jobs SET state='completed',
            result=%s,updated_at=%s WHERE job_id=%s AND project_id=%s AND state='pending'
            RETURNING job_id""",(json.dumps(result),time.time(),job_id,project)).fetchone()
        if not row: raise BridgeError("job_not_pending")
    return {"job_id":job_id,"state":"completed"}

def status(payload):
    job_id=payload.get("job_id")
    project=payload.get("project_id")
    if not isinstance(job_id,str) or not isinstance(project,str): raise BridgeError("invalid_id")
    with connection() as db:
        row=db.execute("SELECT operation,state,result FROM public.cwc_bridge_jobs WHERE job_id=%s AND project_id=%s",(job_id,project)).fetchone()
    if not row: raise BridgeError("job_not_found")
    return {"job_id":job_id,"operation":row[0],"state":row[1],"result":row[2]}
