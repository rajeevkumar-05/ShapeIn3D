"""BenchKeeper's HTTP server: the bind, the request gate, the response headers and the static files.

Standard library only. The routes themselves live in an app object (``WorkshopApp`` protocol) that is given to the
server, so this module is tested with a stand-in app.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import http.client
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qs

from workshop_files import (
    StrictJSONError,
    get_logger,
    parse_strict_json,
    register_secret,
)
from workshop_paths import WorkshopPaths, example_dir, pack_dir, pack_kind, split_target

HOST = "127.0.0.1"
PORT = 8750
APP_ID = "shapein3d-workshop"
SOCKET_TIMEOUT_S = 30
MAX_BODY_BYTES = 65_536
MAX_PHOTO_BYTES = 10_485_760
PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp")
PHOTO_CHUNK_BYTES = 65_536
DRAIN_MAX_BYTES = MAX_PHOTO_BYTES + PHOTO_CHUNK_BYTES
DRAIN_MAX_SECONDS = 5.0
EXIT_PORT_IN_USE = 4
PROBE_TIMEOUT_S = 1.5
TOKEN_HEADER = "X-Workshop-Token"

MSG_NO_PAGE = "There is no such page in BenchKeeper. Go back to the Dashboard."
MSG_NO_PACK = "There is no such tool or part in BenchKeeper. Go back to the Dashboard."
MSG_NO_EXAMPLE = "There is no such example in BenchKeeper. Go back to the Dashboard."
MSG_INTERNAL = (
    "Something went wrong in BenchKeeper. It is still running; the details are in .venv/_logs/workshop.log. Try again."
)
MSG_EXAMPLE_READ_ONLY = "This is an example. Click Make my own copy to change or print it."
MSG_BAD_BODY = "The BenchKeeper page sent something it should not have. Reload it."
MSG_NOT_A_PHOTO = "Use a JPEG, PNG or WebP photo of at most 10 MB."

STATIC_NAME_RE = re.compile(r"[a-z0-9][a-z0-9_.-]*\.(js|css|svg|json)")
CONTENT_TYPES = {
    "js": "text/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "svg": "image/svg+xml",
    "json": "application/json; charset=utf-8",
}
JSON_TYPE = "application/json; charset=utf-8"
TEXT_TYPE = "text/plain; charset=utf-8"
HTML_TYPE = "text/html; charset=utf-8"
THREE_URL = "https://cdn.jsdelivr.net/npm/three@0.160.0/"


# --- What the router and the app exchange ----------------------------------------------------------------------------


@dataclass(frozen=True)
class ApiResponse:
    """An answer from the app. ``body`` is JSON-encoded unless it is ``bytes``."""

    status: int = 200
    body: Any = None
    content_type: str = JSON_TYPE
    headers: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def error(cls, status: int, code: str, message: str) -> ApiResponse:
        return cls(status, error_body(code, message))


@dataclass(frozen=True)
class ApiRequest:
    """A request that passed the gate. ``segments`` are the path segments (``("api", "overview")``).

    ``pack`` and ``pack_dir`` are set for ``/api/packs/<pack>/...`` and ``/api/shelf/<pack>/...``, ``example`` and
    ``example_dir`` for ``/api/examples/<example>/...``. A Photo upload has no ``body``: its bytes are in
    ``raw_body`` and its type in ``content_type``.
    """

    method: str
    segments: tuple[str, ...]
    query: Mapping[str, list[str]]
    body: dict[str, Any] | None
    pack: str | None
    pack_dir: Path | None
    server: WorkshopServer
    raw_body: bytes | None = None
    content_type: str | None = None
    example: str | None = None
    example_dir: Path | None = None


class WorkshopApp(Protocol):
    """What the server needs from the routes (built in workshop_app.py). Only ``/api/...`` requests reach it."""

    def handle(self, request: ApiRequest) -> ApiResponse: ...


def error_body(code: str, message: str) -> dict[str, dict[str, str]]:
    """The JSON error shape: ``{"error": {"code", "message"}}``."""
    return {"error": {"code": code, "message": message}}


class StartError(Exception):
    """The server could not start; ``exit_code`` is the process exit code."""

    exit_code = 1


class WorkshopAlreadyRunning(StartError):
    """This repository's BenchKeeper already answers on the port (the launcher reuses it and exits with 0)."""

    exit_code = 0


class PortInUse(StartError):
    """Another program holds the port (exit code 4). No other port is tried."""

    exit_code = EXIT_PORT_IN_USE


