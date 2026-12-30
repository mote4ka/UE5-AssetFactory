"""Explicit Epic Account Services login and project-specific local consent."""
from base64 import b64encode
import getpass
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import secrets
import sys
import time
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

from pipeline.fab_client import Client, FabError, request_json
from pipeline.jobs import write_json

EULA = "https://www.fab.com/eula"
AUTHORIZE = "https://www.epicgames.com/id/authorize"
TOKEN = "https://api.epicgames.dev/epic/oauth/v2/token"
CALLBACK = "/fab/callback"
REDIRECT = "http://127.0.0.1:8765" + CALLBACK


def project_key(root):
    path = os.path.normcase(str(root.resolve()))
    return hashlib.sha256(path.encode()).hexdigest()[:24]


def receipt(root):
    # Different project roots and local users must opt in separately.
    user = os.environ.get("USERDOMAIN", "") + "\\" + getpass.getuser()
    key = hashlib.sha256(user.encode()).hexdigest()[:20]
    return root / ".local" / f"fab-eula-{project_key(root)}-{key}.json"


def agreed(root):
    path = receipt(root)
    return path.is_file() and json.loads(path.read_text("utf-8")).get("accepted") == EULA


def accept(root, answer):
    if answer.strip().lower() not in ("yes", "да"):
        raise FabError("Согласие не получено. Загрузка отменена.")
    write_json(receipt(root), {"accepted": EULA, "at": int(time.time())})
    return {"accepted": EULA}


def open_browser(url):
    # A newly spawned browser must not inherit the application's client secret.
    secret = os.environ.pop("FAB_CLIENT_SECRET", None)
    try:
        if not webbrowser.open(url, new=2):
            raise FabError("Не удалось открыть системный браузер")
    finally:
        if secret is not None:
            os.environ["FAB_CLIENT_SECRET"] = secret


def callback_code(path, host, expected_host, state):
    url = urlsplit(path)
    if host != expected_host or url.path != CALLBACK or url.scheme or url.netloc:
        return None
    qs = parse_qs(url.query, max_num_fields=16, keep_blank_values=True)
    if qs.get("state") != [state]:
        return None
    codes = qs.get("code", [])
    if "error" in qs or len(codes) != 1 or not codes[0]:
        return ""
    return codes[0]


def browser_code(client_id, redirect, *, timeout=180):
    dest = urlsplit(redirect)
    if (dest.scheme != "http" or dest.hostname not in ("127.0.0.1", "localhost")
            or not dest.port or dest.port < 1024
            or redirect != f"http://{dest.hostname}:{dest.port}{CALLBACK}"):
        raise FabError("FAB_REDIRECT_URI должен быть локальным, например " + REDIRECT)
    state = secrets.token_urlsafe(32)
    url = AUTHORIZE + "?" + urlencode(dict(client_id=client_id, response_type="code",
                                          redirect_uri=redirect, scope="basic_profile", state=state))

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # The query string contains the one-time authorization code.

        def do_GET(self):
            try:
                code = callback_code(self.path, self.headers.get("Host"), dest.netloc, state)
            except ValueError:
                code = None
            self.send_response(200 if code else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            if code is not None:
                self.server.code = code
            text = "Ответ Epic получен. Вернитесь в AssetFactory." if code else "Вход не подтверждён."
            self.wfile.write(text.encode())

    class LocalServer(HTTPServer):
        allow_reuse_address = False
        code = None

        def get_request(self):
            conn, peer = super().get_request()
            conn.settimeout(3)
            return conn, peer

        def handle_error(self, request, client_address):
            pass  # A browser may close a speculative connection before sending a request.

    with LocalServer(("127.0.0.1", dest.port), Callback) as server:
        server.timeout = 0.5
        deadline = time.monotonic() + timeout
        open_browser(url)
        while server.code is None and time.monotonic() < deadline:
            server.handle_request()
        if server.code is None:
            raise FabError("Время ожидания входа через Epic истекло")
        if not server.code:
            raise FabError("Вход через Epic отменён")
        return server.code


def sign_in():
    client_id = os.environ.get("FAB_CLIENT_ID", "").strip()
    if not client_id:
        raise FabError("Для входа нужен FAB_CLIENT_ID приложения Epic Account Services. "
                       "См. docs/FAB.md. Без настройки доступна команда asset fab open.")
    secret = os.environ.get("FAB_CLIENT_SECRET")
    if not secret and sys.stdin.isatty():
        secret = getpass.getpass("Client Secret приложения Epic (ввод скрыт) ")
    if not secret:
        raise FabError("Не задан секрет приложения Epic. См. docs/FAB.md.")
    redirect = os.environ.get("FAB_REDIRECT_URI", REDIRECT)
    code = browser_code(client_id, redirect)
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
            "scope": "basic_profile"}
    if os.environ.get("FAB_DEPLOYMENT_ID"):
        form["deployment_id"] = os.environ["FAB_DEPLOYMENT_ID"]
    basic = b64encode(f"{client_id}:{secret}".encode()).decode("ascii")
    result = request_json(TOKEN, authorization="Basic " + basic, data=urlencode(form).encode())
    token = result.get("access_token")
    ttl = result.get("expires_in")
    if (not isinstance(token, str) or not token.isascii() or not token.isprintable()
            or not token or " " in token or type(ttl) is not int or ttl <= 0
            or str(result.get("token_type", "bearer")).lower() != "bearer"):
        raise FabError("Epic не выдал действующий сеанс")
    # Fab rejects even a public request if its Authorization header is invalid.
    Client(token).sellers("Quixel", count=1)
    return {"access": token, "expires": int(time.time()) + ttl}


