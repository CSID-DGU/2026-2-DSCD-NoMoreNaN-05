"""Read-only product-scoped RAG. No web, arbitrary SQL or cross-product search."""
from copy import deepcopy
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from .common import digest
from ..reference.lexicon import Lexicon,ingredient_key
from ..reference.nutrients import DAILY_VALUES,canonical

ALIASES={'BASE_STANDARD':'specification','SRV_USE':'intake_method','DISTB_PD':'shelf_life',
         'INTAKE_HINT1':'intake_precautions','SUNGSANG':'appearance','STTEMNT_NO':'manufacturing_report_number','MAIN_FNCTN':'main_functionality'}
KEYWORDS={'RAWMTRL_NM':'성분 기능지표 원료','INDIV_RAWMTRL_NM':'원재료 개별 부원료','ETC_RAWMTRL_NM':'기타 원료',
 'CAP_RAWMTRL_NM':'캡슐 원료','specification':'함량 규격 표시량 기준치','intake_method':'섭취량 횟수 섭취방법',
 'main_functionality':'기능성 효과 효능','intake_precautions':'주의사항 안전 대상 섭취',
 'RAWMTRL_STD_INFO':'원료 인정 기능성 섭취량 주의사항','RAWMTRL_DICT_INFO':'원료 이명 영어 학명',
 'RAWMTRL_CLASS_INFO':'원료 분류 인정','shelf_life':'유통기한 소비기한','PRMS_DT':'품목 허가일',
 'BSSH_PRMS_DT':'제조사 인허가일 업력','INDUTY_CD_NM':'업종 제조업','PRDT_SHAP_CD_NM':'제형',
 'manufacturing_report_number':'신고번호 등록번호','company_name':'회사 제조사 업체','product_name':'제품명'}


class Store:
    def __init__(self,path):self.path=Path(path).resolve()
    def _connect(self):
        c=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True);c.execute('PRAGMA query_only=ON');c.row_factory=sqlite3.Row;return c
    def product(self,pid):
        if type(pid) is not int:raise ValueError('Mapped product_id must be an integer')
        with closing(self._connect()) as c:r=c.execute('SELECT * FROM products WHERE product_id=?',(pid,)).fetchone()
        if r is None:raise ValueError('Mapped product_id not present; no rematching performed')
        return dict(r)
    def resolve(self,product):
        status=product.get('match',{}).get('status')
        if status!='confirmed':return None
        pid=product.get('product_id')
        if pid is None:pid=(product.get('evi_product') or {}).get('product_id')
        if pid is not None:self.product(pid);return pid
        # Compatibility adapter: locate the ALREADY selected row by its exact,
        # unique report number. No fuzzy search, candidate promotion or ID choice.
        report=product.get('manufacturing_report_number')
        if not report:raise ValueError('Confirmed mapping needs product_id or an exact unique report pointer')
        with closing(self._connect()) as c:rows=c.execute('SELECT product_id FROM products WHERE manufacturing_report_number=?',(report,)).fetchall()
        if len(rows)!=1:raise ValueError('Legacy report is not a unique row pointer; supply the mapped product_id')
        return rows[0]['product_id']


class Dictionary:
    def __init__(self,store,pid):self.store=store;self.pid=pid;self.facts={};self.lexicon=None
    def remember(self,kind,field,value,source,**metadata):
        base=dict(kind=kind,product_id=self.pid,field=field,value=deepcopy(value),source=source,**metadata)
        fid='fact_'+digest(base)[:24];fact=dict(evidence_id=fid,**base);self.facts[fid]=fact;return fact
    def query(self,source,query,fields,offset,limit):
        if source=='reference':return self.reference(query)
        row=self.store.product(self.pid)
        if not query and not fields:return dict(fields=[dict(name=k,description=KEYWORDS.get(k,'')) for k in row],aliases=ALIASES,
            note='Same mapped product only. Select fields or query; an empty field is unavailable, not contradictory.')
        if fields:
            selected=[]
            for field in fields:
                name=ALIASES.get(field,field)
                if name not in row:raise ValueError('Unknown product field; inspect Dictionary catalog')
                if name not in selected:selected.append(name)
        else:
            terms=[t.casefold() for t in re.findall(r'[\w가-힣]+',unicodedata.normalize('NFC',query))]
            def score(k):
                description=(k+' '+KEYWORDS.get(k,'')+' '+str(row[k] or '')).casefold()
                return sum(1 for t in terms if t in description)+sum(3 for t in terms if t in (k+' '+KEYWORDS.get(k,'')).casefold())
            selected=[k for k in sorted(row,key=score,reverse=True) if score(k)>0][:limit]
        result=[];missing=[]
        for field in selected[:limit]:
            value=row[field]
            if value in (None,'','[]'):missing.append(field);continue
            text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)
            end=min(len(text),offset+6000)
            if offset>=len(text):missing.append(field);continue
            result.append(self.remember('product',field,text[offset:end],str(self.store.path),
                table='products',row_id=self.pid,offset=offset,end=end,total_chars=len(text),complete_field=offset==0 and end==len(text)))
        return dict(facts=result,unavailable_fields=missing,not_found=not result,
            note='Only observed fields are evidence. Page long fields using offset. No absence inference from a partial/search result.')
    def reference(self,query):
        if query in {'unit_conversions','단위환산','단위 환산'}:
            from ..reference.units import MASS,VOLUME
            from ..reference.constants import IU_PER_UG_VITAMIN_D
            value=dict(mass_to_micrograms={k:str(v) for k,v in MASS.items()},volume_to_milliliters={k:str(v) for k,v in VOLUME.items()},
                vitamin_D_IU_per_microgram=str(IU_PER_UG_VITAMIN_D),
                applicability='Vitamin D factor only; do not apply to vitamins A/E or infer serving count. Unit definitions do not prove product content.')
            return dict(facts=[self.remember('reference','unit_conversions',value,'Existing project unit parser and vitamin-D conversion constant')])
        nutrient=canonical(query)
        if nutrient in DAILY_VALUES:
            a=DAILY_VALUES[nutrient]
            value=dict(nutrient=nutrient,value=str(a.value),unit=a.unit,basis=a.basis,
                reference_count=len(DAILY_VALUES),version='Project 33-entry reference, declared revision 2020-09-09',
                applicability='Not product content or recommended intake. Confirm age, reference version and serving denominator; not directly applicable to infants aged two or younger.')
            return dict(facts=[self.remember('reference','daily_value',value,'claim_verification/reference/nutrients.py')])
        if query in {'daily_values','영양성분 기준치'}:
            return dict(available_nutrients=list(DAILY_VALUES),reference_count=len(DAILY_VALUES),note='Query a nutrient for its source/versioned value')
        if self.lexicon is None:self.lexicon=Lexicon.load()
        hits=self.lexicon.lookup(query)
        value=dict(query=query,normalized_key=ingredient_key(query),canonical_candidates=hits,ambiguous=len(hits)!=1)
        return dict(facts=[self.remember('reference','ingredient_alias',value,'claim_verification/reference/ingredient_aliases.py')],
            note='Alias lookup does not prove this product contains the ingredient.')
