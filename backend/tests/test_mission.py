import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from app import db as data
from app.main import ROOT, create_app
from conftest import BASE, HEADERS, blocker, evidence, move, project, send, task

def test_T_DB_01(db):
    data.initialize(db, db.parent/"backups")
    with data.connection(db) as c:
        catalog = data.schema(c)
        assert {kind:sum(row[0]==kind for row in catalog) for kind in ("table","trigger","index")} == {"table":9,"trigger":8,"index":9}
        assert c.execute("SELECT count(*) FROM schema_migrations").fetchone()[0]==2
        assert c.execute("SELECT count(*) FROM ai_agents").fetchone()[0]==5

def test_T_DB_02(client,db):
    project(client)
    with data.connection(db) as c:
        before=list(c.iterdump())
    for _ in range(2):
        data.initialize(db,db.parent/"backups")
    with data.connection(db) as c:
        assert list(c.iterdump())==before

def test_T_DB_03(db,monkeypatch):
    monkeypatch.setattr(data,"CHECKSUMS",("0"*64, data.CHECKSUMS[1]))
    with pytest.raises(RuntimeError,match="checksum"):
        data.initialize(db,db.parent/"backups")
    assert not db.exists()

def test_T_DB_04(db):
    with data.connection(db) as c:
        c.execute("PRAGMA user_version=100")
    before=db.read_bytes()
    with pytest.raises(RuntimeError,match="AHEAD"):
        data.initialize(db,db.parent/"backups")
    assert db.read_bytes()==before

def test_T_DB_05(db):
    data.initialize(db,db.parent/"backups")
    with data.connection(db) as c:
        c.execute("CREATE TABLE synthetic_drift(id)")
    before=db.read_bytes()
    with pytest.raises(RuntimeError,match="DRIFT"):
        data.initialize(db,db.parent/"backups")
    assert db.read_bytes()==before

def test_T_DB_06(client,db):
    a,b=project(client),project(client,"SYN-B")
    t=task(client,a["id"])
    with data.connection(db) as c:
        assert data.scalar(c,"PRAGMA foreign_keys")==1
        with pytest.raises(sqlite3.IntegrityError,match="FOREIGN KEY"):
            c.execute("""INSERT INTO blockers(project_id,task_id,kind,title,severity,created_at,updated_at)
                         VALUES (?,?,'blocker','synthetic','high','t','t')""",(b["id"],t["id"]))

def test_T_DB_07(client,db):
    p=project(client)
    t=task(client,p["id"])
    e=evidence(client,t)
    move(client,t["id"],"in_progress")
    send(client,"/approvals",{"task_id":t["id"],"result":"PASS","reviewer":"合成","summary":"合成","evidence_ids":[e["id"]]},201)
    with data.connection(db) as c:
        for sql in ("UPDATE task_events SET summary='synthetic'", "DELETE FROM task_events",
                    "UPDATE approvals SET summary='synthetic'", "DELETE FROM approvals",
                    "DELETE FROM evidence", "DELETE FROM projects", "DELETE FROM tasks",
                    "UPDATE evidence SET id=100,voided_at='t',void_reason='synthetic'"):
            with pytest.raises(sqlite3.IntegrityError,match="immutable|only|cannot"):
                c.execute(sql)
        c.execute("UPDATE evidence SET voided_at='t',void_reason='synthetic'")
        with pytest.raises(sqlite3.IntegrityError,match="only"):
            c.execute("UPDATE evidence SET void_reason='other'")

@pytest.mark.parametrize("sql",[
    "UPDATE tasks SET status='done'","UPDATE tasks SET due_date='2026-02-30'",
    "UPDATE tasks SET status='blocked'","UPDATE tasks SET status_before_block='todo'",
    """INSERT INTO approvals(project_id,task_id,result,reviewer,summary,created_at)
       VALUES(1,1,'PASS_LIMITED','syn','syn','t')""",
])
def test_T_DB_08(client,db,sql):
    task(client,project(client)["id"])
    with data.connection(db) as c, pytest.raises(sqlite3.IntegrityError,match="CHECK"):
        c.execute(sql)

