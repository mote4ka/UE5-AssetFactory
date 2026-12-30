"""No real browser, account, credential vault or remote service is used."""
from base64 import b64decode
import http.client
from io import BytesIO
import json
from queue import Queue
from types import SimpleNamespace
import threading
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from pipeline import fab_auth as auth, fab_client as api


def test_browser_exchange(monkeypatch, unused_port, capsys):
    redirect = f"http://127.0.0.1:{unused_port}/fab/callback"
    env = {"FAB_CLIENT_ID": "test-app", "FAB_CLIENT_SECRET": "fake-secret",
           "FAB_DEPLOYMENT_ID": "test-deployment", "FAB_REDIRECT_URI": redirect}
    monkeypatch.setattr(auth.os, "environ", env.copy())
    received = Queue()
    thread = None

    def browser(url, new):
        nonlocal thread
        assert "FAB_CLIENT_SECRET" not in auth.os.environ
        assert url.startswith(auth.AUTHORIZE + "?") and "fake-secret" not in url
        query = parse_qs(urlsplit(url).query)
        assert query["client_id"] == ["test-app"] and query["scope"] == ["basic_profile"]
        assert query["redirect_uri"] == [redirect] and query["response_type"] == ["code"]
        state = query["state"][0]
        assert len(state) > 24

        def callback():
            for value in ("wrong", state):
                connection = http.client.HTTPConnection("127.0.0.1", unused_port, timeout=5)
                connection.request("GET", f"/fab/callback?state={value}&code=mock-code")
                response = connection.getresponse()
                received.put((response.status, response.read()))
                connection.close()

        thread = threading.Thread(target=callback)
        thread.start()
        return True

    def exchange(url, *, data, authorization):
        assert url == auth.TOKEN and authorization.startswith("Basic ")
        assert b64decode(authorization[6:]) == b"test-app:fake-secret"
        assert parse_qs(data.decode()) == {
            "code": ["mock-code"], "grant_type": ["authorization_code"],
            "redirect_uri": [redirect], "deployment_id": ["test-deployment"], "scope": ["basic_profile"]}
        return {"access_token": "mock-access", "expires_in": 600, "refresh_token": "not-retained"}

    def check(url, *, authorization):
        assert url.startswith(api.API + "sellers/search?")
        assert authorization == "Bearer mock-access"
        return {"results": []}

    monkeypatch.setattr(auth.webbrowser, "open", browser)
    monkeypatch.setattr(auth, "request_json", exchange)
    monkeypatch.setattr(api, "request_json", check)
    callback = auth.browser_code
    monkeypatch.setattr(auth, "browser_code", lambda cid, uri: callback(cid, uri, timeout=5))
    session = auth.sign_in()
    thread.join(5)
    assert session["access"] == "mock-access" and set(session) == {"access", "expires"}
    assert auth.os.environ == env
    assert received.get_nowait()[0] == 400
    status, page = received.get_nowait()
    assert status == 200 and b"mock-code" not in page
    assert capsys.readouterr() == ("", "")


@pytest.fixture
def unused_port():
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_callback_rejects_bad_host_state_path_and_errors():
    def code(path, host="localhost:8765"):
        return auth.callback_code(path, host, "localhost:8765", "test")
    path = "/fab/callback?code=ok&state=test"
    assert code(path) == "ok"
    assert code(path, "example.org") is None
    assert code("/not-callback?code=ok&state=test") is None
    assert code(path + "&state=") is None
    assert code("/fab/callback?code=bad") is None
    assert code(path + "&code=other") == ""
    assert code(path + "&error=denied") == ""


@pytest.mark.parametrize("redirect", [
    "https://example.org/fab/callback", "http://127.0.0.1:8081/elsewhere",
    "http://0.0.0.0:8765/fab/callback", "http://localhost:8765@evil.example/fab/callback",
    "http://localhost:8765/fab/callback?bad",
])
def test_local_redirect_only(monkeypatch, redirect):
    monkeypatch.setattr(auth, "open_browser", lambda *_: pytest.fail("unexpected browser"))
    with pytest.raises(api.FabError):
        auth.browser_code("mock", redirect)


def test_no_client_config_or_timeout(monkeypatch, unused_port):
    monkeypatch.setattr(auth.os, "environ", {})
    monkeypatch.setattr(auth, "open_browser", lambda *_: None)
    with pytest.raises(api.FabError, match="FAB_CLIENT_ID"):
        auth.sign_in()
    with pytest.raises(api.FabError, match="истекло"):
        auth.browser_code("mock", f"http://localhost:{unused_port}/fab/callback", timeout=0)


def test_optional_login_and_session(monkeypatch, tmp_path):
    saved = {}
    actions = []

    def store(root, action, session=None):
        assert root == tmp_path
        actions.append(action)
        if action == "save":
            saved.update(session)
        if action == "clear":
            saved.clear()
        if action == "read":
            return saved.copy()

    monkeypatch.setattr(auth, "vault", store)
    monkeypatch.setattr(auth, "sign_in", lambda: {"access": "mock", "expires": time.time() + 99})
    monkeypatch.setattr(auth.sys, "platform", "win32")
    args = SimpleNamespace(account=False, login=False)
    assert not auth.client(tmp_path, args).signed_in and not actions
    args.login = True
    assert auth.client(tmp_path, args).signed_in and not actions
    args.login, args.account = False, True
    with pytest.raises(api.FabError):
        auth.client(tmp_path, args)
    result = auth.session_command(tmp_path, "login")
    assert result["session"] == "active" and "mock" not in json.dumps(result)
    assert auth.client(tmp_path, args).signed_in
    saved.update(expires=0)
    assert auth.session_command(tmp_path, "status")["session"] == "expired"
    with pytest.raises(api.FabError):
        auth.client(tmp_path, args)
    auth.session_command(tmp_path, "logout")
    assert auth.session_command(tmp_path, "status") == {"session": "none"}


