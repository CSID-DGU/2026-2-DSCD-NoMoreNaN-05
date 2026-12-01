"""Complete local fixture runs. Never calls a cloud model or downloads weights."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
import unittest

from claim_verification.agentic.common import load,save,sha,digest
from claim_verification.agentic.cli import main
from claim_verification.agentic.execution import execute
from claim_verification.agentic.run import prepare
from claim_verification.reference.ingredient_aliases import TERMS
from claim_verification.reference.nutrients import DAILY_VALUES
import tests.test_agentic_verification as fixtures


class FixtureBackend(fixtures.Script):
    """Clearly tagged test metadata; production audit cannot accept this backend."""
    def run(self,session):
        result=super().run(session)
        result['_execution']=dict(role=session.role,model=session.config.model,reasoning_effort=session.config.reasoning_effort,path='TEST_FIXTURE_NOT_A_MODEL_CALL')
        return result


class PortableRunnerTests(unittest.TestCase):
    setUp=fixtures.AgenticTests.setUp
    tearDown=fixtures.AgenticTests.tearDown
    observed=fixtures.AgenticTests.observed

    def source(self,count=2,gate=False):
        video=deepcopy(self.video);video['claims']=[]
        for i in range(count):
            claim=deepcopy(self.claim);claim['claim_id']=f'c{i+1}';claim['effect']='original extraction, not a DB value'
            claim['claim_type']=['QUANTITY'];video['claims'].append(claim)
        if gate:video['claims'][-1]['product_ref']='missing'
        path=self.folder/'source.json';save(path,[video]);return path,video

    def backend(self,on_orchestrator=None):
        def act(s):
            if s.role=='worker':
                ids=self.observed(s);s.call('finish_worker',dict(decision=fixtures.decision(s,facts=ids)))
            elif s.role=='orchestrator':
                if on_orchestrator:on_orchestrator(s)
                span=s.request['claim']['text']
                s.call('plan',dict(parts=[fixtures.part(span,['amount'])],strategy='Fixture full runner'))
                s.call('call_worker',dict(skill='amount',claim_part=span))
                s.call('review',dict(observation_token=s.observation_token,complete=True,reason='Fixture current observations',feedback=[]))
                s.call('finish',dict(reason='Fixture complete'))
            else:
                s.call('finish_report',dict(report=dict(summary='Fixture report',claims=[dict(claim_id=r['claim_id'],explanation='Fixture explanation',evidence_ids=r['evidence_ids']) for r in s.request['claims']])))
        return FixtureBackend(act)

    def test_input_to_claim_output_to_report_and_completed_resume(self):
        source,video=self.source(3,gate=True);source_bytes=source.read_bytes();db_hash=sha(self.db);out=Path(self.config.output)
        prepare(source,self.config);backend=self.backend()
        rows=execute(out,backend=backend,verify_model_turns=False,parallel_claims=2)
        self.assertEqual([r['final_label'] for r in rows],['SUPPORTED','SUPPORTED','UNCLEAR'])
        self.assertEqual([r['original_claim'] for r in rows],video['claims'])
        self.assertEqual(load(out/'run_state.json')['status'],'completed')
        self.assertEqual(len(load(out/'verification_reports.json')[0]['claims']),3)
        self.assertEqual(source.read_bytes(),source_bytes);self.assertEqual(sha(self.db),db_hash)
        hashes=[sha(out/'claims'/f'{i:05}'/'result.json') for i in range(1,4)];calls=len(backend.calls)
        execute(out,backend=backend,verify_model_turns=False)
        self.assertEqual(len(backend.calls),calls)
        self.assertEqual(hashes,[sha(out/'claims'/f'{i:05}'/'result.json') for i in range(1,4)])

    def test_stop_then_model_switch_preserves_completed_claim_bytes(self):
        source,_=self.source();prepare(source,self.config);out=Path(self.config.output)
        backend=self.backend(lambda s:(out/'STOP').touch())
        rows=execute(out,backend=backend,verify_model_turns=False,parallel_claims=1)
        self.assertEqual(len(rows),1);self.assertEqual(load(out/'run_state.json')['status'],'stopped_by_user')
        original=(out/'claims/00001/result.json').read_bytes()
        rows=execute(out,model='sol',backend=self.backend(),verify_model_turns=False,parallel_claims=1)
        self.assertEqual([r['execution']['model'] for r in rows],['gpt-6-astra','gpt-6-sol'])
        self.assertEqual((out/'claims/00001/result.json').read_bytes(),original)
        self.assertEqual(load(out/'run_state.json')['completed_by_model'],{'gpt-6-astra':1,'gpt-6-sol':1})

    def test_technical_failure_archived_and_retried_without_label_fabrication(self):
        source,_=self.source(1);prepare(source,self.config);out=Path(self.config.output);attempt=[]
        def fail_once(s):
            attempt.append(1)
            if len(attempt)==1:raise OSError('Fixture transient failure')
        rows=execute(out,backend=self.backend(fail_once),verify_model_turns=False)
        self.assertEqual(len(rows),1);self.assertTrue((out/'claims/00001/attempts/0001/failure.json').exists())
        self.assertEqual(len(load(out/'run_state.json')['errors']),1)

    def test_incomplete_attempt_needs_explicit_retry(self):
        source,_=self.source(1);prepare(source,self.config);out=Path(self.config.output)
        save(out/'claims/00001/started.json',dict(fixture=True))
        with self.assertRaisesRegex(ValueError,'incomplete attempt'):execute(out,backend=self.backend(),verify_model_turns=False)
        self.assertEqual(execute(out,retry_failed=True,backend=self.backend(),verify_model_turns=False)[0]['final_label'],'SUPPORTED')

    def test_gate_only_run_passes_real_audit_without_model_calls(self):
        source,_=self.source(1,gate=True);prepare(source,self.config);out=Path(self.config.output)
        rows=execute(out,with_report=False,backend=FixtureBackend(lambda s:self.fail('Unexpected model call')))
        self.assertTrue(rows[0]['product_gate']);seal=load(out/'prediction_seal.json')
        self.assertFalse(seal['gold_labels_used']);self.assertEqual(load(out/'execution_audit.json'),[])

    def test_cli_prepare_status_and_stop_are_offline(self):
        source,_=self.source(1);out=Path(self.config.output)
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(main(['prepare','--input',str(source),'--database',str(self.db),'--out',str(out),'--model','sol']),0)
            self.assertEqual(main(['status','--out',str(out)]),0)
            self.assertEqual(main(['stop','--out',str(out)]),0)
        self.assertTrue((out/'STOP').exists());self.assertIn('prepared',output.getvalue())

    def test_reference_values_and_lexicon_are_exactly_preserved(self):
        self.assertEqual(len(DAILY_VALUES),33);self.assertEqual(len(TERMS),2516)
        self.assertEqual(digest(TERMS),'52e386f3eb1b9af1237632d4b48a973f71d007f4afa7d988e7cc6cc12d3ac0f4')


if __name__=='__main__':unittest.main()
