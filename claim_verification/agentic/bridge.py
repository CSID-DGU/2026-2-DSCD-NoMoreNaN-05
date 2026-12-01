"""Strict stdio MCP adapter; no filesystem/network tools exposed to the LLM."""
import argparse
import json
from pathlib import Path
import sys
from .common import load,save
from .backend import Codex
from .sessions import from_job


def serve(job_path,state_path):
    session=from_job(load(job_path),Codex())
    for line in sys.stdin.buffer:
        request={}
        try:
            request=json.loads(line);method=request['method'];rid=request.get('id')
            if method=='initialize':result=dict(protocolVersion='2024-11-05',capabilities=dict(tools={}),serverInfo=dict(name='truead_skill_workers',version='1'))
            elif method=='tools/list':result=dict(tools=session.tools())
            elif method=='tools/call':
                p=request['params'];value=session.call(p['name'],p.get('arguments',{}));save(state_path,session.snapshot())
                result=dict(content=[dict(type='text',text=json.dumps(value,ensure_ascii=False))],isError='error' in value)
            elif method.startswith('notifications/') or rid is None:continue
            elif method=='ping':result={}
            else:raise ValueError('Unknown MCP method')
            response=dict(jsonrpc='2.0',id=rid,result=result)
        except Exception as error:response=dict(jsonrpc='2.0',id=request.get('id'),error=dict(code=-32603,message=type(error).__name__+': '+str(error)))
        sys.stdout.buffer.write((json.dumps(response,ensure_ascii=False)+'\n').encode('utf-8'));sys.stdout.buffer.flush()


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--job',type=Path,required=True);p.add_argument('--state',type=Path,required=True);a=p.parse_args();serve(a.job,a.state)
