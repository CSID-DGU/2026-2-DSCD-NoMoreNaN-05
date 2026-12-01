"""Portable resumable execution; no gold data or experiment-specific population."""
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
from datetime import datetime,timezone
from pathlib import Path
import ctypes
import os
from .common import ROOT,load,save,sha
from .models import select_model,load_selections,planned_model,selection_hash,model_counts
from .pipeline import Pipeline
from .backend import Codex,verify_event_trace

now=lambda:datetime.now(timezone.utc).isoformat()
key=lambda r:(r['video_id'],r.get('product_ref'),r['claim_id'])


def available_memory_gb():
    if os.name=='nt':
        class Memory(ctypes.Structure):
            _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong),*[(k,ctypes.c_ulonglong) for k in ['total','available','total_page','available_page','total_virtual','available_virtual','extended']]]
        v=Memory();v.length=ctypes.sizeof(v)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(v)):return v.available/2**30
    path=Path('/proc/meminfo')
    if path.exists():
        values={line.split(':')[0]:int(line.split()[1])*1024 for line in path.read_text().splitlines() if len(line.split())>=2 and line.split()[1].isdigit()}
        available=values.get('MemAvailable');limit=Path('/sys/fs/cgroup/memory.max');used=Path('/sys/fs/cgroup/memory.current')
        if limit.exists() and used.exists() and limit.read_text().strip().isdigit():available=min(available or float('inf'),max(0,int(limit.read_text())-int(used.read_text())))
        return available/2**30 if available is not None else None
    return None


def complete(folder):
    if not (folder/'completed.json').exists():return False
    if sha(folder/'result.json')!=load(folder/'completed.json')['sha256']:raise ValueError('Completed prediction changed')
    return True


def collect(out,manifest):
    rows=[load(out/'claims'/f'{i:05}'/'result.json') for i in range(1,len(manifest['jobs'])+1) if complete(out/'claims'/f'{i:05}')]
    if len({key(r) for r in rows})!=len(rows):raise ValueError('Duplicate Claim identity')
    save(out/'internal_results.json',rows);return rows


def archive_attempt(out,index,error):
    folder=out/'claims'/f'{index:05}'
    if complete(folder):raise ValueError('A completed Claim cannot be retried')
    previous=[int(p.name) for p in (folder/'attempts').glob('*') if p.is_dir() and p.name.isdigit()]
    target=folder/'attempts'/f'{max(previous,default=0)+1:04}';target.mkdir(parents=True)
    names=[n for n in ['started.json','result.json'] if (folder/n).exists()]
    save(target/'failure.json',dict(error=error,archived_at=now(),hashes={n:sha(folder/n) for n in names}))
    for name in names:(folder/name).rename(target/name)


def one(out,index,job,video,config,sid,backend):
    folder=out/'claims'/f'{index:05}'
    if complete(folder):return
    if (folder/'started.json').exists():raise ValueError('Incomplete attempt preserved; explicitly use --retry-failed after inspection')
    selected_hash=selection_hash(out,sid)
    save(folder/'started.json',dict(job=job,started_at=now(),model=config.model,model_selection_id=sid,model_selection_sha256=selected_hash))
    claim=next(c for c in video['claims'] if c['claim_id']==job['claim_id'])
    result=Pipeline(config,backend).claim(video,claim,job['binding'])
    if result['original_claim']!=claim:raise ValueError('Original Claim fields/effect changed')
    save(folder/'result.json',result);save(folder/'completed.json',dict(sha256=sha(folder/'result.json'),completed_at=now(),model=config.model,model_selection_id=sid,model_selection_sha256=selected_hash))


def audit(out,progress=None):
    from .run import verify
    manifest,base=verify(out);history=load_selections(out,base);rows=collect(out,manifest)
    if len(rows)!=manifest['claims']:raise ValueError('All selected Claims must complete before sealing')
    source={(v['video_id'],c.get('product_ref'),c['claim_id']):c for v in load(out/'source_input.json') for c in v['claims']};records=[]
    for i,row in enumerate(rows,1):
        marker=load(out/'claims'/f'{i:05}'/'completed.json');model,sid=planned_model(i,history,base.model)
        if key(row)!=key(manifest['jobs'][i-1]) or row['original_claim']!=source[key(row)]:raise ValueError('Claim identity or original fields changed')
        if marker['model_selection_id']!=sid or marker['model_selection_sha256']!=selection_hash(out,sid):raise ValueError('Model selection marker changed')
        if not row['product_gate']:
            for execution in [row['execution'],*[w['_execution'] for w in row['workers']]]:
                folder=ROOT/execution['path'];invocation=load(folder/'invocation.json')
                if execution['model']!=model or invocation['model']!=model or invocation['reasoning_effort']!=base.reasoning_effort:raise ValueError('Actual model differs from approved selection')
                records.append(dict(claim_key=list(key(row)),model=model,role=execution['role'],path=execution['path'],usage=verify_event_trace(folder,load(folder/'state.json'))))
        if progress and i%10==0:progress(i)
    save(out/'execution_audit.json',records)
    names=['manifest.json','config.json','internal_results.json','execution_audit.json']+[str(p.relative_to(out)) for p in sorted((out/'model_selections').glob('*.json'))]
    save(out/'prediction_seal.json',dict(claims=len(rows),model_counts=model_counts(rows),gold_labels_used=False,created_at=now(),hashes={n:sha(out/n) for n in names}))
    return rows


