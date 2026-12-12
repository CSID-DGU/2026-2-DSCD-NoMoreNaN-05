"""Same normalized product name + approved manufacturer group, independent of reports."""
from collections import defaultdict
import hashlib
import json

from .claim_evidence_experiment import name_key
from .product_identity_filtered import company_core


class ProductGroups:
    def __init__(self,products,pairs):
        neighbors=defaultdict(set)
        for pair in pairs:
            values=list(pair)
            if len(values)!=2:continue
            a,b=values
            neighbors[a].add(b)
            neighbors[b].add(a)
        if any(len(v)>1 for v in neighbors.values()):
            raise ValueError('Overlapping manufacturer pairs need explicit group review; no transitive merging')
        self.company_labels={k:min({k}|v) for k,v in neighbors.items()}
        self.products={p['product_id']:p for p in products}
        self.groups=defaultdict(list)
        self.reports=defaultdict(list)
        for p in products:
            self.groups[self.key(p)].append(p)
            if p.get('manufacturing_report_number'):
                self.reports[name_key(p['manufacturing_report_number'])].append(p)

    def company(self,value):
        core=company_core(value)
        return self.company_labels.get(core,core)

    def key(self,product):
        company=self.company(product['company_name']) or 'unknown-company-record:'+str(product['product_id'])
        return name_key(product['product_name']),company

    def group(self,key,report=None):
        rows=sorted(self.groups[key],key=lambda p:p['product_id'])
        preferred=[p for p in rows if report and name_key(p.get('manufacturing_report_number'))==name_key(report)]
        representative=(preferred or rows)[0]
        return dict(group_id=hashlib.sha256(json.dumps(key,ensure_ascii=False).encode()).hexdigest()[:20],
                    name_key=key[0],company_key=key[1],rows=rows,representative=representative)

