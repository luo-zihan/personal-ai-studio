from contextlib import contextmanager
import argparse
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
OPENER = build_opener(ProxyHandler({}))

def request(port,path,body=None,expected=200,method=None,extra=None):
    headers={"Content-Type":"application/json","X-Studio-Client":"web",**(extra or {})}
    request=Request(f"http://127.0.0.1:{port}{path}",headers=headers,method=method,
                    data=None if body is None else json.dumps(body).encode())
    try:
        reply=OPENER.open(request,timeout=2)
    except HTTPError as http_error:
        reply=http_error
    with reply:
        assert reply.status==expected,(path,reply.status,expected)
        return json.load(reply) if "application/json" in reply.headers.get("content-type","") else reply.read()

@contextmanager
def server(db,port):
    official=ROOT/"data"/"studio.db"
    assert db.resolve()!=official.resolve() and db.parent.name.startswith("studio-e2e-")
    argv=[sys.executable,"-B","-m","app","--no-browser","--test-db",str(db),"--test-port",str(port)]
    process=subprocess.Popen(argv,cwd=ROOT/"backend")
    marker=db.parent/"run"/"server.json"
    try:
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if process.poll() is not None:
                raise RuntimeError("測試服務提早結束")
            try:
                if request(port,"/api/v1/health")["status"]=="ok":
                    break
            except (OSError,URLError):
                time.sleep(.1)
        else:
            raise RuntimeError("測試服務未就緒")
        yield argv
    finally:
        if process.poll() is None and marker.is_file():
            record=json.loads(marker.read_text(encoding="utf-8"))
            assert process.pid in (record["pid"],record.get("parent_pid")) and record["port"]==port
            try:
                request(port,"/api/v1/system/shutdown",{"confirmed":True},
                        extra={"X-Studio-Instance":record["instance"]})
            except OSError:
                pass
        try:
            assert process.wait(timeout=10)==0
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=5)
            raise
        assert not marker.exists()

