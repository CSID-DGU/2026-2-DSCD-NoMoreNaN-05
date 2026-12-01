from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from claim_verification.agentic.common import ROOT,Config,save,load,sha
from claim_verification.agentic.models import resolve_model,select_model,load_selections,planned_model,model_counts
from claim_verification.agentic.pipeline import Pipeline
import tests.test_agentic_verification as fixtures


class ModelSelectionTests(unittest.TestCase):
    def test_aliases_are_explicit_and_unknown_models_are_rejected(self):
        self.assertEqual(resolve_model('astra'),'gpt-6-astra');self.assertEqual(resolve_model('sol'),'gpt-6-sol')
        self.assertEqual(resolve_model('gpt-6-sol'),'gpt-6-sol')
        with self.assertRaises(ValueError):resolve_model('automatic')

    def test_switch_keeps_completed_bytes_and_records_only_remaining_indices(self):
        with TemporaryDirectory(dir=ROOT/'tests') as temporary:
            out=Path(temporary);base=Config(str(out/'unused.db'),str(out));save(out/'config.json',base.to_dict())
            save(out/'manifest.json',dict(config_sha256=sha(out/'config.json'),jobs=[{}, {}, {}]))
            def completed(index,model):
                folder=out/'claims'/f'{index:05}';save(folder/'result.json',dict(product_gate=False,execution=dict(model=model)))
                save(folder/'completed.json',dict(sha256=sha(folder/'result.json')))
            completed(1,'gpt-6-astra');original=(out/'claims/00001/result.json').read_bytes();config_hash=sha(out/'config.json')
            selected,sid,history=select_model(out,base,'sol')
            self.assertEqual(selected.model,'gpt-6-sol');self.assertEqual(sid,1);self.assertEqual(history[0]['remaining_indices'],[2,3])
            self.assertEqual(history[0]['preserved_model_counts'],{'gpt-6-astra':1})
            self.assertEqual((out/'claims/00001/result.json').read_bytes(),original);self.assertEqual(sha(out/'config.json'),config_hash)
            self.assertEqual(select_model(out,base)[0].model,'gpt-6-sol');self.assertEqual(select_model(out,base,'gpt-6-sol')[1],1)
            completed(2,'gpt-6-sol');selected,sid,history=select_model(out,base,'astra')
            self.assertEqual(sid,2);self.assertEqual(planned_model(1,history,base.model),('gpt-6-astra',0))
            self.assertEqual(planned_model(2,history,base.model),('gpt-6-sol',1));self.assertEqual(planned_model(3,history,base.model),('gpt-6-astra',2))
            save(out/'claims/00001/result.json',dict(product_gate=False,execution=dict(model='gpt-6-sol')))
            with self.assertRaisesRegex(ValueError,'preserved model prediction'):load_selections(out,base)

    def test_running_pipeline_cannot_be_reconfigured_or_duplicated(self):
        with TemporaryDirectory(dir=ROOT/'tests') as temporary:
            out=Path(temporary);base=Config('fixture',str(out));save(out/'run_state.json',dict(status='running'))
            with self.assertRaisesRegex(ValueError,'in-flight'):select_model(out,base,'sol')
            self.assertFalse((out/'model_selections').exists())


class PipelineModelPropagationTests(unittest.TestCase):
    setUp=fixtures.AgenticTests.setUp
    tearDown=fixtures.AgenticTests.tearDown
    observed=fixtures.AgenticTests.observed

    def test_selected_model_reaches_orchestrator_worker_and_report(self):
        seen=[];config=replace(self.config,model='gpt-6-sol')
        def act(s):
            seen.append((s.role,s.config.model))
            if s.role=='worker':
                ids=self.observed(s);s.call('finish_worker',dict(decision=fixtures.decision(s,facts=ids)))
            elif s.role=='report':
                r=s.request['claims'][0]
                s.call('finish_report',dict(report=dict(summary='Fixture summary',claims=[dict(claim_id=r['claim_id'],explanation='Fixture explanation',evidence_ids=r['evidence_ids'])])))
            else:
                s.call('plan',dict(parts=[fixtures.part(self.claim['text'],['amount'])],strategy='Fixture selected-model check'))
                s.call('call_worker',dict(skill='amount',claim_part=self.claim['text']))
                s.call('review',dict(observation_token=s.observation_token,complete=True,reason='Fixture observations reviewed',feedback=[]))
                s.call('finish',dict(reason='Fixture complete'))
        pipeline=Pipeline(config,fixtures.Script(act));result=pipeline.claim(self.video,self.claim);pipeline.report(self.video,[result])
        self.assertEqual(seen,[('orchestrator','gpt-6-sol'),('worker','gpt-6-sol'),('report','gpt-6-sol')])
        self.assertEqual(result['original_claim'],self.claim);self.assertEqual(config.nli_model,self.config.nli_model)


if __name__=='__main__':unittest.main()
