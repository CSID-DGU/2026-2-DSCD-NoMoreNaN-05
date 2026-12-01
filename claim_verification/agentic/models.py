"""Explicit model selection with immutable history of preserved predictions."""
from collections import Counter
from dataclasses import replace
from datetime import datetime,timezone
from pathlib import Path
from .common import load,save,sha

MODELS={'astra':'gpt-6-astra','sol':'gpt-6-sol'}
MODEL_CHOICES=tuple(MODELS)+tuple(MODELS.values())


def resolve_model(value):
    if value in MODELS:return MODELS[value]
    if value in MODELS.values():return value
    raise ValueError('Choose astra or sol explicitly; no automatic model fallback')


def planned_model(index,selections,default_model):
    model=default_model;selection_id=0
    for selection in selections:
        if index in selection['remaining_indices']:model=selection['model'];selection_id=selection['id']
    return model,selection_id


def model_counts(rows):
    return dict(Counter('no_llm_product_gate' if r.get('product_gate') else r['execution']['model'] for r in rows))


def load_selections(out,base):
    paths=sorted((out/'model_selections').glob('*.json'));history=[];previous=None
    if not paths:return history
    manifest=load(out/'manifest.json')
    if sha(out/'config.json')!=manifest['config_sha256']:raise ValueError('Original model configuration changed')
    population=set(range(1,len(manifest['jobs'])+1))
    for path in paths:
        row=load(path)
        if row['id']!=len(history)+1 or path.name!=f"{row['id']:04}.json" or row['previous_sha256']!=previous:raise ValueError('Model selection history changed')
        if row['base_config_sha256']!=manifest['config_sha256'] or row['reasoning_effort']!=base.reasoning_effort:raise ValueError('Unapproved model/effort configuration change')
        resolve_model(row['model'])
        kept={int(i) for i in row['preserved_predictions']};remaining=row['remaining_indices']
        if len(remaining)!=len(set(remaining)) or kept.intersection(remaining) or kept.union(remaining)!=population:raise ValueError('Model switch changed the evaluation population')
        for index,h in row['preserved_predictions'].items():
            folder=out/'claims'/index
            if not (folder/'completed.json').exists() or sha(folder/'result.json')!=h:raise ValueError('A preserved model prediction changed')
            result=load(folder/'result.json')
            if not result.get('product_gate') and result['execution']['model']!=planned_model(int(index),history,base.model)[0]:raise ValueError('A preserved prediction was relabeled as a different model')
        history.append(row);previous=sha(path)
    return history


def select_model(out,base,requested=None):
    """Select for future work only. Never rewrite original config or results."""
    history=load_selections(out,base);current=history[-1]['model'] if history else base.model
    target=resolve_model(requested) if requested is not None else current
    state=load(out/'run_state.json') if (out/'run_state.json').exists() else {}
    if state.get('status')=='running':raise ValueError('Finish current in-flight Claims before selecting a model; do not launch duplicate work')
    if target!=current:
        manifest=load(out/'manifest.json');kept={};rows=[]
        for index in range(1,len(manifest['jobs'])+1):
            folder=out/'claims'/f'{index:05}'
            if not (folder/'completed.json').exists():continue
            h=sha(folder/'result.json')
            if load(folder/'completed.json')['sha256']!=h:raise ValueError('Completed prediction hash changed')
            kept[f'{index:05}']=h;rows.append(load(folder/'result.json'))
        sid=len(history)+1;path=out/'model_selections'/f'{sid:04}.json'
        if path.exists():raise ValueError('Model selection records cannot be overwritten')
        save(path,dict(id=sid,model=target,reasoning_effort=base.reasoning_effort,selected_at=datetime.now(timezone.utc).isoformat(),
            reason='Explicit user/CLI model selection for remaining work only',previous_sha256=sha(out/'model_selections'/f'{sid-1:04}.json') if history else None,
            base_config_sha256=manifest['config_sha256'],preserved_predictions=kept,preserved_model_counts=model_counts(rows),
            remaining_indices=[i for i in range(1,len(manifest['jobs'])+1) if f'{i:05}' not in kept]))
        history=load_selections(out,base)
    return replace(base,model=target),history[-1]['id'] if history else 0,history


def selection_hash(out,selection_id):
    return sha(out/'model_selections'/f'{selection_id:04}.json') if selection_id else None
