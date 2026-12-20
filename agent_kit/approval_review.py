"""Bounded, immutable approval evidence validation; no capture or client imports.

Source bytes are never rewritten. Integrity checks detect inconsistent records,
not a process with permission to rewrite every field of the approval database.
"""
import hashlib
import io
import json
import math
import re
import struct
from datetime import datetime, timezone
import os
from pathlib import Path
import stat
import time
import uuid

from . import overlay_review


# Match the perception limits without importing its capture/client dependencies.
MAX_IMAGE_BYTES = 24 * 1024 * 1024
MAX_IMAGE_DIMENSION = 8192
MAX_IMAGE_PIXELS = 16_777_216
MAX_REVIEW_METADATA_BYTES = 64 * 1024


class ReviewError(ValueError):
    """Review evidence is missing, inconsistent or outside its bounded contract."""


def render_review_html(image_bytes, overlay_geometry, texts):
    """Pure adapter from a validated stored bundle to the reviewed MIT renderer."""
    overlays, centers = [], []
    labels = [
        "Private screenshot; pending state at generation time; not a live status view.",
        "Decide with the local CLI in a separate terminal. Browser copies may remain."]
    for target in overlay_geometry['targets']:
        label = f"{target['role']} mark {target['id']}: content untrusted; interactivity unknown"
        if target['kind'] == 'visual_point':
            center = tuple(n + .5 for n in target['point'])
            overlays.append(overlay_review.Point(*center, label=label, style='model_guess'))
        else:
            x0, y0, x1, y1 = target['bbox']
            center = ((x0 + x1) / 2, (y0 + y1) / 2)
            overlays.append(overlay_review.Box(x0, y0, x1, y1, label=label))
        centers.append(center)
    if overlay_geometry['drag']:
        if centers[0] == centers[1]:
            labels.append('Drag start and end are coincident; no directional arrow.')
        else:
            overlays.append(overlay_review.Drag(*centers[0], *centers[1], label='start to end'))
    if not centers:
        labels.append('No pointer target for this action')
    # Split without truncation to respect the generic renderer's per-text limit.
    # The bounded canonical action already includes template/reference metadata.
    for name, value in (('Action', texts['action']),
                        ('Untrusted target metadata', json.dumps(texts['targets'], ensure_ascii=False,
                                                               sort_keys=True))):
        text = name + ': ' + value
        labels.extend(text[i:i + 4000] for i in range(0, len(text), 4000))
    return overlay_review.render_review_html(
        image_bytes, overlay_geometry['mime'], overlay_geometry['width'], overlay_geometry['height'],
        overlays, {
            'summary': 'content untrusted; interactivity unknown. This contains a private screenshot.',
            'risk_reasons': texts['reasons'],
            'digest': (f"Approval ID: {texts['approval_id']}\nAction digest: {texts['action_digest']}"
                       f"\nSource SHA-256: {texts['source_sha256']}"),
            'expires': datetime.fromtimestamp(texts['expires_at'], timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC'),
            'labels': labels})


def _header_dimensions(image_bytes, mime):
    """Parse PNG IHDR or JPEG SOF dimensions before Pillow touches the bytes."""
    if mime == "image/png":
        if (len(image_bytes) < 24
                or image_bytes[:8] != b"\x89PNG\r\n\x1a\n"
                or image_bytes[8:12] != b"\x00\x00\x00\x0d"
                or image_bytes[12:16] != b"IHDR"):
            return None
        return struct.unpack(">II", image_bytes[16:24])
    if mime == "image/jpeg":
        if len(image_bytes) < 4 or image_bytes[:2] != b"\xff\xd8":
            return None
        pos = 2
        total = len(image_bytes)
        sof_markers = {0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7,
                       0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf}
        while pos < total:
            if image_bytes[pos] != 0xff:
                return None
            while pos < total and image_bytes[pos] == 0xff:
                pos += 1
            if pos >= total:
                return None
            marker = image_bytes[pos]
            pos += 1
            if marker in (0x00, 0xd9, 0xda):
                return None
            if marker in (0x01, 0xd8) or 0xd0 <= marker <= 0xd7:
                continue
            if pos + 2 > total:
                return None
            length = struct.unpack(">H", image_bytes[pos:pos + 2])[0]
            if length < 2 or pos + length > total:
                return None
            if marker in sof_markers:
                if length < 7:
                    return None
                height, width = struct.unpack(">HH", image_bytes[pos + 3:pos + 7])
                return width, height
            pos += length
        return None
    return None


def _validate_review_image(image_bytes, frame):
    if not isinstance(image_bytes, bytes) or not 1 <= len(image_bytes) <= MAX_IMAGE_BYTES:
        raise ReviewError("review image exceeds bounds or is missing")
    if not isinstance(frame, dict):
        raise ReviewError("invalid review frame")
    size = frame.get("image_size")
    screen = frame.get("screen_size")
    roi = frame.get("roi")
    if (not isinstance(size, list) or len(size) != 2
            or any(type(n) is not int or not 1 <= n <= MAX_IMAGE_DIMENSION for n in size)
            or size[0] * size[1] > MAX_IMAGE_PIXELS
            or not isinstance(screen, list) or len(screen) != 2
            or any(type(n) is not int or n <= 0 for n in screen)
            or not isinstance(roi, list) or len(roi) != 4
            or any(type(n) is not int or n < 0 for n in roi)
            or min(roi[2:]) <= 0 or roi[0] + roi[2] > screen[0] or roi[1] + roi[3] > screen[1]
            or frame.get("mime") not in ("image/png", "image/jpeg")):
        raise ReviewError("invalid review frame")

    dims = _header_dimensions(image_bytes, frame["mime"])
    if dims is None:
        raise ReviewError("invalid review image")
    width, height = dims
    if (not 1 <= width <= MAX_IMAGE_DIMENSION
            or not 1 <= height <= MAX_IMAGE_DIMENSION
            or width * height > MAX_IMAGE_PIXELS):
        raise ReviewError("invalid review image")
    if [width, height] != size:
        raise ReviewError("review image does not match its frame")

    # Pillow remains optional for legacy text-only store callers.
    from PIL import Image

    try:
        with Image.open(io.BytesIO(image_bytes), formats=["PNG", "JPEG"]) as image:
            if (list(image.size) != size
                    or Image.MIME.get(image.format) != frame["mime"]):
                raise ReviewError("review image does not match its frame")
            image.verify()
        with Image.open(io.BytesIO(image_bytes), formats=["PNG", "JPEG"]) as image:
            image.load()
    except ReviewError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ReviewError("invalid review image") from None


def _validate_overlay(command, frame):
    width, height = frame["image_size"]
    targets = command.get("target_review", {})
    kind = command.get("action")
    if kind not in {"click", "double_click", "move", "drag", "scroll", "type_text", "key"}:
        raise ReviewError("invalid review action")
    fields = {"mark_id"} if kind in {"click", "double_click", "move", "drag"} else set()
    if kind == "drag":
        fields.add("to_mark_id")
    if kind == "scroll" and "mark_id" in command:
        fields.add("mark_id")
    if (not isinstance(targets, dict) or set(targets) != fields
            or {field for field in ("mark_id", "to_mark_id") if field in command} != fields):
        raise ReviewError("review targets do not match the action")
    overlay = []
    for field in ("mark_id", "to_mark_id"):
        if field not in fields:
            continue
        mark = targets[field]
        if (not isinstance(mark, dict) or type(mark.get("id")) is not int or mark["id"] <= 0
                or type(command[field]) is not int or mark["id"] != command[field]):
            raise ReviewError("invalid review target")
        target = {"id": mark["id"], "kind": mark.get("kind"),
                  "role": ("start" if field == "mark_id" else "end") if kind == "drag" else "target"}
        if mark.get("kind") == "ocr_text":
            box = mark.get("bbox")
            if (not isinstance(box, list) or len(box) != 4
                    or any(type(n) not in (int, float) or not math.isfinite(n) for n in box)
                    or not 0 <= box[0] < box[2] <= width or not 0 <= box[1] < box[3] <= height
                    or "point" in mark):
                raise ReviewError("invalid review box")
            target["bbox"] = list(box)
        elif mark.get("kind") == "visual_point":
            point = mark.get("point")
            if (not isinstance(point, list) or len(point) != 2
                    or any(type(n) is not int for n in point)
                    or not 0 <= point[0] < width or not 0 <= point[1] < height or "bbox" in mark):
                raise ReviewError("invalid review point")
            target["point"] = list(point)
        else:
            raise ReviewError("invalid review target kind")
        overlay.append(target)
    return {"width": width, "height": height, "mime": frame["mime"],
            "targets": overlay, "drag": kind == "drag"}


def build_review_bundle(image_bytes, command, reasons, *, approval_id, action_digest,
                        canonical_action, expires_at):
    """Derive bounded metadata from the exact canonical proposal and source bytes."""
    try:
        if (not isinstance(command, dict) or not isinstance(canonical_action, str)
                or len(canonical_action.encode("utf-8")) > 32768
                or not isinstance(approval_id, str) or not re.fullmatch(r"[0-9a-f]{32}", approval_id)
                or type(expires_at) not in (int, float) or not math.isfinite(expires_at)
                or not isinstance(reasons, (list, tuple)) or len(reasons) > 16
                or any(not isinstance(reason, str) or len(reason) > 100 for reason in reasons)):
            raise ReviewError("invalid review links")
        encoded = json.dumps(command, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        if (encoded != canonical_action
                or hashlib.sha256(encoded.encode("utf-8")).hexdigest() != action_digest):
            raise ReviewError("review action digest mismatch")
        frame = command.get("review_frame")
        _validate_review_image(image_bytes, frame)
        source_digest = hashlib.sha256(image_bytes).hexdigest()
        if command.get("source_sha256") != source_digest:
            raise ReviewError("review source digest mismatch")
        bundle = {
            "version": 1, "overlay_geometry": _validate_overlay(command, frame),
            "texts": {"approval_id": approval_id, "action_digest": action_digest,
                      "source_sha256": source_digest, "expires_at": expires_at,
                      "action": canonical_action, "targets": command.get("target_review", {}),
                      "reasons": list(reasons)}}
        metadata = json.dumps(bundle, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        if len(metadata.encode("utf-8")) > MAX_REVIEW_METADATA_BYTES:
            raise ReviewError("review metadata exceeds bounds")
        return json.loads(metadata)
    except ReviewError:
        raise
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise ReviewError("invalid review bundle") from None


def validate_review_bundle(image_bytes, bundle, command, reasons, *, approval_id,
                           action_digest, canonical_action, expires_at):
    """Rebuild and compare every link/projection, including JSON scalar types."""
    try:
        encoded = json.dumps(bundle, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        if len(encoded.encode("utf-8")) > MAX_REVIEW_METADATA_BYTES:
            raise ReviewError("review metadata exceeds bounds")
        expected = build_review_bundle(
            image_bytes, command, reasons, approval_id=approval_id, action_digest=action_digest,
            canonical_action=canonical_action, expires_at=expires_at)
        if encoded != json.dumps(expected, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False):
            raise ReviewError("review bundle does not match the approval")
        return expected
    except ReviewError:
        raise
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise ReviewError("invalid review bundle") from None


def _verify_dacl_sddl(actual_sddl, expected_sid, is_dir):
    """Verify a Windows DACL SDDL string allows only SYSTEM and the owner with protection."""
    if not isinstance(actual_sddl, str) or not actual_sddl.startswith('D:'):
        return False
    body = actual_sddl[2:]
    first_ace = body.find('(')
    if first_ace < 0:
        return False
    flags = body[:first_ace]
    aces_text = body[first_ace:]
    if 'P' not in flags or not re.fullmatch(r'(?:P|AI|AR)+', flags):
        return False
    if not re.fullmatch(r'(?:\([^()]+\))+', aces_text):
        return False
    expected_trustee = 'SY' if expected_sid == 'S-1-5-18' else expected_sid
    expected_trustees = {'SY', expected_trustee}
    seen_trustees = set()
    for ace in re.findall(r'\(([^()]+)\)', aces_text):
        fields = ace.split(';')
        if len(fields) != 6:
            return False
        ace_type, ace_flags, rights, obj_guid, inherit_guid, trustee = fields
        if ace_type != 'A' or rights.upper() not in ('FA', '0X1F01FF') or obj_guid or inherit_guid:
            return False
        if len(ace_flags) % 2 != 0:
            return False
        flag_tokens = [ace_flags[i:i + 2] for i in range(0, len(ace_flags), 2)]
        if len(flag_tokens) != len(set(flag_tokens)):
            return False
        expected_flags = {'OI', 'CI'} if is_dir else set()
        if set(flag_tokens) != expected_flags:
            return False
        norm_trustee = 'SY' if trustee == 'S-1-5-18' else trustee
        if norm_trustee in seen_trustees:
            return False
        seen_trustees.add(norm_trustee)
    return seen_trustees == expected_trustees


def _restrict_review_permissions(path, *, platform=os.name):
    """Establish and verify owner-only access; never access a credential store."""
    try:
        if platform != 'nt':
            if path.stat().st_uid != os.getuid():
                raise OSError()
            mode = 0o700 if path.is_dir() else 0o600
            os.chmod(path, mode)
            if stat.S_IMODE(path.stat().st_mode) != mode:
                raise OSError()
            return
        import ctypes
        from ctypes import wintypes as w

        advapi = ctypes.WinDLL('advapi32', use_last_error=True)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        # Explicit pointer/handle signatures are required on 64-bit Windows.
        signatures = {
            'OpenProcessToken': ([w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)], w.BOOL),
            'GetTokenInformation': ([w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)], w.BOOL),
            'ConvertSidToStringSidW': ([w.LPVOID, ctypes.POINTER(w.LPWSTR)], w.BOOL),
            'ConvertStringSecurityDescriptorToSecurityDescriptorW': (
                [w.LPCWSTR, w.DWORD, ctypes.POINTER(w.LPVOID), ctypes.POINTER(w.DWORD)], w.BOOL),
            'GetFileSecurityW': ([w.LPCWSTR, w.DWORD, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)], w.BOOL),
            'GetSecurityDescriptorOwner': ([w.LPVOID, ctypes.POINTER(w.LPVOID), ctypes.POINTER(w.BOOL)], w.BOOL),
            'EqualSid': ([w.LPVOID, w.LPVOID], w.BOOL),
            'SetFileSecurityW': ([w.LPCWSTR, w.DWORD, w.LPVOID], w.BOOL),
            'ConvertSecurityDescriptorToStringSecurityDescriptorW': (
                [w.LPVOID, w.DWORD, w.DWORD, ctypes.POINTER(w.LPWSTR), ctypes.POINTER(w.DWORD)], w.BOOL)}
        for name, (args, result) in signatures.items():
            function = getattr(advapi, name)
            function.argtypes, function.restype = args, result
        kernel.GetCurrentProcess.restype = w.HANDLE
        kernel.CloseHandle.argtypes = [w.HANDLE]
        kernel.LocalFree.argtypes, kernel.LocalFree.restype = [w.LPVOID], w.LPVOID
        token, sid_text, descriptor = w.HANDLE(), w.LPWSTR(), w.LPVOID()
        expected_text, actual_text = w.LPWSTR(), w.LPWSTR()
        try:
            if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):
                raise OSError()
            needed = w.DWORD()
            advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))  # TokenUser, not credentials.
            user = ctypes.create_string_buffer(needed.value)
            if not advapi.GetTokenInformation(token, 1, user, len(user), ctypes.byref(needed)):
                raise OSError()
            sid = ctypes.cast(user, ctypes.POINTER(w.LPVOID))[0]
            if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(sid_text)):
                raise OSError()
            # Refuse unowned artifacts before changing any DACL.
            advapi.GetFileSecurityW(str(path), 1, None, 0, ctypes.byref(needed))
            owner_buffer = ctypes.create_string_buffer(needed.value)
            owner, defaulted = w.LPVOID(), w.BOOL()
            if (not advapi.GetFileSecurityW(str(path), 1, owner_buffer, len(owner_buffer), ctypes.byref(needed))
                    or not advapi.GetSecurityDescriptorOwner(owner_buffer, ctypes.byref(owner), ctypes.byref(defaulted))
                    or not advapi.EqualSid(sid, owner)):
                raise OSError()
            is_dir = path.is_dir()
            inheritance = 'OICI' if is_dir else ''
            sid_value = sid_text.value
            if sid_value in ('SY', 'S-1-5-18'):
                sddl = f'D:P(A;{inheritance};FA;;;SY)'
            else:
                sddl = f'D:P(A;{inheritance};FA;;;SY)(A;{inheritance};FA;;;{sid_value})'
            if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None):
                raise OSError()
            # Windows can render the same SID as an SDDL alias (for example LA).
            # Format the trusted expected descriptor with the same API as the actual one.
            expected_owner = sid_value
            if sid_value not in ('SY', 'S-1-5-18'):
                if not advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                        descriptor, 1, 4, ctypes.byref(expected_text), None):
                    raise OSError()
                trustees = set(re.findall(r';;;([^;()]+)\)', expected_text.value))
                trustees.difference_update(('SY', 'S-1-5-18'))
                if len(trustees) != 1:
                    raise OSError()
                expected_owner = trustees.pop()
            if not advapi.SetFileSecurityW(str(path), 4, descriptor):
                raise OSError()
            advapi.GetFileSecurityW(str(path), 4, None, 0, ctypes.byref(needed))
            actual = ctypes.create_string_buffer(needed.value)
            if (not advapi.GetFileSecurityW(str(path), 4, actual, len(actual), ctypes.byref(needed))
                    or not advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                        actual, 1, 4, ctypes.byref(actual_text), None)
                    or not _verify_dacl_sddl(actual_text.value, expected_owner, is_dir)):
                raise OSError()
        finally:
            for pointer in (sid_text, descriptor, expected_text, actual_text):
                if pointer:
                    kernel.LocalFree(ctypes.cast(pointer, w.LPVOID))
            if token:
                kernel.CloseHandle(token)
    except Exception:
        raise ReviewError('cannot establish private permissions') from None