def smoke(db,port,browser=None):
    def api(path,body=None,expected=200,method=None,extra=None):
        return request(port,"/api/v1"+path,body,expected,method,extra)

    with server(db,port) as args:
        assert b'<div id="root">' in request(port,"/")
        assert b'<div id="root">' in request(port,"/tasks/1")
        html=request(port,"/").decode()
        asset=html.split('src="')[1].split('"')[0]
        assert len(request(port,asset))>1000
        if browser is not None:
            command=[str(browser),"--headless","--disable-gpu","--no-first-run","--disable-background-networking",
                     "--disable-component-update","--disable-sync","--no-proxy-server","--dump-dom",
                     "--virtual-time-budget=3000",f"--user-data-dir={db.parent/'browser-profile'}",
                     f"http://127.0.0.1:{port}/"]
            output=subprocess.run(command,capture_output=True,timeout=25)
            dom=output.stdout.decode("utf-8")
            if output.returncode != 0:
                diagnostics = output.stderr.decode("utf-8", errors="replace")
                denied = "Access is denied" in diagnostics or "0x5" in diagnostics or "access denied" in diagnostics.lower()
                raise RuntimeError(f"瀏覽器結束碼 {output.returncode}；環境拒絕存取訊號={denied}")
            assert "儀表板" in dom and 'class="metric"' in dom, (
                "瀏覽器未完成儀表板呈現", len(dom), 'id="root"' in dom, "儀表板" in dom
            )
            print("PASS installed browser rendered navigation and database metrics",flush=True)
        p=api("/projects",{"code":"SYN-E2E","name":"合成 E2E 專案"},201)
        project_path=f"/projects/{p['id']}"
        p=api(project_path,{"name":"合成 E2E 已編輯","expected_version":p["version"]},method="PATCH")
        assert api("/projects?q=E2E&status=active")["items"][0]["name"]==p["name"]
        t=api("/tasks",{"project_id":p["id"],"title":"合成 E2E 任務","acceptance_criteria":"合成驗收",
                       "scope_allowed":"讀取合成規格"},201)
        path=f"/tasks/{t['id']}"
        t=api(path,{"title":"合成 E2E 已編輯","expected_version":t["version"]},method="PATCH")
        assert api("/tasks?status=todo&q=E2E")["items"][0]["id"]==t["id"]

        def move(target,expected=200):
            return api(path+"/transition",{"to_status":target,"expected_version":api(path)["version"]},expected)

        codex=next(a for a in api("/agents")["items"] if a["code"]=="codex")
        preview=api(path+"/instructions/preview",{"agent_id":codex["id"]})
        event=api(path+"/instructions/issue",{"agent_id":codex["id"],"text":preview["text"]})
        assert json.loads(event["payload_json"])["text_sha256"]==hashlib.sha256(preview["text"].encode()).hexdigest()
        assert move("done",409)["error"]["code"]=="INVALID_TRANSITION"
        assert move("in_progress")["status"]=="in_progress"
        b=api("/blockers",{"project_id":p["id"],"task_id":t["id"],"kind":"blocker","title":"合成阻塞",
                           "severity":"high","blocks_task":1},201)
        assert api(path)["status"]=="blocked" and api("/dashboard")["counts"]["blocked"]==1
        api(f"/blockers/{b['id']}/close",{"status":"resolved","resolution":"合成解除","expected_version":b["version"]})
        assert api(path)["status"]=="in_progress"
        move("review")
        approval={"task_id":t["id"],"result":"PASS","reviewer":"合成審查","summary":"合成通過"}
        assert api("/approvals",approval,422)["error"]["code"]=="EVIDENCE_REQUIRED"
        e=api("/evidence",{"project_id":p["id"],"task_id":t["id"],"evidence_type":"test_report","title":"合成證據",
                            "content":"合成測試完成","result":"PASS"},201)
        api("/approvals",{**approval,"evidence_ids":[e["id"]]},201)
        assert move("done")["status"]=="done"
        assert [event["event_type"] for event in reversed(api(path+"/events")["items"])]==[
            "created","updated","instruction_issued","status_changed","blocker_opened","status_changed",
            "blocker_closed","status_changed","status_changed","evidence_added","approval_recorded","status_changed",
        ]
        sample="api_key="+"x"*20
        err=api("/projects",{"code":"SYN-SECRET","name":sample},422)
        assert err["error"]["code"]=="SECRET_DETECTED" and sample not in str(err)
        assert api("/projects",{"code":"SYN-CROSS","name":"合成跨站"},403,extra={"Origin":"https://foreign.invalid"})["error"]["code"]=="FORBIDDEN_ORIGIN"
        backup=api("/system/backups",{})
        assert api("/system/backups/"+backup["file_name"]+"/verify",{})["verified"]
        assert api("/system/shutdown",{"confirmed":True},403)["error"]["code"]=="FORBIDDEN_ORIGIN"
        second=subprocess.run(args,cwd=ROOT/"backend",capture_output=True,timeout=15)
        assert second.returncode==0 and api("/health")["status"]=="ok"
        print("PASS HTTP shell, CRUD, dispatch audit, blockers, approval, transitions, origin, backup, instance",flush=True)

    with server(db,port):
        assert api(path)["status"]=="done" and api(project_path)["name"]=="合成 E2E 已編輯"
        assert api(path+"/events")["total"]==12
    print("PASS authenticated graceful stop, restart, and persisted task, project and audit",flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--browser", type=Path, help="Optional installed Chromium browser executable")
    args=parser.parse_args()
    cache=ROOT/".test"
    cache.mkdir(exist_ok=True)
    official=ROOT/"data"/"studio.db"
    before=official.stat().st_mtime_ns if official.exists() else None
    with tempfile.TemporaryDirectory(prefix="studio-e2e-",dir=cache) as directory:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
            sock.listen()
            occupied=subprocess.run([sys.executable,"-B","-m","app","--no-browser","--test-db",
                                     str(Path(directory)/"synthetic.db"),"--test-port",str(port)],
                                    cwd=ROOT/"backend",capture_output=True,timeout=10)
            assert occupied.returncode==1 and sock.getsockname()[1]==port and not (Path(directory)/"synthetic.db").exists()
            print("PASS occupied port: foreign listener untouched and no database created",flush=True)
        smoke(Path(directory)/"synthetic.db",port,args.browser)
    assert (official.stat().st_mtime_ns if official.exists() else None)==before
    print("PASS E2E isolation: formal database unchanged")

if __name__=="__main__":
    main()
