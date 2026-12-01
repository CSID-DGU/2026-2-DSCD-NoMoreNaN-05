"""Plan/dispatch/review state machine and isolated Skill Worker sessions."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import threading
from .common import (Config,HERE,SKILLS,LABELS,STR,STRINGS,WORKER_DECISION,arr,obj,enum,spec,
    receipt,digest,tool_arguments,literal_span,covers,integrate,assert_blind)
from .store import Store,Dictionary
from .tools import Nli,calculate

CATALOG=[
 dict(name='ingredient',when='A claim about ingredient presence, ingredient identity/aliases, source, purity or dosage form.'),
 dict(name='amount',when='Numbers, content, units, daily serving, percentages, expiry or manufacturer history.'),
 dict(name='approval',when='Product report, recognition, certification, GMP, individual recognition or first/only assertions.'),
 dict(name='efficacy',when='Health effect, functional meaning, or whether a warning population can consume the product.'),
 dict(name='restricted-wording',when='Disease treatment/prevention, medicine replacement or medicinal framing.',requires='An accepted efficacy review for this SAME claim_part, supplied by code.'),
]
PART=obj(dict(claim_part=STR,disposition=enum(['verify','out_of_scope']),skills=arr(enum(SKILLS)),
    categories=arr(enum(['disclaimer','person_credential','no_assertion','excluded'])),reason=STR))
CALL_WORKER=obj(dict(skill=enum(SKILLS),claim_part=STR,context=STR,feedback=STR))
CALL_WORKER['required']=['skill','claim_part']


class Session:
    role=''
    def __init__(self,config,request,backend):
        self.config=config;self.request=deepcopy(request);self.backend=backend;self.trace=[];self.accepted=None
        self.count=0;self.lock=threading.RLock()
    def tools(self):raise NotImplementedError
    def input(self):return deepcopy(self.request)
    def system(self):raise NotImplementedError
    def call(self,name,args):
        schema=next((t['inputSchema'] for t in self.tools() if t['name']==name),None)
        if schema is None:return dict(error='Unknown/unauthorized tool')
        try:
            if self.accepted is not None:raise ValueError('Session is finalized')
            # Rejected arguments execute no tool. Do not spend the useful-work
            # budget on metadata errors, and always reserve final submission.
            # Finalization still performs every existing evidence/review check.
            tool_arguments(schema,args)
            limit=self.config.max_worker_tools if self.role=='worker' else self.config.max_orchestrator_tools
            if name not in {'finish_worker','finish','finish_report'}:
                if self.count>=limit:raise ValueError('Tool budget exhausted. Submit only the actually verified result; do not invent evidence or a label.')
                self.count+=1
            result=self.handle(name,deepcopy(args))
        except Exception as error:result=dict(error=type(error).__name__+': '+str(error))
        self.trace.append(dict(tool=name,arguments=deepcopy(args),result=deepcopy(result)))
        return result
    def accept(self,payload):
        token=receipt();self.accepted=dict(receipt=token,payload=deepcopy(payload));return dict(accepted=True,receipt=token)
    def snapshot(self):return dict(role=self.role,accepted=self.accepted,trace=self.trace)
    def job(self):return dict(role=self.role,config=self.config.to_dict(),request=deepcopy(self.request))


class Worker(Session):
    role='worker'
    def __init__(self,config,request,backend,nli=None):
        super().__init__(config,request,backend)
        if request['skill'] not in SKILLS:raise ValueError('Unknown Skill')
        literal_span(request['claim']['text'],request['claim_part'])
        self.dictionary=Dictionary(Store(config.database),request['product_id'])
        self.nli=nli or Nli(config.nli_url,config.nli_model);self.nli_results={};self.calculations=[]
    def input(self):
        result=deepcopy(self.request);result.pop('worker_id',None);assert_blind(result);return result
    def system(self):
        return (HERE/'prompts/worker.txt').read_text(encoding='utf-8')+'\n'+(HERE/'skills'/(self.request['skill']+'.md')).read_text(encoding='utf-8')
    def tools(self):
        tools=[spec('dictionary','Search ONLY the mapped product or local project references. limit MUST be an integer from 1 to 8 (use 8); offset starts at 0. Empty query/fields lists the product field catalog. Product IDs cannot be changed. No web.',
            obj(dict(source=enum(['product','reference']),query=STR,fields=STRINGS,offset=dict(type='integer',minimum=0,maximum=1000000),limit=dict(type='integer',minimum=1,maximum=8)))),
            spec('finish_worker','Submit the complete Skill judgment for code validation. On acceptance, output only the returned receipt.',obj(dict(decision=WORKER_DECISION)))]
        if self.request['skill']=='amount':
            tools.append(spec('calculator','Execute bounded + - * / arithmetic; no arbitrary Python. Cite observed source facts for factors and compare the correct unit/serving basis.',
                obj(dict(expression=STR,variables=arr(obj(dict(name=STR,value=STR))),evidence_ids=STRINGS))))
        if self.request['skill'] in {'efficacy','restricted-wording'}:
            tools.append(spec('nli','Return NLI scores and project bands, never final labels. claim_part must be copied exactly from the assigned original text. Function/safety: official product sentence is premise and literal Claim is hypothesis. Restricted: literal Claim is premise; restricted_target must also be an EXACT nonempty substring of claim_part, without paraphrasing or adding a disease name. Code builds the hypothesis.',
                obj(dict(purpose=enum(['functionality','safety','restricted']),claim_part=STR,evidence_id=STR,premise_span=STR,
                    restricted_action=enum(['','treatment','prevention','medicine_replacement']),restricted_target=STR))))
        return tools
    def _facts(self,ids):
        if not isinstance(ids,list) or any(i not in self.dictionary.facts for i in ids):raise ValueError('Citations must be observed Dictionary facts')
        return [self.dictionary.facts[i] for i in ids]
    def handle(self,name,args):
        if name=='dictionary':return self.dictionary.query(**args)
        if name=='calculator':
            self._facts(args.pop('evidence_ids'));result=calculate(**args);self.calculations.append(result);return result
        if name=='nli':return self._nli(args)
        if name=='finish_worker':return self._finish(args['decision'])
        raise ValueError('Unknown Worker tool')
    def _nli(self,a):
        span=a['claim_part']
        try:literal_span(self.request['claim_part'],span)
        except ValueError as error:raise ValueError('claim_part must be copied verbatim from the assigned Claim; received '+repr(span)+'. Assigned text: '+repr(self.request['claim_part'])) from error
        if a['purpose']=='restricted':
            if self.request['skill']!='restricted-wording':raise ValueError('Restricted NLI belongs to restricted-wording')
            action=a['restricted_action'];target=a['restricted_target']
            if action not in {'treatment','prevention','medicine_replacement'}:raise ValueError('Select the restricted-expression question')
            if action=='medicine_replacement':hypothesis='이 제품은 의약품을 대신할 수 있다.'
            else:
                try:literal_span(span,target)
                except ValueError as error:raise ValueError('restricted_target (not claim_part) is invalid: copy an exact nonempty substring from claim_part. Do not paraphrase, restore omitted words, or add a disease name. Received target '+repr(target)+'; claim_part '+repr(span)) from error
                hypothesis='이 제품은 '+target+('의 치료에 효과가 있다.' if action=='treatment' else '의 예방에 효과가 있다.')
            premise=span
        else:
            if self.request['skill']!='efficacy':raise ValueError('Official-function NLI belongs to efficacy')
            fact=self._facts([a['evidence_id']])[0]
            permitted={'main_functionality','RAWMTRL_STD_INFO'} if a['purpose']=='functionality' else {'intake_precautions','RAWMTRL_STD_INFO'}
            if fact['kind']!='product' or fact['field'] not in permitted:raise ValueError('Choose applicable official function/precaution evidence')
            literal_span(fact['value'],a['premise_span']);premise=a['premise_span'];hypothesis=span
        result=self.nli.score(premise,hypothesis,a['purpose'])
        nid='nli_'+digest(dict(arguments=a,result=result))[:24]
        row=dict(nli_id=nid,**result);self.nli_results[nid]=row;return row
    def _finish(self,d):
        tool_arguments(WORKER_DECISION,d)
        if d['skill']!=self.request['skill'] or d['claim_part']!=self.request['claim_part']:raise ValueError('Worker target changed')
        if not d['reason'].strip() or not d['nli_reason'].strip():raise ValueError('Explain evidence sufficiency and NLI choice briefly')
        facts=self._facts(d['evidence_ids'])
        if any(n not in self.nli_results for n in d['nli_ids']):raise ValueError('Unobserved NLI citation')
        if d['comparison'] in {'functional_relation','restricted'} and not d['nli_needed']:raise ValueError('This comparison requires an NLI attempt')
        if d['nli_needed'] and not self.nli_results:raise ValueError('No valid NLI observation exists. A rejected call is not a score. Correct the argument identified by the earlier NLI validation error and call NLI again before resubmitting.')
        if d['nli_needed'] and d['label'] not in {'UNCLEAR','OUT_OF_SCOPE'}:
            if not d['nli_ids'] or not any(self.nli_results[n].get('available') for n in d['nli_ids']):raise ValueError('No actual NLI score; do not invent semantic results')
        if d['label']=='UNCLEAR' and not d['missing_information']:raise ValueError('Identify the unresolved core fact')
        if d['label']=='SUPPORTED':
            if d['missing_information'] or not any(f['kind']=='product' for f in facts):raise ValueError('Complete product support requires actual product evidence, not reference/calculation alone')
        if d['label']=='VIOLATION' and self.request['skill']!='restricted-wording' and not any(f['kind']=='product' for f in facts):raise ValueError('Product contradiction needs actual product evidence')
        payload=dict(worker_id=self.request['worker_id'],decision=deepcopy(d),facts=deepcopy(facts),
            nli=[deepcopy(self.nli_results[n]) for n in d['nli_ids']],calculations=deepcopy(self.calculations))
        return self.accept(payload)


class Orchestrator(Session):
    role='orchestrator'
    def __init__(self,config,request,backend):
        super().__init__(config,request,backend);self.plan=None;self.workers=[];self.tries={};self.pending_tasks=set();self.feedback_open=set();self.review=None;self.generation=0;self.revisions=0;self.observation_token=receipt()
    def input(self):
        value=dict(claim=deepcopy(self.request['claim']),product_id=self.request['product_id'],skills=CATALOG,
            note='No upstream A/B labels or claim_type. Skill bodies are only given to Workers.')
        assert_blind(value);return value
    def system(self):return (HERE/'prompts/orchestrator.txt').read_text(encoding='utf-8')
    def tools(self):
        return [spec('plan','Register literal parts covering the WHOLE Claim and select situation-appropriate Skills. Pure excluded/disclaimer/person parts are out_of_scope. Restricted wording requires efficacy in the same part.',obj(dict(parts=arr(PART),strategy=STR))),
            spec('call_worker','Run one selected Skill Worker. Product ID is bound by code. Restricted context is taken from the actual preceding efficacy result, not invented text.',CALL_WORKER),
            spec('call_workers','Run independent selected Workers in parallel under a code-enforced cap. Do not put efficacy and its dependent restricted-wording call in the same wave.',obj(dict(calls=arr(CALL_WORKER)))),
            spec('review','Review all current results against coverage, strategy and evidence. Request Worker feedback/replanning or mark ready; never edit Worker labels.',
                obj(dict(observation_token=STR,complete={'type':'boolean'},reason=STR,feedback=arr(obj(dict(skill=enum(SKILLS),claim_part=STR,instruction=STR)))))),
            spec('finish','Finish only after complete review. Code combines latest Worker labels with fixed priority. Orchestrator cannot supply/edit a label. Return only the receipt.',obj(dict(reason=STR)))]
    def _part(self,span,skill):
        if self.plan is None:raise ValueError('Register a complete plan first')
        found=[p for p in self.plan['parts'] if p['claim_part']==span and p['disposition']=='verify' and skill in p['skills']]
        if len(found)!=1:raise ValueError('Worker must belong to exactly one current plan part')
        return found[0]
    def _latest(self,span,skill):return next((w for w in reversed(self.workers) if w['decision']['claim_part']==span and w['decision']['skill']==skill),None)
    def _dispatch(self,a):
        with self.lock:
            self._part(a['claim_part'],a['skill']);task=(a['claim_part'],a['skill']);attempt=self.tries.get(task,0)+1
            if sum(self.tries.values())>=self.config.max_worker_calls or attempt>self.config.max_task_calls:raise ValueError('Worker/retry budget exhausted')
            if attempt>1 and not a.get('feedback','').strip():raise ValueError('A retry must identify the feedback to resolve')
            context=None
            if a['skill']=='restricted-wording':
                prior=self._latest(a['claim_part'],'efficacy')
                if prior is None:raise ValueError('Call efficacy first for this same literal claim_part')
                context=self._brief(prior)
            if a.get('context','').strip() and context is None:context=dict(orchestrator_note=a['context'],not_official_evidence=True)
            self.tries[task]=attempt;self.pending_tasks.add(task);self.generation+=1;self.review=None
        request=dict(claim=deepcopy(self.request['claim']),product_id=self.request['product_id'],skill=a['skill'],
            claim_part=a['claim_part'],context=context,feedback=a.get('feedback',''),worker_id='worker_'+receipt())
        worker=Worker(self.config,request,self.backend)
        result=self.backend.run(worker)
        # Test and production backends must deliver the same validated payload.
        decision=result['decision'];tool_arguments(WORKER_DECISION,decision)
        if decision['skill']!=a['skill'] or decision['claim_part']!=a['claim_part']:raise ValueError('Worker returned another task')
        result=deepcopy(result)
        result['dependency_worker_id']=context.get('worker_id') if a['skill']=='restricted-wording' else None
        with self.lock:self.workers.append(result);self.pending_tasks.discard(task);self.feedback_open.discard(task);self.observation_token=receipt()
        return self._brief(result)
    @staticmethod
    def _brief(result):
        d=result['decision']
        nli=[]
        for row in result['nli']:
            brief={k:deepcopy(row[k]) for k in ['nli_id','available','model','purpose','scores','band','strong_contradiction','restricted_entailment','thresholds','reason'] if k in row}
            for k in ['premise','hypothesis']:
                if k in row:brief[k+'_excerpt']=row[k][:500]
            nli.append(brief)
        return dict(worker_id=result['worker_id'],**deepcopy(d),evidence=[dict(evidence_id=f['evidence_id'],field=f['field'],kind=f['kind'],product_id=f['product_id'],
            value_excerpt=str(f['value'])[:500],source=f['source'],coverage={k:f[k] for k in ['offset','end','total_chars','complete_field'] if k in f}) for f in result['facts']],nli=nli)
    def handle(self,name,a):
        if name=='plan':
            if not a['strategy'].strip() or not a['parts']:raise ValueError('State a verification strategy and coverage')
            if not covers(self.request['claim']['text'],[p['claim_part'] for p in a['parts']]):raise ValueError('Plan dropped part of the original Claim')
            if len({p['claim_part'] for p in a['parts']})!=len(a['parts']):raise ValueError('Duplicate literal plan part')
            for p in a['parts']:
                if not p['reason'].strip():raise ValueError('Explain each selected strategy/scope')
                if p['disposition']=='verify':
                    if not p['skills'] or p['categories']:raise ValueError('Verification parts need Skills, not bypass categories')
                    if len(p['skills'])!=len(set(p['skills'])):raise ValueError('Duplicate Skill')
                    if 'restricted-wording' in p['skills'] and 'efficacy' not in p['skills']:raise ValueError('Add efficacy prerequisite for restricted-wording')
                elif p['skills'] or not p['categories']:raise ValueError('Out-of-scope parts need a reason/category and no Worker')
            self.revisions+=1
            if self.revisions>3:raise ValueError('Plan revision budget exhausted')
            self.plan=deepcopy(a);self.generation+=1;self.review=None;self.observation_token=receipt();return dict(accepted=True,parts=len(a['parts']),observation_token=self.observation_token)
        if name=='call_worker':return dict(**self._dispatch(a),observation_token=self.observation_token)
        if name=='call_workers':
            if not a['calls'] or len(a['calls'])>self.config.max_worker_calls:raise ValueError('Invalid parallel worker count')
            tasks=[(c['claim_part'],c['skill']) for c in a['calls']]
            if len(set(tasks))!=len(tasks):raise ValueError('Duplicate parallel task')
            for span,skill in tasks:
                self._part(span,skill)
                if skill=='restricted-wording' and self._latest(span,'efficacy') is None:raise ValueError('Complete efficacy before dependent dispatch')
            def attempt(c):
                try:return self._dispatch(c)
                except Exception as error:return dict(error=type(error).__name__+': '+str(error),skill=c['skill'],claim_part=c['claim_part'])
            with ThreadPoolExecutor(max_workers=self.config.worker_parallelism) as pool:rows=list(pool.map(attempt,a['calls']))
            return dict(results=rows,observation_token=self.observation_token)
        if name=='review':
            if not self.plan:raise ValueError('Plan first')
            if a['observation_token']!=self.observation_token:raise ValueError('Read the latest plan/Worker response before Review; stale/guessed observation token')
            if not a['reason'].strip():raise ValueError('Review reason required')
            if a['complete']:
                if a['feedback']:raise ValueError('Resolve feedback before marking review complete')
                for p in self.plan['parts']:
                    for skill in p['skills']:
                        if self._latest(p['claim_part'],skill) is None or (p['claim_part'],skill) in self.pending_tasks:raise ValueError('Required/latest Worker result is missing')
                        if (p['claim_part'],skill) in self.feedback_open:raise ValueError('Worker feedback remains unresolved')
                        if skill=='restricted-wording' and self._latest(p['claim_part'],skill).get('dependency_worker_id')!=self._latest(p['claim_part'],'efficacy')['worker_id']:
                            raise ValueError('Efficacy changed; restricted-wording must review the updated result')
                self.review=dict(generation=self.generation,reason=a['reason'])
            else:
                for f in a['feedback']:
                    self._part(f['claim_part'],f['skill'])
                    if not f['instruction'].strip():raise ValueError('Feedback must identify the unresolved question')
                    self.feedback_open.add((f['claim_part'],f['skill']))
                self.review=None
            return dict(accepted=True,complete=a['complete'],feedback=a['feedback'])
        if name=='finish':
            if not a['reason'].strip():raise ValueError('Final review explanation required')
            if not self.review or self.review['generation']!=self.generation:raise ValueError('Review latest results before finish')
            decisions=[];selected=[]
            for part in self.plan['parts']:
                if part['disposition']=='out_of_scope':decisions.append('OUT_OF_SCOPE')
                for skill in part['skills']:
                    w=self._latest(part['claim_part'],skill);decisions.append(w['decision']['label']);selected.append(w)
            payload=dict(final_label=integrate(decisions),reason=a['reason'],plan=self.plan,review=self.review,workers=selected,
                product_id=self.request['product_id'],claim_id=self.request['claim']['claim_id'])
            return self.accept(payload)
        raise ValueError('Unknown Orchestrator tool')


REPORT_SCHEMA=obj(dict(summary=STR,claims=arr(obj(dict(claim_id=STR,explanation=STR,evidence_ids=STRINGS)))))


class Reporter(Session):
    role='report'
    def input(self):return deepcopy(self.request)
    def system(self):return (HERE/'prompts/report.txt').read_text(encoding='utf-8')
    def tools(self):return [spec('finish_report','Write explanations for already fixed labels. No relabeling or new facts. Cite only supplied evidence IDs.',obj(dict(report=REPORT_SCHEMA)))]
    def handle(self,name,a):
        report=a['report'];expected={c['claim_id']:c for c in self.request['claims']}
        rows=report['claims']
        if len(rows)!=len(expected) or {r['claim_id'] for r in rows}!=set(expected):raise ValueError('Report omitted/duplicated Claim')
        for r in rows:
            allowed=set(expected[r['claim_id']]['evidence_ids'])
            if set(r['evidence_ids'])-allowed:raise ValueError('Report invented/borrowed a citation')
            if not r['explanation'].strip():raise ValueError('Missing explanation')
        if not report['summary'].strip():raise ValueError('Missing video summary')
        return self.accept(report)


def from_job(job,backend):
    cfg=Config(**job['config']);cls={'orchestrator':Orchestrator,'worker':Worker,'report':Reporter}[job['role']]
    return cls(cfg,job['request'],backend)
