"""Command line entry point. Model calls occur only in run/execute."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request
from .common import ROOT,Config,load
from .models import MODEL_CHOICES,resolve_model
from .run import prepare,execute,verify


def executable(explicit=None):
    value=explicit or os.environ.get('CODEX_EXECUTABLE') or shutil.which('codex')
    if not value:return None
    return str(Path(shutil.which(value) or value).resolve())


def read_health(url):
    with urllib.request.urlopen(url,timeout=4) as response:return json.load(response)


def local_nli(timeout=180):
    folder=ROOT/'local_models/klue_roberta_nli';manifest=load(folder/'manifest.json')
    def ready():
        if not (folder/'server.json').exists():return None
        state=load(folder/'server.json')
        try:
            health=read_health(state['health_url'])
            if health.get('ready') and health.get('model')==manifest['model_id']:return state
        except (OSError,ValueError):pass
        return None
    state=ready()
    if state:return state['url'],state['model']
    kwargs=dict(creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) if os.name=='nt' else dict(start_new_session=True)
    with (folder/'server.log').open('ab') as log:
        process=subprocess.Popen([sys.executable,'-X','utf8','-m','scripts.serve_public_nli'],cwd=ROOT,stdout=log,stderr=log,**kwargs)
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        state=ready()
        if state:return state['url'],state['model']
        if process.poll() is not None:raise RuntimeError('Local NLI failed; inspect local_models/klue_roberta_nli/server.log')
        time.sleep(.5)
    raise TimeoutError('NLI startup timed out; inspect its process and server.log before retry')


def doctor(codex_executable=None,nli_url=None,nli_model=None):
    exe=executable(codex_executable);result=dict(python=sys.version.split()[0],codex_executable=exe,ready=False)
    if sys.version_info<(3,12):raise RuntimeError('Python 3.12 or newer is required')
    if not exe or not Path(exe).is_file():raise RuntimeError('Set --codex-executable or CODEX_EXECUTABLE to the native Codex CLI executable')
    native=dict(creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) if os.name=='nt' else {}
    reply=subprocess.run([exe,'exec','--help'],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=30,**native)
    help_text=reply.stdout+reply.stderr
    required=['--ignore-user-config','--json','--ephemeral','--skip-git-repo-check','--sandbox','--output-schema','--output-last-message']
    missing=[name for name in required if name not in help_text]
    if reply.returncode or missing:raise RuntimeError('Codex CLI is incompatible with this transport; missing flags: '+', '.join(missing))
    login=subprocess.run([exe,'login','status'],capture_output=True,timeout=30,**native)
    if login.returncode:raise RuntimeError('Codex CLI login is required; run codex login locally. Credentials are not read by this project.')
    if nli_url:
        from .tools import Nli
        Nli(nli_url,nli_model)
        health=read_health(nli_url.rsplit('/',1)[0]+'/health')
        if not health.get('ready') or health.get('model')!=nli_model:raise RuntimeError('Local NLI identity/health mismatch')
        result['nli_model']=health['model']
    result['ready']=True;return result


def status(out):
    manifest=load(out/'manifest.json')
    return load(out/'run_state.json') if (out/'run_state.json').exists() else dict(status='prepared',total=manifest['claims'],completed=0)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    stages=parser.add_subparsers(dest='stage',required=True)
    for name in ['prepare','run','execute','status','stop','doctor']:
        p=stages.add_parser(name)
        if name!='doctor':p.add_argument('--out',type=Path,required=True)
        if name in {'prepare','run'}:
            p.add_argument('--input',type=Path,required=True);p.add_argument('--database',type=Path,required=True)
            p.add_argument('--limit',type=int,help='Optional positive Claim count; by default select every Claim')
            p.add_argument('--effort',choices=['low','medium','high'],default='low')
            p.add_argument('--worker-parallelism',type=int,choices=[1,2],default=2)
            p.add_argument('--nli-url');p.add_argument('--nli-model');p.add_argument('--local-nli',action='store_true')
            p.add_argument('--codex-executable')
        if name=='doctor':p.add_argument('--codex-executable');p.add_argument('--nli-url');p.add_argument('--nli-model')
        if name in {'prepare','run','execute'}:p.add_argument('--model',choices=MODEL_CHOICES)
        if name in {'run','execute'}:
            p.add_argument('--parallel-claims',type=int,choices=[1,2,3,4],default=4)
            p.add_argument('--min-free-memory-gb',type=float,default=2.5)
            p.add_argument('--retry-failed',action='store_true',help='Explicitly archive and retry inspected incomplete attempts')
            p.add_argument('--no-report',action='store_true',help='Only classify Claims; skip the additional report model calls')
    args=parser.parse_args(argv)
    try:
        if args.stage=='doctor':print(json.dumps(doctor(args.codex_executable,args.nli_url,args.nli_model),ensure_ascii=False,indent=2));return 0
        out=args.out.resolve()
        if not out.is_relative_to(ROOT):raise ValueError('--out must stay inside the cloned project')
        if args.stage=='status':print(json.dumps(status(out),ensure_ascii=False,indent=2));return 0
        if args.stage=='stop':
            if not (out/'manifest.json').exists():raise ValueError('No prepared run at this output path')
            (out/'STOP').touch();print('Stop requested. Active Claims finish and completed results remain saved.');return 0
        if args.stage in {'prepare','run'}:
            if args.local_nli and (args.nli_url or args.nli_model):raise ValueError('Choose --local-nli or an explicit --nli-url/--nli-model pair')
            if bool(args.nli_url)!=bool(args.nli_model):raise ValueError('--nli-url and --nli-model are required together')
            url,checkpoint=local_nli() if args.local_nli else (args.nli_url,args.nli_model)
            cfg=Config(str(args.database.resolve()),str(out),model=resolve_model(args.model or 'astra'),reasoning_effort=args.effort,
                nli_url=url,nli_model=checkpoint,worker_parallelism=args.worker_parallelism,codex_executable=executable(args.codex_executable))
            if args.stage=='run':doctor(cfg.codex_executable,cfg.nli_url,cfg.nli_model)
            prepare(args.input,cfg,args.limit)
        if args.stage in {'run','execute'}:
            if args.stage=='execute':
                _,cfg=verify(out)
                # Restart the pinned local service on its saved port when a run
                # used --local-nli and the PC has since restarted.
                if cfg.nli_url:
                    saved=ROOT/'local_models/klue_roberta_nli/server.json'
                    if saved.exists() and load(saved).get('url')==cfg.nli_url:
                        try:read_health(cfg.nli_url.rsplit('/',1)[0]+'/health')
                        except OSError:raise RuntimeError('Restart scripts.serve_public_nli with the SAME --port before resuming')
                doctor(cfg.codex_executable,cfg.nli_url,cfg.nli_model)
            execute(out,not args.no_report,args.model,parallel_claims=args.parallel_claims,min_free_memory_gb=args.min_free_memory_gb,retry_failed=args.retry_failed)
            print(json.dumps(status(out),ensure_ascii=False,indent=2))
        return 0
    except (OSError,ValueError,RuntimeError,TimeoutError) as error:
        parser.exit(2,type(error).__name__+': '+str(error)+'\n')


if __name__=='__main__':main()
