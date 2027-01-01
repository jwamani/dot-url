"""A small copy of Telegram on this machine, to see the messages without an account.

Open http://localhost:8081. It accepts what the real one accepts, and refuses the mistakes that are
easy to make. Messages are forgotten when it stops.
"""

import json
import re
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ADDRESS = ("127.0.0.1", 8081)
LONGEST_MESSAGE = 4096
TAGS = re.compile(r"</?(?:b|i|u|s|code|pre|a)(?: href=\"[^\"]*\")?>")
SEND = re.compile(r"^/bot\d+:[\w-]+/sendMessage$")
PAGE = """<!doctype html><meta charset=utf-8><meta http-equiv=refresh content=3>
<title>Telegram stand-in</title><style>
body {{ font: 16px system-ui; background: #cfe0ec; max-width: 34rem; margin: 2rem auto;
    padding: 0 1rem }}
p {{ background: #fff; color: #111; border-radius: .8rem; padding: .7rem 1rem;
    white-space: pre-wrap; overflow-wrap: anywhere }}
small {{ color: #567; display: block; margin-top: .4rem }}
</style><h1>Messages</h1>{messages}"""

messages: deque[tuple[str, bool, str]] = deque(maxlen=100)


def problem_with(path: str, message: dict[str, object]) -> tuple[int, str] | None:
    if not SEND.match(path):
        return 401, "Unauthorized"
    if not re.fullmatch(r"-?\d+", str(message.get("chat_id", ""))):
        return 400, "Bad Request: chat not found"
    text = str(message.get("text", ""))
    if not text.strip():
        return 400, "Bad Request: message text is empty"
    if len(text) > LONGEST_MESSAGE:
        return 400, "Bad Request: message is too long"
    if "<" in TAGS.sub("", text):
        return 400, "Bad Request: can't parse entities"
    return None


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length", 0))
        message = json.loads(self.rfile.read(size))
        problem = problem_with(self.path, message)
        if problem is not None:
            status, description = problem
            self._answer(status, {"ok": False, "error_code": status, "description": description})
            return
        silent = str(message.get("disable_notification", "")).lower() == "true"
        messages.appendleft(
            (time.strftime("%H:%M:%S UTC", time.gmtime()), silent, str(message["text"]))
        )
        print(f"{'silent' if silent else 'RINGS'}: {message['text']}", flush=True)
        chat = {"id": int(str(message["chat_id"])), "type": "private"}
        result = {"message_id": len(messages), "date": int(time.time()), "chat": chat}
        self._answer(200, {"ok": True, "result": result})

    def do_GET(self) -> None:
        # The text was checked above, so it holds no tags except harmless ones.
        shown = "".join(
            f"<p>{text}<small>{at}, {'silent' if silent else 'the phone rings'}</small></p>"
            for at, silent, text in messages
        )
        page = PAGE.format(messages=shown or "<p>Nothing yet.</p>").encode()
        self._send(200, "text/html; charset=utf-8", page)

    def _answer(self, status: int, body: dict[str, object]) -> None:
        self._send(status, "application/json", json.dumps(body).encode())

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """Say nothing about each request: the address holds the secret token."""


if __name__ == "__main__":
    ThreadingHTTPServer(ADDRESS, Handler).serve_forever()
