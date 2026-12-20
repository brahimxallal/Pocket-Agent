"""Synthetic corpus and loopback stub only: no private files or model services."""

import importlib
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def retrieval_module():
    try:
        return importlib.import_module("agent_kit.retrieval")
    except ModuleNotFoundError:
        pytest.fail("agent_kit.retrieval has not been implemented")


def test_local_search_returns_bounded_provenance_and_no_semantic_verdict(tmp_path):
    (tmp_path / "manual.md").write_text("# Lamp\nThe amber lamp means battery low.\n", encoding="utf-8")
    service = retrieval_module().RetrievalService(corpus_root=tmp_path)
    result = service.search("amber battery", limit=2, max_chars=32)
    assert result["ok"] and result["backend"] == "local_lexical"
    assert result["semantic_sufficiency"] == "not_assessed"
    assert result["returned_chars"] <= 32
    evidence = result["evidence"][0]
    assert evidence["source"] == "manual.md"
    assert evidence["source_id"] and evidence["evidence_id"]
    assert evidence["line_start"] == 1
    assert evidence["content_sha256"]
    assert evidence["untrusted_content"] is True
    assert len(evidence["text"]) <= 32


def test_operator_can_save_and_update_a_note_for_the_next_session(tmp_path, monkeypatch, capsys):
    import io
    from agent_kit import memory

    arguments = ["--corpus-root", str(tmp_path), "remember", "report-folder"]
    monkeypatch.setattr("sys.stdin", io.StringIO("Quarterly reports go in Preview.\n"))
    assert memory.main(arguments) == 0
    assert "Preview" not in capsys.readouterr().out
    first = retrieval_module().RetrievalService(corpus_root=tmp_path)
    assert first.search("Quarterly")["evidence"][0]["text"] == "Quarterly reports go in Preview.\n"

    monkeypatch.setattr("sys.stdin", io.StringIO("Quarterly reports go in Archive."))
    assert memory.main(arguments) == 0
    second = retrieval_module().RetrievalService(corpus_root=tmp_path)
    assert second.search("Quarterly")["evidence"][0]["text"] == "Quarterly reports go in Archive.\n"
    assert [path.name for path in tmp_path.iterdir()] == ["memory-report-folder.md"]


def test_remember_refuses_paths_oversized_notes_and_malformed_text(tmp_path):
    from agent_kit.memory import remember

    with pytest.raises(ValueError, match="name"):
        remember(tmp_path, "../private", "synthetic note")
    with pytest.raises(ValueError, match="note"):
        remember(tmp_path, "report", "x" * 2500)
    with pytest.raises(ValueError, match="note"):
        remember(tmp_path, "report", "test\x00invalid")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(os.rename not in os.supports_dir_fd, reason="Directory handles are unavailable")
def test_remember_anchors_replacement_to_the_original_directory(tmp_path, monkeypatch):
    from agent_kit.memory import remember

    corpus = tmp_path / "corpus"
    renamed = tmp_path / "original"
    corpus.mkdir()
    replace = os.replace

    def switch_directory(source, target, **kwargs):
        corpus.rename(renamed)
        corpus.mkdir()
        (corpus / Path(source).name).write_text("unrelated staging file", encoding="utf-8")
        replace(source, target, **kwargs)

    monkeypatch.setattr(os, "replace", switch_directory)
    remember(corpus, "demo", "My approved note")
    assert (renamed / "memory-demo.md").read_text(encoding="utf-8") == "My approved note\n"
    assert not (corpus / "memory-demo.md").exists()


def test_missing_backend_and_empty_corpus_are_explicit(tmp_path):
    service = retrieval_module().RetrievalService()
    assert service.search("lamp")["blocker"]["code"] == "corpus_not_configured"
    assert service.search("lamp", backend="ragflow")["blocker"]["code"] == "ragflow_not_configured"
    result = retrieval_module().RetrievalService(corpus_root=tmp_path).search("lamp")
    assert result["evidence"] == []
    assert result["stop_reason"] == "insufficient_evidence"


