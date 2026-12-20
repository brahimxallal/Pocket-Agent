"""Generated review evidence only; no browser, network or capture operations."""
import copy
import hashlib
import importlib
import io
import json
import sqlite3
import base64
import os
from pathlib import Path
from types import SimpleNamespace
from html.parser import HTMLParser

import pytest
from PIL import Image

from agent_kit.action_safety import ApprovalStore, SafetyError


class ParsedReview(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.tags, self.texts = [], []
        self.feed(document)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.texts.append(data)


def render_bundle(tmp_path, fmt='PNG', size=(100, 50), change=None):
    api = validation_api()
    assert callable(getattr(api, 'render_review_html', None)), 'pure renderer is missing'
    image, command = source(fmt, size)
    command['target_review']['mark_id']['bbox'] = [10, 10, 30, 20]
    command['target_review']['to_mark_id']['point'] = [40, 20]
    if change:
        change(command)
    store = ApprovalStore(tmp_path / 'renderer.sqlite', clock=lambda: 100)
    pending = store.request(command, ['synthetic risk'], review_image=image)
    bundle = store.review(pending['approval_id'])
    document = api.render_review_html(image, bundle['overlay_geometry'], bundle['texts'])
    return document, bundle, command


@pytest.mark.parametrize('fmt', ['PNG', 'JPEG'])
def test_renderer_contract(tmp_path, fmt):
    document, bundle, command = render_bundle(tmp_path, fmt)
    parsed = ParsedReview(document)
    images = [attrs for tag, attrs in parsed.tags if tag == 'img']
    assert len(images) == 1
    assert base64.b64decode(images[0]['src'].split(',', 1)[1]) == bundle['image_bytes']
    assert (images[0]['width'], images[0]['height']) == ('100', '50')
    text = ''.join(parsed.texts)
    for value in (bundle['texts']['approval_id'], bundle['texts']['action_digest'],
                  bundle['texts']['source_sha256'], '1970-01-01 00:03:40 UTC',
                  'Action digest', 'Source SHA-256', 'synthetic risk', 'model guess',
                  'content untrusted', 'interactivity unknown', 'private screenshot',
                  'not a live status view', 'separate terminal', 'synthetic query'):
        assert value in text
    assert bundle['texts']['action_digest'] != bundle['texts']['source_sha256']
    assert command['source_sha256'] in text
    assert text.count('1970-01-01 00:03:40 UTC') == 1


def test_renderer_geometry(tmp_path):
    document, _, _ = render_bundle(tmp_path)
    tags = ParsedReview(document).tags
    assert next(a for t, a in tags if t == 'svg')['viewbox'] == '0 0 100 50'
    assert any(t == 'rect' and all(a.get(k) == v for k, v in
               {'x': '10', 'y': '10', 'width': '20', 'height': '10'}.items()) for t, a in tags)
    assert any(t == 'circle' and a.get('cx') == '40.5' and a.get('cy') == '20.5' for t, a in tags)
    assert any(t == 'line' and a.get('x1') == '20' and a.get('y1') == '15' for t, a in tags)
    assert any(t == 'polygon' and a['points'].startswith('40.5,20.5 ') for t, a in tags)


@pytest.mark.parametrize('kind', ['point', 'box', 'coincident', 'empty'])
def test_renderer_geometry_edges(tmp_path, kind):
    api = validation_api()
    assert callable(getattr(api, 'render_review_html', None)), 'pure renderer is missing'
    image, command = source(size=(1, 1))
    command['target_review']['mark_id']['bbox'] = [0, 0, 1, 1]
    command['target_review']['to_mark_id']['point'] = [0, 0]
    if kind != 'coincident':
        target = command['target_review']['to_mark_id' if kind == 'point' else 'mark_id']
        command.update(action='click', mark_id=target['id'], target_review={'mark_id': target})
        del command['to_mark_id']
    if kind == 'empty':
        command.update(action='key', keys='ENTER', target_review={})
        del command['mark_id']
    store = ApprovalStore(tmp_path / 'edge.sqlite', clock=lambda: 100)
    pending = store.request(command, [], review_image=image)
    bundle = store.review(pending['approval_id'])
    document = api.render_review_html(image, bundle['overlay_geometry'], bundle['texts'])
    parsed = ParsedReview(document)
    if kind == 'point':
        assert any(t == 'circle' and a.get('cx') == '0.5' and a.get('cy') == '0.5' for t, a in parsed.tags)
    if kind == 'coincident':
        assert 'coincident' in ''.join(parsed.texts)
        assert not any(t == 'polygon' for t, _ in parsed.tags)
    if kind == 'empty':
        assert 'No pointer target for this action' in ''.join(parsed.texts)


def test_renderer_text_and_csp(tmp_path):
    hostile = '\"\'><svg onload=bad></svg></script><script>BAD</script> https://fake.invalid/\u202e\x00'
    def change(command):
        command['target_review']['mark_id']['text'] = hostile
        command['target_review']['to_mark_id']['label'] = hostile
        command['target_review']['to_mark_id']['provenance']['model'] = hostile
    document, _, _ = render_bundle(tmp_path, change=change)
    parsed = ParsedReview(document)
    csp_index = next(i for i, (t, a) in enumerate(parsed.tags)
                     if t == 'meta' and a.get('http-equiv') == 'Content-Security-Policy')
    assert csp_index < next(i for i, (t, _) in enumerate(parsed.tags) if t in ('style', 'body', 'img', 'svg'))
    csp = parsed.tags[csp_index][1]['content']
    assert "default-src 'none'" in csp and 'img-src data:' in csp
    assert "style-src 'unsafe-inline'" in csp
    assert "base-uri 'none'" in csp and "form-action 'none'" in csp
    for tag, attrs in parsed.tags:
        assert tag not in ('script', 'form', 'iframe', 'object', 'embed', 'foreignobject', 'use', 'a', 'button')
        assert not (tag == 'meta' and attrs.get('http-equiv', '').lower() == 'refresh')
        for key, value in attrs.items():
            assert not key.lower().startswith('on')
            assert 'fake.invalid' not in (value or '')
            if key in ('src', 'href', 'action'):
                assert tag == 'img' and value.startswith('data:image/png;base64,')
    assert '\u202e' not in document and '\x00' not in document
    assert '&lt;script&gt;BAD&lt;/script&gt;' in document
    assert '[U+202E]' in document and r'\u0000' in document


def test_renderer_is_pure(tmp_path, monkeypatch):
    import builtins
    import pathlib
    import time
    document, bundle, _ = render_bundle(tmp_path)
    api = validation_api()
    def forbidden(*args, **kwargs):
        pytest.fail('renderer performed I/O or read a clock')
    with monkeypatch.context() as patch:
        patch.setattr(builtins, 'open', forbidden)
        patch.setattr(pathlib.Path, 'open', forbidden)
        patch.setattr(time, 'time', forbidden)
        patch.setattr(time, 'monotonic', forbidden)
        assert api.render_review_html(bundle['image_bytes'], bundle['overlay_geometry'], bundle['texts']) == document


def test_renderer_contract_long_action(tmp_path):
    text = 'x' * 12000 + 'END_OF_TEMPLATE'
    def change(command):
        command.update(action='type_text', text=text, target_review={})
        del command['mark_id'], command['to_mark_id']
    document, _, _ = render_bundle(tmp_path, change=change)
    assert text in ''.join(ParsedReview(document).texts)


@pytest.fixture
def view_setup(tmp_path, monkeypatch):
    api = validation_api()
    now = SimpleNamespace(wall=100.0, mono=0.0, ticks=[], messages=[], opened=[], permissions=[])
    image, command = source()
    store = ApprovalStore(tmp_path / 'view.sqlite', clock=lambda: now.wall)
    pending = store.request(command, ['risk'], review_image=image)
    def permissions(path):
        now.permissions.append(Path(path))
    # Never call the real Windows security APIs in synthetic tests.
    monkeypatch.setattr(api, '_restrict_review_permissions', permissions, raising=False)
    def output(message, *, flush=False):
        assert flush
        now.messages.append(str(message))
    def sleep(seconds):
        assert 0 < seconds <= .25
        now.ticks.append(seconds)
        now.wall += seconds
        now.mono += seconds
    kwargs = dict(no_open=False, timeout_seconds=.5, clock=lambda: now.wall,
                  monotonic=lambda: now.mono, sleep=sleep, output=output,
                  opener=lambda uri: now.opened.append(uri) or True)
    return api, store, pending, now, kwargs


def run_view(fixture):
    api, store, pending, _, kwargs = fixture
    assert callable(getattr(api, 'review_approval', None)), 'foreground review driver missing'
    def checked(callback):
        def check(*args, **options):
            try:
                return callback(*args, **options)
            except AssertionError as error:
                pytest.fail(str(error))
        return check
    options = dict(kwargs)
    for name in ('opener', 'renderer', 'sleep', 'output'):
        if name in options:
            options[name] = checked(options[name])
    return api.review_approval(store, pending['approval_id'], **options)


@pytest.mark.parametrize('no_open', [False, True])
def test_review_opener_and_no_open(view_setup, no_open):
    api, store, pending, now, kwargs = view_setup
    kwargs['no_open'] = no_open
    def opener(uri):
        path = Path(now.messages[0])
        assert path.exists() and uri == path.as_uri() and uri.startswith('file:///')
        assert path.name == 'review.html' and path.parent.parent == store.path.parent / '.approval-reviews'
        assert sorted(p.name for p in path.parent.iterdir()) == ['review.html']
        assert store.review_status(pending['approval_id'])['status'] == 'pending'
        assert path.parent in now.permissions and path in now.permissions
        now.opened.append(uri)
        return True
    kwargs['opener'] = opener
    assert run_view(view_setup) == 0
    assert len(now.opened) == (0 if no_open else 1)
    assert now.messages and not Path(now.messages[0]).exists()
    assert not list((store.path.parent / '.approval-reviews').iterdir())
    assert store.inspect(pending['approval_id'])['status'] == 'pending'


def test_review_permissions_before_write_payload(view_setup, monkeypatch):
    api, _, _, now, _ = view_setup
    restrict = api._restrict_review_permissions
    def check(path):
        if not Path(path).is_dir() and Path(path).stat().st_size != 0:
            pytest.fail('image written before file privacy established')
        restrict(path)
    monkeypatch.setattr(api, '_restrict_review_permissions', check)
    assert run_view(view_setup) == 0
    assert any(p.name == 'review.html' for p in now.permissions)


@pytest.mark.parametrize('fault', ['permissions', 'symlink', 'junction', 'reparse', 'ancestor_link'])
def test_review_permissions_before_write(view_setup, monkeypatch, fault):
    api, store, _, now, _ = view_setup
    assert callable(getattr(api, 'review_approval', None)), 'foreground review driver missing'
    root = store.path.parent / '.approval-reviews'
    if fault == 'permissions':
        def deny(path):
            raise OSError('PRIVATE_SENTINEL')
        monkeypatch.setattr(api, '_restrict_review_permissions', deny)
    elif fault in ('symlink', 'ancestor_link'):
        original = Path.is_symlink
        target = root if fault == 'symlink' else store.path.parent
        monkeypatch.setattr(Path, 'is_symlink', lambda p: p == target or original(p))
    elif fault == 'junction':
        monkeypatch.setattr(Path, 'is_junction', lambda p: p == root)
    elif fault == 'reparse':
        root.mkdir()
        original = Path.lstat
        def attributes(p):
            metadata = original(p)
            if p == root:
                return SimpleNamespace(st_mode=metadata.st_mode, st_file_attributes=0x400)
            return metadata
        monkeypatch.setattr(Path, 'lstat', attributes)
    assert run_view(view_setup) == 1
    assert not now.opened and 'PRIVATE_SENTINEL' not in ''.join(now.messages)
    assert not list(store.path.parent.rglob('review.html'))
    if fault != 'permissions':
        assert now.messages == ['Review directory path contains a link or reparse point.']


@pytest.mark.parametrize('platform', ['posix', 'nt'])
def test_review_permissions_failure_contract(tmp_path, monkeypatch, platform):
    api = validation_api()
    assert callable(getattr(api, '_restrict_review_permissions', None)), 'private permissions missing'
    path = tmp_path / 'private'
    path.mkdir()
    def deny(*args, **kwargs):
        raise OSError('PRIVATE_SENTINEL')
    if platform == 'posix':
        monkeypatch.setattr(os, 'chmod', deny)
    else:
        import ctypes
        monkeypatch.setattr(ctypes, 'WinDLL', deny, raising=False)
    with pytest.raises(api.ReviewError, match='private permissions') as error:
        api._restrict_review_permissions(path, platform=platform)
    assert 'PRIVATE_SENTINEL' not in str(error.value)


@pytest.mark.parametrize('state', ['approved', 'rejected', 'consumed', 'expired', 'missing', 'db_error'])
def test_review_deadlines_and_states(view_setup, monkeypatch, state):
    api, store, _, now, kwargs = view_setup
    sleep = kwargs['sleep']
    def transition(seconds):
        sleep(seconds)
        if state in ('missing', 'db_error'):
            def missing(*args):
                raise sqlite3.OperationalError('PRIVATE_SENTINEL')
            monkeypatch.setattr(store, 'review_status', missing)
        else:
            monkeypatch.setattr(store, 'review_status', lambda _: {'status': state, 'expires_at': 220})
    kwargs['sleep'] = transition
    assert run_view(view_setup) == (1 if state in ('missing', 'db_error') else 0)
    assert now.ticks == [.25] and not Path(now.messages[0]).exists()
    assert 'PRIVATE_SENTINEL' not in ''.join(now.messages)


@pytest.mark.parametrize('fault', ['rollback', 'expiry', 'render_timeout', 'ctrl_c', 'render', 'open', 'open_false', 'publication'])
def test_review_deadlines_and_states_boundaries(view_setup, monkeypatch, fault):
    api, store, pending, now, kwargs = view_setup
    assert callable(getattr(api, 'review_approval', None)), 'foreground review driver missing'
    if fault == 'rollback':
        sleep = kwargs['sleep']
        def rollback(seconds):
            sleep(seconds)
            now.wall -= 100
        kwargs['sleep'] = rollback
    elif fault == 'expiry':
        now.wall = 219.9
    elif fault == 'render_timeout':
        def render(*args):
            now.mono += .5
            return 'PRIVATE_HTML'
        kwargs['renderer'] = render
    elif fault == 'ctrl_c':
        def interrupt(seconds):
            raise KeyboardInterrupt()
        kwargs['sleep'] = interrupt
    elif fault == 'render':
        def fail(*args):
            raise ValueError('PRIVATE_HTML')
        kwargs['renderer'] = fail
    elif fault in ('open', 'open_false'):
        def fail(uri):
            if fault == 'open':
                raise OSError('PRIVATE_HTML')
            return False
        kwargs['opener'] = fail
    else:
        render = api.render_review_html
        def approve(*args):
            document = render(*args)
            store.approve(pending['approval_id'], pending['action_digest'])
            return document
        kwargs['renderer'] = approve
    result = run_view(view_setup)
    assert result == (1 if fault in ('ctrl_c', 'render') else
                      2 if fault in ('render_timeout', 'publication') else 0)
    assert not list(store.path.parent.rglob('review.html'))
    assert 'PRIVATE_HTML' not in ''.join(now.messages)
    if fault in ('render_timeout', 'publication'):
        assert not now.opened and not any(m.endswith('review.html') for m in now.messages)
    if fault == 'rollback':
        assert now.mono == .5
    if fault == 'expiry':
        assert now.mono <= .101
    if fault in ('open', 'open_false'):
        assert any('browser' in m for m in now.messages)


def test_review_cleanup_failures(view_setup, monkeypatch):
    api, _, _, now, _ = view_setup
    assert callable(getattr(api, '_cleanup_review_directory', None)), 'cleanup missing'
    cleanup = api._cleanup_review_directory
    remaining = []
    def fail(path, **kwargs):
        remaining.append(path)
        raise OSError('PRIVATE_HTML')
    monkeypatch.setattr(api, '_cleanup_review_directory', fail)
    assert run_view(view_setup) == 1
    assert any('cleanup failed' in m.lower() and str(remaining[0]) in m for m in now.messages)
    assert 'PRIVATE_HTML' not in ''.join(now.messages)
    cleanup(remaining[0])


def test_review_stale_cleanup(view_setup, monkeypatch):
    api, store, _, now, _ = view_setup
    assert callable(getattr(api, '_prune_stale_reviews', None)), 'stale recovery missing'
    root = store.path.parent / '.approval-reviews'
    root.mkdir()
    now.wall = 1000
    stale = root / ('review-' + 'a' * 32 + '-800')
    live = root / ('review-' + 'b' * 32 + '-999')
    unknown = root / 'operator-files'
    unexpected = root / ('review-' + 'c' * 32 + '-800')
    linked = root / ('review-' + 'd' * 32 + '-800')
    for directory in (stale, live, unknown, unexpected, linked):
        directory.mkdir()
        (directory / 'review.html').write_text('SYNTHETIC_HTML')
    (unexpected / 'keep.txt').write_text('keep')
    original = Path.is_symlink
    monkeypatch.setattr(Path, 'is_symlink', lambda p: p == linked or original(p))
    with pytest.raises(api.ReviewError, match='cleanup failed') as error:
        api._prune_stale_reviews(root, now.wall)
    assert error.value.cleanup_path == unexpected
    assert not (unexpected / 'review.html').exists()
    assert (unexpected / 'keep.txt').read_text() == 'keep'
    # A second invocation can continue recovery past the now image-free directory.
    api._prune_stale_reviews(root, now.wall)
    assert not stale.exists()
    assert all(p.exists() for p in (live, unknown, unexpected, linked))


@pytest.mark.parametrize('timeout', [0, -1, 121, float('inf'), float('nan'), True])
def test_review_deadlines_invalid(view_setup, timeout):
    _, store, _, now, kwargs = view_setup
    kwargs['timeout_seconds'] = timeout
    assert run_view(view_setup) == 1
    assert not now.opened and not list(store.path.parent.rglob('review.html'))


def test_review_approve_between_render_and_open(view_setup):
    _, store, pending, now, kwargs = view_setup
    output = kwargs['output']
    def approve_on_publication(message, **options):
        output(message, **options)
        if str(message).endswith('review.html'):
            store.approve(pending['approval_id'], pending['action_digest'])
    kwargs['output'] = approve_on_publication
    assert run_view(view_setup) == 2
    assert not now.opened
    assert not Path(now.messages[0]).exists()
    assert now.messages[-1] == 'Review not published: approval is no longer pending.'


def test_review_expiry_poll_scrubs_without_later_lookup(view_setup):
    _, store, _, now, _ = view_setup
    now.wall = 219.9
    assert run_view(view_setup) == 0
    # Raw SQL prevents a later public lookup from masking a missing expiry poll.
    with store._connect() as db:
        row = db.execute('SELECT review_image, review_metadata, action FROM approvals').fetchone()
    assert tuple(row) == (None, None, 'null')


def test_review_stale_cleanup_preserves_live_and_unrecognized(view_setup):
    api, store, _, now, kwargs = view_setup
    def opener(uri):
        active = Path(now.messages[0]).parent
        unexpected = active.parent / ('review-' + 'e' * 32 + '-0')
        unexpected.mkdir()
        (unexpected / 'operator.txt').write_text('keep')
        empty = active.parent / ('review-' + 'f' * 32 + '-0')
        empty.mkdir()
        api._prune_stale_reviews(active.parent, 1000)
        assert active.exists() and (active / 'review.html').exists()
        assert unexpected.exists() and unexpected not in now.permissions
        assert empty.exists() and empty not in now.permissions
        return True
    kwargs['opener'] = opener
    assert run_view(view_setup) == 0
    assert not Path(now.messages[0]).exists()


@pytest.mark.parametrize('kind', ['missing', 'legacy', 'corrupt', 'nonpending'])
def test_review_invalid_bundle_has_no_artifacts(view_setup, kind, caplog):
    _, store, pending, now, _ = view_setup
    if kind == 'missing':
        pending['approval_id'] = '0' * 32
    elif kind == 'legacy':
        with store._connect() as db:
            db.execute('UPDATE approvals SET review_image=NULL, review_metadata=NULL')
    elif kind == 'corrupt':
        with store._connect() as db:
            db.execute("UPDATE approvals SET review_metadata='PRIVATE_SENTINEL'")
    else:
        store.reject(pending['approval_id'])
    assert run_view(view_setup) == 1
    assert not now.opened and not list(store.path.parent.rglob('review.html'))
    assert 'PRIVATE_SENTINEL' not in ''.join(now.messages) + caplog.text


@pytest.mark.parametrize('fault', ['write', 'permission_after_mkdir'])
def test_review_cleanup_failures_before_publication(view_setup, monkeypatch, fault):
    api, store, _, now, _ = view_setup
    if fault == 'write':
        monkeypatch.setattr(api, 'render_review_html', lambda *a: SimpleNamespace(
            encode=lambda *a: (_ for _ in ()).throw(OSError('PRIVATE_SENTINEL'))))
    else:
        restrict = api._restrict_review_permissions
        def fail_child(path):
            if Path(path).name.startswith('review-'):
                raise OSError('PRIVATE_SENTINEL')
            restrict(path)
        monkeypatch.setattr(api, '_restrict_review_permissions', fail_child)
    assert run_view(view_setup) == 1
    assert not now.opened and not list(store.path.parent.rglob('review.html'))
    assert not list((store.path.parent / '.approval-reviews').iterdir())
    assert 'PRIVATE_SENTINEL' not in ''.join(now.messages)


@pytest.mark.parametrize('fault', [None, 'owner', 'dacl', 'set'])
def test_review_permissions_windows_fake_dacl(tmp_path, monkeypatch, fault):
    import ctypes
    from ctypes import wintypes as w
    api = validation_api()
    path = tmp_path / 'private'
    path.mkdir()
    calls, allocated, sddls = [], [], []
    sid = 'S-1-5-21-123-456-789-1001'
    expected = f'D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{sid})'
    def write_number(out, value, kind):
        ctypes.cast(out, ctypes.POINTER(kind))[0] = value
    def write_text(out, value):
        buffer = ctypes.create_unicode_buffer(value)
        allocated.append(buffer)
        write_number(out, ctypes.addressof(buffer), ctypes.c_void_p)
    def handler(name, *args):
        calls.append((name, args))
        if name == 'OpenProcessToken':
            write_number(args[2], 123, w.HANDLE)
        elif name == 'GetTokenInformation':
            write_number(args[4], 64, w.DWORD)
            if args[2] is not None:
                write_number(args[2], 111, ctypes.c_void_p)
        elif name == 'ConvertSidToStringSidW':
            write_text(args[1], sid)
        elif name == 'GetFileSecurityW':
            write_number(args[4], 64, w.DWORD)
        elif name == 'GetSecurityDescriptorOwner':
            write_number(args[1], 111, ctypes.c_void_p)
        elif name == 'EqualSid':
            return fault != 'owner'
        elif name == 'ConvertStringSecurityDescriptorToSecurityDescriptorW':
            sddls.append(args[0])
            write_number(args[2], 222, ctypes.c_void_p)
        elif name == 'ConvertSecurityDescriptorToStringSecurityDescriptorW':
            write_text(args[3], 'D:(A;;FA;;;WD)' if fault == 'dacl' else expected)
        elif name == 'SetFileSecurityW':
            return fault != 'set'
        elif name == 'GetCurrentProcess':
            return 999
        return 1
    class Function:
        def __init__(self, name):
            self.name = name
        def __call__(self, *args):
            return handler(self.name, *args)
    class Library:
        def __getattr__(self, name):
            function = Function(name)
            setattr(self, name, function)
            return function
    monkeypatch.setattr(ctypes, 'WinDLL', lambda *a, **k: Library())
    if fault:
        with pytest.raises(api.ReviewError, match='private permissions'):
            api._restrict_review_permissions(path, platform='nt')
    else:
        api._restrict_review_permissions(path, platform='nt')
    assert not any('Cred' in name for name, _ in calls)
    assert any(name == 'CloseHandle' for name, _ in calls)
    if fault != 'owner':
        assert sddls == [expected]
        assert next(args for name, args in calls if name == 'SetFileSecurityW')[1] == 4


@pytest.mark.parametrize('verified', [True, False])
def test_review_permissions_posix_verified(tmp_path, monkeypatch, verified):
    api = validation_api()
    path = tmp_path / 'private'
    path.mkdir()
    calls = []
    original = Path.stat
    def metadata(p, *args, **kwargs):
        if p == path:
            return SimpleNamespace(st_mode=0o40700 if verified else 0o40777, st_uid=42)
        return original(p, *args, **kwargs)
    monkeypatch.setattr(Path, 'stat', metadata)
    monkeypatch.setattr(os, 'getuid', lambda: 42, raising=False)
    monkeypatch.setattr(os, 'chmod', lambda p, mode: calls.append((p, mode)))
    if verified:
        api._restrict_review_permissions(path, platform='posix')
    else:
        with pytest.raises(api.ReviewError, match='private permissions'):
            api._restrict_review_permissions(path, platform='posix')
    assert calls == [(path, 0o700)]


def test_review_stale_cleanup_failure_is_reported(view_setup, monkeypatch):
    _, store, _, now, _ = view_setup
    root = store.path.parent / '.approval-reviews'
    stale = root / ('review-' + 'a' * 32 + '-0')
    stale.mkdir(parents=True)
    artifact = stale / 'review.html'
    artifact.write_text('PRIVATE_HTML')
    now.wall = 200
    original = Path.unlink
    def fail(p, *args, **kwargs):
        if p == artifact:
            raise OSError('PRIVATE_HTML')
        return original(p, *args, **kwargs)
    monkeypatch.setattr(Path, 'unlink', fail)
    assert run_view(view_setup) == 1
    assert not now.opened and artifact.exists()
    assert any('cleanup failed' in m.lower() and str(stale) in m for m in now.messages)
    assert 'PRIVATE_HTML' not in ''.join(now.messages)


def test_review_stale_cleanup_refuses_hardlinks(view_setup):
    api, store, _, _, _ = view_setup
    root = store.path.parent / '.approval-reviews'
    stale = root / ('review-' + 'a' * 32 + '-0')
    stale.mkdir(parents=True)
    original = store.path.parent / 'operator.html'
    original.write_text('KEEP')
    (stale / 'review.html').hardlink_to(original)
    api._prune_stale_reviews(root, 200)
    assert (stale / 'review.html').exists() and original.read_text() == 'KEEP'


@pytest.mark.parametrize('kind', ['dotdot', 'subst'])
def test_review_path_normalization(view_setup, monkeypatch, kind):
    api, store, pending, now, kwargs = view_setup
    if kind == 'dotdot':
        intermediate = store.path.parent / 'intermediate'
        intermediate.mkdir()
        supplied = intermediate / '..' / store.path.name
    else:
        supplied = store.path
        # A subst-drive alias may resolve to another drive. No resolution is
        # needed to create/check/delete through that same supplied drive.
        monkeypatch.setattr(Path, 'resolve', lambda p, *a, **k: Path('Z:/different-drive') / p.name)
    proxy = SimpleNamespace(path=supplied, review=store.review, review_status=store.review_status)
    assert run_view((api, proxy, pending, now, kwargs)) == 0
    published = Path(now.messages[0])
    assert published.parent.parent == store.path.parent / '.approval-reviews'
    assert '..' not in published.parts
    assert not published.parent.exists()


@pytest.mark.parametrize('failure', [False, True])
def test_review_path_short_name_expansion(view_setup, monkeypatch, failure):
    import ctypes
    api, store, pending, now, kwargs = view_setup
    short_parent = store.path.parent / 'SYNTH~1'
    calls = []
    class LongPath:
        def __call__(self, path, buffer, capacity):
            calls.append((path, capacity))
            if failure:
                raise OSError('PRIVATE_PATH_SENTINEL')
            if path == str(short_parent):
                expanded = str(store.path.parent)
            else:
                expanded = path
            if buffer is None:
                return len(expanded) + 1
            assert capacity > len(expanded)
            buffer.value = expanded
            return len(expanded)
    def kernel(name, **kwargs):
        assert name == 'kernel32'
        return SimpleNamespace(GetLongPathNameW=LongPath())
    monkeypatch.setattr(ctypes, 'WinDLL', kernel)
    proxy = SimpleNamespace(path=short_parent / store.path.name,
                            review=store.review, review_status=store.review_status)
    assert run_view((api, proxy, pending, now, kwargs)) == (1 if failure else 0)
    assert calls and calls[0][0] == str(short_parent)
    if failure:
        assert now.messages == ['Review directory path could not be normalized.']
        assert not now.opened and not list(store.path.parent.rglob('review.html'))
    else:
        assert Path(now.messages[0]).parent.parent == store.path.parent / '.approval-reviews'
        assert not Path(now.messages[0]).parent.exists()
    assert 'PRIVATE_PATH_SENTINEL' not in ''.join(now.messages)


@pytest.mark.parametrize('stale', [False, True])
@pytest.mark.parametrize('extra', ['desktop.ini', 'Thumbs.db', 'operator-directory'])
def test_review_cleanup_extra_entries(view_setup, stale, extra):
    _, store, _, now, kwargs = view_setup
    leftovers = []
    def add_extra(directory):
        unknown = directory / extra
        if extra == 'operator-directory':
            unknown.mkdir()
            (unknown / 'keep.txt').write_text('KEEP')
        else:
            unknown.write_text('KEEP')
        leftovers.append(unknown)
    if stale:
        directory = store.path.parent / '.approval-reviews' / ('review-' + 'a' * 32 + '-0')
        directory.mkdir(parents=True)
        (directory / 'review.html').write_text('PRIVATE_HTML_SENTINEL')
        add_extra(directory)
        now.wall = 200
    else:
        def opener(uri):
            add_extra(Path(now.messages[0]).parent)
            return True
        kwargs['opener'] = opener
    assert run_view(view_setup) == 1
    directory = leftovers[0].parent
    assert not (directory / 'review.html').exists()
    assert directory.exists() and leftovers[0].exists()
    kept = leftovers[0] / 'keep.txt' if leftovers[0].is_dir() else leftovers[0]
    assert kept.read_text() == 'KEEP'
    assert any('cleanup failed' in m.lower() and str(directory) in m for m in now.messages)
    assert 'PRIVATE_HTML_SENTINEL' not in ''.join(now.messages)


@pytest.mark.parametrize('state,reason', [
    ('approved', 'approval is no longer pending'), ('expired', 'approval expired'),
    ('timeout', 'viewing deadline elapsed')])
def test_review_unpublished_reason_and_no_directory(view_setup, state, reason):
    api, store, pending, now, kwargs = view_setup
    def render(*args):
        # Pure rendering precedes any private-directory/file creation.
        assert not (store.path.parent / '.approval-reviews').exists()
        document = api.render_review_html(*args)
        if state == 'approved':
            store.approve(pending['approval_id'], pending['action_digest'])
        elif state == 'expired':
            now.wall = 220
        else:
            now.mono = .5
        return document
    kwargs['renderer'] = render
    assert run_view(view_setup) == 2
    assert now.messages == [f'Review not published: {reason}.']
    assert not now.opened and not (store.path.parent / '.approval-reviews').exists()


def test_review_render_failure_creates_no_directory(view_setup):
    _, store, _, now, kwargs = view_setup
    def render(*args):
        raise ValueError('PRIVATE_HTML_SENTINEL')
    kwargs['renderer'] = render
    assert run_view(view_setup) == 1
    assert not (store.path.parent / '.approval-reviews').exists() and not now.opened
    assert 'PRIVATE_HTML_SENTINEL' not in ''.join(now.messages)


@pytest.fixture(autouse=True)
def forbid_side_effects(monkeypatch):
    import socket
    import webbrowser
    from agent_kit.kvm_client import LocalKVMClient

    def forbidden(*args, **kwargs):
        pytest.fail("network, browser and capture are forbidden in review tests")

    for name in ("socket", "getaddrinfo", "create_connection"):
        monkeypatch.setattr(socket, name, forbidden)
    for name in ("open", "open_new", "open_new_tab", "get"):
        monkeypatch.setattr(webbrowser, name, forbidden)
    monkeypatch.setattr(LocalKVMClient, "screenshot", forbidden)


def source(fmt="PNG", size=(4, 3)):
    stream = io.BytesIO()
    Image.new("RGB", size, "white").save(stream, format=fmt)
    image = stream.getvalue()
    command = {
        "action": "drag", "mark_id": 1, "to_mark_id": 2,
        "source_sha256": hashlib.sha256(image).hexdigest(),
        "review_frame": {"mime": "image/png" if fmt == "PNG" else "image/jpeg",
                         "image_size": list(size), "screen_size": [40, 30], "roi": [10, 5, 20, 15]},
        "target_review": {
            "mark_id": {"id": 1, "kind": "ocr_text", "bbox": [0, 0, 4, 3],
                        "text": "Save", "confidence": 1, "trust": "untrusted_screen_content",
                        "interactive": "unknown"},
            "to_mark_id": {"id": 2, "kind": "visual_point", "point": [3, 2],
                           "label": "synthetic query", "interactive": "unknown",
                           "trust": "untrusted_content", "label_trust": "untrusted",
                           "point_format": "xy_screenshot_pixel_indices",
                           "labels": ["interactivity unknown", "content untrusted", "model guess"],
                           "provenance": {"model": "fake", "model_family": "fake",
                                          "endpoint": "127.0.0.1:1"}}}}
    return image, command


def validation_api():
    assert importlib.util.find_spec("agent_kit.approval_review") is not None, \
        "review bundle validation is not implemented"
    return importlib.import_module("agent_kit.approval_review")


@pytest.mark.parametrize("fmt", ["PNG", "JPEG"])
def test_review_validation_exact_bytes_and_links(fmt):
    api = validation_api()
    image, command = source(fmt)
    encoded = json.dumps(command, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    links = dict(approval_id="a" * 32, action_digest=hashlib.sha256(encoded.encode()).hexdigest(),
                 canonical_action=encoded, expires_at=220)
    bundle = api.build_review_bundle(image, command, ["risk"], **links)
    assert api.validate_review_bundle(image, bundle, command, ["risk"], **links) == bundle
    assert bundle["overlay_geometry"]["drag"] is True
    assert [target["role"] for target in bundle["overlay_geometry"]["targets"]] == ["start", "end"]
    assert bundle["overlay_geometry"]["targets"][1]["point"] == [3, 2]
    assert bundle["texts"]["targets"] == command["target_review"]
    command["target_review"]["mark_id"]["text"] = "changed"
    assert bundle["texts"]["targets"]["mark_id"]["text"] == "Save"
    with pytest.raises(api.ReviewError):
        api.validate_review_bundle(image, bundle, command, ["risk"], **links)


@pytest.mark.parametrize("change", [
    "empty", "corrupt", "unsupported", "truncated", "wrong_hash", "mime", "dimensions",
    "zero_dimension", "bool_dimension", "missing_frame", "screen", "roi", "roi_outside",
    "nan_bbox", "inf_bbox", "bool_bbox", "empty_bbox", "outside_bbox", "missing_bbox",
    "fractional_point", "bool_point", "negative_point", "outside_point", "unknown_kind",
    "id_mismatch", "bool_id", "third_target", "missing_target", "extra_target",
    "wrong_role", "nonfinite_text_field", "missing_hash",
])
def test_review_validation_refuses_invalid_atomically(tmp_path, change):
    image, command = source()
    frame = command["review_frame"]
    first = command["target_review"]["mark_id"]
    second = command["target_review"]["to_mark_id"]
    if change == "empty":
        image = b""
    elif change == "corrupt":
        image = b"SYNTHETIC_PRIVATE_NOT_AN_IMAGE"
    elif change == "unsupported":
        image, _ = source("GIF")
        command["source_sha256"] = hashlib.sha256(image).hexdigest()
    elif change == "truncated":
        image = image[:40]
        command["source_sha256"] = hashlib.sha256(image).hexdigest()
    elif change == "wrong_hash":
        command["source_sha256"] = "0" * 64
    elif change == "mime":
        frame["mime"] = "image/jpeg"
    elif change == "dimensions":
        frame["image_size"] = [3, 4]
    elif change == "zero_dimension":
        frame["image_size"][0] = 0
    elif change == "bool_dimension":
        frame["image_size"][0] = True
    elif change == "missing_frame":
        del command["review_frame"]
    elif change == "screen":
        frame["screen_size"][0] = False
    elif change == "roi":
        frame["roi"][2] = 0
    elif change == "roi_outside":
        frame["roi"][0] = 39
    elif change in {"nan_bbox", "inf_bbox", "bool_bbox"}:
        first["bbox"][0] = {"nan_bbox": float("nan"), "inf_bbox": float("inf"), "bool_bbox": True}[change]
    elif change == "empty_bbox":
        first["bbox"][2] = 0
    elif change == "outside_bbox":
        first["bbox"][2] = 5
    elif change == "missing_bbox":
        del first["bbox"]
    elif change in {"fractional_point", "bool_point", "negative_point", "outside_point"}:
        second["point"][0] = {"fractional_point": .5, "bool_point": True,
                              "negative_point": -1, "outside_point": 4}[change]
    elif change == "unknown_kind":
        second["kind"] = "link"
    elif change == "id_mismatch":
        second["id"] = 1
    elif change == "bool_id":
        first["id"] = True
    elif change == "third_target":
        command["target_review"]["extra"] = copy.deepcopy(first)
    elif change == "missing_target":
        del command["target_review"]["to_mark_id"]
    elif change == "extra_target":
        command["action"] = "key"
    elif change == "wrong_role":
        command["action"] = "click"
    elif change == "nonfinite_text_field":
        second["provenance"]["model"] = float("inf")
    elif change == "missing_hash":
        del command["source_sha256"]
    store = ApprovalStore(tmp_path / "review.sqlite", clock=lambda: 100)
    with pytest.raises(SafetyError) as error:
        store.request(command, [], review_image=image)
    assert "SYNTHETIC_PRIVATE" not in str(error.value)
    connection = sqlite3.connect(str(store.path))
    try:
        assert connection.execute("SELECT count(*) FROM approvals").fetchone()[0] == 0
    finally:
        connection.close()


@pytest.mark.parametrize("bound", ["dimension", "pixels"])
def test_review_validation_image_limits(tmp_path, monkeypatch, bound):
    api = validation_api()
    image, command = source()
    name, limit = ("MAX_IMAGE_DIMENSION", 4) if bound == "dimension" else ("MAX_IMAGE_PIXELS", 12)
    monkeypatch.setattr(api, name, limit)
    store = ApprovalStore(tmp_path / "review.sqlite", clock=lambda: 100)
    store.request(command, [], review_image=image)
    monkeypatch.setattr(api, name, limit - 1)
    with pytest.raises(SafetyError):
        store.request(command, [], review_image=image)


@pytest.mark.parametrize("kind", ["key", "type_text", "scroll"])
def test_review_validation_empty_overlay(tmp_path, kind):
    image, command = source(size=(1, 1))
    command.update(action=kind)
    for key in ("mark_id", "to_mark_id", "target_review"):
        del command[key]
    store = ApprovalStore(tmp_path / "review.sqlite", clock=lambda: 100)
    pending = store.request(command, [], review_image=image)
    overlay = store.review(pending["approval_id"])["overlay_geometry"]
    assert overlay == {"width": 1, "height": 1, "mime": "image/png", "targets": [], "drag": False}
