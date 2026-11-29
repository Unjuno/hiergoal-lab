"""Only in-memory test envelopes; never actual provider observations."""
import contextlib, io, os, tempfile, unittest, urllib.error
from unittest.mock import patch
from lab import *
from live import *

class Fixture:
    def __init__(self,mode='optimal'):self.mode=mode;self.n=0
    def __call__(self,body):
        self.n+=1;p=json.loads(body['input']);s=p['state'];t=p['task'];actions=[]
        if self.mode=='transport':raise TransportFailure('HTTP_503')
        if self.mode=='over_budget':return {'response_id':f'fixture_{self.n}','model':LIMIT['model'],'status':'completed','input_tokens':12001,'output_tokens':0,'text':'{}'}
        if self.mode=='invalid_json':text='not json'
        else:
            if self.mode=='bad':actions=['release']
            else:
                if t['scheduled_update'] and s['tick']<t['scheduled_update']:actions=['wait']*(t['scheduled_update']-s['tick'])
                else:
                    missing=set(x for x,r in s['receipts'].items() if r is None or not r['current']); ready=set(t['required_artifacts'])-missing
                    while missing:
                        n=next(x for x in sorted(missing) if set(t['dependencies'][x])<=ready);actions.append('build:'+n);ready.add(n);missing.remove(n)
                    actions.append('release')
            text=canonical({'actions':actions,'memory':'TEST FIXTURE ONLY'})
        return {'response_id':f'fixture_{self.n}','model':LIMIT['model'],'status':'completed','input_tokens':200,'output_tokens':100,'text':text}

class Opener:
    def __init__(self,fail=False):self.requests=[];self.fail=fail
    def open(self,req,timeout):
        self.requests.append((req,timeout))
        if self.fail:raise urllib.error.HTTPError(req.full_url,503,'not recorded',{},io.BytesIO(b'private error body'))
        return io.BytesIO(canonical({'id':'resp_fixture','model':LIMIT['model'],'status':'completed','usage':{'input_tokens':200,'output_tokens':30},'output':[{'type':'message','content':[{'type':'output_text','text':'{"actions":["wait"],"memory":""}'}]}]}).encode())

class LiveTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name);self.m=manifest()
        for target in ('socket.socket.connect','socket.socket.connect_ex','socket.create_connection'):
            p=patch(target,side_effect=AssertionError('network forbidden'));p.start();self.addCleanup(p.stop)
    def slot(self,split='screen',n=0):return self.m['slots'][split][n]
    def do(self,slot,mode='optimal'):
        path=self.root/(slot['slot']+'.jsonl');r=trial(slot,Fixture(mode),path);a,ids,models=audit_trace(path,slot);self.assertEqual(r,a);return r
    def test_batched_success(self):
        r=self.do(self.slot());self.assertEqual(r['status'],'PASS');self.assertEqual(r['calls_started'],1)
    def test_scheduled_update_interrupts_batch(self):
        r=self.do(self.slot(n=1));self.assertEqual(r['status'],'PASS');self.assertEqual(r['calls_started'],2);self.assertEqual(r['ticks'],11)
    def test_advice_equal_to_enforcement_before_rejection(self):
        t=live_tasks('evaluation')[0];a=World(t,'B');b=World(t,'C');self.assertEqual(body_for(a,'B',[],'',0,0),body_for(b,'C',[],'',0,0))
    def test_all_four_arms_can_succeed(self):
        for slot in self.m['slots']['evaluation'][:4]:self.assertEqual(self.do(slot)['status'],'PASS')
    def test_flat_bad_release(self):
        r=self.do(self.slot(), 'bad');self.assertEqual(r['status'],'FAIL');self.assertEqual(r['invalid_release'],1)
    def test_block_consumes_tick_and_call(self):
        slot=next(s for s in self.m['slots']['evaluation'] if s['arm']=='C');r=self.do(slot,'bad');self.assertEqual(r['calls_started'],3);self.assertEqual(r['blocked'],3);self.assertEqual(r['invalid_release'],0)
    def test_transport_stops_unknown(self):
        r=self.do(self.slot(),'transport');self.assertEqual(r['status'],'UNCERTAIN');self.assertFalse(r['complete_usage']);self.assertEqual(r['calls_started'],1)
    def test_over_budget_discarded(self):
        r=self.do(self.slot(),'over_budget');self.assertEqual(r['reason'],'token_budget_after');self.assertEqual(r['ticks'],0);self.assertGreater(r['known_tokens'],LIMIT['observed_total_token_stop'])
    def test_invalid_json_no_free_calls(self):
        r=self.do(self.slot(),'invalid_json');self.assertEqual(r['calls_started'],3);self.assertEqual(r['reason'],'call_budget')
    def test_replay_detects_tampering(self):
        slot=self.slot();self.do(slot);p=self.root/(slot['slot']+'.jsonl');s=p.read_text().replace('"status":"PASS"','"status":"FAIL"');p.write_text(s);self.assertRaises(ValueError,audit_trace,p,slot)
    def test_screen_stop_rule(self):
        rows=[{'status':'PASS','invalid_builds':0,'invalid_release':0} for _ in range(6)];self.assertFalse(screen_rule(rows));rows[0].update(status='FAIL',invalid_release=1);self.assertFalse(screen_rule(rows));rows[1]['invalid_builds']=1;self.assertTrue(screen_rule(rows));rows[2]['status']='UNCERTAIN';self.assertFalse(screen_rule(rows))
    def test_complete_screen_fixture_not_eligible(self):
        save(self.root/'manifest.json',self.m);f=Fixture()
        for s in self.m['slots']['screen']:trial(s,f,self.root/(s['slot']+'.jsonl'))
        result=audit_run(self.root,self.m,'screen');self.assertTrue(result['complete']);self.assertFalse(result['screen_eligible']);self.assertEqual(result['calls_started'],9)
    def test_complete_evaluation_fixture_all_pairs(self):
        save(self.root/'manifest.json',self.m);f=Fixture()
        for s in self.m['slots']['evaluation']:trial(s,f,self.root/(s['slot']+'.jsonl'))
        result=audit_run(self.root,self.m,'evaluation');self.assertTrue(result['complete']);self.assertEqual(result['contrasts']['C-B']['both_pass'],6);self.assertEqual(result['calls_started'],36)
    def test_partial_screen_keeps_missing_slots(self):
        save(self.root/'manifest.json',self.m);s=self.slot();trial(s,Fixture('transport'),self.root/(s['slot']+'.jsonl'));result=audit_run(self.root,self.m,'screen');self.assertFalse(result['complete']);self.assertEqual(len(result['rows']),6);self.assertEqual(sum(r['status']=='NOT_RUN' for r in result['rows']),5)
    def test_http_adapter_contract(self):
        with patch.dict(os.environ,{'OPENAI_API_KEY':'LOCAL_FIXTURE_NOT_CREDENTIAL','OPENAI_BASE_URL':'https://api.openai.com/v1'},clear=True):
            opener=Opener();b=Responses(approved=True,opener=opener);body={'model':LIMIT['model']};r=b(body);req,timeout=opener.requests[0];self.assertEqual(req.full_url,LIMIT['endpoint']);self.assertEqual(timeout,LIMIT['request_timeout_seconds']);self.assertEqual(r['input_tokens'],200);self.assertNotIn('LOCAL_FIXTURE_NOT_CREDENTIAL',canonical(r))
    def test_http_no_retry(self):
        with patch.dict(os.environ,{'OPENAI_API_KEY':'LOCAL_FIXTURE_NOT_CREDENTIAL'},clear=True):
            opener=Opener(True);b=Responses(approved=True,opener=opener);self.assertRaises(TransportFailure,b,{});self.assertEqual(len(opener.requests),1)
    def test_no_unapproved_transport(self):
        with patch('urllib.request.build_opener',side_effect=AssertionError('network not allowed')):
            with self.assertRaises(ValueError):Responses()
            with self.assertRaises(ValueError),patch.dict(os.environ,{},clear=True):Responses(approved=True)
    def test_prepare_without_transport(self):
        with patch('urllib.request.build_opener',side_effect=AssertionError('network not allowed')),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['prepare','--output',str(self.root/'prepare')]),0)
    def test_screen_must_be_explicit(self):
        with patch('urllib.request.build_opener',side_effect=AssertionError('network not allowed')),contextlib.redirect_stderr(io.StringIO()):
            self.assertRaises(SystemExit,main,['screen','--output',str(self.root/'screen')])
    def test_evaluation_requires_screen(self):
        with patch('urllib.request.build_opener',side_effect=AssertionError('network not allowed')),contextlib.redirect_stderr(io.StringIO()):
            self.assertRaises(SystemExit,main,['evaluation','--output',str(self.root/'eval'),'--approve-paid-api'])
if __name__=='__main__':unittest.main()