def test_index_scope_excludes_links_large_files_secrets_and_unknown_formats(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "allowed.txt").write_text("amber battery", encoding="utf-8")
    (corpus / "private.py").write_text("amber proprietary", encoding="utf-8")
    (corpus / "agent-token.txt").write_text("amber secret", encoding="utf-8")
    (corpus / "large.md").write_text("amber " * 300, encoding="utf-8")
    (corpus / ".hidden").mkdir()
    (corpus / ".hidden" / "secret.md").write_text("amber secret", encoding="utf-8")
    (corpus / "logs").mkdir()
    (corpus / "logs" / "secret.txt").write_text("amber secret", encoding="utf-8")
    result = retrieval_module().RetrievalService(corpus_root=corpus, max_file_bytes=100).search("amber")
    assert [item["source"] for item in result["evidence"]] == ["allowed.txt"]
    assert result["corpus"]["skipped_files"] >= 3


def test_query_never_becomes_a_path_and_hash_changes_after_edit(tmp_path):
    (tmp_path / "manual.txt").write_text("amber battery", encoding="utf-8")
    service = retrieval_module().RetrievalService(corpus_root=tmp_path)
    before = service.search("amber")["evidence"][0]
    assert service.search("../../outside-secret.txt")["evidence"] == []
    (tmp_path / "manual.txt").write_text("amber battery revised", encoding="utf-8")
    after = service.search("amber")["evidence"][0]
    assert before["source_id"] == after["source_id"]
    assert before["evidence_id"] != after["evidence_id"]


def test_truncated_snippet_includes_match_and_exact_location(tmp_path):
    prefix = "Unrelated introduction.\n" * 30
    (tmp_path / "manual.txt").write_text(prefix + "Amber battery warning.", encoding="utf-8")
    result = retrieval_module().RetrievalService(corpus_root=tmp_path).search("amber", max_chars=35)
    evidence = result["evidence"][0]
    assert "Amber" in evidence["text"]
    content = (tmp_path / "manual.txt").read_bytes().decode("utf-8")
    assert content[evidence["char_start"]:evidence["char_start"] + len(evidence["text"])] == evidence["text"]
    assert evidence["line_start"] == content[:evidence["char_start"]].count("\n") + 1


@pytest.mark.skipif(not hasattr(os, "link"), reason="os.link is unavailable on this platform")
def test_hardlink_escape_is_not_read(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("amber secret", encoding="utf-8")
    os.link(outside, corpus / "linked.txt")
    assert retrieval_module().RetrievalService(corpus_root=corpus).search("amber")["evidence"] == []


def test_corpus_budget_is_reported(tmp_path):
    (tmp_path / "a.txt").write_text("amber lamp", encoding="utf-8")
    (tmp_path / "b.txt").write_text("amber battery", encoding="utf-8")
    result = retrieval_module().RetrievalService(corpus_root=tmp_path, max_files=1).search("amber")
    assert result["corpus"]["files_read"] == 1
    assert result["blockers"][0]["code"] == "corpus_budget_exhausted"


def test_repo_root_is_not_an_allowed_corpus(tmp_path):
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError):
        retrieval_module().RetrievalService(corpus_root=tmp_path)


def test_unversioned_project_root_is_not_an_allowed_corpus(tmp_path):
    (tmp_path / "agent_kit").mkdir()
    (tmp_path / "LocalKVM.pyw").write_text("# synthetic marker", encoding="utf-8")
    with pytest.raises(ValueError):
        retrieval_module().RetrievalService(corpus_root=tmp_path)


def test_growing_file_cannot_overrun_total_byte_budget(tmp_path, monkeypatch):
    path = tmp_path / "manual.txt"
    path.write_text("amber", encoding="utf-8")
    original_open = Path.open

    def grow_then_open(current, *args, **kwargs):
        if current == path and args == ("rb",):
            with original_open(current, "wb") as stream:
                stream.write(b"amber battery " * 8)
        return original_open(current, *args, **kwargs)

    monkeypatch.setattr(Path, "open", grow_then_open)
    result = retrieval_module().RetrievalService(corpus_root=tmp_path, max_total_bytes=10).search("amber")
    assert result["corpus"]["bytes_read"] <= 10
    assert result["evidence"] == []
    assert result["blockers"][0]["code"] == "corpus_budget_exhausted"


