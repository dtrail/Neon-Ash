"""A very small web server on top of Python's own one, so that the game needs nothing but Python: no pip, no compiler, and
the same on a phone, a PC or a Raspberry Pi.

    app = App(hosts={"127.0.0.1"})

    @app.get("/api/things/{name}")
    def thing(name: str, wait: float = 0): return {"name": name}     # dict/list -> JSON

    @app.post("/api/things")
    def add(data: dict): …                                           # `data` = the JSON body

It has no login, so only this device's own pages may talk to it: a foreign Host (DNS rebinding) or a foreign Origin (any
website the browser has open) is refused.
"""
import contextlib
import inspect
import json
import os
import re
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

MAX_BODY = 2_000_000


def ranged(r, headers):
    """Browsers ask for sound in pieces, and Safari plays nothing without that."""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", (headers.get("Range") or "").strip())
    if r.status_code != 200 or r.headers.get("Accept-Ranges") != "bytes" or not m or not (m[1] or m[2]):
        return r
    size = len(r.body)
    first, last = (int(m[1]), min(int(m[2] or size), size - 1)) if m[1] else (max(0, size - int(m[2])), size - 1)
    if first > last:
        return Response(b"", r.media_type, 416, {"Content-Range": f"bytes */{size}"})
    return Response(r.body[first:last + 1], r.media_type, 206, r.headers | {"Content-Range": f"bytes {first}-{last}/{size}"})


class HTTPException(Exception):
    def __init__(self, status_code, detail=""):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


class Response:
    def __init__(self, content=b"", media_type="text/plain; charset=utf-8", status_code=200, headers=None):
        self.body = content.encode("utf-8") if isinstance(content, str) else content
        self.media_type, self.status_code, self.headers = media_type, status_code, headers or {}


def as_json(data, status=200):
    return Response(json.dumps(data, ensure_ascii=False), "application/json", status)


class App:
    def __init__(self, hosts):
        self.hosts, self.routes, self.httpd = set(hosts), [], None
        self.large = {}  # address -> how much may be sent there, if it is more than usual
        self.trace = getattr(self, "trace", None)  # (client, what) for every step of a connection, if wanted

    def _route(self, method, path):
        def add(call):
            pattern = re.compile("".join(f"(?P<{p[1:-1]}>[^/]+)" if p.startswith("{") else re.escape(p) for p in re.split(r"(\{\w+\})", path)))
            self.routes.append((method, pattern, call, inspect.signature(call).parameters))
            return call
        return add

    def get(self, path):
        return self._route("GET", path)

    def post(self, path):
        return self._route("POST", path)

    def allowed(self, headers):
        host, origin = headers.get("Host") or "", headers.get("Origin")
        return urlsplit("//" + host).hostname in self.hosts and (not origin or urlsplit(origin).netloc == host)

    def answer(self, method, target, headers, body=b"", client=""):
        """-> Response, whatever happens."""
        try:
            if not self.allowed(headers):
                raise HTTPException(403, "Only the pages of this device may use this server.")
            url = urlsplit(target)
            found = [(call, wants, m) for verb, pattern, call, wants in self.routes if verb == method for m in [pattern.fullmatch(url.path)] if m]
            if not found:
                raise HTTPException(404, "Not found")
            call, wants, m = found[0]
            given = dict(parse_qsl(url.query)) | {k: unquote(v) for k, v in m.groupdict().items()}
            args = {}
            for name, p in wants.items():
                if name == "raw":  # a file as it is
                    args[name] = body
                elif name == "data":
                    args[name] = json.loads(body or b"{}")
                    if not isinstance(args[name], dict):
                        raise ValueError("JSON object expected")
                elif name in given:
                    args[name] = p.annotation(given[name]) if p.annotation in (int, float) else given[name]
                elif p.default is p.empty:
                    raise ValueError(f"{name} is missing")
            out = call(**args)
            return ranged(out, headers) if isinstance(out, Response) else as_json(out)
        except HTTPException as e:
            return as_json({"detail": e.detail}, e.status_code)
        except ValueError as e:
            return as_json({"detail": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            return as_json({"detail": f"{type(e).__name__}: {e}"}, 500)

    def open(self, port, host="127.0.0.1"):
        """Takes the port -> the server, not yet answering. OSError = in use."""
        app = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version, timeout = "HTTP/1.1", 75  # an idle connection of a closed page ends by itself

            def log_message(self, *a):
                pass

            def note(self, what):
                if app.trace:
                    app.trace(self.client_address[0], what)

            def setup(self):
                super().setup()
                self.note("connected")

            def finish(self):
                with contextlib.suppress(OSError):
                    super().finish()
                self.note("closed")

            def _do(self):
                size = int(self.headers.get("Content-Length") or 0)
                if size > app.large.get(self.path.split("?")[0], MAX_BODY):
                    self.close_connection = True
                    r = as_json({"detail": "Too large"}, 413)
                else:
                    self.note(f"asks {self.command} {self.path.split('?')[0]}")
                    r = app.answer(self.command, self.path, self.headers, self.rfile.read(size) if size else b"", self.client_address[0])
                try:
                    self.send_response(r.status_code)
                    for k, v in ({"Content-Type": r.media_type, "Content-Length": len(r.body), "X-Content-Type-Options": "nosniff",
                                  "Cache-Control": "no-store"} | r.headers).items():
                        self.send_header(k, str(v))
                    self.end_headers()
                    self.wfile.write(r.body)
                    self.wfile.flush()
                    self.note(f"answered {r.status_code}, {len(r.body)} bytes")
                except OSError as e:  # the page is gone: what it asked for is done all the same
                    self.close_connection = True
                    self.note(f"could not answer: {e}")

            do_GET = do_POST = _do

        class Server(ThreadingHTTPServer):
            daemon_threads, allow_reuse_address = True, os.name != "nt"  # Windows would share the port with a second server
            request_queue_size = 32

            def handle_error(self, request, client_address):
                if not isinstance(sys.exc_info()[1], OSError):
                    super().handle_error(request, client_address)

        self.httpd = Server((host, port), Handler)
        return self.httpd

    def close(self, delay=0.4):
        """Ends serve_forever() a moment later, so that the page still gets its answer."""
        def end():
            time.sleep(delay)
            self.httpd.shutdown()
        threading.Thread(target=end, daemon=True).start()
