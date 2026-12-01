"""Shared protocol, immutable source identity, and private experiment I/O."""
from copy import deepcopy
from dataclasses import dataclass,asdict
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
SKILLS=('ingredient','amount','approval','efficacy','restricted-wording')
LABELS=('VIOLATION','OVERCLAIM','UNCLEAR','SUPPORTED','OUT_OF_SCOPE')
MATCH_STATUSES=('confirmed','unresolved','not_found')
STR={'type':'string'}
STRINGS={'type':'array','items':STR}


def obj(fields):return dict(type='object',properties=fields,required=list(fields),additionalProperties=False)
def enum(values):return dict(type='string',enum=list(values))
def arr(items):return dict(type='array',items=items)
def spec(name,description,parameters):return dict(name=name,description=description,inputSchema=parameters)
def _read_bytes(path):
    if os.name!='nt':return Path(path).read_bytes()
    # Readers must allow atomic replacement while retaining their own handle
    # to the previous complete file. Otherwise a progress read can block save.
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[ctypes.c_wchar_p,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p]
    kernel.CreateFileW.restype=ctypes.c_void_p
    kernel.ReadFile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_ulong,ctypes.POINTER(ctypes.c_ulong),ctypes.c_void_p]
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    handle=kernel.CreateFileW(str(path),0x80000000,7,None,3,0x80,None)
    if handle==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    pieces=[]
    try:
        while True:
            buffer=ctypes.create_string_buffer(65536);count=ctypes.c_ulong()
            if not kernel.ReadFile(handle,buffer,len(buffer),ctypes.byref(count),None):raise ctypes.WinError(ctypes.get_last_error())
            if not count.value:break
            pieces.append(buffer.raw[:count.value])
    finally:kernel.CloseHandle(handle)
    return b''.join(pieces)


def load(path):return json.loads(_read_bytes(path).decode('utf-8-sig'))


def _replace_retry(source,target,timeout_sec=10):
    """Retry Windows sharing/access conflicts; preserve other I/O errors."""
    until=time.monotonic()+timeout_sec;attempt=0
    while True:
        try:source.replace(target);return
        except PermissionError as error:
            if os.name!='nt' or getattr(error,'winerror',None) not in {5,32,33} or time.monotonic()>=until:raise
            time.sleep(min(.025*2**min(attempt,4),.4));attempt+=1
def save(path,value):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');_replace_retry(tmp,p)
def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(4*1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
def receipt():return uuid.uuid4().hex


@dataclass(frozen=True)
class Config:
    database:str
    output:str
    model:str='gpt-6-astra'
    reasoning_effort:str='low'
    nli_url:str|None=None
    nli_model:str|None=None
    max_worker_calls:int=10
    max_task_calls:int=2
    max_worker_tools:int=12
    max_orchestrator_tools:int=24
    worker_parallelism:int=2
    codex_executable:str|None=None
    timeout_sec:int=900

    def __post_init__(self):
        if self.model not in {'gpt-6-astra','gpt-6-sol'}:raise ValueError('Explicitly select Astra or Sol; no automatic fallback')
        if self.reasoning_effort not in {'low','medium','high'}:raise ValueError('Unknown reasoning effort')
        if self.nli_url and not self.nli_model:raise ValueError('Configure the actual NLI checkpoint identity with nli_url; KLUE-RoBERTa family name alone is not a checkpoint')
        if any(type(v) is not int or v<1 for v in [self.max_worker_calls,self.max_task_calls,self.max_worker_tools,self.max_orchestrator_tools,self.worker_parallelism,self.timeout_sec]):raise ValueError('Positive execution budgets required')

    def to_dict(self):return asdict(self)


FORBIDDEN={'gold_label','gold_labels','expected_label','review_note','is_synthetic','source_kind','baseline_review_index',
           'A','B','upstream_observations','initial_label','predicted_label','final_label','candidate_products','DB','claim_type'}


def model_claim(original):
    """A type-less view, without modifying any field of the original input."""
    return {k:deepcopy(original[k]) for k in ['claim_id','product_ref','text','ingredients','effect','quantity','intake_basis','t_start','t_end'] if k in original}


def assert_blind(value):
    if isinstance(value,dict):
        if FORBIDDEN.intersection(value):raise ValueError('Prejudgment, type routing, DB preload or reference annotation in model input')
        for v in value.values():assert_blind(v)
    elif isinstance(value,list):
        for v in value:assert_blind(v)


def literal_span(text,span):
    if not isinstance(span,str) or not span.strip() or span not in text:raise ValueError('claim_part must be an exact nonempty original span')


def covers(text,spans):
    covered=set()
    for span in spans:
        literal_span(text,span);start=0
        while True:
            pos=text.find(span,start)
            if pos<0:break
            covered.update(range(pos,pos+len(span)));start=pos+1
    return all(i in covered for i,ch in enumerate(text) if ch.isalnum())


def integrate(labels):
    if not labels:raise ValueError('No reviewed decisions to aggregate')
    if any(label not in LABELS for label in labels):raise ValueError('Unknown/new label')
    return next(label for label in LABELS if label in labels)


WORKER_DECISION=obj(dict(skill=enum(SKILLS),claim_part=STR,label=enum(LABELS),reason=STR,
    evidence_ids=STRINGS,nli_ids=STRINGS,missing_information=STRINGS,
    comparison=enum(['direct','functional_relation','safety','restricted','insufficient','excluded']),
    nli_needed={'type':'boolean'},nli_reason=STR))
RECEIPT=obj(dict(receipt=STR))


def tool_arguments(schema,value):
    """Small strict schema validator; does not validate the meaning of prose."""
    typ=schema.get('type')
    if isinstance(typ,list):
        if any(_matches_type(t,value) for t in typ):return
        raise ValueError('Unexpected nullable argument type')
    if not _matches_type(typ,value):raise ValueError('Unexpected argument type: '+str(typ))
    if 'enum' in schema and value not in schema['enum']:raise ValueError('Argument outside approved enum')
    if typ=='object':
        if set(schema.get('required',[]))-set(value):raise ValueError('Missing required argument')
        if schema.get('additionalProperties') is False and set(value)-set(schema['properties']):raise ValueError('Unknown argument')
        for k,v in value.items():
            try:tool_arguments(schema['properties'][k],v)
            except ValueError as error:raise ValueError(str(k)+': '+str(error)) from error
    elif typ=='array':
        if len(value)<schema.get('minItems',0) or len(value)>schema.get('maxItems',10000):raise ValueError('Array budget exceeded')
        for v in value:tool_arguments(schema['items'],v)
    elif typ in {'integer','number'}:
        low=schema.get('minimum',float('-inf'));high=schema.get('maximum',float('inf'))
        if value<low or value>high:raise ValueError(f'Numeric argument must be between {low} and {high}; received {value}')


def _matches_type(t,value):
    return {'object':lambda:isinstance(value,dict),'array':lambda:isinstance(value,list),'string':lambda:isinstance(value,str),
            'integer':lambda:type(value) is int,'number':lambda:type(value) in (int,float),'boolean':lambda:type(value) is bool,'null':lambda:value is None}[t]()
