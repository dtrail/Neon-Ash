"""What every test needs: a save folder of its own, and a client that asks the real server over HTTP."""
import http.client
import json
import os
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME = os.path.join(ROOT, "game")
SAVE = os.environ["NEON_ASH_SAVE"] = tempfile.mkdtemp(prefix="neon_ash_test_")  # before the game is imported: never a real save
sys.path.insert(0, GAME)


def as_bytes(data):
    return json.dumps(data).encode()


class Answer:
    def __init__(self, status, headers, content):
        self.status_code, self.headers, self.content, self.text = status, headers, content, content.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.text)


class Client:
    _url = None

    def __init__(self):
        if Client._url is None:
            import server
            httpd = server.app.open(0)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            Client._url = f"http://127.0.0.1:{httpd.server_port}"

    def _ask(self, method, path, body=None, headers=None):
        con = http.client.HTTPConnection(self._url[7:], timeout=40)  # not urllib: the tests replace that one to play the providers
        try:
            con.request(method, path, body, {"Content-Type": "application/json"} | (headers or {}))
            r = con.getresponse()
            return Answer(r.status, r.headers, r.read())
        finally:
            con.close()

    def get(self, path, headers=None):
        return self._ask("GET", path, headers=headers)

    def post(self, path, json=None, headers=None):
        return self._ask("POST", path, as_bytes(json or {}), headers)
