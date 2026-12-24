import os, tempfile, unittest, sqlite3, time, io
from urllib.parse import urlencode
from concurrent.futures import ThreadPoolExecutor
from subprocess import run
from unittest.mock import patch
from pathlib import Path
import refresh_store as store
import server

class RefreshStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "oauth.sqlite")
        self.env = patch.dict(os.environ, {"CWC_BRAIN_DB":self.path,
            "CWC_OAUTH_DATABASE_URL":"", "CWC_OAUTH_DURABLE":"0",
            "CWC_BRAIN_TOKEN":"synthetic-local-test-token"}, clear=False)
        self.env.start()
    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()
    def test_only_digest_stored(self):
        token = store.issue_refresh("client-a")
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT token_hash,client_id,expires FROM oauth_refresh").fetchone()
        self.assertEqual(row[0],store._digest(token))
        self.assertNotEqual(row[0],token)
        self.assertEqual(row[1],"client-a")
    def test_restart_and_replay(self):
        token = store.issue_refresh("client-a")
        p = run(["python","-c","import refresh_store as s,sys; print(s.rotate_refresh(sys.argv[1], 'client-a') or '')",token],
                cwd=Path(__file__).parent, capture_output=True, text=True, check=True)
        updated = p.stdout.strip()
        self.assertTrue(updated)
        self.assertIsNone(store.rotate_refresh(token,"client-a"))
        self.assertTrue(store.rotate_refresh(updated,"client-a"))
    def test_other_client_rejected(self):
        token = store.issue_refresh("client-a")
        self.assertIsNone(store.rotate_refresh(token,"client-b"))
        self.assertTrue(store.rotate_refresh(token,"client-a"))
    def test_concurrent_single_use(self):
        token=store.issue_refresh("client-a")
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda _:store.rotate_refresh(token,"client-a"),range(8)))
        self.assertEqual(sum(x is not None for x in results),1)
    def test_expires(self):
        token=store.issue_refresh("client-a")
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE oauth_refresh SET expires=?",(time.time()-1,))
        self.assertIsNone(store.rotate_refresh(token,"client-a"))
    def test_required_never_falls_back(self):
        os.environ["CWC_OAUTH_DURABLE"]="1"
        self.assertRaises(store.RefreshUnavailable,store.issue_refresh,"client-a")
        self.assertFalse(Path(self.path).exists())
    def test_unavailable_pg_never_falls_back(self):
        os.environ["CWC_OAUTH_DATABASE_URL"]="postgresql://test:fake@localhost:1/test"
        self.assertRaises(store.RefreshUnavailable,store.issue_refresh,"client-a")
        self.assertFalse(Path(self.path).exists())
    def test_live_protocol_access_token_survives_reload(self):
        cid=server.seal({"kind":"client","exp":time.time()+1000,"method":"none","redirect":server.REDIRECT})
        token=store.issue_refresh(cid)
        result=server.token_result(cid,token)
        self.assertTrue(server.oauth_token_ok("Bearer "+result["access_token"]))
        self.assertTrue(store.rotate_refresh(token,cid))
    def test_token_endpoint_and_temporary_failure(self):
        cid=server.seal({"kind":"client","exp":time.time()+1000,"method":"none","redirect":server.REDIRECT})
        token=store.issue_refresh(cid)
        class FakeHandler:
            def __init__(self, pair):
                raw=urlencode(pair).encode()
                self.headers={"Content-Length":str(len(raw))}
                self.rfile=io.BytesIO(raw)
            def send_json(self,status,data):
                self.status,self.data=status,data
        def request(refresh_token):
            h=FakeHandler({"client_id":cid,"grant_type":"refresh_token","refresh_token":refresh_token,"scope":server.SCOPE})
            self.assertTrue(server.oauth_post(h,"/token"))
            return h
        os.environ["CWC_OAUTH_DURABLE"]="1"
        self.assertEqual(request(token).status,503)
        os.environ["CWC_OAUTH_DURABLE"]="0"
        ok=request(token)
        self.assertEqual(ok.status,200)
        self.assertEqual(request(token).status,400)
        self.assertEqual(request(ok.data["refresh_token"]).status,200)
    def test_paid_gate_still_denies(self):
        with patch.dict(os.environ,{"CWC_PAID_CALLS_ENABLED":"1","CWC_BRAIN_ENABLED":"1","OPENAI_API_KEY":"synthetic-do-not-use","CWC_PAID_GRANT":""}):
            with patch.object(server.urllib.request,"urlopen",side_effect=AssertionError("Paid call attempted")):
                status,_=server.respond({"project_id":"p","conversation_id":"c","request_id":"r","message":"synthetic"})
        self.assertEqual(status,403)

if __name__=="__main__":
    unittest.main(verbosity=2)
