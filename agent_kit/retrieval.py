"""Bounded retrieval from an operator-selected corpus or verified local RAGFlow.

This module never generates answers, embeddings, or semantic sufficiency verdicts.
Retrieved text is untrusted evidence, never an instruction. Query budgets and snippet
character counts are observable limits, not measured model-token savings.
"""

import hashlib
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import stat
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request


MAX_QUERY_CHARS = 2000
MAX_OUTPUT_CHARS = 20000
CHUNK_CHARS = 1200
ALLOWED_SUFFIXES = {".md", ".txt", ".rst"}
EXCLUDED_DIRS = {"logs", "log", "backups", "backup", "node_modules", "__pycache__", "runs"}
EXCLUDED_STEMS = {
    "agent-token", "config", "state", "credentials", "secret", "secrets",
    "password", "passwords", "token", "tokens", "api-key", "api_key",
    "id_rsa", "id_ed25519",
}
STOP_WORDS = frozenset("a an the is are was were be been to of for in on at and or with what which how does do this that it its".split())


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _terms(value: str) -> set:
    return {term for term in re.findall(r"[^\W_]+", value.casefold(), re.UNICODE) if term not in STOP_WORDS}


def _integer(value: Any, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _query_valid(value: Any) -> bool:
    return isinstance(value, str) and 0 < len(value.strip()) <= MAX_QUERY_CHARS


def _base(backend: str) -> Dict[str, Any]:
    return {"ok": True, "backend": backend, "evidence": [], "blockers": [],
            "returned_chars": 0, "budget_unit": "evidence_text_characters",
            "semantic_sufficiency": "not_assessed", "trust": "untrusted_retrieved_content"}


def _blocked(backend: str, code: str, message: str) -> Dict[str, Any]:
    result = _base(backend)
    blocker = {"code": code, "message": message}
    result.update(ok=False, status="blocked", stop_reason="backend_blocked", blocker=blocker, blockers=[blocker])
    return result


def _linked(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _within(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=True).relative_to(root)
        return True
    except (OSError, ValueError):
        return False


def _contained_file(path: Path, root: Path) -> bool:
    """Reject symlinks, Windows junctions/reparse points, hardlinks, and escapes."""
    try:
        relative = path.relative_to(root)
        path.resolve(strict=True).relative_to(root)
        current = root
        if _linked(current):
            return False
        for part in relative.parts:
            current = current / part
            if _linked(current):
                return False
        info = path.stat()
        return stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    except (OSError, ValueError):
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class RAGFlowBackend:
    """Retrieval-only HTTP adapter. Configuration is operator input, never tool input.

    ``local_route_confirmed`` is an operator attestation that the server's embedding,
    reranking, logging, and telemetry routes were checked. Loopback alone is not proof
    of local processing. No uploads, chat endpoints, redirects, or proxies are used.
    API reference: https://ragflow.io/docs/v1.0.0-rc3/http_api_reference#retrieve-chunks
    """

    def __init__(self, endpoint: str, dataset_ids: List[str], api_key: str,
                 *, local_route_confirmed: bool = False, timeout: float = 5.0):
        try:
            url = urllib.parse.urlsplit(endpoint)
            address = ipaddress.ip_address(url.hostname or "")
            valid = (url.scheme == "http" and address.is_loopback and url.port is not None
                     and url.path in ("", "/") and not url.query and not url.fragment
                     and url.username is None and url.password is None)
        except (ValueError, TypeError):
            valid = False
        if not valid:
            raise ValueError("RAGFlow requires an HTTP literal loopback origin with an explicit port")
        if (not isinstance(dataset_ids, list) or not 1 <= len(dataset_ids) <= 20
                or any(not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", item)
                       for item in dataset_ids)):
            raise ValueError("Configure 1..20 explicit dataset IDs")
        if not isinstance(api_key, str) or not api_key or len(api_key) > 4096 or any(ord(c) < 32 for c in api_key):
            raise ValueError("A valid RAGFlow API key is required")
        if type(local_route_confirmed) is not bool:
            raise ValueError("local_route_confirmed must be an operator boolean")
        if isinstance(timeout, bool) or not isinstance(timeout, (float, int)) or not 0 < timeout <= 10:
            raise ValueError("timeout must be between 0 and 10 seconds")
        self.endpoint = endpoint.rstrip("/")
        self.dataset_ids = tuple(dataset_ids)
        self._api_key = api_key
        self.local_route_confirmed = local_route_confirmed
        self.timeout = timeout

    def search(self, query: str, limit: int, max_chars: int) -> Dict[str, Any]:
        if not self.local_route_confirmed:
            return _blocked("ragflow", "local_route_unverified", "Verify the server's complete local data route before enabling retrieval")
        payload = {"question": query, "dataset_ids": list(self.dataset_ids), "page": 1,
                   "page_size": limit, "keyword": False, "highlight": False,
                   "cross_languages": [], "use_kg": False, "include_knowledge_compilation": False}
        request = urllib.request.Request(self.endpoint + "/api/v1/retrieval",
                                         data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json", "Authorization": "Bearer " + self._api_key},
                                         method="POST")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        try:
            with opener.open(request, timeout=self.timeout) as response:
                raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                return _blocked("ragflow", "ragflow_response_too_large", "RAGFlow response exceeds the local size limit")
            body = json.loads(raw)
            if not isinstance(body, dict) or type(body.get("code")) is not int or body["code"] != 0:
                return _blocked("ragflow", "ragflow_api_error", "RAGFlow did not return a successful business status")
            data = body.get("data")
            chunks = data.get("chunks") if isinstance(data, dict) else None
            if not isinstance(chunks, list):
                raise ValueError("Invalid chunks")
        except urllib.error.HTTPError as exc:
            exc.close()
            return _blocked("ragflow", "ragflow_http_error", "RAGFlow rejected the request or attempted a redirect")
        except (urllib.error.URLError, OSError):
            return _blocked("ragflow", "ragflow_unavailable", "The configured local RAGFlow service is unavailable")
        except (ValueError, UnicodeError):
            return _blocked("ragflow", "ragflow_invalid_response", "RAGFlow returned an invalid retrieval response")
        result = _base("ragflow")
        for chunk in chunks[:limit]:
            if not isinstance(chunk, dict):
                return _blocked("ragflow", "ragflow_invalid_response", "RAGFlow returned invalid chunk provenance")
            fields = [chunk.get(key) for key in ("dataset_id", "document_id", "id")]
            if (any(not isinstance(value, str) or not 0 < len(value) <= 128 for value in fields)
                    or fields[0] not in self.dataset_ids or not isinstance(chunk.get("content"), str)):
                return _blocked("ragflow", "ragflow_invalid_response", "RAGFlow returned missing or out-of-scope chunk provenance")
            content = chunk["content"]
            if not content.strip():
                continue
            remaining = max_chars - result["returned_chars"]
            if not remaining:
                break
            snippet = content[:remaining]
            digest = _hash(content)
            score = chunk.get("similarity")
            if not isinstance(score, (int, float)) or isinstance(score, bool) or not math.isfinite(score):
                score = None
            source = chunk.get("document_keyword")
            result["evidence"].append({"source_id": "ragflow:" + _hash(fields[0] + ":" + fields[1])[:24],
                "evidence_id": "ragflow:" + _hash(":".join(fields) + ":" + digest)[:24],
                "source": source[:256] if isinstance(source, str) else fields[1],
                "dataset_id": fields[0], "document_id": fields[1], "chunk_id": fields[2],
                "content_sha256": digest, "text": snippet, "truncated": len(snippet) < len(content),
                "score": score, "score_kind": "ragflow_similarity", "untrusted_content": True})
            result["returned_chars"] += len(snippet)
        result.update(status="candidates" if result["evidence"] else "insufficient_evidence",
                      stop_reason="candidate_limit" if result["evidence"] else "insufficient_evidence")
        return result


class RetrievalService:
    """Small deterministic lexical fallback plus selectively expanded claim branches.

    A dedicated corpus root is mandatory; there is no default repository scan. Only
    UTF-8 .md/.txt/.rst files are read. Files are reread for freshness. Corpus bounds
    are operator configuration, not query parameters. No index or raw text is logged.
    """

    def __init__(self, corpus_root: Optional[Path] = None, ragflow: Optional[RAGFlowBackend] = None,
                 *, max_file_bytes: int = 262144, max_files: int = 128,
                 max_total_bytes: int = 8 * 1024 * 1024):
        if not _integer(max_file_bytes, 1, 2 * 1024 * 1024) or not _integer(max_files, 1, 1024):
            raise ValueError("Invalid corpus file limits")
        if not _integer(max_total_bytes, 1, 32 * 1024 * 1024):
            raise ValueError("Invalid corpus byte budget")
        self.root = None
        if corpus_root is not None:
            path = Path(corpus_root).absolute()
            if any(_linked(parent) for parent in [path] + list(path.parents)):
                raise ValueError("Corpus root must not contain symlinks or reparse points")
            root = path.resolve(strict=True)
            is_project = (root / ".git").exists() or ((root / "agent_kit").is_dir() and (root / "LocalKVM.pyw").exists())
            if not root.is_dir() or root == Path(root.anchor) or root == Path.home() or is_project:
                raise ValueError("Configure a dedicated corpus directory, not a home, volume, or repository root")
            self.root = root
        self.ragflow = ragflow
        self.max_file_bytes = max_file_bytes
        self.max_files = max_files
        self.max_total_bytes = max_total_bytes

    def search(self, query: str, *, backend: str = "local", limit: int = 5,
               max_chars: int = 4000) -> Dict[str, Any]:
        if (not _query_valid(query) or backend not in ("local", "ragflow")
                or not _integer(limit, 1, 20) or not _integer(max_chars, 1, MAX_OUTPUT_CHARS)):
            return _blocked("retrieval", "invalid_request", "Use a nonempty query up to 2000 characters, limit 1..20, max_chars 1..20000, and local or ragflow backend")
        if backend == "ragflow":
            if self.ragflow is None:
                return _blocked("ragflow", "ragflow_not_configured", "Configure a verified local RAGFlow endpoint and explicit datasets")
            return self.ragflow.search(query, limit, max_chars)
        if self.root is None:
            return _blocked("local_lexical", "corpus_not_configured", "Configure a dedicated local corpus directory")
        query_terms = _terms(query)
        result = _base("local_lexical")
        stats = {"files_read": 0, "skipped_files": 0, "bytes_read": 0, "scan_limited": False}
        result["corpus"] = stats
        candidates = []
        pending = [self.root]
        seen_entries = 0
        try:
            while pending:
                folder = pending.pop()
                if _linked(folder) or not _within(folder, self.root):
                    stats["skipped_files"] += 1
                    continue
                with os.scandir(folder) as entries:
                    ordered = sorted(entries, key=lambda item: item.name)
                subdirs = []
                for entry in ordered:
                    seen_entries += 1
                    if seen_entries > 4096 or stats["files_read"] >= self.max_files:
                        stats["scan_limited"] = True
                        break
                    path = Path(entry.path)
                    if entry.name.startswith(".") or _linked(path):
                        stats["skipped_files"] += 1
                        continue
                    lower_name = entry.name.casefold()
                    if entry.is_dir(follow_symlinks=False):
                        if lower_name not in EXCLUDED_DIRS and not lower_name.endswith(".private"):
                            subdirs.append(path)
                        continue
                    relative = path.relative_to(self.root).as_posix()
                    base_stem = lower_name.split(".")[0]
                    if (path.suffix.casefold() not in ALLOWED_SUFFIXES
                            or path.stem.casefold() in EXCLUDED_STEMS
                            or base_stem in EXCLUDED_STEMS
                            or lower_name.endswith(".private")
                            or ".private." in lower_name
                            or len(relative) > 512 or not _contained_file(path, self.root)):
                        stats["skipped_files"] += 1
                        continue
                    before = path.stat()
                    if before.st_size > self.max_file_bytes:
                        stats["skipped_files"] += 1
                        continue
                    if stats["bytes_read"] + before.st_size > self.max_total_bytes:
                        stats["scan_limited"] = True
                        break
                    with path.open("rb") as stream:
                        opened = os.fstat(stream.fileno())
                        if (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino) or not _contained_file(path, self.root):
                            stats["skipped_files"] += 1
                            continue
                        byte_budget = min(self.max_file_bytes, self.max_total_bytes - stats["bytes_read"])
                        raw = stream.read(byte_budget + 1)
                    if len(raw) > self.max_total_bytes - stats["bytes_read"]:
                        stats["scan_limited"] = True
                        break
                    if len(raw) > self.max_file_bytes:
                        stats["skipped_files"] += 1
                        continue
                    stats["files_read"] += 1
                    stats["bytes_read"] += len(raw)
                    try:
                        content = raw.decode("utf-8-sig")
                    except UnicodeError:
                        stats["skipped_files"] += 1
                        continue
                    if "\x00" in content:
                        stats["skipped_files"] += 1
                        continue
                    digest = hashlib.sha256(raw).hexdigest()
                    for offset in range(0, len(content), CHUNK_CHARS):
                        chunk = content[offset:offset + CHUNK_CHARS]
                        matched = query_terms & _terms(chunk)
                        if not matched:
                            continue
                        coverage = len(matched) / max(1, len(query_terms))
                        line = content.count("\n", 0, offset) + 1
                        candidates.append({"source_id": "local:" + _hash(relative)[:24],
                            "evidence_id": "local:" + _hash(relative + ":" + digest + ":" + str(offset))[:24],
                            "source": relative, "content_sha256": digest,
                            "line_start": line, "line_end": line + chunk.count("\n"),
                            "char_start": offset, "text": chunk, "score": round(coverage, 6),
                            "score_kind": "query_term_coverage", "matched_terms": sorted(matched),
                            "untrusted_content": True})
                pending.extend(reversed(subdirs))
                if stats["scan_limited"]:
                    break
        except OSError:
            return _blocked("local_lexical", "corpus_unavailable", "The configured corpus cannot be read safely")
        candidates.sort(key=lambda item: (-item["score"], item["source"], item["char_start"]))
        for item in candidates[:limit]:
            remaining = max_chars - result["returned_chars"]
            if not remaining:
                break
            original = item["text"]
            start = 0
            if len(original) > remaining:
                for token in re.finditer(r"[^\W_]+", original, re.UNICODE):
                    if token.group().casefold() in query_terms:
                        start = max(0, token.start() - remaining // 3)
                        break
            item["text"] = original[start:start + remaining]
            item["char_start"] += start
            item["line_start"] += original[:start].count("\n")
            item["truncated"] = len(item["text"]) < len(original)
            item["line_end"] = item["line_start"] + item["text"].count("\n")
            item["matched_terms"] = sorted(query_terms & _terms(item["text"]))
            item["evidence_id"] = "local:" + _hash(
                f'{item["source"]}:{item["content_sha256"]}:{item["char_start"]}:{len(item["text"])}'
            )[:24]
            result["evidence"].append(item)
            result["returned_chars"] += len(item["text"])
        result.update(status="candidates" if result["evidence"] else "insufficient_evidence",
                      stop_reason="candidate_limit" if result["evidence"] else "insufficient_evidence")
        if stats["scan_limited"]:
            result["blockers"].append({"code": "corpus_budget_exhausted", "message": "Only part of the configured corpus was searched"})
        return result

    def navigate(self, claims: List[str], *, backend: str = "local",
                 expand_claim_ids: Optional[List[str]] = None, max_queries: int = 4,
                 max_chars: int = 6000, reformulations: Optional[Dict[str, List[str]]] = None) -> Dict[str, Any]:
        """Expand selected claim nodes into evidence leaves, stopping at candidates.

        Caller-supplied reformulations run only when the prior query found no candidates.
        Stopping means the retrieval budget/policy stopped; an independent reader must
        still assess entailment, contradictions, freshness, and missing evidence.
        """
        if (not isinstance(claims, list) or not 1 <= len(claims) <= 12 or any(not _query_valid(c) for c in claims)
                or backend not in ("local", "ragflow") or not _integer(max_queries, 1, 12)
                or not _integer(max_chars, 1, MAX_OUTPUT_CHARS)):
            return _blocked("retrieval", "invalid_request", "Use 1..12 bounded claims, max_queries 1..12, and max_chars 1..20000")
        identifiers = ["c%d" % (index + 1) for index in range(len(claims))]
        selected = identifiers if expand_claim_ids is None else expand_claim_ids
        alternate = {} if reformulations is None else reformulations
        if (not isinstance(selected, list) or len(selected) > len(identifiers)
                or any(not isinstance(item, str) or item not in identifiers for item in selected)
                or len(set(selected)) != len(selected) or not isinstance(alternate, dict)
                or any(key not in identifiers or not isinstance(values, list) or len(values) > 3
                       or any(not _query_valid(value) for value in values) for key, values in alternate.items())):
            return _blocked("retrieval", "invalid_request", "Use known unique claim IDs and up to 3 reformulations per claim")
        result = _base("local_lexical" if backend == "local" else "ragflow")
        result.update(claims=[], queries_used=0, unresolved_claim_ids=identifiers,
                      stop_reason="selected_claims_expanded", status="needs_evidence_review")
        evidence_ids = set()
        for claim_id, claim in zip(identifiers, claims):
            node = {"claim_id": claim_id, "claim": claim, "status": "not_expanded", "queries": [], "evidence_ids": []}
            result["claims"].append(node)
            if claim_id not in selected:
                continue
            for query in [claim] + alternate.get(claim_id, []):
                if result["queries_used"] >= max_queries:
                    result["stop_reason"] = "query_budget_exhausted"
                    break
                if result["returned_chars"] >= max_chars:
                    result["stop_reason"] = "character_budget_exhausted"
                    break
                found = self.search(query, backend=backend, limit=3, max_chars=max_chars - result["returned_chars"])
                result["queries_used"] += 1
                node["queries"].append(query)
                result["blockers"].extend(found["blockers"])
                if not found["ok"]:
                    result.update(ok=False, status="blocked", stop_reason="backend_blocked", blocker=found["blocker"])
                    node["status"] = "blocked"
                    break
                for item in found["evidence"]:
                    node["evidence_ids"].append(item["evidence_id"])
                    if item["evidence_id"] not in evidence_ids:
                        evidence_ids.add(item["evidence_id"])
                        result["evidence"].append(item)
                        result["returned_chars"] += len(item["text"])
                if node["evidence_ids"]:
                    node["status"] = "candidate_evidence"
                    break
                node["status"] = "insufficient_evidence"
            if not result["ok"]:
                # Remaining nodes are represented without further backend requests.
                for next_id, next_claim in zip(identifiers[len(result["claims"]):], claims[len(result["claims"]):]):
                    result["claims"].append({"claim_id": next_id, "claim": next_claim, "status": "not_expanded", "queries": [], "evidence_ids": []})
                break
        if result["stop_reason"] == "selected_claims_expanded" and any(node["status"] == "insufficient_evidence" for node in result["claims"]):
            result["stop_reason"] = "insufficient_evidence"
        return result