# --- Identity --------------------------------------------------------------------------------------------------------


def repository_id(root: Path | str) -> str:
    """The first 16 hex digits of the SHA-256 of the resolved repository path (case-folded on Windows)."""
    text = os.path.normcase(os.path.realpath(root))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def probe_identity(port: int, repository: str, timeout: float = PROBE_TIMEOUT_S) -> bool:
    """True when this repository's BenchKeeper answers ``GET /api/identity`` on ``127.0.0.1:<port>``."""
    connection = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        connection.request("GET", "/api/identity")
        response = connection.getresponse()
        if response.status != 200:
            return False
        data = json.loads(response.read(65_536).decode("utf-8"))
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        connection.close()
    return isinstance(data, dict) and data.get("app") == APP_ID and data.get("repository") == repository


# --- GitHub Codespaces -----------------------------------------------------------------------------------------------

_CODESPACE_NAME_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,98}[a-z0-9])?")
_FORWARDING_DOMAIN_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+")


def codespaces_host(port: int, environ: Mapping[str, str] | None = None) -> str | None:
    """``<CODESPACE_NAME>-<port>.<GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN>`` inside a codespace, else None.

    Only when ``CODESPACES`` is ``true`` and both other variables are set to plain host-name text. The one host
    this gives is for this port only; the server still binds to 127.0.0.1.
    """
    env = os.environ if environ is None else environ
    if env.get("CODESPACES") != "true":
        return None
    name = env.get("CODESPACE_NAME", "").lower()
    domain = env.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "").lower()
    if not _CODESPACE_NAME_RE.fullmatch(name) or not _FORWARDING_DOMAIN_RE.fullmatch(domain):
        return None
    return f"{name}-{port}.{domain}"


def public_address(port: int) -> str:
    """The address the person opens: the Codespaces one inside a codespace, else ``http://127.0.0.1:<port>/``."""
    host = codespaces_host(port)
    return f"https://{host}/" if host is not None else f"http://{HOST}:{port}/"


def allowed_hosts(port: int) -> tuple[str, ...]:
    """The Host header values the gate accepts for this port (lower case)."""
    hosts = (f"127.0.0.1:{port}", f"localhost:{port}")
    extra = codespaces_host(port)
    return hosts + (extra,) if extra is not None else hosts


def allowed_origins(port: int) -> tuple[str, ...]:
    """The Origin header values the gate accepts on a POST for this port."""
    origins = (f"http://127.0.0.1:{port}", f"http://localhost:{port}")
    extra = codespaces_host(port)
    return origins + (f"https://{extra}",) if extra is not None else origins


# --- The server ------------------------------------------------------------------------------------------------------


class WorkshopServer(ThreadingHTTPServer):
    """Bound to 127.0.0.1 only; HTTP/1.0; never shares a port (exclusive on Windows)."""

    allow_reuse_address = False
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        *,
        app: WorkshopApp,
        paths: WorkshopPaths,
        token: str | None = None,
        instance: str | None = None,
        system: str | None = None,
        page_path: Path | None = None,
    ) -> None:
        self.app = app
        self.paths = paths
        self.token = token or secrets.token_urlsafe(32)
        self.instance = instance or secrets.token_hex(8)
        self.system = system or _system_name()
        self.page_path = page_path or Path(__file__).resolve().parent / "workshop.html"
        self.static_files = list_static_files(paths.assets)
        register_secret(self.token)
        self._bound = False
        super().__init__(address, WorkshopRequestHandler)
        self._bound = True

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def server_bind(self) -> None:
        # HTTPServer.server_bind also asks for the host's full name, which can be slow; it is not needed here.
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif os.name == "posix":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name = HOST
        self.server_port = self.server_address[1]

    def server_close(self) -> None:
        """However the server ends, the app closes first (chat, then the watcher and the worker), then the socket."""
        close = getattr(self.app, "close", None)
        try:
            # A failed bind calls this too (inside ``__init__``); the app is not closed then.
            if self._bound and callable(close):
                close()
        finally:
            super().server_close()

    def request_shutdown(self) -> None:
        """Stop ``serve_forever`` from another thread (so a request can end the server after it answers)."""
        threading.Thread(target=self.shutdown, name="workshop-shutdown", daemon=True).start()

    def handle_error(self, request: Any, client_address: Any) -> None:
        get_logger().error("server_error", exc_info=sys.exc_info())


