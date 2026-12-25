"""Durable, fail-closed cumulative budget for the CWC only.

Owner provisions CWC_BUDGET_GRANT as JSON {"id":"unique-id","usd_limit":"0.10"}.
Pricing bounds must be configured explicitly in USD per million tokens.
No caller can create or increase the grant. All reservations are transactional.
"""
import os, json, decimal, time
from contextlib import contextmanager
D=decimal.Decimal
class BudgetUnavailable(Exception): pass
def config():
    try:
        g=json.loads(os.environ["CWC_BUDGET_GRANT"])
        ident=g["id"]
        limit=D(str(g["usd_limit"]))
        inp=D(os.environ["CWC_MAX_INPUT_USD_PER_M"])
        out=D(os.environ["CWC_MAX_OUTPUT_USD_PER_M"])
        if not isinstance(ident,str) or not 8<=len(ident)<=128 or not all(x.is_finite() for x in (limit,inp,out)) or limit<=0 or limit>D("100") or inp<=0 or out<=0:
            raise ValueError()
        return ident,limit,inp,out
    except (KeyError,ValueError,TypeError,decimal.InvalidOperation):
        raise BudgetUnavailable("budget_not_configured")
@contextmanager
def db():
    try:
        import psycopg
        import certifi
        dsn=os.environ["CWC_OAUTH_DATABASE_URL"]
        with psycopg.connect(dsn,connect_timeout=12,sslmode="verify-full",sslrootcert=certifi.where()) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS public.cwc_budget
              (grant_id text PRIMARY KEY, limit_usd numeric NOT NULL, used_usd numeric NOT NULL DEFAULT 0)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS public.cwc_budget_calls
              (grant_id text NOT NULL, request_key text NOT NULL, reserved_usd numeric NOT NULL,
               actual_usd numeric, state text NOT NULL, created_at double precision NOT NULL,
               PRIMARY KEY(grant_id,request_key))""")
            yield conn
    except Exception:
        raise BudgetUnavailable("budget_storage_unavailable") from None
def reserve(request_key,input_tokens,output_tokens):
    ident,limit,inp,out=config()
    if not isinstance(input_tokens,int) or not isinstance(output_tokens,int) or input_tokens<0 or output_tokens<0:
        raise BudgetUnavailable("invalid_token_bound")
    upper=(D(input_tokens)*inp+D(output_tokens)*out)/D(1000000)
    with db() as conn:
        conn.execute("INSERT INTO public.cwc_budget(grant_id,limit_usd) VALUES (%s,%s) ON CONFLICT DO NOTHING",(ident,limit))
        row=conn.execute("SELECT limit_usd,used_usd FROM public.cwc_budget WHERE grant_id=%s FOR UPDATE",(ident,)).fetchone()
        if row[0]!=limit: raise BudgetUnavailable("budget_grant_changed")
        if conn.execute("SELECT 1 FROM public.cwc_budget_calls WHERE grant_id=%s AND request_key=%s",(ident,request_key)).fetchone():
            raise BudgetUnavailable("request_already_reserved")
        if row[1]+upper>limit: raise BudgetUnavailable("budget_exhausted")
        conn.execute("UPDATE public.cwc_budget SET used_usd=used_usd+%s WHERE grant_id=%s",(upper,ident))
        conn.execute("INSERT INTO public.cwc_budget_calls VALUES (%s,%s,%s,NULL,'reserved',%s)",(ident,request_key,upper,time.time()))
    return ident,upper
def settle(ident,request_key,usage):
    _,_,inp,out=config()
    try:
        input_count=int(usage["input_tokens"])
        output_count=int(usage["output_tokens"])
        if min(input_count,output_count)<0: return
        actual=(D(input_count)*inp+D(output_count)*out)/D(1000000)
        with db() as conn:
            row=conn.execute("SELECT limit_usd FROM public.cwc_budget WHERE grant_id=%s FOR UPDATE",(ident,)).fetchone()
            call=conn.execute("SELECT reserved_usd,state FROM public.cwc_budget_calls WHERE grant_id=%s AND request_key=%s FOR UPDATE",(ident,request_key)).fetchone()
            if not row or not call or call[1]!='reserved': return
            # If reported usage exceeds reservation, keep conservative reservation;
            # freeze the grant to prevent spending beyond the approved limit.
            if actual>call[0]:
                conn.execute("UPDATE public.cwc_budget_calls SET state='overrun',actual_usd=%s WHERE grant_id=%s AND request_key=%s",(actual,ident,request_key))
                conn.execute("UPDATE public.cwc_budget SET used_usd=limit_usd WHERE grant_id=%s",(ident,))
            else:
                conn.execute("UPDATE public.cwc_budget SET used_usd=used_usd-%s WHERE grant_id=%s",(call[0]-actual,ident))
                conn.execute("UPDATE public.cwc_budget_calls SET state='settled',actual_usd=%s WHERE grant_id=%s AND request_key=%s",(actual,ident,request_key))
    except Exception:
        # Never refund a reservation on an uncertain result.
        return
def status():
    ident,limit,_,_=config()
    with db() as conn:
        row=conn.execute("SELECT used_usd FROM public.cwc_budget WHERE grant_id=%s",(ident,)).fetchone()
    if row and D(row[0]) < 0:
        raise BudgetUnavailable("budget_invalid_balance")
    used=row[0] if row else D(0)
    if used > limit:
        raise BudgetUnavailable("budget_over_limit")
    return {"limit_usd":str(limit),"reserved_and_spent_usd":str(used),"available_usd":str(limit-used),"mode":"cumulative","currency":"USD"}
