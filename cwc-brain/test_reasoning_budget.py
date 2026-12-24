import io, json, os, sqlite3, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
import server

class ReasoningBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name)/'test.sqlite')
        self.env = patch.dict(os.environ, {'CWC_BRAIN_DB':self.db,'CWC_BRAIN_ENABLED':'1','OPENAI_API_KEY':'synthetic-not-a-real-key','CWC_PAID_GRANT':''})
        self.model = patch.object(server,'MODEL','gpt-6-luna')
        self.env.start(); self.model.start()
        server.PAID_USED.clear()
        self.payload={'project_id':'p','conversation_id':'c','request_id':'r','message':'Synthetic task, no real data.'}
    def tearDown(self):
        server.PAID_USED.clear(); self.model.stop(); self.env.stop(); self.tmp.cleanup()
    def arm(self):
        q=server.prepare_reasoning(self.payload)
        os.environ['CWC_PAID_GRANT']=json.dumps({**q['grant_spec'],'expires_at':time.time()+60})
        return q
    def response(self, status='completed', answer='Complete synthetic answer.', reason=None):
        return {'status':status,'incomplete_details':{'reason':reason} if reason else None,'output':[{'type':'message','content':[{'type':'output_text','text':answer}]}],'usage':{'input_tokens':495,'output_tokens':1200,'output_tokens_details':{'reasoning_tokens':1191}}}
    def count(self):
        with sqlite3.connect(self.db) as db: return db.execute('select count(*) from turns').fetchone()[0]
    def test_quote_matches_low_effort_and_fixed_cap(self):
        body, grant=server.context_request(self.payload)
        parsed=json.loads(body)
        self.assertEqual(parsed['reasoning'],{'effort':'low'})
        self.assertEqual(parsed['max_output_tokens'],1200)
        self.assertEqual(server.prepare_reasoning(self.payload)['grant_spec'],grant)
    def test_other_model_unchanged(self):
        with patch.object(server,'MODEL','gpt-4.1-mini'):
            body,_=server.context_request(self.payload)
        self.assertNotIn('reasoning',json.loads(body))
    def test_incomplete_fragment_not_success_or_history(self):
        self.arm()
        with patch.object(server.urllib.request,'urlopen',return_value=io.BytesIO(json.dumps(self.response('incomplete','## Estado e decisão','max_output_tokens')).encode())) as mock:
            status,result=server.respond(self.payload)
            self.assertEqual(mock.call_count,1)
            self.assertEqual(json.loads(mock.call_args.args[0].data)['reasoning'],{'effort':'low'})
            self.assertEqual(status,502); self.assertEqual(result['error'],'incomplete_model_response');self.assertEqual(result['reason'],'max_output_tokens');self.assertEqual(result['usage']['output_tokens'],1200)
            self.assertEqual(self.count(),0)
            self.assertEqual(server.respond(self.payload)[0],403)
            self.assertEqual(mock.call_count,1)
    def test_completed_persisted(self):
        self.arm()
        with patch.object(server.urllib.request,'urlopen',return_value=io.BytesIO(json.dumps(self.response()).encode())) as mock:
            status,result=server.respond(self.payload)
        self.assertEqual(status,200);self.assertEqual(result['answer'],'Complete synthetic answer.');self.assertEqual(self.count(),1);self.assertEqual(mock.call_count,1)
    def test_empty_completed_reports_usage(self):
        self.arm()
        with patch.object(server.urllib.request,'urlopen',return_value=io.BytesIO(json.dumps(self.response(answer='')).encode())):
            status,result=server.respond(self.payload)
        self.assertEqual(status,502);self.assertEqual(result['error'],'empty_model_response');self.assertIn('usage',result);self.assertEqual(self.count(),0)
    def test_unapproved_or_changed_task_never_calls_api(self):
        self.arm()
        changed={**self.payload,'message':'Different synthetic task'}
        with patch.object(server.urllib.request,'urlopen',side_effect=AssertionError('Never paid')):
            self.assertEqual(server.respond(changed)[0],403)

if __name__=='__main__': unittest.main(verbosity=2)
