import re

IBAN_START = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{1,4}){3,9}")
IBAN_SHAPE = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]+")
MIN_LENGTH = 15
COUNTRY_LENGTHS = {
    "AE": 23,
    "BE": 16,
    "BH": 22,
    "CH": 21,
    "DE": 22,
    "DK": 18,
    "EG": 29,
    "ES": 24,
    "FR": 27,
    "GB": 22,
    "IE": 22,
    "IT": 27,
    "JO": 30,
    "KW": 30,
    "LB": 28,
    "NL": 18,
    "OM": 23,
    "PL": 28,
    "PT": 25,
    "QA": 29,
    "SA": 24,
    "SE": 24,
    "TR": 26,
}
MAX_LENGTH = 34


def iban_is_valid(iban: str) -> bool:
    if not MIN_LENGTH <= len(iban) <= MAX_LENGTH or not IBAN_SHAPE.fullmatch(iban):
        return False
    if len(iban) != COUNTRY_LENGTHS.get(iban[:2], len(iban)):
        return False
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(int(char, 36)) for char in rearranged)
    return int(digits) % 97 == 1


def ibans_in_text(text: str) -> list[str]:
    found = []
    for match in IBAN_START.finditer(text):
        groups = match.group().split(" ")
        for end in range(len(groups), 0, -1):
            candidate = "".join(groups[:end])
            if iban_is_valid(candidate):
                if candidate not in found:
                    found.append(candidate)
                break
    return found


def settle_iban(extracted: str | None, text: str) -> str | None:
    if extracted is None or iban_is_valid(extracted):
        return extracted
    printed = ibans_in_text(text)
    return printed[0] if len(printed) == 1 else None
