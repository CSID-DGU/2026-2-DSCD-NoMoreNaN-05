"""Bounded arithmetic and NLI observations; neither tool emits final labels."""
import ast
from decimal import Decimal,InvalidOperation,localcontext
import math
import json
import urllib.error
from urllib.parse import urlparse
from .common import digest
from ..nli import ServerNLI


def calculate(expression,variables):
    if len(expression)>300 or len(variables)>20:raise ValueError('Calculation budget exceeded')
    values={}
    for item in variables:
        name=item['name'];value=item['value']
        if not name.isidentifier() or name.startswith('_'):raise ValueError('Invalid calculation variable')
        if name in values:raise ValueError('Duplicate variable')
        d=Decimal(value)
        if not d.is_finite() or abs(d)>Decimal('1e30'):raise ValueError('Invalid numeric input')
        values[name]=d
    tree=ast.parse(expression,mode='eval')
    if len(list(ast.walk(tree)))>80:raise ValueError('Expression too complex')
    def evaluate(node):
        if isinstance(node,ast.Expression):return evaluate(node.body)
        if isinstance(node,ast.Name) and node.id in values:return values[node.id]
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):return Decimal(str(node.value))
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
            v=evaluate(node.operand);return -v if isinstance(node.op,ast.USub) else v
        if isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
            a,b=evaluate(node.left),evaluate(node.right)
            if isinstance(node.op,ast.Add):return a+b
            if isinstance(node.op,ast.Sub):return a-b
            if isinstance(node.op,ast.Mult):return a*b
            if not b:raise ValueError('Division by zero')
            return a/b
        raise ValueError('Only named numbers and + - * / are allowed; no Python execution')
    with localcontext() as context:
        context.prec=28;value=evaluate(tree)
    if not value.is_finite() or abs(value)>Decimal('1e40'):raise ValueError('Calculation result outside budget')
    return dict(expression=expression,variables=variables,result=str(value),note='Numeric result only. Units, factors and serving bases still require evidence.')


class Nli:
    def __init__(self,url=None,expected_model=None,service=None):
        if url:
            p=urlparse(url)
            if p.scheme!='http' or p.hostname not in {'127.0.0.1','localhost','::1'} or p.username or p.password or p.query or p.fragment:
                raise ValueError('Use a local NLI service or SSH tunnel; no arbitrary external endpoint')
        self.service=service or (ServerNLI(url,timeout=45) if url else None);self.expected_model=expected_model
    def score(self,premise,hypothesis,purpose):
        if self.service is None:return dict(available=False,reason='NLI service is not configured; no scores were generated')
        if max(len(premise),len(hypothesis))>6500:raise ValueError('Select a precise NLI sentence pair')
        try:rows=self.service.score([(premise,hypothesis)])
        except urllib.error.HTTPError as error:
            try:detail=error.read(1000).decode('utf-8',errors='replace')
            except Exception:detail='Local NLI request failed'
            return dict(available=False,reason='NLI HTTP '+str(error.code)+': '+detail[:600],
                retry_hint='Select a shorter original sentence for a size error; do not invent scores.')
        except (OSError,TimeoutError) as error:
            return dict(available=False,reason='NLI connection failed: '+type(error).__name__,retry_hint='No scores generated; record the unresolved comparison.')
        if len(rows)!=1:raise ValueError('NLI response count mismatch')
        scores=rows[0];model=self.service.model_id
        if self.expected_model and model!=self.expected_model:raise ValueError('NLI model does not match configured checkpoint')
        for k in ['entailment','neutral','contradiction']:
            v=scores.get(k)
            if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1:raise ValueError('Invalid NLI probability')
        if abs(sum(scores.values())-1)>.001:raise ValueError('NLI E/N/C must sum to one')
        e,c=scores['entailment'],scores['contradiction']
        return dict(available=True,model=model,purpose=purpose,premise=premise,hypothesis=hypothesis,scores=scores,
            band='high_entailment' if e>=.87 else ('low_entailment' if e<=.13 else 'ambiguous'),
            strong_contradiction=c>=.9,restricted_entailment=e>=.9,
            thresholds=dict(entailment_high=.87,entailment_low=.13,violation=.9),
            note='Project slide thresholds. Semantic relation only; Worker must judge applicability and complete Claim.')