def test_consent_per_project_and_user(tmp_path, monkeypatch):
    monkeypatch.setattr(auth.getpass, "getuser", lambda: "one")
    with pytest.raises(api.FabError):
        auth.accept(tmp_path, "нет")
    assert not auth.agreed(tmp_path)
    auth.accept(tmp_path, "да")
    assert auth.agreed(tmp_path)
    assert not auth.agreed(tmp_path / "second-project")
    monkeypatch.setattr(auth.getpass, "getuser", lambda: "two")
    assert not auth.agreed(tmp_path)


@pytest.mark.parametrize("status", [302, 401, 403, 429, 500])
def test_http_errors_redacted(monkeypatch, status):
    def opener(*handlers):
        assert handlers[0].redirect_request() is None

        def request(req, timeout):
            assert req.get_header("Authorization") == "Bearer mock-secret"
            raise HTTPError(req.full_url, status, "mock-secret", {"Retry-After": "5"},
                            BytesIO(b'{"detail":"mock-secret"}'))
        return SimpleNamespace(open=request)

    monkeypatch.setattr(api, "build_opener", opener)
    with pytest.raises(api.FabError, match=str(status)) as error:
        api.Client("mock-secret").sellers("Quixel")
    assert "mock-secret" not in str(error.value)


@pytest.mark.parametrize("reply", [
    {"access_token": "mock", "expires_in": 0},
    {"access_token": "mock", "expires_in": "999"},
    {"access_token": "bad\nheader", "expires_in": 100},
    {"access_token": "mock", "expires_in": 300, "token_type": "unrecognized"},
    {"access_token": "mock", "expires_in": 100},
])
def test_bad_token_or_fab_rejection_never_saved(monkeypatch, tmp_path, reply):
    monkeypatch.setattr(auth.sys, "platform", "win32")
    monkeypatch.setattr(auth.os, "environ", {"FAB_CLIENT_ID": "id", "FAB_CLIENT_SECRET": "fake"})
    monkeypatch.setattr(auth, "browser_code", lambda *args: "test")
    monkeypatch.setattr(auth, "request_json", lambda *a, **k: reply)
    monkeypatch.setattr(auth, "vault", lambda *args: pytest.fail("invalid session persisted"))
    checked = []

    def reject(*args, **kwargs):
        checked.append(True)
        raise api.FabError("HTTP 401")

    monkeypatch.setattr(api, "request_json", reject)
    with pytest.raises(api.FabError):
        auth.session_command(tmp_path, "login")
    assert bool(checked) == (reply == {"access_token": "mock", "expires_in": 100})


def test_failed_browser_restores_environment(monkeypatch):
    monkeypatch.setattr(auth.os, "environ", {"FAB_CLIENT_SECRET": "fake"})
    monkeypatch.setattr(auth.webbrowser, "open", lambda *a, **k: False)
    with pytest.raises(api.FabError):
        auth.open_browser(auth.AUTHORIZE)
    assert auth.os.environ["FAB_CLIENT_SECRET"] == "fake"


def test_vault_marshalling_without_windows_credentials(monkeypatch, tmp_path):
    """Exercise CREDENTIALW pointers against a fake Advapi32, never the system vault."""
    import ctypes as ct
    from unittest.mock import Mock

    api_mock = Mock()
    saved = {}
    keepalive = []
    target = "AssetFactory/Fab/" + auth.project_key(tmp_path)

    def write(pointer, flags):
        cred = pointer._obj
        assert cred.TargetName == target and cred.Type == 1 and cred.Persist == 2
        saved[cred.TargetName] = ct.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
        return True

    def read(name, kind, flags, pointer):
        assert name == target and kind == 1
        if name not in saved:
            return False
        buf = ct.create_string_buffer(saved[name])
        record = pointer._obj._type_(CredentialBlob=ct.addressof(buf), CredentialBlobSize=len(saved[name]))
        keepalive.extend([record, buf])
        ct.cast(pointer, ct.POINTER(type(pointer._obj)))[0] = ct.pointer(record)
        return True

    api_mock.CredWriteW.side_effect = write
    api_mock.CredReadW.side_effect = read
    api_mock.CredDeleteW.side_effect = lambda name, *args: bool(saved.pop(name, None))
    monkeypatch.setattr(auth.sys, "platform", "win32")
    monkeypatch.setattr(ct, "WinDLL", lambda *a, **k: api_mock, raising=False)
    monkeypatch.setattr(ct, "get_last_error", lambda: 1168, raising=False)
    session = {"access": "mock", "expires": 500}
    auth.vault(tmp_path, "save", session)
    assert auth.vault(tmp_path, "read") == session
    api_mock.CredFree.assert_called_once()
    auth.vault(tmp_path, "clear")
    assert auth.vault(tmp_path, "read") is None
