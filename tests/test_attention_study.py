"""Count checks run without any model. The optional tests exercise real CPU PyTorch."""

import json

import pytest

from scripts.verify_attention import RESULTS, verify


def test_development_only_recomputed_counts():
    value = json.loads(RESULTS.read_bytes())
    s = verify(value, 100)
    assert s["encoder"] < s["linear"]
    value["training"][0] = value["development"][0]
    with pytest.raises(ValueError):
        verify(value, 100)


def test_counts_cannot_change_silently():
    value = json.loads(RESULTS.read_bytes())
    value["runs"][0]["document_counts"][0][0] += 1
    with pytest.raises(ValueError):
        verify(value, 100)


def test_classifiers_paired_and_padding_masked():
    torch = pytest.importorskip("torch")
    from scripts import attention_study as a

    rows = [([["bias", "shape:title"], ["bias"]], [1, 0]), ([["bias"]], [0])]
    vocab = a.build_vocab(rows)
    x, y = a.pack(rows, vocab)
    assert x.shape == (2, 2, 2)
    torch.manual_seed(173)
    simple = a.Classifier(len(vocab), False).eval()
    torch.manual_seed(173)
    model = a.Classifier(len(vocab), True).eval()
    assert torch.equal(simple.classifier.weight, model.classifier.weight)
    assert torch.equal(simple.embedding.weight, model.embedding.weight)
    assert model.layer.self_attn.num_heads == 4
    mask = y.eq(-100)
    logits = model(x, mask)
    x[1, 1, :] = 1
    torch.testing.assert_close(logits[1, 0], model(x, mask)[1, 0])
    assert a.pack([([["unseen"]], [0])], vocab)[0].sum().item() == 0


def test_legal_bio_path_and_unicode_offsets():
    pytest.importorskip("torch")
    from scripts import attention_study as a
    import numpy as np

    scores = np.zeros((3, a.TAGS))
    scores[0, a.tag.STATES.index("I-PERSON")] = 1000
    scores[1, a.tag.STATES.index("B-PERSON")] = 1
    scores[2, a.tag.STATES.index("I-PERSON")] = 1
    assert a.spans("😀 Άννα Test", scores) == {(2, 11, "PERSON")}
    with pytest.raises(ValueError):
        a.split({i: {} for i in a.eligible()[:-1]})
