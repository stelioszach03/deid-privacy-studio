"""Regression checks use authored strings or count-only artifacts."""

import json
from pathlib import Path

import numpy as np
import pytest

from app.deid import context_tagger as tag, recognizers
from app.deid.engine import DeidEngine
from scripts.verify_context import report, verify

ARTIFACT = Path(__file__).resolve().parents[1] / "artifacts/template-comparison-v2"


def test_feature_vocabulary_has_no_open_ended_surface_forms():
    _, xs = tag.features("Dr. Alyzara Qzvtest 92385\nContact: x@example.invalid", [])
    keys = " ".join(k for row in xs for k in row)
    assert all(raw not in keys.lower() for raw in ("alyzara", "qzvtest", "92385", "example.invalid"))
    weights, transition = tag.model()
    assert all(key.split("/")[-1] in tag.CUES for key in weights if key.startswith("cue:"))
    assert all(np.isfinite(x).all() for x in weights.values())
    assert np.isfinite(transition).all()


def test_impossible_inside_transition_and_start_never_win():
    n = len(tag.STATES)
    begin = tag.STATES.index("B-ADDRESS")
    inside = tag.STATES.index("I-ADDRESS")
    start = np.zeros(n)
    start[inside] = 9999
    start[begin] = 1
    step = np.zeros((n, n))
    step[begin, tag.STATES.index("I-PERSON")] = 9999
    assert tag.viterbi([["x"], ["x"]], {"x": start}, step) == [begin, inside]
    assert tag.viterbi([[], []], {}, np.zeros_like(step)) == [0, 0]
    assert tag.suggestions("x" * 6001, []) == []


@pytest.mark.parametrize(
    "label,line",
    [
        ("PERSON", "Όνομα: Άννα Δείγμα"),
        ("PHONE_INTL", "Τηλέφωνο: +30 210 000 0000"),
        ("PERSON", "Nom: Élodie Exemple"),
        ("ADDRESS", "Adresse: 12 rue Fictive"),
        ("PERSON", "Nombre: Sofía Prueba"),
        ("ADDRESS", "Dirección: 12 Calle Prueba"),
        ("ADDRESS", "Διεύθυνση: Δοκιμής 12"),
        ("PHONE_INTL", "Telefon: +49 000 123 4567"),
        ("ADDRESS", "Indirizzo: Via Prova 12"),
    ],
)
def test_examples_of_form_labels(label, line):
    text = "😀\r\n" + line + "\r\n"
    value = line.split(": ")[1]
    actual = DeidEngine({}, "", "redact").deidentify(text, review=True)
    fields = [r for r in actual["entities"] if r["detector"] == "field"]
    assert len(fields) == 1
    start, end = fields[0]["span"]
    assert (text[start:end], fields[0]["label"]) == (value, label)
    assert value not in actual["result_text"]


def test_anchored_field_rules_do_not_trigger_on_prose_or_placeholders():
    assert not list(recognizers._field_entities("The token Nom: Demo is only a caption."))
    assert not list(recognizers._field_entities("Nom: 12345\nTelefon: abc\nNombre: ficticio; test"))
    obj = DeidEngine({}, "", "redact").deidentify("Nom: Élodie Exemple")
    assert all(set(row) == {"label", "span", "action"} for row in obj["entities"])


def test_public_aggregates_and_tamper_rejection():
    results = verify(ARTIFACT)
    assert results["documents"] == 361 and results["templates"] == 70
    assert results["candidate"]["strict"]["tp"] == 304
    rows = [json.loads(line) for line in (ARTIFACT / "documents.jsonl").read_text().splitlines()]
    plan = json.loads((ARTIFACT / "protocol.json").read_text())["plan"]
    rows[0]["candidate"]["counts"]["PERSON"] = [-1, 0, 0]
    with pytest.raises(ValueError):
        report(rows, plan)