def test_T_DB_09(client,db,monkeypatch):
    project(client)
    saved=send(client,"/system/backups",{})
    verified=send(client,"/system/backups/"+saved["file_name"]+"/verify",{})
    path=db.parent/"backups"/saved["file_name"]
    before=path.read_bytes()
    assert verified["verified"] and hashlib.sha256(before).hexdigest()==saved["sha256"]
    class Frozen:
        @classmethod
        def now(cls, tz):
            from datetime import datetime
            return datetime.strptime(path.stem, "studio-%Y%m%d-%H%M%S")
    monkeypatch.setattr(data,"datetime",Frozen)
    send(client,"/system/backups",{},500)
    assert path.read_bytes()==before and path.with_suffix(".failure.json").exists()

STATES=("todo","in_progress","review","blocked","done","cancelled")
LEGAL={
    "todo":{"in_progress","blocked","cancelled"},"in_progress":{"todo","review","blocked","cancelled"},
    "review":{"in_progress","done","blocked","cancelled"},"blocked":{"cancelled"},
    "done":{"in_progress"},"cancelled":{"todo"},
}
@pytest.mark.parametrize("before",STATES)
@pytest.mark.parametrize("target",STATES)
def test_T_SVC_01(client,db,before,target):
    t=task(client,project(client)["id"])
    with data.connection(db) as c:
        c.execute("UPDATE tasks SET status=?,status_before_block=?,verification_result=?",(
                    before,"todo" if before=="blocked" else None,"PASS" if before in ("review","done") else "NOT_VERIFIED"))
    ok=target in LEGAL[before]
    result=move(client,t["id"],target,200 if ok else 409,reason="合成理由",
                **({"blocker":{"title":"合成阻塞","severity":"high"}} if target=="blocked" else {}))
    if ok:
        assert result["status"]==target
    else:
        assert result["error"]["code"]=="INVALID_TRANSITION"
        assert send(client,f"/tasks/{t['id']}")["status"]==before

def test_T_SVC_02(client):
    t=task(client,project(client)["id"])
    move(client,t["id"],"in_progress")
    one,two=blocker(client,t),blocker(client,t)
    for item,status in ((one,"blocked"),(two,"in_progress")):
        send(client,f"/blockers/{item['id']}/close",{"expected_version":1,"status":"resolved","resolution":"合成處置"})
        assert send(client,f"/tasks/{t['id']}")["status"]==status
    events=send(client,f"/tasks/{t['id']}/events")["items"]
    assert [x["event_type"] for x in events]==["status_changed","blocker_closed","blocker_closed","blocker_opened","status_changed","blocker_opened","status_changed","created"]

def test_T_SVC_03(client,db):
    t=task(client,project(client)["id"])
    blocker(client,t)
    move(client,t["id"],"in_progress",409)
    move(client,t["id"],"cancelled",reason="合成取消")
    payload={"project_id":t["project_id"],"task_id":t["id"],"title":"合成阻塞","severity":"high","kind":"blocker","blocks_task":1}
    send(client,"/blockers",payload,409)
    with data.connection(db) as c:
        c.execute("UPDATE tasks SET status='done',verification_result='PASS'")
    send(client,"/blockers",payload,409)

def test_T_SVC_04(client):
    p=project(client);t=task(client,p["id"]); other=task(client,p["id"])
    e=evidence(client,t); foreign=evidence(client,other)
    move(client,t["id"],"in_progress")
    values={"task_id":t["id"],"result":"PASS","reviewer":"合成","summary":"合成"}
    assert send(client,"/approvals",values,422)["error"]["code"]=="EVIDENCE_REQUIRED"
    send(client,"/approvals",{**values,"evidence_ids":[foreign["id"]]},422)
    send(client,f"/evidence/{e['id']}/void",{"reason":"合成作廢"})
    send(client,"/approvals",{**values,"evidence_ids":[e["id"]]},422)
    active=evidence(client,t)
    send(client,"/approvals",{**values,"result":"PASS_LIMITED","evidence_ids":[active["id"]]},422)
    send(client,"/approvals",{**values,"result":"SKIP","conditions":"合成不適用"},422)
    send(client,"/approvals",{**values,"evidence_ids":[active["id"]]},201)
    updated=send(client,f"/tasks/{t['id']}")
    assert (updated["status"],updated["verification_result"])==("in_progress","PASS")
    move(client,t["id"],"review");move(client,t["id"],"done")
    send(client,"/approvals",values,409)