def _normalize_review_path(path):
    """Normalize spelling without resolving filesystem links or subst drives."""
    try:
        path = Path(os.path.normpath(os.path.abspath(path)))
        # Non-short-name paths need no Windows API access. GetLongPathNameW
        # expands aliases but does not resolve a junction to its destination.
        if os.name == 'nt' and '~' in str(path):
            import ctypes
            from ctypes import wintypes as w
            function = ctypes.WinDLL('kernel32', use_last_error=True).GetLongPathNameW
            function.argtypes, function.restype = [w.LPCWSTR, w.LPWSTR, w.DWORD], w.DWORD
            size = function(str(path), None, 0)
            if not size:
                raise OSError()
            buffer = ctypes.create_unicode_buffer(size)
            written = function(str(path), buffer, size)
            if not 0 < written < size:
                raise OSError()
            path = Path(os.path.normpath(buffer.value))
        return path
    except Exception:
        raise ReviewError('Review directory path could not be normalized.') from None


def _private_review_directory(database_path, wall_now):
    """Create an unpredictable child only after validating the complete path."""
    parent = _normalize_review_path(Path(database_path).absolute().parent)
    root = parent / '.approval-reviews'
    for path in (root, *root.parents):
        if (path.is_symlink() or path.is_junction()
                or path.exists() and getattr(path.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ReviewError('Review directory path contains a link or reparse point.')
    root.mkdir(mode=0o700, exist_ok=True)
    _restrict_review_permissions(root)
    _prune_stale_reviews(root, wall_now)
    directory = root / f'review-{uuid.uuid4().hex}-{int(wall_now)}'
    directory.mkdir(mode=0o700)
    try:
        _restrict_review_permissions(directory)
    except Exception:
        directory.rmdir()
        raise
    return directory


def _cleanup_review_directory(directory, *, stale=False):
    """Delete only the recognized owned HTML and its empty, non-link directory."""
    directory = _normalize_review_path(directory)
    for ancestor in (directory, *directory.parents):
        if (ancestor.is_symlink() or ancestor.is_junction()
                or getattr(ancestor.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ReviewError('unsafe review cleanup path')
    if directory.parent.name != '.approval-reviews' or not re.fullmatch(r'review-[0-9a-f]{32}-[0-9]+', directory.name):
        raise ReviewError('unrecognized review directory')
    artifact = next((p for p in directory.iterdir() if p.name == 'review.html'), None)
    if artifact is not None and (artifact.is_symlink() or artifact.is_junction() or not artifact.is_file()
            or artifact.stat().st_nlink != 1
            or getattr(artifact.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ReviewError('unrecognized review artifact')
    handle = None
    try:
        if stale and artifact is not None:
            # A live foreground view holds the same OS lock. Never remove it,
            # even if wall time jumps forward beyond the filename timestamp.
            try:
                handle = artifact.open('r+b')
                if os.name == 'nt':
                    import msvcrt
                    handle.seek(64 * 1024 * 1024)  # Beyond EOF; browser reads remain unblocked.
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise ReviewError('review artifact is active or inaccessible') from None
            _restrict_review_permissions(directory)
            _restrict_review_permissions(artifact)
        if handle:
            handle.close()
            handle = None
        try:
            if artifact is not None:
                artifact.unlink()
            # Unknown entries are never removed; rmdir reports what remains
            # after the sensitive, independently validated HTML is deleted.
            directory.rmdir()
        except OSError:
            error = ReviewError('review cleanup failed')
            error.cleanup_path = directory
            raise error from None
    finally:
        if handle:
            handle.close()


def _prune_stale_reviews(root, wall_now):
    """Narrow crash recovery on explicit invocation; no recursion or image reads."""
    for directory in root.iterdir():
        match = re.fullmatch(r'review-[0-9a-f]{32}-([0-9]+)', directory.name)
        if (not match or wall_now - int(match[1]) < 120 or not directory.is_dir()
                or directory.is_symlink() or directory.is_junction()):
            continue
        try:
            # Empty/unrecognized directories contain no review payload. Extra
            # entries must not prevent removal of a safe, owned review.html.
            if not any(p.name == 'review.html' for p in directory.iterdir()):
                continue
            _cleanup_review_directory(directory, stale=True)
        except ReviewError as error:
            # Leave unrecognized, unowned, locked or unsafe artifacts untouched.
            if getattr(error, 'cleanup_path', None):
                raise
            continue
        except OSError:
            continue


def review_approval(store, approval_id, *, no_open=False, timeout_seconds=60,
                    renderer=None, opener=None, clock=time.time, monotonic=time.monotonic,
                    sleep=time.sleep, output=print):
    """Foreground-only view; separate CLI decisions retain all authorization."""
    directory = handle = bundle = document = None
    result = 0
    try:
        if (not isinstance(approval_id, str) or not re.fullmatch(r'[0-9a-f]{32}', approval_id)
                or type(timeout_seconds) not in (int, float) or not math.isfinite(timeout_seconds)
                or not 0 < timeout_seconds <= 120 or type(no_open) is not bool):
            raise ReviewError('invalid review options')
        started = monotonic()
        bundle = store.review(approval_id)
        expiry = bundle['texts']['expires_at']
        deadline = started + min(timeout_seconds, expiry - clock())
        if not math.isfinite(deadline):
            raise ReviewError('invalid review deadline')
        def check_publication():
            status = store.review_status(approval_id)['status']
            if status == 'expired' or clock() >= expiry:
                raise ReviewError('Review not published: approval expired.')
            if status != 'pending':
                raise ReviewError('Review not published: approval is no longer pending.')
            if monotonic() >= deadline:
                raise ReviewError('Review not published: viewing deadline elapsed.')
        document = (renderer or render_review_html)(bundle['image_bytes'], bundle['overlay_geometry'], bundle['texts'])
        check_publication()
        directory = _private_review_directory(store.path, clock())
        path = directory / 'review.html'
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, 'O_BINARY', 0), 0o600)
        handle = os.fdopen(descriptor, 'w+b')
        _restrict_review_permissions(path)  # Before the first payload write.
        if os.name == 'nt':
            import msvcrt
            handle.seek(64 * 1024 * 1024)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            handle.seek(0)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        handle.write(document.encode('utf-8'))
        handle.flush()
        bundle = document = None
        check_publication()
        output(str(path), flush=True)
        # Printing can block; check again immediately before browser publication.
        check_publication()
        if not no_open:
            if opener is None:
                import webbrowser
                opener = webbrowser.open
            try:
                opened = opener(path.as_uri())
            except Exception:
                opened = False
            if not opened:
                output('Could not open browser; use the printed path until this command exits.', flush=True)
        while True:
            status = store.review_status(approval_id)
            if status['status'] != 'pending' or clock() >= expiry or monotonic() >= deadline:
                break
            delay = min(.25, expiry - clock(), deadline - monotonic())
            if delay <= 0:
                break
            sleep(delay)
    except KeyboardInterrupt:
        output('Review interrupted; cleaning up local view.', flush=True)
        result = 1
    except Exception as error:
        remaining = getattr(error, 'cleanup_path', None)
        message = str(error) if isinstance(error, ReviewError) else ''
        if remaining:
            output(f'Review cleanup failed; remove this local directory manually: {remaining}', flush=True)
        elif message in ('Review not published: approval expired.',
                         'Review not published: approval is no longer pending.',
                         'Review not published: viewing deadline elapsed.'):
            output(message, flush=True)
            result = 2
        elif message in ('Review directory path could not be normalized.',
                         'Review directory path contains a link or reparse point.'):
            output(message, flush=True)
        else:
            output('Approval review unavailable; no decision was changed.', flush=True)
        if result != 2:
            result = 1
    finally:
        bundle = document = None
        try:
            if handle:
                handle.close()
            if directory:
                _cleanup_review_directory(directory)
        except Exception:
            output(f'Review cleanup failed; remove this local directory manually: {directory}', flush=True)
            result = 1
    return result
