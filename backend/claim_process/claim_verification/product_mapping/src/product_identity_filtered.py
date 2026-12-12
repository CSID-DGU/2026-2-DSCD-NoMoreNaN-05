"""Product-only matching with auditable company-site suffix normalization."""
from collections import defaultdict
import re
import unicodedata

from .claim_evidence_experiment import name_key


def company_core(value):
    text = unicodedata.normalize("NFC", str(value or "")).casefold()
    # Preserve boundaries while removing corporate markers: these often separate
    # the legal company from an attached factory/business-unit name.
    text = re.sub(r"\(\s*주\s*\)|㈜|주식회사|\(\s*유\s*\)|유한회사", " ", text).strip()
    text = re.sub(r"\s+", " ", text)
    # A separated suffix can include a location/business-unit name. Never strip
    # arbitrary substrings such as '헬스케어' from the legal company name.
    text = re.sub(r"\s+[^\s]*(?:공장|지점|사업부문|사업부|사업장)$", "", text)
    text = re.sub(r"\s*(?:제\s*)?\d+\s*(?:공장|지점)$", "", text)
    text = re.sub(r"\s+(?:포천|음성|세종|청주|오송|천안|안성|익산|진천|평택|화성)$", "", text)
    return re.sub(r"\s+", "", text)


class FilteredProductCatalog:
    def __init__(self, db):
        # Intentionally read only product identity fields, not Evidence texts.
        self.products = db.execute(
            "SELECT product_id, product_name, company_name, manufacturing_report_number FROM products ORDER BY product_id").fetchall()
        self.names, self.reports, self.companies = defaultdict(list), defaultdict(list), defaultdict(list)
        for row in self.products:
            self.names[name_key(row["product_name"])].append(row)
            self.reports[name_key(row["manufacturing_report_number"])].append(row)
            self.companies[company_core(row["company_name"])].append(row)
