from pathlib import Path
import sqlite3

import pytest
from fastapi.testclient import TestClient
from app.main import ROOT, create_app

BASE = "http://127.0.0.1:8765"
HEADERS = {"X-Studio-Client": "web"}

@pytest.fixture(autouse=True)
def isolation(tmp_path, monkeypatch):
    original = sqlite3.connect
    formal = ROOT / "data" / "studio.db"
    previous = formal.stat().st_mtime_ns if formal.exists() else None
    def guarded(path, *args, **kwargs):
        if path != ":memory:":
            if str(path).startswith("file:"):
                from urllib.parse import urlsplit
                from urllib.request import url2pathname
                path_check = url2pathname(urlsplit(str(path)).path)
            else:
                path_check = path
            assert Path(path_check).resolve().is_relative_to(tmp_path.resolve()), "outside isolated test database"
        return original(path, *args, **kwargs)
    monkeypatch.setattr(sqlite3, "connect", guarded)
    yield
    assert (formal.stat().st_mtime_ns if formal.exists() else None) == previous

@pytest.fixture
def db(tmp_path):
    return tmp_path / "synthetic.db"

@pytest.fixture
def application(db):
    return create_app(db)

@pytest.fixture
def client(application):
    with TestClient(application, base_url=BASE, headers=HEADERS, raise_server_exceptions=False) as client:
        yield client

def send(client, path, body=None, status=200, method=None, headers=None):
    response = client.request(method or ("GET" if body is None else "POST"), "/api/v1"+path, json=body, headers=headers)
    assert response.status_code == status, (path, response.status_code, response.text)
    return response.json()

def project(client, code="SYN-A"):
    return send(client, "/projects", {"code":code,"name":"合成專案","workspace_path":"C:\\Synthetic","description":"合成背景"}, 201)

def task(client, pid, **extra):
    return send(client, "/tasks", {"project_id":pid,"title":"合成任務","acceptance_criteria":"合成驗收","description":"合成說明",**extra}, 201)

def move(client, tid, target, status=200, **extra):
    row = send(client, f"/tasks/{tid}")
    return send(client, f"/tasks/{tid}/transition", {"to_status":target,"expected_version":row["version"],**extra}, status)

def blocker(client, t, **extra):
    return send(client,"/blockers",{"project_id":t["project_id"],"task_id":t["id"],"title":"合成阻塞",
                                   "severity":"high","kind":"blocker","blocks_task":1,**extra},201)

def evidence(client,t):
    return send(client,"/evidence",{"project_id":t["project_id"],"task_id":t["id"],"title":"合成證據",
                                    "evidence_type":"test_report","content":"合成輸出","result":"PASS"},201)
