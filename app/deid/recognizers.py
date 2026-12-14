"""
Entity recognition pipeline for US/CA healthcare and financial PHI/PII.

Layers:
  1. spaCy en_core_web_sm for PERSON / ORG / GPE / LOC / DATE.
  2. Regex rules from `regex_rules.py` for structured identifiers
     (SSN, NPI, MRN, credit card, IBAN, US street, ZIP, dates, etc.).
  3. Dedupe by (priority, length, position) so structured rules win
     over noisy NER spans on overlap.

English NER is supplemented by explicit form labels in several languages.
Only the anchored fields have multilingual support.
"""

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

try:
    import spacy  # type: ignore
except Exception:  # pragma: no cover - spaCy optional at runtime
    spacy = None  # type: ignore

try:
    from .regex_rules import PATTERNS  # preferred: prioritized patterns
except Exception:  # fallback
    from .regex_rules import RULES as _RULES

    PATTERNS = [(k, v, 0) for k, v in _RULES.items()]


@dataclass
class Entity:
    start: int
    end: int
    text: str
    label: str
    detector: str  # spacy, regex, context or field


_NLP_EN = None


def _get_nlp(lang: str):
    """Load English spaCy pipeline lazily. Returns None if unavailable."""
    global _NLP_EN
    if spacy is None or lang != "en":
        return None
    if _NLP_EN is None:
        try:
            _NLP_EN = spacy.load(
                "en_core_web_sm",
                disable=["tagger", "lemmatizer", "textcat", "parser"],
            )
        except Exception:
            _NLP_EN = None
    return _NLP_EN


def _spacy_entities(text: str, lang_hint: Optional[str]) -> List[Entity]:
    ents: List[Entity] = []
    labels = {"PERSON", "ORG", "GPE", "LOC", "DATE"}
    nlp = _get_nlp("en")  # single-language pipeline
    if nlp is None:
        return ents
    doc = nlp(text)
    for e in doc.ents:
        if e.label_ in labels:
            ents.append(
                Entity(
                    start=e.start_char,
                    end=e.end_char,
                    text=e.text,
                    label=e.label_,
                    detector="spacy",
                )
            )
    return ents


def _regex_entities(text: str) -> List[Entity]:
    ents: List[Entity] = []
    for name, pattern, _prio in sorted(PATTERNS, key=lambda t: t[2], reverse=True):
        for m in pattern.finditer(text):
            ents.append(
                Entity(
                    start=m.start(),
                    end=m.end(),
                    text=m.group(0),
                    label=name,
                    detector="regex",
                )
            )
    return ents


# Higher numbers win on span overlap
PRIORITY: Dict[str, int] = {
    # Direct contact
    "EMAIL": 110,
    # Government IDs — always beat generic NER
    "SSN": 108,
    "SIN_CA": 107,
    "NPI": 106,
    "DEA": 105,
    "PASSPORT_US": 104,
    # Healthcare
    "HICN": 103,
    "HEALTH_CARD_CA": 102,
    "MRN": 100,
    # NER ranking applies only after structured-rule matches
    "PERSON": 99,
    # Financial
    "CREDIT_CARD": 95,
    "ROUTING": 94,
    "IBAN": 93,
    # Phone
    "PHONE_US": 90,
    "PHONE_INTL": 88,
    # Technical
    "URL": 85,
    "IP": 85,
    # Temporal
    "DATE": 80,
    # Location
    "GPE": 78,
    "LOC": 77,
    "ADDRESS": 76,
    "US_STREET": 75,
    "POSTAL_CA": 70,
    "ZIP_US": 65,
    # Misc
    "ORG": 60,
}


def _priority(label: str) -> int:
    return PRIORITY.get(label, 10)


def _filter_mrn_overdetections(text: str, entities: List[Entity]) -> List[Entity]:
    """
    Drop MRN candidates that look like noise:
      * purely alphabetic (no digits),
      * shorter than 6 chars with no contextual hint,
      * OR lacking 'MRN'/'Record'/'Patient ID' context and no delimiter.
    """
    out: List[Entity] = []
    lowered = text.lower()
    CTX_KEYS = ("mrn", "record", "patient id", "medical record", "chart")
    for e in entities:
        if e.label != "MRN":
            out.append(e)
            continue
        span_txt = e.text
        has_digit = any(ch.isdigit() for ch in span_txt)
        if not has_digit or span_txt.isalpha():
            continue
        long_enough = len(span_txt) >= 6
        line_start = lowered.rfind("\n", 0, e.start) + 1
        left_ctx = lowered[max(line_start, e.start - 16) : e.start]
        ctx_ok = any(k in left_ctx for k in CTX_KEYS)
        if not long_enough and not ctx_ok:
            continue
        alnum_mix = any(c.isalpha() for c in span_txt) and has_digit
        has_delim = ("-" in span_txt) or ("_" in span_txt)
        if not ctx_ok and not (alnum_mix and has_delim):
            continue
        out.append(e)
    return out


def _dedupe(entities: List[Entity]) -> List[Entity]:
    entities_sorted = sorted(
        entities,
        # A PERSON prediction must not override a complete date or street.
        # Preserve existing priorities between structured matches themselves.
        key=lambda e: (
            {"regex": 0, "field": 1, "context": 2, "spacy": 3}[e.detector],
            -_priority(e.label),
            -(e.end - e.start),
            e.start,
        ),
    )
    kept: List[Entity] = []
    occupied = bytearray(max((e.end for e in entities_sorted), default=0))
    for e in entities_sorted:
        if any(occupied[e.start : e.end]):
            continue
        occupied[e.start : e.end] = b"\x01" * (e.end - e.start)
        kept.append(e)
    return sorted(kept, key=lambda e: e.start)