def test_T_SVC_05(client):
    p=project(client);path=f"/projects/{p['id']}"
    send(client,path,{"name":"合成新版","expected_version":1},method="PATCH")
    error=send(client,path,{"name":"合成舊版","expected_version":1},409,"PATCH")
    assert error["error"]["code"]=="VERSION_CONFLICT" and send(client,path)["name"]=="合成新版"

def test_T_SVC_06(client):
    p=project(client);t=task(client,p["id"]); path=f"/projects/{p['id']}/archive"
    send(client,path,{"expected_version":1,"confirm_code":"BAD"},422)
    move(client,t["id"],"in_progress")
    send(client,path,{"expected_version":1,"confirm_code":p["code"]},409)
    move(client,t["id"],"todo")
    send(client,path,{"expected_version":1,"confirm_code":p["code"]})
    send(client,"/tasks",{"project_id":p["id"],"title":"合成任務"},409)

@pytest.mark.parametrize("value",["sk-"+"a"*20,"sk-ant-"+"a"*20,"ghp_"+"a"*20,"github_pat_"+"a"*20,"AKIA"+"A"*16,
                                   "xoxb-"+"b"*20,"xoxp-"+"b"*20,"Bearer "+"c"*20,"-----BEGIN RSA PRIVATE KEY-----","api_key="+"d"*20],
                         ids=["openai","anthropic","github-classic","github-fine-grained","aws","slack-bot","slack-user","bearer","pem","assignment"])
def test_T_SVC_07(client,db,value,capsys):
    response=client.post("/api/v1/projects",json={"code":"SYN","name":value})
    assert response.status_code==422 and response.json()["error"]["code"]=="SECRET_DETECTED"
    assert value not in response.text
    assert send(client,"/projects")["total"]==0
    assert send(client,"/projects",{"code":"SYN","name":"合成：token 化，密碼欄位說明"},201)["id"]
    captured=capsys.readouterr()
    assert value not in captured.out + captured.err
    assert value not in (db.parent/"logs"/"requests.log").read_text(encoding="utf-8")

def test_extended_approval_controls(client):
    t=task(client,project(client)["id"])
    e=evidence(client,t)
    move(client,t["id"],"in_progress")
    body={"task_id":t["id"],"reviewer":"合成人工","summary":"合成審查"}
    send(client,"/approvals",{**body,"result":"PASS_LIMITED","conditions":"合成範圍","evidence_ids":[e["id"]]},422)
    limited=send(client,"/approvals",{**body,"result":"PASS_LIMITED","conditions":"合成範圍",
        "unverified_items":"合成瀏覽器操作","evidence_ids":[e["id"]]},201)
    assert limited["conditions"]=="限定範圍：合成範圍\n未驗證事項：合成瀏覽器操作"
    skipped=send(client,"/approvals",{**body,"result":"SKIP","conditions":"合成不適用","human_approved":True},201)
    assert skipped["result"]=="SKIP"
    event=send(client,f"/tasks/{t['id']}/events")["items"][0]
    assert json.loads(event["payload_json"])["human_approved"] is True

