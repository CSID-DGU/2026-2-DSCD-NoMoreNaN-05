"""Product identity and source-grounded candidate preparation following the supplied PDF."""
import re
import unicodedata


def name_key(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", str(value or "")).casefold())


def company_key(value):
    text = unicodedata.normalize("NFC", str(value or "")).casefold()
    text = re.sub(r"\(\s*주\s*\)|㈜|주식회사|\(\s*유\s*\)|유한회사", "", text)
    text = re.sub(r"제(?=\s*\d+\s*공장)", "", text)
    return re.sub(r"\s+", "", text)


GENERIC_PRODUCT_NAMES = {"유산균", "멀티비타민", "종합비타민", "비타민", "마그네슘", "홍삼정", "홍삼", "칼슘", "루테인", "밀크씨슬", "오메가3", "콜라겐", "프로폴리스"}