def _filter_field_names(text: str, statistical: List[Entity], structured: List[Entity]) -> List[Entity]:
    """Keep field labels readable only when a matching identifier follows.

    An acronym used elsewhere (for example an organization named SSN) is
    still a statistical entity. This is not a general acronym stop list.
    """
    fields = {"SSN": "SSN", "MRN": "MRN", "NPI": "NPI", "ZIP": "ZIP_US", "IBAN": "IBAN"}
    kept = []
    for entity in statistical:
        label = fields.get(entity.text.upper())
        is_field = label and any(
            candidate.label == label
            and 0 <= candidate.start - entity.end <= 24
            and re.fullmatch(
                r"\s*(?:(?:on file|number)\s*)?[:#=-]?\s*", text[entity.end : candidate.start], re.IGNORECASE
            )
            for candidate in structured
        )
        if not is_field:
            kept.append(entity)
    return kept


# Only values on complete form lines. Unsupported prose remains unclassified.
_FIELD_LABELS = {
    "PERSON": ("όνομα", "ονοματεπώνυμο", "nombre", "nom", "name", "full name"),
    "ADDRESS": ("διεύθυνση", "dirección", "adresse", "indirizzo", "dirección postal"),
    "PHONE_INTL": ("τηλέφωνο", "κινητό", "teléfono", "téléphone", "telefon", "telefono"),
}
_FIELD_MAP = {word: key for key, words in _FIELD_LABELS.items() for word in words}
_FIELD = re.compile(
    r"^[ \t]*(?P<key>"
    + "|".join(map(re.escape, _FIELD_MAP))
    + r")[ \t]*[:：][ \t]*(?P<value>[^\r\n;]{2,140}?)[ \t]*\r?$",
    re.I | re.M,
)
_DATE_FORM = re.compile(
    r"\b(?:\d{4}|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|"
    r"today|tomorrow|yesterday|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|\d[./-]\d",
    re.I,
)


def _field_entities(text):
    for match in _FIELD.finditer(text):
        value = match["value"]
        label = _FIELD_MAP.get(match["key"].casefold())
        if not label:
            continue
        if label == "PERSON" and not (
            2 <= sum(c.isalpha() for c in value) <= 80 and all(c.isalpha() or c in " .'-’" for c in value)
        ):
            continue
        if label == "PHONE_INTL" and not (
            7 <= sum(c.isdigit() for c in value) <= 15 and all(c.isdigit() or c in " .+()-" for c in value)
        ):
            continue
        start, end = match.span("value")
        yield Entity(start, end, value, label, "field")


def detect_entities(text: str, lang_hint: Optional[str] = None, *, contextual=False) -> List[Entity]:
    sp = _spacy_entities(text, lang_hint)
    rx = _regex_entities(text)
    fields = list(_field_entities(text))
    spans = []
    if contextual and _NLP_EN is not None:
        from .context_tagger import suggestions

        for start, end, label in suggestions(text, sp):
            spans.append(Entity(start, end, text[start:end], label, "context"))
        # Keep concrete calendar expressions. Statistical DATE tags on
        # quantities (e.g. durations) otherwise cause needless masking.
        sp = [e for e in sp if e.label != "DATE" or _DATE_FORM.search(e.text)]

    # Keep field labels readable even in scripts unknown to the English NER.
    def is_key(e):
        return e.text.casefold().strip(" :") in _FIELD_MAP and any(0 <= f.start - e.end <= 4 for f in fields)

    sp = [e for e in sp if not is_key(e)]
    spans = [
        e
        for e in spans
        if not is_key(e)
        and not (
            e.label in {"ORG", "GPE", "PERSON"}
            and (
                "\n" in e.text
                or ":" in e.text
                or e.text.endswith("'")
                or e.text in {"ABA", "ACH", "MRN", "NPI", "SSN", "ZIP", "IBAN"}
            )
        )
    ]
    # Complete field values and context predictions can absorb a nested
    # phone or ZIP fragment only when the wider candidate will actually win.
    # Never drop a structured span on the strength of a discarded candidate.
    chosen = []
    for candidate in fields + spans:
        if candidate.label not in {"ADDRESS", "PHONE_INTL"}:
            continue
        shadowed = [e for e in rx if e.start < candidate.end and candidate.start < e.end]
        fragment = {"ZIP_US"} if candidate.label == "ADDRESS" else {"PHONE_US", "PHONE_INTL"}
        if shadowed and all(
            e.label in fragment
            and candidate.start <= e.start
            and e.end <= candidate.end
            and candidate.end - candidate.start > e.end - e.start
            for e in shadowed
        ):
            if not any(
                other.start < candidate.end and candidate.start < other.end
                for other in chosen + fields
                if other != candidate
            ):
                chosen.append(candidate)
                rx = [e for e in rx if e not in shadowed]
    # Prioritize any covering replacement over competing statistical spans.
    sp = [e for e in sp if not any(c.start < e.end and e.start < c.end for c in chosen)]
    spans = [e for e in spans if e in chosen or not any(c.start < e.end and e.start < c.end for c in chosen)]
    combined = _filter_mrn_overdetections(text, _filter_field_names(text, sp, rx) + rx + fields + spans)
    return _dedupe(combined)


def recognize(text: str, lang: str = "en") -> List[Dict]:
    """Compatibility layer — returns dicts consumed by `apply_policies`."""
    ents = detect_entities(text, lang_hint=lang)
    return [{"type": e.label, "start": e.start, "end": e.end, "value": e.text} for e in ents]