def _system_name() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "mac"
    return "linux"


def list_static_files(assets: Path) -> dict[str, tuple[Path, str]]:
    """The allow-list of ``/assets/<name>`` made at start: name -> (file, content type)."""
    found: dict[str, tuple[Path, str]] = {}
    try:
        entries = sorted(assets.iterdir())
    except OSError:
        return found
    for entry in entries:
        match = STATIC_NAME_RE.fullmatch(entry.name)
        if match is not None and entry.is_file():
            found[entry.name] = (entry, CONTENT_TYPES[match.group(1)])
    return found


def create_server(
    app: WorkshopApp,
    paths: WorkshopPaths,
    *,
    port: int = PORT,
    probe: Any = probe_identity,
    **options: Any,
) -> WorkshopServer:
    """Bind ``127.0.0.1:<port>`` (8750) and no other port.

    Raises ``WorkshopAlreadyRunning`` when this repository's BenchKeeper answers there, and ``PortInUse`` (exit 4)
    when the bind fails for any other reason. Port 0 (tests only) lets the system choose.
    """
    try:
        return WorkshopServer((HOST, port), app=app, paths=paths, **options)
    except OSError:
        if port and probe(port, repository_id(paths.root)):
            raise WorkshopAlreadyRunning(f"BenchKeeper already runs on port {port}") from None
        raise PortInUse(f"port {port} is in use by another program") from None


# --- The request handler ---------------------------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, status: int, code: str, message: str, *, plain: bool = False) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.plain = plain


def _is_photo_upload(method: str, segments: tuple[str, ...]) -> bool:
    return method == "POST" and len(segments) == 4 and segments[:2] == ("api", "shelf") and segments[3] == "photo"


