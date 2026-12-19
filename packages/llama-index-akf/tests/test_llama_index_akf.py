"""Functional tests: AKFNodeParser reads AKF in every supported input shape."""

import json

import pytest
from llama_index.core.schema import TextNode

import akf
from llama_index_akf import AKFNodeParser

UNIT = akf.create("Revenue was $4.2B", confidence=0.9, source="SEC 10-Q")
UNIT_JSON = UNIT.to_json() if hasattr(UNIT, "to_json") else json.dumps(
    UNIT.model_dump(by_alias=True, exclude_none=True))
UNIT_DICT = json.loads(UNIT_JSON)


@pytest.mark.parametrize("node", [
    TextNode(text="body", metadata={"_akf": UNIT_JSON}),
    TextNode(text="body", metadata={"akf": UNIT_DICT}),
    TextNode(text="body", metadata={"_akf": UNIT}),
    TextNode(text=UNIT_JSON),
], ids=["metadata-json", "metadata-dict", "metadata-object", "json-text"])
def test_akf_is_extracted(node):
    out = AKFNodeParser()._parse_nodes([node])
    assert out[0].text == "Revenue was $4.2B"
    assert out[0].metadata["akf_source"] == "SEC 10-Q"
    assert out[0].metadata["akf_trust"] > 0.5


def test_long_json_text_does_not_crash():
    text = json.dumps({"v": "1.0", "claims": [{"c": "y" * 400, "t": 0.8, "src": "doc"}]})
    out = AKFNodeParser()._parse_nodes([TextNode(text=text)])
    assert out[0].metadata["akf_source"] == "doc"


def test_plain_text_gets_default_trust():
    out = AKFNodeParser(default_trust=0.5)._parse_nodes([TextNode(text="nothing")])
    assert out[0].metadata["akf_trust"] == 0.5


def test_min_trust_drops_low_claims():
    low = akf.create("weak", confidence=0.1)
    out = AKFNodeParser(min_trust=0.5)._parse_nodes([TextNode(text="b", metadata={"_akf": low})])
    assert out == []