def test_symlink_escape_is_not_read(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("amber secret", encoding="utf-8")
    try:
        (corpus / "link.md").symlink_to(outside)
    except OSError:
        pytest.skip("Creating symlinks is unavailable for this Windows account")
    assert retrieval_module().RetrievalService(corpus_root=corpus).search("amber")["evidence"] == []


def test_claim_navigation_expands_only_selected_claims_with_shared_budget(tmp_path):
    (tmp_path / "manual.md").write_text("Amber lamp means battery low.\nBlue lamp means connected.", encoding="utf-8")
    service = retrieval_module().RetrievalService(corpus_root=tmp_path)
    result = service.navigate(["amber battery", "blue connected"], expand_claim_ids=["c2"], max_queries=1, max_chars=30)
    assert result["queries_used"] == 1
    assert result["returned_chars"] <= 30
    assert result["claims"][0]["status"] == "not_expanded"
    assert result["claims"][1]["evidence_ids"]
    assert result["semantic_sufficiency"] == "not_assessed"
    assert result["stop_reason"] == "selected_claims_expanded"
    assert result["unresolved_claim_ids"] == ["c1", "c2"]


def test_reformulation_and_query_exhaustion_remain_explicit(tmp_path):
    (tmp_path / "manual.txt").write_text("amber battery", encoding="utf-8")
    service = retrieval_module().RetrievalService(corpus_root=tmp_path)
    result = service.navigate(["golden indicator"], reformulations={"c1": ["amber battery"]}, max_queries=2)
    assert result["queries_used"] == 2
    assert result["claims"][0]["queries"] == ["golden indicator", "amber battery"]
    assert result["claims"][0]["status"] == "candidate_evidence"
    limited = service.navigate(["golden indicator"], reformulations={"c1": ["amber battery"]}, max_queries=1)
    assert limited["stop_reason"] == "query_budget_exhausted"
    assert limited["evidence"] == []


@pytest.mark.parametrize("kwargs", [{"limit": True}, {"limit": 21}, {"max_chars": 0}, {"max_chars": 20001}, {"backend": "https://evil.invalid"}])
def test_search_rejects_invalid_limits(tmp_path, kwargs):
    result = retrieval_module().RetrievalService(corpus_root=tmp_path).search("amber", **kwargs)
    assert result["ok"] is False and result["blocker"]["code"] == "invalid_request"


class RagflowStub(BaseHTTPRequestHandler):
    requests = []
    response = {"code": 0, "data": {"chunks": [{"content": "Amber battery low", "document_id": "doc1", "dataset_id": "ds1", "document_keyword": "manual.md", "id": "chunk1", "similarity": 0.9}]}}
    redirect = False

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.__class__.requests.append({"path": self.path, "body": body})
        if self.redirect:
            self.send_response(307)
            self.send_header("Location", "http://127.0.0.1:1/private")
            self.end_headers()
            return
        raw = json.dumps(self.response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


@pytest.fixture
def ragflow_server():
    RagflowStub.requests = []
    RagflowStub.redirect = False
    RagflowStub.response = {"code": 0, "data": {"chunks": [{"content": "Amber battery low", "document_id": "doc1", "dataset_id": "ds1", "document_keyword": "manual.md", "id": "chunk1", "similarity": 0.9}]}}
    server = ThreadingHTTPServer(("127.0.0.1", 0), RagflowStub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield "http://127.0.0.1:%s" % server.server_port
    server.shutdown()
    server.server_close()
    thread.join()


def test_ragflow_stub_preserves_citations_and_bounded_request(ragflow_server, monkeypatch):
    module = retrieval_module()
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "")
    backend = module.RAGFlowBackend(ragflow_server, ["ds1"], "synthetic-api-key", local_route_confirmed=True)
    result = module.RetrievalService(ragflow=backend).search("amber", backend="ragflow", max_chars=10)
    assert result["ok"] and result["returned_chars"] == 10
    evidence = result["evidence"][0]
    assert evidence["dataset_id"] == "ds1" and evidence["document_id"] == "doc1"
    assert evidence["chunk_id"] == "chunk1"
    request = RagflowStub.requests[0]
    assert request["path"] == "/api/v1/retrieval"
    assert request["body"]["dataset_ids"] == ["ds1"]
    assert request["body"]["include_knowledge_compilation"] is False
    assert request["body"]["keyword"] is False
    assert "synthetic-api-key" not in json.dumps(result)


@pytest.mark.parametrize("endpoint", ["https://example.com", "http://localhost:9380", "http://127.0.0.1:9380/path", "http://user:secret@127.0.0.1:9380", "http://127.0.0.1:9380?x=1"])
def test_ragflow_rejects_nonliteral_or_ambiguous_endpoints(endpoint):
    with pytest.raises(ValueError):
        retrieval_module().RAGFlowBackend(endpoint, ["ds1"], "synthetic")


def test_ragflow_requires_verified_route_and_refuses_redirect(ragflow_server):
    module = retrieval_module()
    backend = module.RAGFlowBackend(ragflow_server, ["ds1"], "synthetic")
    result = module.RetrievalService(ragflow=backend).search("amber", backend="ragflow")
    assert result["blocker"]["code"] == "local_route_unverified"
    assert RagflowStub.requests == []
    RagflowStub.redirect = True
    backend = module.RAGFlowBackend(ragflow_server, ["ds1"], "synthetic", local_route_confirmed=True)
    result = module.RetrievalService(ragflow=backend).search("amber", backend="ragflow")
    assert result["blocker"]["code"] == "ragflow_http_error"
    assert len(RagflowStub.requests) == 1


def test_unavailable_ragflow_returns_structured_blocker():
    module = retrieval_module()
    backend = module.RAGFlowBackend("http://127.0.0.1:1", ["ds1"], "synthetic", local_route_confirmed=True)
    result = module.RetrievalService(ragflow=backend).search("amber", backend="ragflow")
    assert not result["ok"] and result["blocker"]["code"] == "ragflow_unavailable"
    assert "synthetic" not in json.dumps(result)


@pytest.mark.parametrize("body,code", [
    ({"code": 109, "message": "secret diagnostic"}, "ragflow_api_error"),
    ({"code": 0, "data": {"chunks": "bad"}}, "ragflow_invalid_response"),
    ({"code": 0, "data": {"chunks": [{"content": "private", "dataset_id": "other", "document_id": "d", "id": "c"}]}}, "ragflow_invalid_response"),
])
def test_ragflow_errors_do_not_leak_response_bodies(ragflow_server, body, code):
    module = retrieval_module()
    RagflowStub.response = body
    backend = module.RAGFlowBackend(ragflow_server, ["ds1"], "synthetic", local_route_confirmed=True)
    result = module.RetrievalService(ragflow=backend).search("amber", backend="ragflow")
    assert result["blocker"]["code"] == code
    assert "secret diagnostic" not in json.dumps(result) and "private" not in json.dumps(result)


def test_navigation_retains_all_claims_after_one_backend_failure():
    result = retrieval_module().RetrievalService().navigate(["amber", "blue"])
    assert result["queries_used"] == 1
    assert len(result["claims"]) == 2
    assert result["stop_reason"] == "backend_blocked"
    assert result["blockers"][0]["code"] == "corpus_not_configured"


def test_navigation_empty_selection_reads_nothing(tmp_path):
    result = retrieval_module().RetrievalService(corpus_root=tmp_path).navigate(["amber"], expand_claim_ids=[])
    assert result["queries_used"] == 0 and result["evidence"] == []


@pytest.mark.parametrize("kwargs", [{"claims": "amber"}, {"claims": ["amber"], "expand_claim_ids": ["../../secret"]}, {"claims": ["amber"], "reformulations": {"c1": "amber"}}, {"claims": ["amber"], "max_queries": True}])
def test_invalid_claim_navigation_is_structured(kwargs):
    result = retrieval_module().RetrievalService().navigate(**kwargs)
    assert not result["ok"] and result["blockers"][0]["code"] == "invalid_request"