def vault(root, action, session=None):
    """Only store a short-lived access token. No cookies, client or refresh secrets."""
    if sys.platform != "win32":
        raise FabError("Хранилище сеансов доступно в Windows. Для одного запроса есть --login.")
    import ctypes as ct
    from ctypes import wintypes as w

    class Credential(ct.Structure):
        _fields_ = [
            ("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR),
            ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
            ("CredentialBlobSize", w.DWORD), ("CredentialBlob", ct.c_void_p),
            ("Persist", w.DWORD), ("AttributeCount", w.DWORD), ("Attributes", ct.c_void_p),
            ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR),
        ]

    api = ct.WinDLL("Advapi32.dll", use_last_error=True)
    target = "AssetFactory/Fab/" + project_key(root)
    generic, local_machine, not_found = 1, 2, 1168
    ptr = ct.POINTER(Credential)
    api.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ct.POINTER(ptr)]
    api.CredWriteW.argtypes = [ptr, w.DWORD]
    api.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
    api.CredFree.argtypes = [ct.c_void_p]
    api.CredFree.restype = None
    if action == "save":
        blob = json.dumps(session).encode()
        buf = ct.create_string_buffer(blob)
        record = Credential(Type=generic, TargetName=target, Persist=local_machine,
                            CredentialBlobSize=len(blob), CredentialBlob=ct.addressof(buf),
                            UserName="AssetFactory")
        ok = api.CredWriteW(ct.byref(record), 0)
    elif action == "clear":
        ok = api.CredDeleteW(target, generic, 0)
    elif action == "read":
        out = ptr()
        ok = api.CredReadW(target, generic, 0, ct.byref(out))
        if ok:
            try:
                saved = out.contents
                return json.loads(ct.string_at(saved.CredentialBlob, saved.CredentialBlobSize))
            finally:
                api.CredFree(out)
    else:
        raise ValueError("Unknown credential operation")
    if not ok and (action == "save" or ct.get_last_error() != not_found):
        raise FabError("Хранилище учётных данных Windows недоступно. Для одного запроса есть --login.")


def session_command(root, action):
    if action == "logout":
        vault(root, "clear")
        return {"session": "none"}
    if action == "login":
        if sys.platform != "win32":
            raise FabError("Для разового входа на этой системе используйте --login у команды Fab")
        session = sign_in()
        vault(root, "save", session)
    else:
        session = vault(root, "read")
    if not session:
        return {"session": "none"}
    return {"session": "active" if session["expires"] > time.time() else "expired",
            "expiresAt": session["expires"]}


def client(root, args):
    if args.login:
        return Client(sign_in()["access"])
    if args.account:
        session = vault(root, "read")
        if not session or session["expires"] <= time.time():
            raise FabError("Нет активного сеанса. Используйте asset fab login или запрос без --account.")
        return Client(session["access"])
    return Client()
