"""Freeze a mapped video input and execute the Skill/Worker pipeline."""
from datetime import datetime,timezone
from pathlib import Path
from .common import ROOT,HERE,Config,load,save,sha
from .store import Store
from .pipeline import validate,binding


def prepare(input_path,config,limit=None):
    input_path=Path(input_path).resolve();out=Path(config.output).resolve()
    if not out.is_relative_to(ROOT):raise ValueError('Output must stay inside the cloned project')
    if limit is not None and (type(limit) is not int or limit<1):raise ValueError('Claim limit must be positive')
    if (out/'manifest.json').exists():raise ValueError('Use a new output directory; prepared inputs are immutable')
    videos=load(input_path);validate(videos);store=Store(config.database);jobs=[]
    for v in videos:
        for c in v['claims']:
            if limit is not None and len(jobs)>=limit:break
            jobs.append(dict(video_id=v['video_id'],claim_id=c['claim_id'],product_ref=c.get('product_ref'),binding=binding(v,c,store)))
        if limit is not None and len(jobs)>=limit:break
    if not jobs:raise ValueError('No Claims selected')
    save(out/'source_input.json',videos);save(out/'config.json',config.to_dict())
    files=[p for p in HERE.rglob('*') if p.is_file() and p.suffix in {'.py','.txt','.md'} and '__pycache__' not in p.parts]
    files+=list((ROOT/'claim_verification/reference').glob('*.py'))
    files+=[ROOT/'claim_verification/nli.py',ROOT/'scripts/serve_public_nli.py',ROOT/'scripts/download_public_nli.py']
    manifest=dict(created_at=datetime.now(timezone.utc).isoformat(),input_path=str(input_path.resolve()),source_sha256=sha(out/'source_input.json'),
        config_sha256=sha(out/'config.json'),database_sha256=sha(config.database),
        code_hashes={str(p.relative_to(ROOT)):sha(p) for p in files},jobs=jobs,claims=len(jobs),
        claim_type_required=False,previous_ab_predictions_used=False,reference_labels_sent=False,
        standalone_disclaimer_label='OUT_OF_SCOPE',unconfirmed_first=True,
        public_handoff_replaced=False,ready_for_nli=bool(config.nli_url),model_calls_during_prepare=0)
    save(out/'manifest.json',manifest)
    print(dict(prepared=len(jobs),product_gated=sum(j['binding']['product_id'] is None for j in jobs),nli_configured=bool(config.nli_url),actual_model_calls=0))


def verify(out):
    m=load(out/'manifest.json');cfg=Config(**load(out/'config.json'))
    if sha(out/'source_input.json')!=m['source_sha256'] or sha(out/'config.json')!=m['config_sha256'] or sha(cfg.database)!=m['database_sha256']:raise ValueError('Prepared source/config/DB changed')
    for name,h in m['code_hashes'].items():
        if sha(ROOT/name)!=h:raise ValueError('Prepared code/reference changed: '+name)
    return m,cfg


def execute(out,with_report=True,model=None,**options):
    from .execution import execute as run_execution
    return run_execution(Path(out).resolve(),with_report,model,**options)


if __name__=='__main__':
    from .cli import main
    main()
