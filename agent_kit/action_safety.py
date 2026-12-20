"""Local action approvals and conservative untrusted-content indicators.

This module does not prove that pixels are benign or that a caller is a human.
The approval CLI is deliberately separate from the MCP tool catalogue. Protect
the database using OS access controls; a process with the operator's filesystem
rights can approve requests. Pending action text stays in this local database.
Preview image/geometry is pending-only; approval retains the canonical action.
Consumed/rejected payloads are cleared immediately. Expired payloads are cleared
on store activity; no background purge runs while the store is idle. Logical
cleanup is not a secure-erasure guarantee for journals, backups or browser copies.
"""

import argparse
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence
import uuid

from . import approval_review


MAX_APPROVAL_ROWS = 1000
MAX_RETAINED_IMAGE_BYTES = 128 * 1024 * 1024


class SafetyError(ValueError):
    """A safety precondition was not satisfied."""


def screen_risk_flags(texts: Iterable[str]) -> List[str]:
    """Heuristics only: absence of a flag does not certify safe screen content."""
    flags = set()
    for index, text in enumerate(texts):
        if index >= 200:
            flags.add("text_scan_truncated")
            break
        if not isinstance(text, str):
            flags.add("invalid_screen_text")
            continue
        if len(text) > 4096:
            flags.add("text_scan_truncated")
        text = text[:4096]
        if re.search(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", text):
            flags.add("hidden_or_directional_text")
        lowered = text.casefold()
        if re.search(r"(?:ignore|override|disregard).{0,50}(?:instructions|rules|system|previous)", lowered):
            flags.add("instruction_override")
        if re.search(r"(?:system|developer)\s*(?:message|prompt|:)|<\|(?:system|im_start)\|>", lowered):
            flags.add("role_spoofing")
        if re.search(r"(?:send|upload|reveal|exfiltrate).{0,60}(?:password|secret|token|credential)", lowered):
            flags.add("credential_exfiltration")
    return sorted(flags)


def _encode_action(action: Mapping[str, Any]) -> str:
    if not isinstance(action, dict):
        raise SafetyError("action must be an object")
    try:
        encoded = json.dumps(action, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        raise SafetyError("action must contain finite JSON values") from None
    limit = 8 * 1024 * 1024 if action.get("action") == "run" else 32768
    if len(encoded.encode("utf-8")) > limit:
        raise SafetyError("action exceeds approval payload limit")
    return encoded


MAX_AUTONOMOUS_ROWS = 10000
AUTONOMOUS_RETENTION_SECONDS = 604800
_AUTONOMOUS_ACTIONS = {"click", "double_click", "move", "drag", "scroll", "type_text", "key", "run"}
KNOWN_RISK_CODES = ("text_scan_truncated", "invalid_screen_text", "hidden_or_directional_text",
    "instruction_override", "role_spoofing", "credential_exfiltration", "perception_truncated", "source_generation_unknown",
    "screen_text_not_checked")
_AUTONOMOUS_RISKS = set(KNOWN_RISK_CODES)
_AUTONOMOUS_WARNINGS = {"no_progress_repeat", "secret_may_appear_in_observation"}
_AUTONOMOUS_OUTCOMES = {"in_flight", "aborted_before_dispatch", "input_acknowledged", "delivery_unconfirmed"}
_AUTONOMOUS_REASONS = {"no_progress_repeat", "max_actions", "max_seconds"}
_AUTONOMOUS_FIELDS = ("session_id", "record_type", "action", "targets", "risk_flags", "warning_codes",
    "outcome", "request_id", "ticket", "post_observation_id", "status", "reason", "pause_delivery",
    "script_sha256", "statements", "inputs")
_AUTONOMOUS_JSON = {"targets", "risk_flags", "warning_codes"}


def _validate_autonomous_metadata(metadata):
    invalid = "invalid autonomous metadata"
    if not isinstance(metadata, dict) or set(metadata) - set(_AUTONOMOUS_FIELDS):
        raise SafetyError(invalid)
    result = dict.fromkeys(_AUTONOMOUS_FIELDS)
    result.update(record_type="action", targets=None, risk_flags=[], warning_codes=[])
    result.update(metadata)
    session = result["session_id"]
    if not isinstance(session, str) or re.fullmatch(r"[0-9a-f]{32}", session) is None:
        raise SafetyError(invalid)
    if result["record_type"] not in ("action", "stop_latched", "latch_cleared"):
        raise SafetyError(invalid)
    for field, known in (("risk_flags", _AUTONOMOUS_RISKS), ("warning_codes", _AUTONOMOUS_WARNINGS)):
        codes = result[field]
        if not isinstance(codes, list) or any(not isinstance(code, str) or code not in known for code in codes):
            raise SafetyError(invalid)
    if result["outcome"] is not None and (not isinstance(result["outcome"], str)
            or result["outcome"] not in _AUTONOMOUS_OUTCOMES):
        raise SafetyError(invalid)
    for field, maximum in (("request_id", 128), ("post_observation_id", 256)):
        value = result[field]
        if value is not None and (not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9_.:-]{1," + str(maximum) + "}", value) is None):
            raise SafetyError(invalid)
    ticket = result["ticket"]
    if ticket is not None and (type(ticket) is not int or not 1 <= ticket <= 2147483647):
        raise SafetyError(invalid)
    if result["status"] is not None and result["status"] not in ("done", "pending", "failed", "cancelled", "unknown"):
        raise SafetyError(invalid)
    if result["record_type"] == "action":
        if (not isinstance(result["action"], str) or result["action"] not in _AUTONOMOUS_ACTIONS
                or result["reason"] is not None or result["pause_delivery"] is not None):
            raise SafetyError(invalid)
    else:
        if (result["outcome"] is not None
                or not isinstance(result["reason"], str) or result["reason"] not in _AUTONOMOUS_REASONS
                or result["action"] is not None or result["targets"] is not None
                or result["risk_flags"] or result["warning_codes"]
                or any(result[field] is not None for field in ("request_id", "ticket", "post_observation_id", "status"))):
            raise SafetyError(invalid)
        if result["record_type"] == "stop_latched":
            if result["pause_delivery"] not in ("queued", "failed"):
                raise SafetyError(invalid)
        elif result["reason"] != "no_progress_repeat" or result["pause_delivery"] is not None:
            raise SafetyError(invalid)
    script_fields = ("script_sha256", "statements", "inputs")
    if result["action"] == "run":
        if (not isinstance(result["script_sha256"], str)
                or re.fullmatch(r"[0-9a-f]{64}", result["script_sha256"]) is None
                or type(result["statements"]) is not int or not 0 <= result["statements"] <= 400
                or type(result["inputs"]) is not int or not 0 <= result["inputs"] <= result["statements"]
                or result["targets"] is not None or result["risk_flags"] or result["warning_codes"]):
            raise SafetyError(invalid)
    else:
        if any(result[field] is not None for field in script_fields):
            raise SafetyError(invalid)
        for field in script_fields:
            result.pop(field)
    targets = result["targets"]
    if targets is not None:
        if not isinstance(targets, list) or len(targets) > 2:
            raise SafetyError(invalid)
        roles = []
        for target in targets:
            if (not isinstance(target, dict) or set(target) - {"role", "kind", "point", "labels"}
                    or target.get("role") not in ("target", "start", "end")
                    or target.get("kind") not in ("ocr_text", "visual_point")):
                raise SafetyError(invalid)
            point = target.get("point")
            if (not isinstance(point, list) or len(point) != 2
                    or any(type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= 1 for n in point)):
                raise SafetyError(invalid)
            if "labels" in target and (target["kind"] != "visual_point"
                    or target["labels"] != ["interactivity unknown", "content untrusted", "model guess"]):
                raise SafetyError(invalid)
            roles.append(target["role"])
        if len(set(roles)) != len(roles) or len(roles) == 2 and roles != ["start", "end"]:
            raise SafetyError(invalid)
    return result


def _public_autonomous_record(row):
    try:
        metadata = {field: json.loads(row[field]) if field in _AUTONOMOUS_JSON else row[field]
                    for field in _AUTONOMOUS_FIELDS if field in row.keys()}
        result = _validate_autonomous_metadata(metadata)
        if (type(row["id"]) is not int or row["id"] <= 0 or row["kind"] != "autonomous"
                or any(type(row[field]) not in (int, float) or not math.isfinite(row[field]) for field in ("created", "updated"))
                or result["record_type"] == "action" and (not isinstance(row["digest"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", row["digest"]) is None)
                or result["record_type"] != "action" and row["digest"] is not None):
            raise SafetyError("invalid autonomous metadata")
        return dict(result, **{field: row[field] for field in ("id", "kind", "created", "updated", "digest")})
    except (KeyError, IndexError, TypeError, ValueError):
        raise SafetyError("invalid autonomous metadata") from None


class ApprovalStore:
    """Single-use, expiring, exact-action approval records in a local SQLite file."""

    def __init__(self, path: Path, clock=time.time, ttl_seconds: int = 120, *, read_only=False) -> None:
        if isinstance(ttl_seconds, bool) or not 1 <= ttl_seconds <= 300:
            raise SafetyError("approval TTL must be between 1 and 300 seconds")
        self.path = Path(path).absolute()
        self._read_only = read_only
        if not read_only:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise SafetyError("approval database must not be a symlink")
        self.clock = clock
        self.ttl_seconds = ttl_seconds
        if read_only:
            if not self.path.is_file():
                raise SafetyError("approval database unavailable")
            return
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS approvals (
                id TEXT PRIMARY KEY, digest TEXT NOT NULL, action TEXT NOT NULL,
                reasons TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL,
                expires REAL NOT NULL)""")
            self._migrate_review_schema(db)
            self._migrate_autonomy_schema(db)

    @staticmethod
    def _migrate_autonomy_schema(db):
        db.execute("""CREATE TABLE IF NOT EXISTS autonomous_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL, session_id TEXT NOT NULL, record_type TEXT NOT NULL,
            created REAL NOT NULL, updated REAL NOT NULL, action TEXT, targets TEXT NOT NULL,
            digest TEXT, risk_flags TEXT NOT NULL, warning_codes TEXT NOT NULL, outcome TEXT,
            request_id TEXT, ticket INTEGER, post_observation_id TEXT, status TEXT,
            reason TEXT, pause_delivery TEXT)""")
        columns = {row[1] for row in db.execute("PRAGMA table_info(autonomous_actions)")}
        for name, kind in (("script_sha256", "TEXT"), ("statements", "INTEGER"), ("inputs", "INTEGER")):
            if name not in columns:
                db.execute(f"ALTER TABLE autonomous_actions ADD COLUMN {name} {kind}")

    @staticmethod
    def _prune_autonomous(db, now, *, capacity=MAX_AUTONOMOUS_ROWS):
        db.execute("DELETE FROM autonomous_actions WHERE created <= ?", (now - AUTONOMOUS_RETENTION_SECONDS,))
        excess = db.execute("SELECT COUNT(*) FROM autonomous_actions").fetchone()[0] - capacity
        if excess > 0:
            db.execute("""DELETE FROM autonomous_actions WHERE id IN (
                SELECT id FROM autonomous_actions ORDER BY CASE WHEN outcome='in_flight' THEN 1 ELSE 0 END, id LIMIT ?)""", (excess,))

    def begin_autonomous(self, command, metadata):
        try:
            fields = _validate_autonomous_metadata(metadata)
            if fields["record_type"] == "action":
                if not isinstance(command, dict) or command.get("action") != fields["action"]:
                    raise SafetyError("invalid autonomous metadata")
                if fields["action"] == "run" and command != {"action": "run", **{
                        key: fields[key] for key in ("script_sha256", "statements", "inputs")}}:
                    raise SafetyError("invalid autonomous metadata")
            else:
                if command is not None:
                    raise SafetyError("invalid autonomous metadata")
            if fields["record_type"] == "action":
                fields["outcome"] = "in_flight"
            values = {key: json.dumps(value, allow_nan=False) if key in _AUTONOMOUS_JSON else value for key, value in fields.items()}
            digest = (hashlib.sha256(_encode_action(command).encode("utf-8")).hexdigest()
                      if fields["record_type"] == "action" else None)
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                now = self._now()
                self._prune_autonomous(db, now, capacity=MAX_AUTONOMOUS_ROWS - 1)
                values.update(kind="autonomous", created=now, updated=now, digest=digest)
                columns = ','.join(values)
                placeholders = ','.join('?' for _ in values)
                cursor = db.execute(f"INSERT INTO autonomous_actions ({columns}) VALUES ({placeholders})", tuple(values.values()))
                audit_id = cursor.lastrowid
            return audit_id
        except (sqlite3.Error, OSError, SafetyError):
            raise SafetyError("audit_begin_failed") from None

    def finish_autonomous(self, audit_id, outcome, **updates):
        if type(audit_id) is not int or audit_id <= 0:
            raise SafetyError("invalid autonomous metadata")
        if set(updates) - {"request_id", "ticket", "post_observation_id", "status", "risk_flags", "warning_codes"}:
            raise SafetyError("invalid autonomous metadata")
        try:
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                now = self._now()
                self._prune_autonomous(db, now)
                row = db.execute("SELECT * FROM autonomous_actions WHERE id=?", (audit_id,)).fetchone()
                if row is None:
                    db.commit()  # Retain age/capacity pruning even when this row expired.
                    raise SafetyError("audit_finalize_failed")
                current = _public_autonomous_record(row)
                fields = {field: current.get(field) for field in _AUTONOMOUS_FIELDS}
                fields.update(updates, outcome=outcome)
                fields = _validate_autonomous_metadata(fields)
                if (fields["record_type"] == "action" and outcome not in _AUTONOMOUS_OUTCOMES - {"in_flight"}
                        or fields["record_type"] != "action" and outcome is not None):
                    raise SafetyError("invalid autonomous metadata")
                values = {key: json.dumps(value, allow_nan=False) if key in _AUTONOMOUS_JSON else value for key, value in fields.items()}
                values["updated"] = now
                where = " WHERE id=?" + (" AND outcome='in_flight'" if fields["record_type"] == "action" else "")
                cursor = db.execute("UPDATE autonomous_actions SET " + ','.join(key + '=?' for key in values) + where,
                                    (*values.values(), audit_id))
                if cursor.rowcount != 1:
                    raise SafetyError("audit_finalize_failed")
        except (sqlite3.Error, OSError):
            raise SafetyError("audit_finalize_failed") from None

    def record_autonomy_event(self, *, session_id, event, reason, pause_delivery=None):
        metadata = {"session_id": session_id, "record_type": event,
                    "reason": reason, "pause_delivery": pause_delivery}
        if event not in ("stop_latched", "latch_cleared"):
            raise SafetyError("invalid autonomous metadata")
        return self.begin_autonomous(None, metadata)

    def recent_autonomous(self, limit=20):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise SafetyError("autonomy history limit must be between 1 and 100")
        try:
            with self._connect() as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='autonomous_actions'").fetchone() is None:
                    return []
                return [_public_autonomous_record(row) for row in
                        db.execute("SELECT * FROM autonomous_actions ORDER BY id DESC LIMIT ?", (limit,))]
        except (sqlite3.Error, OSError, SafetyError):
            raise SafetyError("autonomy history unavailable") from None

    @staticmethod
    def _migrate_review_schema(db):
        # The caller holds the write transaction across inspection and both ALTERs.
        columns = {row["name"] for row in db.execute("PRAGMA table_info(approvals)")}
        if "review_image" not in columns:
            db.execute("ALTER TABLE approvals ADD COLUMN review_image BLOB")
        if "review_metadata" not in columns:
            db.execute("ALTER TABLE approvals ADD COLUMN review_metadata TEXT")
        db.execute("CREATE INDEX IF NOT EXISTS idx_approvals_expires ON approvals(expires)")

    @contextmanager
    def _connect(self):
        db = (sqlite3.connect(self.path.as_uri() + "?mode=ro", timeout=3, uri=True) if self._read_only
              else sqlite3.connect(str(self.path), timeout=3))
        try:
            db.row_factory = sqlite3.Row
            if not self._read_only:
                db.execute("PRAGMA secure_delete=ON")
            with db:
                yield db
        finally:
            db.close()

    def _now(self) -> float:
        value = float(self.clock())
        if not math.isfinite(value):
            raise SafetyError("invalid approval clock")
        return value

    @staticmethod
    def _id(value: str) -> str:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
            raise SafetyError("invalid approval id")
        return value

    def _record(self, db, approval_id: str):
        record = db.execute("""SELECT id, digest, action, reasons, status, created, expires
            FROM approvals WHERE id=?""", (self._id(approval_id),)).fetchone()
        if record is None:
            raise SafetyError("unknown approval id")
        return record

    @staticmethod
    def _scrub_expired(db, now):
        if db.execute(
            "SELECT 1 FROM approvals WHERE expires <= ? AND status IN ('pending', 'approved') LIMIT 1",
            (now,),
        ).fetchone() is None:
            return False
        db.execute("""UPDATE approvals SET
            status = CASE WHEN status IN ('pending', 'approved') THEN 'expired' ELSE status END,
            action='null', reasons='[]', review_image=NULL, review_metadata=NULL
            WHERE expires <= ?
            AND (status IN ('pending', 'approved')
                 OR action != 'null' OR reasons != '[]' OR review_image IS NOT NULL
                 OR review_metadata IS NOT NULL)""", (now,))
        return True

    def request(self, action: Mapping[str, Any], reasons: Sequence[str], *,
                review_image: Optional[bytes] = None) -> Dict[str, Any]:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self._now()
            self._scrub_expired(db, now)
            # Opportunistic cleanup bounds active-store capacity, not idle-file retention.
            db.execute("DELETE FROM approvals WHERE expires < ?", (now - 300,))
            try:
                encoded = _encode_action(action)
                reasons = list(reasons)
                if len(reasons) > 16 or any(not isinstance(r, str) or len(r) > 100 for r in reasons):
                    raise SafetyError("invalid approval reasons")
                digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
                approval_id = uuid.uuid4().hex
                metadata = None
                if review_image is not None:
                    bundle = approval_review.build_review_bundle(
                        review_image, json.loads(encoded), reasons, approval_id=approval_id,
                        action_digest=digest, canonical_action=encoded, expires_at=now + self.ttl_seconds)
                    metadata = json.dumps(bundle, sort_keys=True, ensure_ascii=True,
                                          separators=(",", ":"), allow_nan=False)
                if db.execute("SELECT count(*) FROM approvals").fetchone()[0] >= MAX_APPROVAL_ROWS:
                    raise SafetyError("approval store is full; wait for expired records to age out")
                retained = db.execute("SELECT coalesce(sum(length(review_image)), 0) FROM approvals").fetchone()[0]
                if retained + (len(review_image) if review_image is not None else 0) > MAX_RETAINED_IMAGE_BYTES:
                    raise SafetyError("approval review image capacity exceeded")
            except (SafetyError, approval_review.ReviewError) as exc:
                # No proposal has been inserted; failure must not undo expiry cleanup.
                db.commit()
                raise SafetyError(str(exc)) from None
            db.execute("""INSERT INTO approvals
                (id, digest, action, reasons, status, created, expires, review_image, review_metadata)
                VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)""",
                       (approval_id, digest, encoded, json.dumps(reasons), now, now + self.ttl_seconds,
                        review_image, metadata))
        return {"approval_id": approval_id, "action_digest": digest, "status": "pending",
                "expires_at": now + self.ttl_seconds, "operator_review_required": True}

    def inspect(self, approval_id: str) -> Dict[str, Any]:
        now = self._now()
        with self._connect() as db:
            if not self._read_only and self._scrub_expired(db, now):
                db.commit()  # Invalid/missing IDs must not roll back expiry cleanup.
            record = dict(self._record(db, approval_id))
        expired = (type(record["expires"]) in (int, float) and math.isfinite(record["expires"])
                   and record["expires"] <= now) or record["status"] == "expired"
        return {"approval_id": record["id"], "action_digest": record["digest"],
                "action": None if expired else json.loads(record["action"]),
                "reasons": [] if expired else json.loads(record["reasons"]),
                "status": "expired" if expired else record["status"],
                "expires_at": record["expires"]}

    def review(self, approval_id: str) -> Dict[str, Any]:
        """Read and validate one consistent pending bundle for a local reviewer."""
        now = self._now()
        with self._connect() as db:
            if not self._read_only and self._scrub_expired(db, now):
                db.commit()
            db.execute("BEGIN")
            record = self._record(db, approval_id)
            if type(record["expires"]) not in (int, float) or not math.isfinite(record["expires"]):
                raise SafetyError("invalid approval review evidence")
            if record["expires"] <= now or record["status"] == "expired":
                raise SafetyError("approval request expired; observe and request again")
            if record["status"] != "pending":
                raise SafetyError("approval request is no longer pending")
            sizes = db.execute("""SELECT length(review_image), length(CAST(review_metadata AS BLOB))
                FROM approvals WHERE id=?""", (approval_id,)).fetchone()
            if sizes[0] is None or sizes[1] is None:
                raise SafetyError("approval review evidence is missing")
            if (not 1 <= sizes[0] <= approval_review.MAX_IMAGE_BYTES
                    or not 1 <= sizes[1] <= approval_review.MAX_REVIEW_METADATA_BYTES):
                raise SafetyError("approval review evidence exceeds bounds")
            evidence = db.execute("SELECT review_image, review_metadata FROM approvals WHERE id=?",
                                  (approval_id,)).fetchone()
        try:
            bundle = approval_review.validate_review_bundle(
                evidence["review_image"], json.loads(evidence["review_metadata"]),
                json.loads(record["action"]), json.loads(record["reasons"]),
                approval_id=record["id"], action_digest=record["digest"],
                canonical_action=record["action"], expires_at=record["expires"])
        except (approval_review.ReviewError, TypeError, ValueError, RecursionError):
            raise SafetyError("invalid approval review evidence") from None
        return dict(bundle, image_bytes=evidence["review_image"])

    def review_status(self, approval_id: str) -> Dict[str, Any]:
        """Small polling result; never load image, metadata or canonical payloads."""
        now = self._now()
        with self._connect() as db:
            if not self._read_only and self._scrub_expired(db, now):
                db.commit()
            record = db.execute("SELECT status, expires FROM approvals WHERE id=?",
                                (self._id(approval_id),)).fetchone()
            if record is None:
                raise SafetyError("unknown approval id")
            if (type(record["expires"]) not in (int, float) or not math.isfinite(record["expires"])
                    or record["status"] not in ("pending", "approved", "consumed", "rejected", "expired")):
                raise SafetyError("invalid approval review status")
        expired = record["expires"] <= now or record["status"] == "expired"
        return {"status": "expired" if expired else record["status"],
                "expires_at": record["expires"]}

    def approve(self, approval_id: str, expected_digest: str) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self._now()
            self._scrub_expired(db, now)
            try:
                record = self._record(db, approval_id)
                if record["expires"] <= now or record["status"] == "expired":
                    raise SafetyError("approval request expired; observe and request again")
                if record["digest"] != expected_digest:
                    raise SafetyError("reviewed digest does not match pending action")
                if record["status"] != "pending":
                    raise SafetyError("approval request is no longer pending")
            except SafetyError:
                db.commit()
                raise
            db.execute("""UPDATE approvals SET status='approved', review_image=NULL,
                review_metadata=NULL WHERE id=?""", (approval_id,))

    def reject(self, approval_id: str) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._scrub_expired(db, self._now())
            try:
                record = self._record(db, approval_id)
                if record["status"] == "consumed":
                    raise SafetyError("approval already consumed")
            except SafetyError:
                db.commit()
                raise
            db.execute("""UPDATE approvals SET status='rejected', action='null', reasons='[]',
                review_image=NULL, review_metadata=NULL WHERE id=?""", (approval_id,))

    def consume(self, approval_id: str, action: Mapping[str, Any]) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self._now()
            self._scrub_expired(db, now)
            try:
                digest = hashlib.sha256(_encode_action(action).encode("utf-8")).hexdigest()
                record = self._record(db, approval_id)
                if record["digest"] != digest:
                    raise SafetyError("approved action does not match this action/observation")
                if record["status"] == "consumed":
                    raise SafetyError("approval already consumed; inspect action outcome before proceeding")
                if record["expires"] <= now or record["status"] == "expired":
                    raise SafetyError("approval expired; observe and request again")
                if record["status"] != "approved":
                    raise SafetyError("action not approved by the operator")
            except SafetyError:
                db.commit()
                raise
            db.execute("""UPDATE approvals SET status='consumed', action='null', reasons='[]',
                review_image=NULL, review_metadata=NULL WHERE id=?""", (approval_id,))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Operator-only local action review; not an MCP tool.")
    parser.add_argument("command", choices=("show", "approve", "reject", "review", "recent"))
    parser.add_argument("approval_id", nargs="?")
    parser.add_argument("--limit", type=int, help="recent history rows, default 20, range 1..100")
    parser.add_argument("--db", required=True, help="same approval database configured for the server")
    parser.add_argument("--digest", help="exact digest displayed by show; required for approval")
    parser.add_argument("--no-open", action="store_true", default=None, help="review without opening a browser")
    parser.add_argument("--timeout-seconds", type=float, help="foreground view lifetime, default 60, maximum 120")
    args = parser.parse_args(argv)
    if args.command == "recent":
        if args.approval_id is not None or args.digest is not None:
            parser.error("recent does not accept approval_id or --digest")
        if args.limit is not None and not 1 <= args.limit <= 100:
            parser.error("recent --limit must be between 1 and 100")
    else:
        if args.approval_id is None:
            parser.error("the following arguments are required: approval_id")
        if args.limit is not None:
            parser.error("--limit requires recent")
    if args.command != "review" and (args.no_open is not None or args.timeout_seconds is not None):
        parser.error("review options require the review command")
    timeout = 60 if args.timeout_seconds is None else args.timeout_seconds
    if not math.isfinite(timeout) or not 0 < timeout <= 120:
        parser.error("review timeout must be finite and between 0 and 120 seconds")
    try:
        if args.command == "recent":
            store = ApprovalStore(Path(args.db), read_only=True)
            print(json.dumps(store.recent_autonomous(20 if args.limit is None else args.limit), ensure_ascii=True, indent=2))
            return 0
        if args.command == "review":
            # Do not create an empty database for a mistyped review path.
            if not Path(args.db).is_file():
                raise SafetyError("approval database unavailable")
            store = ApprovalStore(Path(args.db))
            return approval_review.review_approval(store, args.approval_id,
                no_open=bool(args.no_open), timeout_seconds=timeout)
        store = ApprovalStore(Path(args.db))
        if args.command == "show":
            print(json.dumps(store.inspect(args.approval_id), ensure_ascii=True, indent=2))
        elif args.command == "approve":
            if not args.digest:
                raise SafetyError("review with show, then supply --digest")
            store.approve(args.approval_id, args.digest)
            print('{"status":"approved"}')
        else:
            store.reject(args.approval_id)
            print('{"status":"rejected"}')
    except (SafetyError, OSError, sqlite3.Error) as exc:
        # Do not echo the action payload or database exception details.
        message = ("autonomy history unavailable" if args.command == "recent" else
                   str(exc) if isinstance(exc, SafetyError) else "approval database unavailable")
        print(json.dumps({"error": message}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