def execute(out,with_report=True,model=None,parallel_claims=4,min_free_memory_gb=2.5,retry_failed=False,backend=None,verify_model_turns=True):
    from .run import verify
    out=Path(out).resolve()
    if not out.is_relative_to(ROOT):raise ValueError('Output must stay inside the cloned project')
    if not 1<=parallel_claims<=4 or min_free_memory_gb<2.5:raise ValueError('Use 1..4 parallel Claims and a memory reserve of at least 2.5 GB')
    previous=load(out/'run_state.json') if (out/'run_state.json').exists() else {}
    if previous.get('status')=='running':raise ValueError('Run is marked active; do not start duplicate work')
    manifest,base=verify(out);config,sid,_=select_model(out,base,model);backend=backend or Codex()
    if (out/'STOP').exists():
        if model is None:raise ValueError('Explicitly pass --model astra/sol to resume after a requested stop')
        (out/'STOP').unlink()
    videos={v['video_id']:v for v in load(out/'source_input.json')};existing=collect(out,manifest)
    state=dict(status='running',stage='claims',pid=os.getpid(),started_at=previous.get('started_at',now()),resumed_at=now(),total=manifest['claims'],completed=len(existing),
        completed_by_model=model_counts(existing),model=config.model,reasoning_effort=config.reasoning_effort,model_selection_id=sid,active=[],errors=[],max_parallel_claims=parallel_claims)
    def checkpoint():state['updated_at']=now();save(out/'run_state.json',state)
    checkpoint()
    try:
        queue=[(i,j) for i,j in enumerate(manifest['jobs'],1) if not complete(out/'claims'/f'{i:05}')]
        for i,_ in queue:
            if (out/'claims'/f'{i:05}'/'started.json').exists():
                if not retry_failed:raise ValueError(f'Claim {i} has an incomplete attempt; explicitly use --retry-failed after inspection')
                archive_attempt(out,i,'Explicit user retry of preserved incomplete attempt')
        futures={};cursor=0;attempts={};consecutive=0;stop=False
        with ThreadPoolExecutor(max_workers=parallel_claims) as pool:
            while futures or cursor<len(queue):
                if (out/'STOP').exists():stop=True
                memory=available_memory_gb()
                while not stop and cursor<len(queue) and len(futures)<parallel_claims and (not futures or memory is None or memory>=min_free_memory_gb):
                    i,job=queue[cursor];cursor+=1;attempts[i]=attempts.get(i,0)+1
                    futures[pool.submit(one,out,i,job,videos[job['video_id']],config,sid,backend)]=i;memory=available_memory_gb()
                if not futures:break
                state.update(active=list(futures.values()),available_memory_gb=round(memory,2) if memory is not None else None);checkpoint()
                done,_=wait(futures,timeout=5,return_when=FIRST_COMPLETED)
                for future in done:
                    i=futures.pop(future)
                    try:future.result();consecutive=0
                    except Exception as error:
                        consecutive+=1;message=type(error).__name__+': '+str(error);retry=attempts[i]<2 and consecutive<5
                        state['errors'].append(dict(index=i,error=message,attempt=attempts[i],recorded_at=now(),retry_scheduled=retry))
                        if retry:archive_attempt(out,i,message);queue.append((i,manifest['jobs'][i-1]))
                        if consecutive>=5:stop=True
                if done:
                    rows=collect(out,manifest);state.update(completed=len(rows),completed_by_model=model_counts(rows));checkpoint()
        rows=collect(out,manifest);state.update(completed=len(rows),completed_by_model=model_counts(rows),active=[])
        if len(rows)!=manifest['claims']:
            state['status']='stopped_by_user' if (out/'STOP').exists() else 'stopped_on_error';return rows
        state['stage']='audit';checkpoint()
        if verify_model_turns:audit(out,lambda i:checkpoint())
        if with_report:
            state['stage']='reports';checkpoint();reports=[]
            for video in videos.values():
                selected=[r for r in rows if r['video_id']==video['video_id']]
                if not selected:continue
                if (out/'STOP').exists():state['status']='stopped_by_user';return rows
                folder=out/'reports'/f'{len(reports)+1:05}'
                if (folder/'completed.json').exists():
                    if sha(folder/'report.json')!=load(folder/'completed.json')['sha256']:raise ValueError('Completed report changed')
                    report=load(folder/'report.json')
                else:
                    if (folder/'started.json').exists():raise ValueError('Incomplete report preserved; inspect before retry')
                    save(folder/'started.json',dict(video_id=video['video_id'],model=config.model,started_at=now()))
                    report=Pipeline(config,backend).report(video,selected);save(folder/'report.json',report);save(folder/'completed.json',dict(sha256=sha(folder/'report.json')))
                reports.append(report);save(out/'verification_reports.json',reports);checkpoint()
        state.update(status='completed',stage='complete');return rows
    except BaseException as error:state.update(status='stopped_on_error',error=type(error).__name__+': '+str(error));raise
    finally:state['active']=[];checkpoint()
