import contextlib, http.client, json, os, re, sqlite3, tempfile, threading, unittest, urllib.parse
from unittest.mock import patch
import server, studio_web as studio

class Bridge(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=self.tmp.name+"/queue.db"
        self.origin="https://spark-your-first-draft.lovable.app"
        self.env=patch.dict(os.environ,{"CWC_BRAIN_TOKEN":"synthetic-local-test-token"})
        self.env.start()
        @contextlib.contextmanager
        def db():
            with sqlite3.connect(self.path) as conn:
                conn.execute("CREATE TABLE IF NOT EXISTS cwc_studio_jobs (id text primary key,kind text,body text,state text,outcome text default '',created_at real,updated_at real)")
                class Adapter:
                    def execute(self,sql,args=()):return conn.execute(sql.replace("public.","").replace("%s","?").replace(" FOR UPDATE",""),args)
                yield Adapter()
        self.db=patch.object(studio,"connection",db);self.db.start()
        self.http=server.ThreadingHTTPServer(("127.0.0.1",0),server.Handler)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.http.shutdown();self.http.server_close();self.thread.join();self.db.stop();self.env.stop();self.tmp.cleanup()
    def req(self,method,path,body=None,origin=None,token=None,content_type="application/json"):
        c=http.client.HTTPConnection("127.0.0.1",self.http.server_port,timeout=4)
        headers={"Content-Type":content_type}
        if origin:headers["Origin"]=origin
        if token:headers["Authorization"]="Bearer "+token
        c.request(method,path,body,headers);r=c.getresponse();result=(r.status,dict(r.getheaders()),r.read().decode());c.close();return result
    def authenticate(self):
        q=urllib.parse.urlencode({"origin":self.origin,"state":"a"*32})
        status,_,page=self.req("GET","/studio/connect?"+q)
        self.assertEqual(status,200)
        nonce=re.search("name='nonce' value='([^']+)'",page)[1]
        data=urllib.parse.urlencode({"nonce":nonce,"token":"synthetic-local-test-token"})
        status,headers,page=self.req("POST","/studio/connect",data,content_type="application/x-www-form-urlencoded")
        self.assertEqual(status,200);self.assertNotIn("synthetic-local-test-token",page)
        self.assertEqual(headers["Cache-Control"],"no-store")
        token=re.search(r'"token": "([^"]+)"',page)[1]
        return token
    def test_auth_scope(self):
        token=self.authenticate()
        self.assertEqual(self.req("GET","/studio/v1/status",origin=self.origin,token=token)[0],200)
        self.assertEqual(self.req("GET","/studio/v1/jobs",origin=self.origin)[0],401)
        self.assertEqual(self.req("GET","/studio/v1/jobs",origin="https://evil.example",token=token)[0],403)
        self.assertEqual(self.req("POST","/mcp",json.dumps({"method":"tools/list","id":1}),token=token)[0],401)
        self.assertEqual(self.req("POST","/v1/brain/turn","{}",token=token)[0],401)
    def test_queue_and_agent(self):
        token=self.authenticate()
        job={"id":"12345678-1234-1234-1234-123456789abc","kind":"ugc","body":json.dumps({"cenas":[{"fala":"Teste sem geração"}]})}
        def submit():return self.req("POST","/studio/v1/jobs",json.dumps(job),origin=self.origin,token=token)
        self.assertEqual(submit()[0],200);self.assertEqual(submit()[0],200)
        def mcp(name,args):
            resp=self.req("POST","/mcp",json.dumps({"method":"tools/call","id":1,"params":{"name":name,"arguments":args}}),token="synthetic-local-test-token")
            return json.loads(json.loads(resp[2])["result"]["content"][0]["text"])
        jobs=mcp("studio_list_jobs",{})["jobs"];self.assertEqual(len(jobs),1)
        self.assertEqual(mcp("studio_update_job",{"id":job["id"],"state":"finished"})["error"],"invalid_transition")
        self.assertEqual(mcp("studio_update_job",{"id":job["id"],"state":"claimed"})["state"],"claimed")
        self.assertEqual(mcp("studio_update_job",{"id":job["id"],"state":"blocked","outcome":"GPU gratuita indisponível"})["state"],"blocked")
        self.assertEqual(json.loads(self.req("GET","/studio/v1/jobs",origin=self.origin,token=token)[2])["jobs"][0]["state"],"blocked")
    def test_origin_and_preflight(self):
        self.assertEqual(self.req("GET","/studio/connect?origin=https://evil.example&state="+"a"*32)[0],400)
        status,headers,_=self.req("OPTIONS","/studio/v1/jobs",origin=self.origin)
        self.assertEqual(status,204);self.assertEqual(headers["Access-Control-Allow-Origin"],self.origin)
        self.assertEqual(self.req("OPTIONS","/studio/v1/jobs",origin="https://evil.example")[0],403)
    def test_mcp_inventory(self):
        status,_,body=self.req("POST","/mcp",json.dumps({"method":"tools/list","id":1}),token="synthetic-local-test-token")
        tools=json.loads(body)["result"]["tools"]
        self.assertEqual(status,200)
        self.assertTrue({"connection_status","budget_status","think_deeply","studio_list_jobs","studio_update_job"}.issubset({t["name"] for t in tools}))
if __name__=="__main__":unittest.main()
