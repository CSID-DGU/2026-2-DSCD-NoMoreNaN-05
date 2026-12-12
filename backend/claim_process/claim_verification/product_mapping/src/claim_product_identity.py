"""Extract explicit, product-scoped identity declarations without an LLM."""
import re

LABEL = re.compile(
    r'(?P<label>품목\s*제조\s*(?:신고|보고)\s*번호|제조\s*(?:신고|보고)\s*번호|'
    r'유통\s*전문\s*판매원|수입\s*판매원|수입원|판매업소명[·ㆍ/]제조업소명|'
    r'제조\s*(?:업소명|업체명|업소|업체|원|사)|판매\s*(?:업소명|원|사)|'
    r'브랜드(?:명)?|제품명)(?:\s*[:：]\s*|\s+(?=\(?주\)?|[A-Za-z가-힣]))')


def declarations(claims, product_ref):
    observations = []
    for claim in claims:
        if claim.get('product_ref') != product_ref:
            continue
        text = claim.get('text') or ''
        matches = list(LABEL.finditer(text))
        for index, match in enumerate(matches):
            label = re.sub(r'\s+', '', match['label'])
            if label in ('브랜드','브랜드명','제품명') and not re.search(r'[:：]',match[0]):
                continue
            prefix = text[max(0, match.start()-12):match.start()]
            if re.search(r'원료\s*$|원재료\s*$|예시\s*$|예를\s*들어\s*$', prefix):
                continue
            end = matches[index+1].start() if index+1 < len(matches) else len(text)
            value = text[match.end():end]
            value = re.split(r'[\r\n;|]|(?:소재지|주소|고객센터|소비자상담실)\s*[:：]', value)[0]
            value = value.strip(' \t.,/·ㆍ-')
            if not value or re.search(r'미확인|알\s*수\s*없|불명|아님|아닌|예시', value):
                continue
            if '번호' in label:
                digits = re.match(r'[\d\s-]+', value)
                value = re.sub(r'\D', '', digits[0]) if digits else ''
                if not 11 <= len(value) <= 20:
                    continue
                role = 'report_number'
            elif label == '제품명':
                role = 'product_name'
            elif label.startswith('브랜드'):
                role = 'brand_name'
            elif label.startswith('제조') or label == '판매업소명·제조업소명':
                role = 'manufacturer_name'
            else:
                role = 'seller_name'
            observations.append(dict(role=role, value=value, claim_id=claim.get('claim_id'),
                product_ref=product_ref, text=text, start=match.end(), end=match.end()+len(text[match.end():end])))
    return observations

