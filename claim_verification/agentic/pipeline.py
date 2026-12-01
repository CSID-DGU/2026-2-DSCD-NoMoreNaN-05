"""Type-less input adapter, product-first gate, and label-preserving report stage."""
from copy import deepcopy
from .common import MATCH_STATUSES,Config,model_claim
from .store import Store
from .sessions import Orchestrator,Reporter


def validate(videos):
    if not isinstance(videos,list):raise ValueError('Expected original video list')
    ids=[]
    for video in videos:
        if not isinstance(video.get('video_id'),str) or not isinstance(video.get('products'),list) or not isinstance(video.get('claims'),list):raise ValueError('video_id/products/claims required')
        ids.append(video['video_id']);refs=[];claims=[]
        for p in video['products']:
            if not isinstance(p.get('product_ref'),str) or p.get('match',{}).get('status') not in MATCH_STATUSES:raise ValueError('Agreed product_ref and match.status are required')
            refs.append(p['product_ref'])
        for c in video['claims']:
            if not isinstance(c.get('claim_id'),str) or not isinstance(c.get('text'),str) or not c['text'].strip():raise ValueError('claim_id and original text are required')
            claims.append(c['claim_id'])
        if len(set(refs))!=len(refs) or len(set(claims))!=len(claims):raise ValueError('Duplicate per-video identity')
    if len(set(ids))!=len(ids):raise ValueError('Duplicate video_id')


def binding(video,claim,store):
    ref=claim.get('product_ref');product=next((p for p in video['products'] if p['product_ref']==ref),None)
    if product is None:return dict(product_id=None,reason='No valid same-video product_ref',match_status=None)
    status=product['match']['status']
    if status!='confirmed':return dict(product_id=None,reason='Product identity is '+status,match_status=status)
    pid=store.resolve(product)
    return dict(product_id=pid,reason=None,match_status=status)


class Pipeline:
    def __init__(self,config,backend):self.config=config;self.backend=backend;self.store=Store(config.database)
    def claim(self,video,claim,mapped=None):
        mapped=mapped or binding(video,claim,self.store)
        base=dict(video_id=video['video_id'],product_ref=claim.get('product_ref'),claim_id=claim['claim_id'],
            text=claim['text'],original_claim=deepcopy(claim),product_id=mapped['product_id'])
        if mapped['product_id'] is None:
            # Latest explicit policy: BEFORE disclaimer/person/restricted checks.
            return dict(**base,final_label='UNCLEAR',reason=mapped['reason'],workers=[],
                product_gate=True,missing_information=['A confirmed mapped product is required'],evidence_ids=[])
        request=dict(claim=model_claim(claim),product_id=mapped['product_id'])
        result=self.backend.run(Orchestrator(self.config,request,self.backend))
        if result['claim_id']!=claim['claim_id'] or result['product_id']!=mapped['product_id']:raise ValueError('Model session changed Claim/product identity')
        facts={f['evidence_id']:f for w in result['workers'] for f in w['facts']}
        missing=list(dict.fromkeys(m for w in result['workers'] for m in w['decision']['missing_information']))
        return dict(**base,final_label=result['final_label'],reason=result['reason'],workers=result['workers'],
            plan=result['plan'],review=result['review'],product_gate=False,missing_information=missing,evidence_ids=list(facts),execution=result.get('_execution'))
    def report(self,video,results):
        context=[]
        for r in results:
            facts={f['evidence_id']:f for w in r['workers'] for f in w['facts']}
            context.append(dict(claim_id=r['claim_id'],text=r['text'],label=r['final_label'],reason=r['reason'],
                missing_information=r['missing_information'],evidence_ids=list(facts),
                evidence=[dict(evidence_id=f['evidence_id'],field=f['field'],value_excerpt=str(f['value'])[:600],source=f['source']) for f in facts.values()]))
        content=self.backend.run(Reporter(self.config,dict(video_id=video['video_id'],claims=context),self.backend))
        # Reporting cannot supply/change classification fields in the schema.
        return dict(video_id=video['video_id'],url=video.get('url'),summary=content['summary'],
            claims=[dict(**r,final_label=next(x['final_label'] for x in results if x['claim_id']==r['claim_id'])) for r in content['claims']],
            execution=content.get('_execution'))