class WorkshopRequestHandler(BaseHTTPRequestHandler):
    """One request: the gate in its order, then the page, a static file or the app."""

    protocol_version = "HTTP/1.0"
    timeout = SOCKET_TIMEOUT_S
    server: WorkshopServer

    def log_message(self, format: str, *args: Any) -> None:
        get_logger().info("request " + format, *args)

    def log_error(self, format: str, *args: Any) -> None:
        get_logger().warning("request_error " + format, *args)

    # Every method is routed through one function; only GET and POST can pass the gate.
    def do_GET(self) -> None:
        self._serve("GET")

    def do_POST(self) -> None:
        self._serve("POST")

    def do_HEAD(self) -> None:
        self._serve("HEAD")

    def do_PUT(self) -> None:
        self._serve("PUT")

    def do_DELETE(self) -> None:
        self._serve("DELETE")

    def do_PATCH(self) -> None:
        self._serve("PATCH")

    def do_OPTIONS(self) -> None:
        self._serve("OPTIONS")

    def _serve(self, method: str) -> None:
        self._sent = False
        self._body_read = False
        try:
            self._route(method)
        except _Refusal as refusal:
            self._refuse(refusal)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
            return
        except Exception:  # noqa: BLE001  (any unexpected error gives a plain 500)
            get_logger().error("request_failed", exc_info=sys.exc_info())
            if not self._sent:
                self._refuse(_Refusal(500, "internal", MSG_INTERNAL), api=self.path.startswith("/api/"))
        # The decision was made before any body was read; now the answer is out, drop what is left of the body.
        self._drain()

    # -- The gate -------------------------------------------------------------------------------------------------

    def _route(self, method: str) -> None:
        port = self.server.port
        self._check_host(port)
        # The standard library rewrites a target that starts with "//" into one with a single "/" before this point.
        # The gate reads the target as the client wrote it, so "//" is refused as the rules say.
        words = self.requestline.split()
        written = words[1] if len(words) >= 2 else self.path
        target, _, raw_query = written.partition("?")
        segments = split_target(target)
        if segments is None:
            raise _Refusal(404, "no_such_page", MSG_NO_PAGE, plain=True)
        is_api = bool(segments) and segments[0] == "api" and len(segments) > 1
        is_page = segments == ()
        is_asset = len(segments) == 2 and segments[0] == "assets"
        if not (is_api or is_page or is_asset):
            raise _Refusal(404, "no_such_page", MSG_NO_PAGE, plain=True)
        is_chat = is_api and segments[1] == "chat"
        allowed = {"POST"} if is_chat else {"GET", "POST"} if is_api else {"GET"}
        if method not in allowed:
            raise _Refusal(405, "method_not_allowed", "This action is not available here.", plain=not is_api)
        if is_api:
            site = self.headers.get("Sec-Fetch-Site")
            if site is not None and site not in ("same-origin", "none"):
                raise _Refusal(403, "cross_site", "This request came from another web page and was refused.")
        body: dict[str, Any] | None = None
        raw_body: bytes | None = None
        content_type: str | None = None
        if method == "POST":
            self._check_origin_and_token(port)
            if _is_photo_upload(method, segments):
                content_type = (self.headers.get("Content-Type") or "").strip().lower()
                raw_body = self._read_photo(content_type)
            else:
                body = self._read_body()
        pack: str | None = None
        folder: Path | None = None
        if is_api and segments[1] in ("packs", "shelf") and len(segments) >= 3:
            pack = segments[2]
            # The shelf holds spare parts only, so a shelf route accepts a Part_Pack name and nothing else.
            on_shelf_route = segments[1] == "shelf"
            folder = None if on_shelf_route and pack_kind(pack) != "part" else pack_dir(self.server.paths, pack)
            if folder is None:
                self._refuse_missing_pack(method, segments, pack)
        example: str | None = None
        example_folder: Path | None = None
        if is_api and segments[1] == "examples" and len(segments) >= 3:
            example = segments[2]
            example_folder = example_dir(self.server.paths, example)
            if example_folder is None:
                raise _Refusal(404, "no_such_example", MSG_NO_EXAMPLE)
        if is_page:
            self._send_page()
        elif is_asset:
            self._send_asset(segments[1])
        else:
            try:
                query = parse_qs(raw_query, keep_blank_values=True, max_num_fields=20)
            except ValueError:
                raise _Refusal(400, "bad_query", "That address is not valid. Go back to the Dashboard.") from None
            request = ApiRequest(
                method,
                segments,
                query,
                body,
                pack,
                folder,
                self.server,
                raw_body=raw_body,
                content_type=content_type,
                example=example,
                example_dir=example_folder,
            )
            response = self.server.app.handle(request)
            self._send_response(response)

    def _refuse_missing_pack(self, method: str, segments: tuple[str, ...], pack: str) -> None:
        """A Pack name that is not a Pack: an Example_Pack's name gets the example refusal for a change or a download."""
        is_change_or_download = method != "GET" or segments[-1] == "part.stl"
        if (
            is_change_or_download
            and pack_kind(pack) is not None
            and example_dir(self.server.paths, pack) is not None
        ):
            raise _Refusal(409, "example_read_only", MSG_EXAMPLE_READ_ONLY)
        raise _Refusal(404, "no_such_pack", MSG_NO_PACK)

    def _check_host(self, port: int) -> None:
        host = self.headers.get("Host")
        if host is None or host.lower() not in allowed_hosts(port):
            raise _Refusal(
                403,
                "wrong_host",
                f"This address is not BenchKeeper's. Open {public_address(port)} instead.",
                plain=True,
            )

    def _check_origin_and_token(self, port: int) -> None:
        origin = self.headers.get("Origin")
        if origin not in allowed_origins(port):
            raise _Refusal(403, "bad_origin", "This request did not come from the BenchKeeper page and was refused.")
        sent = self.headers.get(TOKEN_HEADER) or ""
        if not hmac.compare_digest(sent.encode("utf-8"), self.server.token.encode("utf-8")):
            raise _Refusal(
                403, "bad_token", "The BenchKeeper page is out of date. Reload the page (F5) and try again."
            )

    def _content_length(self) -> int:
        length = self.headers.get("Content-Length")
        if self.headers.get("Transfer-Encoding") is not None or length is None:
            raise _Refusal(411, "length_required", MSG_BAD_BODY)
        if not length.isascii() or not length.isdigit():
            raise _Refusal(400, "bad_body", MSG_BAD_BODY)
        return int(length)

    def _read_body(self) -> dict[str, Any]:
        content_type = (self.headers.get("Content-Type") or "").replace(" ", "").lower()
        if content_type not in ("application/json", "application/json;charset=utf-8"):
            raise _Refusal(415, "bad_content_type", MSG_BAD_BODY)
        length = self._content_length()
        if length > MAX_BODY_BYTES:
            raise _Refusal(413, "body_too_large", "That is too much text for one request. Make it shorter.")
        raw = self.rfile.read(length)
        self._body_read = True
        try:
            data = parse_strict_json(raw)
        except (StrictJSONError, ValueError):
            data = None
        if not isinstance(data, dict):
            raise _Refusal(400, "bad_body", MSG_BAD_BODY)
        return data

    def _read_photo(self, content_type: str) -> bytes:
        """The Photo upload: the one body that is not JSON and may be up to 10 MB, read in 64 KB pieces."""
        if content_type not in PHOTO_TYPES:
            raise _Refusal(415, "not_a_photo", MSG_NOT_A_PHOTO)
        length = self._content_length()
        if length > MAX_PHOTO_BYTES:
            raise _Refusal(413, "not_a_photo", MSG_NOT_A_PHOTO)
        pieces: list[bytes] = []
        left = length
        while left > 0:
            piece = self.rfile.read(min(PHOTO_CHUNK_BYTES, left))
            if not piece:
                raise _Refusal(400, "bad_body", MSG_BAD_BODY)
            pieces.append(piece)
            left -= len(piece)
        self._body_read = True
        return b"".join(pieces)

    def _drain(self) -> None:
        """After the answer is sent, end the connection cleanly when part of the request body is still unread.

        Closing a socket that still has unread data makes the system send a reset, and the client may then lose
        the answer. So: half-close the write side (the answer is delivered, then a normal end), then read and drop
        the rest of the declared body. The reading is bounded in bytes and in total time and never stores anything.
        """
        self.close_connection = True
        if self._body_read:
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
        except (OSError, ValueError):
            return
        left = min(max(length, 0), DRAIN_MAX_BYTES)
        deadline = time.monotonic() + DRAIN_MAX_SECONDS
        try:
            while left > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.connection.settimeout(remaining)
                piece = self.rfile.read1(min(PHOTO_CHUNK_BYTES, left))
                if not piece:
                    break
                left -= len(piece)
        except (OSError, ValueError):
            pass

    # -- Answers --------------------------------------------------------------------------------------------------

    def _refuse(self, refusal: _Refusal, api: bool | None = None) -> None:
        extra = {"Allow": "GET, POST"} if refusal.status == 405 else {}
        if refusal.plain and not api:
            self._send(refusal.status, refusal.message.encode("utf-8"), TEXT_TYPE, extra)
        else:
            body = json.dumps(error_body(refusal.code, refusal.message), ensure_ascii=False).encode("utf-8")
            self._send(refusal.status, body, JSON_TYPE, extra, api=True)

    def _send_response(self, response: ApiResponse) -> None:
        body = response.body
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        elif body is None:
            data = b""
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self._send(response.status, data, response.content_type, response.headers, api=True)

    def _send_page(self) -> None:
        nonce = secrets.token_urlsafe(16)
        try:
            template = self.server.page_path.read_text(encoding="utf-8")
        except OSError:
            get_logger().error("page_missing")
            raise _Refusal(500, "internal", MSG_INTERNAL, plain=True) from None
        page = render_page(
            template,
            nonce=nonce,
            token=self.server.token,
            instance=self.server.instance,
            system=self.server.system,
        )
        self._send(200, page.encode("utf-8"), HTML_TYPE, nonce=nonce)

    def _send_asset(self, name: str) -> None:
        entry = self.server.static_files.get(name)
        if entry is None:
            raise _Refusal(404, "no_such_page", MSG_NO_PAGE, plain=True)
        try:
            data = entry[0].read_bytes()
        except OSError:
            raise _Refusal(404, "no_such_page", MSG_NO_PAGE, plain=True) from None
        self._send(200, data, entry[1])

    def _send(
        self,
        status: int,
        data: bytes,
        content_type: str,
        extra: Mapping[str, str] | None = None,
        *,
        api: bool | None = None,
        nonce: str | None = None,
    ) -> None:
        # No Access-Control-Allow-* header is ever sent (Req 2.2).
        self._sent = True
        nonce = nonce or secrets.token_urlsafe(16)
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.send_header("Content-Security-Policy", content_security_policy(nonce))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if api if api is not None else self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)


def content_security_policy(nonce: str) -> str:
    """The CSP of every response; the nonce is only used by the page's inline import map."""
    return (
        f"default-src 'none'; script-src 'self' 'nonce-{nonce}' {THREE_URL}; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )


def render_page(template: str, *, nonce: str, token: str, instance: str, system: str) -> str:
    """Fill the page template's four placeholders (values are HTML-escaped)."""
    values = {"nonce": nonce, "token": token, "instance": instance, "system": system}
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", html.escape(value, quote=True))
    return template

