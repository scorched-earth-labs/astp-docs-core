"""Shared tool-logic tests (astp_docs.toolkit) over a synthetic corpus.

The toolkit is the transport-agnostic layer both servers import; these run with
no external corpus and no transport dependency.
"""
import pytest

pytest.importorskip("numpy")  # search_spec / get_hash_preimage use vector search

from astp_docs import toolkit
from astp_docs.core import DocIndex, Document, Retriever, chunk_corpus

SPEC = Document(
    doc_id="SPEC",
    path="SPEC.md",
    text=(
        "# Spec\n\n## 6. Governance Rules\n\n### G-1: Write Guard\n\n"
        "No modifications to sealed nodes.\n\n"
        "## 21. Layer 3\n\n### 4. WorkflowDeclaration\n\n"
        "The content hash binds node_id, node_type, workflow_name in that order.\n"
    ),
)
CONF = Document(
    doc_id="CONFORMANCE",
    path="C.md",
    text="# Conf\n\n## 2. Vectors\n\n**WF-001** — content hash field order\n- **Class:** REQUIRED\n",
)


@pytest.fixture
def r():
    return Retriever(DocIndex(chunk_corpus([SPEC, CONF])), corpus_name="mini")


def test_get_governance_rule(r):
    out = toolkit.get_governance_rule(r, "g1")
    assert out["count"] == 1 and "Write Guard" in out["results"][0]["text"]


def test_get_conformance_vectors(r):
    out = toolkit.get_conformance_vectors(r, "WF-001")
    assert out["count"] == 1
    assert out["results"][0]["anchor"]["id"] == "WF-001"


def test_get_section(r):
    out = toolkit.get_section(r, "21")
    assert out["results"][0]["doc_id"] == "SPEC"


def test_search_spec_reports_method(r):
    out = toolkit.search_spec(r, "content hash order", k=3)
    assert out["search_method"] == "tfidf-local"
    assert out["count"] >= 1


def test_get_hash_preimage_filters_to_hash(r):
    out = toolkit.get_hash_preimage(r, "WorkflowDeclaration", k=3)
    assert out["count"] >= 1
    assert all("hash" in hit["text"].lower() for hit in out["results"])


def test_corpus_info(r):
    info = toolkit.corpus_info(r)
    assert info["docs"] == 2
    assert "G-1" in info["governance_rules"]


def test_anchored_search_puts_named_anchors_first(r):
    hits = toolkit.anchored_search(r, "what does g-1 require, and does WF-001 cover it?", k=4)
    ids = [h.chunk.primary.id for h in hits]
    assert ids[:2] == ["G-1", "WF-001"]
    assert len(ids) == len(set(ids)) <= 4


def test_anchored_search_section_and_fill(r):
    hits = toolkit.anchored_search(r, "explain section 21 and the content hash", k=3)
    assert hits[0].chunk.doc_id == "SPEC" and hits[0].chunk.primary.id == "21"
    assert len(hits) == 3


def test_anchored_search_without_anchors_is_plain_search(r):
    assert [h.chunk.chunk_id for h in toolkit.anchored_search(r, "content hash order", k=2)] == \
        [h.chunk.chunk_id for h in r.search("content hash order", k=2)]


def test_anchored_search_ignores_lookalikes(r):
    # "SHA3-256" / "UTF-8" must not be read as conformance vectors.
    hits = toolkit.anchored_search(r, "is SHA3-256 or UTF-8 used?", k=2)
    assert all(h.chunk.primary.kind.value != "conformance_vector" for h in hits)


def test_exact_lookup_returns_the_normative_document_first():
    """A rule quoted in a changelog must not outrank its statement in the SPEC."""
    from astp_docs.core import DocIndex, Document, Retriever, chunk_corpus
    changelog = Document(doc_id="CHANGELOG", path="CHANGELOG.md", text="# Changelog\n\n## [1.1.0]\n\n- **G-2** — quoted here for the release notes.\n")
    spec = Document(doc_id="SPEC", path="SPEC.md", text="# Spec\n\n## 6. Governance\n\n### G-2: Reparenting Prohibition\n\nparent_node_id is immutable.\n")
    rr = Retriever(DocIndex(chunk_corpus([changelog, spec])), corpus_name="mini")
    res = rr.get_governance_rule("G-2")
    assert [x.chunk.doc_id for x in res] == ["SPEC", "CHANGELOG"]


def test_vector_families_with_a_digit_resolve():
    """L3-001 and G41-001 were never indexed: the family pattern was letters only."""
    from astp_docs.core import DocIndex, Document, Retriever, chunk_corpus
    text = ("# Conf\n\n## 2. Vectors\n\n**L3-001** — spine isolation\n\n**L3-010** — one writer\n\n"
            "**G41-001** — posture required\n\n**ER-003** — ledger of an erasure\n\n**ER3-001** — six-field root\n")
    rr = Retriever(DocIndex(chunk_corpus([Document(doc_id="CONFORMANCE-X", path="CONFORMANCE-X.md", text=text)])), corpus_name="mini")
    ids = lambda q: [x.chunk.primary.id for x in rr.get_conformance_vectors(q)]
    assert ids("L3-001") == ids("l3-1") == ["L3-001"] and ids("G41-001") == ["G41-001"]
    assert ids("L3") == ["L3-001", "L3-010"] and ids("G41") == ["G41-001"]
    assert ids("ER-003") == ["ER-003"] and ids("ER3") == ids("ER3-001") == ["ER3-001"]   # a family that exists wins
    assert ids("ER003") == ["ER-003"]
    assert toolkit.anchored_search(rr, "what does L3-010 say?", k=1)[0].chunk.primary.id == "L3-010"
