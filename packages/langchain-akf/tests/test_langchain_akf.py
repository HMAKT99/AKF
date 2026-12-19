"""Functional tests: the callback and loader against the real akf package."""

import subprocess
import sys

from langchain_core.runnables import RunnableLambda

import akf
from langchain_akf import AKFCallbackHandler, AKFLoader


def test_one_unit_per_top_level_chain_with_agent_and_label():
    h = AKFCallbackHandler(agent_id="agent-x", classification="confidential")
    chain = RunnableLambda(lambda x: x + " world") | RunnableLambda(lambda x: x + "!")
    assert chain.invoke("hello", config={"callbacks": [h]}) == "hello world!"
    assert [u.claims[0].content for u in h.units] == ["hello world!"]
    unit = h.units[0]
    assert unit.agent == "agent-x"
    assert unit.classification == "confidential"
    assert unit.claims[0].ai_generated is True


def test_dict_and_string_outputs_are_captured():
    h = AKFCallbackHandler()
    RunnableLambda(lambda _: {"answer": "42", "n": 3}).invoke({}, config={"callbacks": [h]})
    RunnableLambda(lambda _: "plain").invoke({}, config={"callbacks": [h]})
    assert [u.claims[0].content for u in h.units] == ["42", "plain"]


def test_saved_unit_reads_back(tmp_path):
    h = AKFCallbackHandler(agent_id="agent-x")
    RunnableLambda(lambda _: "saved").invoke({}, config={"callbacks": [h]})
    path = tmp_path / "out.akf"
    h.units[0].save(str(path))
    assert akf.load(str(path)).claims[0].content == "saved"


def test_loader_reads_standalone_and_stamped_files(tmp_path):
    unit = akf.create("Revenue $4.2B", confidence=0.9, source="10-Q")
    unit.save(str(tmp_path / "r.akf"))
    docs = AKFLoader(str(tmp_path / "r.akf")).load()
    assert docs[0].page_content == "Revenue $4.2B" and docs[0].metadata["source"] == "10-Q"

    md = tmp_path / "notes.md"
    md.write_text("# Notes\n")
    subprocess.run([sys.executable, "-m", "akf", "stamp", str(md), "--agent", "t",
                    "--evidence", "2/2 tests passed"], check=True, capture_output=True)
    assert len(AKFLoader(str(md)).load()) == 1


def test_loader_min_trust_filters():
    import tempfile, os
    unit = akf.create("low", confidence=0.2)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "u.akf")
        unit.save(p)
        assert AKFLoader(p, min_trust=0.5).load() == []
