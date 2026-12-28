import argparse
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import threading
import time
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser

import uvicorn

from .db import now, safe_path
from .main import ROOT, create_app

PORT = 8765
OPENER = build_opener(ProxyHandler({}))

def call(port, path, token="", body=None, challenge=""):
    request = Request(f"http://127.0.0.1:{port}/api/v1/{path}",
                      data=None if body is None else json.dumps(body).encode(),
                      headers={"X-Studio-Instance": token, "X-Studio-Challenge": challenge, "X-Studio-Client": "web",
                               "Content-Type": "application/json"})
    with OPENER.open(request, timeout=2) as response:
        return json.load(response)

def listener(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind(("127.0.0.1", port))
        sock.listen(socket.SOMAXCONN)
    except OSError:
        sock.close()
        raise
    return sock

def own_instance(marker, port):
    safe_path(marker)
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        if data["port"] != port or not isinstance(data["instance"], str):
            return None
        nonce = secrets.token_hex(32)
        expected = hmac.digest(data["instance"].encode(), nonce.encode(), "sha256").hex()
        proof = call(port, "health", challenge=nonce).get("instance_proof", "")
        if isinstance(proof, str) and hmac.compare_digest(proof, expected):
            return data
    except (OSError, ValueError, KeyError, TypeError):
        return None

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--test-db", type=Path)
    parser.add_argument("--test-port", type=int)
    args = parser.parse_args()
    db = ROOT / "data" / "studio.db"
    port = PORT
    if args.test_db or args.test_port:
        if not (args.test_db and args.test_port and args.no_browser and 1024 <= args.test_port <= 65535 and args.test_port != PORT):
            parser.error("測試服務必須指定獨立資料庫、測試連接埠及 --no-browser")
        safe_path(args.test_db.absolute())
        db = args.test_db.resolve()
        allowed = (Path(tempfile.gettempdir()).resolve(), ROOT / ".test")
        if not any(db.is_relative_to(parent) for parent in allowed) or not db.parent.name.startswith("studio-e2e-"):
            parser.error("測試資料庫必須位於隔離的 studio-e2e-* 目錄")
        port = args.test_port
    if sys.version_info[:3] != (3, 12, 10):
        parser.error("需要 Python 3.12.10")
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        parser.error("找不到前端建置成果")
    marker = db.parent / "run" / "server.json"
    safe_path(marker)
    url = f"http://127.0.0.1:{port}"
    try:
        sock = listener(port)
    except OSError:
        if own_instance(marker, port):
            print(url, flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            return 0
        print(f"連接埠 {port} 已被其他程序使用。", file=sys.stderr)
        return 1
    with sock:
        token = secrets.token_urlsafe(32)
        app = create_app(db, port=port, instance=token, dev=os.environ.get("STUDIO_DEV") == "1")
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False,
                                              proxy_headers=False, workers=1, log_level="warning"))
        app.state.server = server
        marker.parent.mkdir(parents=True, exist_ok=True)
        temporary = marker.with_name(f"server-{os.getpid()}.tmp")
        with temporary.open("x", encoding="utf-8") as output:
            json.dump(dict(pid=os.getpid(), parent_pid=os.getppid(), port=port, started_at=now(), instance=token), output)
        temporary.replace(marker)

        def ready():
            deadline = time.monotonic() + 15
            while not server.started and not server.should_exit and time.monotonic() < deadline:
                time.sleep(.05)
            if server.started and not server.should_exit:
                print(url, flush=True)
                if not args.no_browser:
                    webbrowser.open(url)
        threading.Thread(target=ready, daemon=True).start()
        try:
            server.run(sockets=[sock])
            return 0 if server.started else 1
        finally:
            marker.unlink(missing_ok=True)

if __name__ == "__main__":
    raise SystemExit(main())