@pytest.mark.parametrize("agent_code",["claude_code","codex","muse","chatgpt"])
def test_T_SVC_08(client,db,agent_code):
    t=task(client,project(client)["id"])
    with data.connection(db) as c:
        c.execute("UPDATE tasks SET updated_at='2026-12-11T12:00:00+08:00' WHERE id=?",(t["id"],))
    agent=next(a for a in send(client,"/agents")["items"] if a["code"]==agent_code)
    prefix=f"/tasks/{t['id']}"
    arguments={"agent_id":agent["id"],"include":{"project_context":True}}
    before=send(client,prefix+"/events")["total"]
    generated=send(client,prefix+"/instructions/preview",arguments)
    assert generated==send(client,prefix+"/instructions/preview",arguments)
    assert send(client,prefix+"/events")["total"]==before
    text=generated["text"]
    assert text==(Path(__file__).parent/"golden"/(agent_code+".txt")).read_text(encoding="utf-8").rstrip("\n")
    assert ("C:\\Synthetic" in text)==(agent_code in ("claude_code","codex"))
    assert "## 八、" not in text
    issue=send(client,prefix+"/instructions/issue",{"agent_id":agent["id"],"text":text})
    assert json.loads(issue["payload_json"])["text_sha256"]==hashlib.sha256(text.encode()).hexdigest()

def test_T_API_01(client,monkeypatch):
    from app import main
    def broken(_):
        raise RuntimeError("private synthetic detail")
    monkeypatch.setattr(main,"dashboard",broken)
    project(client)
    examples=[("/projects",{"name":""},422),("/tasks/999",None,404),("/projects",{"code":"SYN-A","name":"合成"},409),("/dashboard",None,500)]
    for url,body,status in examples:
        result=send(client,url,body,status)["error"]
        assert set(result)=={"code","message","details"} and any("\u4e00"<=c<="\u9fff" for c in result["message"])
        assert "private synthetic detail" not in str(result)

def test_T_API_02(client):
    base={"code":"SYN","name":"合成"}
    for headers in ({"X-Studio-Client":""},{"Host":"evil.invalid"},{"Origin":"https://evil.invalid"},{"Sec-Fetch-Site":"cross-site"},{"Content-Type":"text/plain"}):
        result=send(client,"/projects",base,403,headers=headers)
        assert result["error"]["code"]=="FORBIDDEN_ORIGIN"
    send(client,"/projects",base,201,headers={"Origin":BASE,"Sec-Fetch-Site":"same-origin"})

def test_T_API_03(client):
    p=project(client);t=task(client,p["id"]);b=blocker(client,t);e=evidence(client,t)
    send(client,"/approvals",{"task_id":t["id"],"result":"PASS","reviewer":"合成","summary":"合成","evidence_ids":[e["id"]]},201)
    cases={
        "projects":("q=合成&status=active","priority=P0&status=paused"),
        "tasks":(f"project_id={p['id']}&status[]=blocked","status=done&priority=P0"),
        "blockers":("kind=blocker&severity=high","status=resolved&severity=low"),
        "evidence":(f"task_id={t['id']}&result=PASS","result=FAIL&evidence_type=log"),
        "approvals":(f"task_id={t['id']}&result=PASS","result=FAIL&task_id=999"),
    }
    for resource,(matches,misses) in cases.items():
        result=send(client,f"/{resource}?{matches}&page_size=1000")
        assert result["total"]==1 and result["page_size"]==100
        assert send(client,f"/{resource}?{misses}")["total"]==0

def test_T_API_04(db,tmp_path):
    dist=tmp_path/"dist";dist.mkdir()
    (dist/"index.html").write_text('<div id="root"></div>')
    with TestClient(create_app(db,dist=dist),base_url=BASE,headers=HEADERS) as c:
        assert c.get("/tasks/123").text=='<div id="root"></div>'
        assert send(c,"/nope",status=404)["error"]["code"]=="NOT_FOUND"

def test_T_ISO_01():
    with pytest.raises(AssertionError,match="isolated"):
        sqlite3.connect(ROOT/"data"/"studio.db")

def test_T_IMP_01():
    code = """
import sys
def audit(event,args):
    if event in ('sqlite3.connect','socket.bind','os.mkdir','subprocess.Popen') or event=='open' and args[2] & 3:
        raise AssertionError(event)
sys.addaudithook(audit)
import app.main
print('import OK')
"""
    result=subprocess.run([sys.executable,"-B","-c",code],cwd=ROOT/"backend",capture_output=True,text=True,timeout=10)
    assert result.returncode==0 and result.stdout.strip()=="import OK",result.stderr
