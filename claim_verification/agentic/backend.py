"""Codex account transport with real MCP provenance and receipt-only output."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from .common import ROOT,RECEIPT,save,load,receipt,digest

BAD_TOOLS={'command_execution','file_change','web_search','collab_agent_tool_call','image_generation'}


def terminate_tree(process):
    if process.poll() is not None:return
    if os.name=='nt':subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True,timeout=15)
    else:os.killpg(process.pid,signal.SIGTERM)
    try:process.wait(timeout=5)
    except subprocess.TimeoutExpired:process.kill();process.wait()


def verify_event_trace(folder,snapshot):
    accepted=snapshot.get('accepted')
    if not accepted:raise ValueError('No tool-accepted result; no label/report fabricated')
    terminal=load(folder/'receipt.json')
    if terminal!={'receipt':accepted['receipt']}:raise ValueError('Final receipt does not identify accepted result')
    calls=[];usage=[];final=[]
    for line in (folder/'events.jsonl').read_text(encoding='utf-8').splitlines():
        event=json.loads(line);item=event.get('item',{})
        if item.get('type') in BAD_TOOLS:raise ValueError('Model invoked an unauthorized action')
        if event.get('type')=='turn.completed':usage.append(event.get('usage',{}))
        if event.get('type')!='item.completed':continue
        if item.get('type')=='mcp_tool_call':
            if item.get('server')!='truead':raise ValueError('Unexpected tool server')
            calls.append(item)
        if item.get('type')=='agent_message':
            try:final.append(json.loads(item['text']))
            except (ValueError,KeyError):pass
    if len(usage)!=1 or not final or final[-1]!=terminal:raise ValueError('No verified completed real model turn')
    for observation in snapshot['trace']:
        idx=next((i for i,c in enumerate(calls) if c['tool']==observation['tool'] and c['arguments']==observation['arguments']),None)
        if idx is None:raise ValueError('Observation not requested by the model')
        actual=calls.pop(idx);values=[]
        for block in (actual.get('result') or {}).get('content',[]):
            if block.get('type')=='text':
                try:values.append(json.loads(block['text']))
                except ValueError:pass
        if observation['result'] not in values:raise ValueError('Recorded result was not delivered to model')
    if calls:raise ValueError('Unrecorded tool call')
    return usage[0]


class Codex:
    """One role per model session. Workers never share the controller prompt."""
    def run(self,session):
        config=session.config;out=Path(config.output).resolve()
        if not out.is_relative_to(ROOT):raise ValueError('Inference output must stay inside workspace')
        exe=config.codex_executable or shutil.which('codex')
        if not exe or not Path(exe).is_file():raise RuntimeError('Codex executable unavailable; no substitute model/backend')
        folder=out/'calls'/session.role/receipt();folder.mkdir(parents=True)
        (folder/'isolated').mkdir();save(folder/'job.json',session.job());save(folder/'output_schema.json',RECEIPT)
        settings={'approval_policy':'never','features.shell_tool':False,'features.unified_exec':False,
            'features.apps':False,'features.browser_use':False,'features.computer_use':False,
            'features.image_generation':False,'features.plugins':False,'features.hooks':False,
            'features.skip_host_skill_discovery':True,'features.omit_skill_descriptions':True,'web_search':'disabled',
            'model_reasoning_effort':config.reasoning_effort,
            'mcp_servers.truead.command':sys.executable,
            'mcp_servers.truead.args':['-X','utf8','-m','claim_verification.agentic.bridge','--job',str(folder/'job.json'),'--state',str(folder/'state.json')],
            'mcp_servers.truead.cwd':str(ROOT),'mcp_servers.truead.enabled':True,'mcp_servers.truead.required':True,
            'mcp_servers.truead.startup_timeout_sec':30,'mcp_servers.truead.tool_timeout_sec':config.timeout_sec,
            'mcp_servers.truead.default_tools_approval_mode':'approve'}
        for t in session.tools():settings['mcp_servers.truead.tools.'+t['name']+'.output_token_limit']=32000
        cmd=[str(exe),'exec','--ignore-user-config','--json','--ephemeral','--skip-git-repo-check','--sandbox','read-only',
            '--color','never','--model',config.model,'--cd',str(folder/'isolated'),'--output-schema',str(folder/'output_schema.json'),
            '--output-last-message',str(folder/'receipt.json')]
        for k,v in settings.items():cmd+=['-c',k+'='+json.dumps(v,ensure_ascii=False)]
        cmd+=['-'];save(folder/'invocation.json',dict(command=cmd,role=session.role,model=config.model,reasoning_effort=config.reasoning_effort))
        message=session.system()+'\nINPUT\n'+json.dumps(session.input(),ensure_ascii=False)
        start=time.monotonic()
        with (folder/'events.jsonl').open('wb') as stdout,(folder/'stderr.log').open('wb') as stderr:
            kw=dict(creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) if os.name=='nt' else dict(start_new_session=True)
            process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=stdout,stderr=stderr,**kw)
            save(folder/'process.json',dict(pid=process.pid))
            try:process.communicate(message.encode('utf-8'),timeout=config.timeout_sec)
            except BaseException:terminate_tree(process);raise
        if process.returncode:raise RuntimeError('Codex role failed; logs preserved; no automatic model fallback or purchase')
        snapshot=load(folder/'state.json')
        if not snapshot.get('accepted'):
            errors=[str(t['tool'])+': '+str(t['result']['error']) for t in snapshot.get('trace',[]) if isinstance(t.get('result'),dict) and 'error' in t['result']]
            raise ValueError('No tool-accepted result; no label fabricated. Recent tool validation errors: '+' | '.join(errors[-3:])[:1500])
        usage=verify_event_trace(folder,snapshot)
        result=deepcopy(snapshot['accepted']['payload'])
        result['_execution']=dict(role=session.role,model=config.model,reasoning_effort=config.reasoning_effort,
            path=str(folder.relative_to(ROOT)),elapsed_sec=time.monotonic()-start,usage=usage,actual_model_turn_verified=True)
        save(folder/'validated_result.json',result)
        return result
