"""Offline, localhost-only real Korean NLI service. No gold labels or web search."""
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from claim_verification.agentic.common import load,save,sha

FOLDER=ROOT/'local_models/klue_roberta_nli'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--port',type=int,default=0)
    args=parser.parse_args()
    if not 0<=args.port<=65535:parser.error('--port must be between 0 and 65535')
    os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1';os.environ['TOKENIZERS_PARALLELISM']='false'
    manifest=load(FOLDER/'manifest.json');path=Path(manifest['local_path'])
    for name,h in manifest['files_sha256'].items():
        if sha(path/name)!=h:raise ValueError('Pinned NLI file changed: '+name)
    import torch
    from transformers import AutoTokenizer,AutoModelForSequenceClassification
    torch.set_num_threads(min(4,os.cpu_count() or 1));torch.manual_seed(0)
    tokenizer=AutoTokenizer.from_pretrained(path,local_files_only=True,trust_remote_code=False)
    model=AutoModelForSequenceClassification.from_pretrained(path,local_files_only=True,trust_remote_code=False,weights_only=True,attn_implementation='eager').eval()
    labels={int(k):v.lower() for k,v in model.config.id2label.items()}
    if labels!={0:'entailment',1:'neutral',2:'contradiction'}:raise ValueError('NLI class order not verified')
    max_tokens=min(tokenizer.model_max_length,model.config.max_position_embeddings-(model.config.pad_token_id or 0)-1)
    lock=threading.Lock();cache=OrderedDict();stats=dict(requests=0,pairs=0,cache_hits=0)
    def score(premise,hypothesis):
        key=(premise,hypothesis)
        with lock:
            if key in cache:stats['cache_hits']+=1;return cache[key]
            # This checkpoint uses a Bert tokenizer but RoBERTa type_vocab_size=1.
            # Native RoBERTa uses one segment embedding for the whole pair.
            tokens=tokenizer(premise,hypothesis,return_tensors='pt',truncation=False,return_token_type_ids=False)
            if tokens['input_ids'].shape[1]>max_tokens:raise ValueError('NLI pair exceeds '+str(max_tokens)+' tokens; choose a shorter original sentence. No silent truncation.')
            with torch.inference_mode():values=model(**tokens).logits.softmax(dim=-1)[0].tolist()
            result={labels[i]:float(v) for i,v in enumerate(values)}
            cache[key]=result
            if len(cache)>20000:cache.popitem(last=False)
            return result
    tests=[('한 사람이 길을 걷고 있다.','사람이 걷고 있다.','entailment'),
        ('그 사람은 음식을 먹고 있다.','그 사람은 아무것도 먹지 않는다.','contradiction'),
        ('오늘은 비가 온다.','그 사람은 바둑을 둔다.','neutral')]
    checks=[]
    for p,h,expected in tests:
        result=score(p,h);predicted=max(result,key=result.get);checks.append(dict(premise=p,hypothesis=h,expected=expected,predicted=predicted,scores=result))
    save(FOLDER/'sanity_check.json',dict(model=manifest['model_id'],checks=checks,uses_advertising_gold=False))
    if any(c['expected']!=c['predicted'] for c in checks):raise ValueError('NLI class-direction sanity check failed; inspect before use')
    class Handler(BaseHTTPRequestHandler):
        def send(self,status,data):
            body=json.dumps(data,ensure_ascii=False).encode('utf-8');self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def log_message(self,*args):pass
        def do_GET(self):
            if self.path!='/health':self.send(404,dict(error='Not found'));return
            self.send(200,dict(ready=True,model=manifest['model_id'],device='cpu',max_tokens=max_tokens,stats=stats))
        def do_POST(self):
            if self.path!='/score':self.send(404,dict(error='Not found'));return
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=256000:raise ValueError('Request outside size budget')
                data=json.loads(self.rfile.read(length));pairs=data['pairs']
                if not isinstance(pairs,list) or not 1<=len(pairs)<=16:raise ValueError('Pair count outside budget')
                results=[]
                for pair in pairs:
                    p,h=pair['premise'],pair['hypothesis']
                    if not isinstance(p,str) or not isinstance(h,str) or not p or not h or max(len(p),len(h))>6500:raise ValueError('Invalid pair text')
                    results.append(dict(id=pair['id'],**score(p,h)))
                stats['requests']+=1;stats['pairs']+=len(results)
                self.send(200,dict(model=manifest['model_id'],results=results))
            except (ValueError,KeyError,TypeError) as error:self.send(422,dict(error=str(error)))
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    save(FOLDER/'server.json',dict(ready=True,pid=os.getpid(),url='http://127.0.0.1:'+str(server.server_port)+'/score',health_url='http://127.0.0.1:'+str(server.server_port)+'/health',
        model=manifest['model_id'],revision=manifest['revision'],device='cpu',max_tokens=max_tokens))
    print('READY',manifest['model_id'],server.server_port,flush=True)
    server.serve_forever(poll_interval=.5)


if __name__=='__main__':main()
