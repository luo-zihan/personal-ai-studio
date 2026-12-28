from contextlib import asynccontextmanager
from hashlib import sha256
import hmac
import json
from pathlib import Path
import platform
import re
import sqlite3
import time
from logging import Logger
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException

from . import service as s
from .db import CHECKSUMS, backup, check, connection, initialize, now, safe_path, transaction

ROOT = Path(__file__).resolve().parents[2]
VERSION = "0.1.0"
PREFIX = "/api/v1"
MODULES = [
    ("transfer-manager", "Transfer Manager", "移轉封包與資產清冊", "planned"),
    ("automation-studio", "Automation Studio", "管理本機工作流程", "planned"),
    ("night-shift-agent", "Night Shift Agent", "夜間代理作業", "blocked"),
    ("bug-repair-studio", "Bug Repair Studio", "追蹤與驗收缺陷修復", "planned"),
    ("database-qa-toolkit", "Database QA Toolkit", "資料庫品質驗證", "planned"),
]
DEFAULTS = {"project_context": True, "open_blockers": True, "evidence_summary": True, "latest_approval": True, "evidence_limit": 5}
COLLECTIONS = {
    "projects": ("code name description", "status priority", "name code status priority updated_at"),
    "tasks": ("task_code title description", "project_id status assignee_agent_id verification_result priority", "due_date priority status updated_at title"),
    "blockers": ("title description owner", "kind severity status project_id task_id", "severity status created_at updated_at"),
    "evidence": ("title content reference", "project_id task_id result evidence_type", "created_at result title"),
    "approvals": ("summary reviewer", "task_id project_id result", "created_at result"),
    "task_events": ("summary", "task_id event_type", "id created_at"),
    "agents": ("code display_name", "code", "sort_order display_name"),
}

def error(status, code, message, details=()):
    return JSONResponse({"error": {"code": code, "message": message, "details": list(details)}}, status_code=status)

def page(conn, resource, query, fixed=None):
    search, fields, sortable = (part.split() for part in COLLECTIONS[resource])
    where, parameters = [], []
    if fixed:
        where.append(f"{fixed[0]}=?")
        parameters.append(fixed[1])
    if resource == "projects" and query.get("include_archived") != "true" and not query.getlist("status") and not query.getlist("status[]"):
        where.append("status!='archived'")
    if resource == "evidence" and query.get("include_voided") != "true":
        where.append("voided_at IS NULL")
    if resource == "agents" and query.get("include_inactive") != "true":
        where.append("is_active=1")
    for field in fields:
        values = query.getlist(field) + query.getlist(field + "[]")
        if len(values) > 30:
            s.fail("篩選條件過多", field)
        if values:
            where.append(f"{field} IN (" + ",".join("?" for _ in values) + ")")
            parameters.extend(values)
    term = query.get("q", "").strip()
    if term:
        where.append("(" + " OR ".join(f"instr(lower(coalesce({field},'')),lower(?))>0" for field in search) + ")")
        parameters.extend([term] * len(search))
    clause = " WHERE " + " AND ".join(where) if where else ""
    sort_query = query.get("sort", "sort_order" if resource == "agents" else "-id")
    sort = sort_query.lstrip("-")
    if sort not in sortable and sort != "id":
        s.fail("排序欄位無效", "sort")
    direction = "DESC" if sort_query.startswith("-") else "ASC"
    try:
        number = min(1_000_000, max(1, int(query.get("page", 1))))
        size = min(100, max(1, int(query.get("page_size", 50))))
    except ValueError:
        s.fail("分頁參數必須是數字")
    table = s.table(resource)
    total = conn.execute(f"SELECT count(*) FROM {table}{clause}", parameters).fetchone()[0]
    items = s.rows(conn, f"SELECT * FROM {table}{clause} ORDER BY {sort} {direction},id DESC LIMIT ? OFFSET ?",
                   (*parameters, size, (number - 1) * size))
    if resource == "projects":
        for project in items:
            project.update(project_stats(conn, project["id"]))
    if resource in {"tasks", "blockers", "evidence", "approvals"}:
        for row in items:
            row["project_name"] = s.get(conn, "projects", row["project_id"])["name"]
            if row.get("task_id"):
                row["task_title"] = s.get(conn, "tasks", row["task_id"])["title"]
            agent_id = row.get("assignee_agent_id") or row.get("source_agent_id")
            if agent_id:
                row["agent_name"] = s.get(conn, "agents", agent_id)["display_name"]
    return dict(items=items, total=total, page=number, page_size=size)

def project_stats(conn, project_id):
    task_stats = dict(conn.execute("SELECT status,count(*) FROM tasks WHERE project_id=? GROUP BY status", (project_id,)))
    unresolved = conn.execute(
        "SELECT count(*) FROM blockers WHERE project_id=? AND status IN ('open','mitigating')", (project_id,)
    ).fetchone()[0]
    return dict(task_stats=task_stats, task_total=sum(task_stats.values()), unresolved_blockers=unresolved)

def settings(conn):
    result = dict(DEFAULTS)
    for row in conn.execute("SELECT key,value_json FROM app_settings"):
        if row["key"] in DEFAULTS:
            result[row["key"]] = json.loads(row["value_json"])
    return result

def dashboard(conn):
    by_status = dict(conn.execute("SELECT status,count(*) FROM tasks GROUP BY status"))
    counts = {key: by_status.get(key, 0) for key in ("in_progress", "review", "blocked")}
    counts["high_risks"] = conn.execute(
        "SELECT count(*) FROM blockers WHERE kind='risk' AND severity IN ('high','critical') AND status IN ('open','mitigating')"
    ).fetchone()[0]
    attention = s.rows(conn, """SELECT id,title,status,priority,'task' AS record_type FROM tasks WHERE status='review'
        UNION ALL
        SELECT id,title,status,CASE severity WHEN 'critical' THEN 'P0' ELSE 'P1' END,'blocker'
        FROM blockers WHERE kind='blocker' AND owner='' AND severity IN ('critical','high')
        AND status IN ('open','mitigating') ORDER BY priority,id DESC LIMIT 10""")
    projects = s.rows(conn, "SELECT * FROM projects WHERE status='active' ORDER BY updated_at DESC,id DESC LIMIT 10")
    for project in projects:
        project.update(project_stats(conn, project["id"]))
    return {
        "counts": counts,
        "needs_attention": attention,
        "active_projects": projects,
        "recent_activity": s.rows(conn, "SELECT * FROM task_events ORDER BY id DESC LIMIT 10"),
    }

def create_app(db_path=None, *, dist=None, port=8765, dev=False, instance=None):
    db_path = Path(db_path or ROOT / "data" / "studio.db").absolute()
    dist = Path(dist or ROOT / "frontend" / "dist").absolute()
    backup_dir = db_path.parent / "backups"
    official = ROOT / "data" / "studio.db"
    testing = db_path != official
    if testing and (db_path.resolve() == official.resolve() or official.exists() and db_path.exists() and db_path.samefile(official)):
        raise RuntimeError("測試資料庫不得指向正式資料庫")

    @asynccontextmanager
    async def lifespan(app):
        safe_path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        initialize(db_path, backup_dir)
        logs = db_path.parent / "logs"
        for name in ("requests.log", *(f"requests.log.{index}" for index in range(1, 6))):
            safe_path(logs / name)
        logs.mkdir(exist_ok=True)
        handler = RotatingFileHandler(logs / "requests.log", maxBytes=1_048_576, backupCount=5, encoding="utf-8")
        app.state.request_log = Logger("studio.requests")
        app.state.request_log.addHandler(handler)
        try:
            yield
        finally:
            handler.close()

    app = FastAPI(title="Personal AI Studio", version=VERSION, lifespan=lifespan)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {"http://" + host for host in hosts}
    development_origins = {"http://127.0.0.1:5173", "http://localhost:5173"} if dev else set()

    @app.middleware("http")
    async def guard(request, call_next):
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        approved = origin == "http://" + host or origin in development_origins
        if host not in hosts or len(request.headers.getlist("host")) != 1 or len(request.headers.getlist("origin")) > 1:
            return error(403, "FORBIDDEN_ORIGIN", "拒絕未核准的來源")
        if request.url.path.startswith("/api"):
            cross_site = request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}
            if (origin is not None and not approved) or (cross_site and origin not in development_origins):
                return error(403, "FORBIDDEN_ORIGIN", "拒絕跨站請求")
            if request.method == "OPTIONS":
                if origin not in development_origins:
                    return error(403, "FORBIDDEN_ORIGIN", "拒絕未核准的預檢")
                return JSONResponse(None, headers={"Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Methods": "GET, POST, PATCH",
                    "Access-Control-Allow-Headers": "Content-Type, X-Studio-Client", "Vary": "Origin"})
            if request.method in {"POST", "PATCH", "DELETE", "PUT"} and (
                request.headers.get("x-studio-client") != "web"
                or request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json"
            ):
                return error(403, "FORBIDDEN_ORIGIN", "缺少本機請求標頭")
            if request.method in {"POST", "PATCH"}:
                data = bytearray()
                async for chunk in request.stream():
                    data.extend(chunk)
                    if len(data) > 1_500_000:
                        return error(400, "BAD_REQUEST", "請求內容過大")
                try:
                    body = json.loads(data)
                except (ValueError, RecursionError):
                    return error(400, "BAD_REQUEST", "無法解析 JSON")
                if not isinstance(body, dict):
                    return error(422, "VALIDATION_ERROR", "請使用 JSON 物件")
                try:
                    s.scan(body)
                except RecursionError:
                    return error(400, "BAD_REQUEST", "請求巢狀層數超出限制")
                except s.Problem as exc:
                    return error(exc.status, exc.code, exc.message, exc.details)
                request.state.body = body
        try:
            response = await call_next(request)
        except Exception:
            response = error(500, "INTERNAL_ERROR", "系統暫時無法完成操作")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
        if origin in development_origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
        return response

    @app.exception_handler(s.Problem)
    async def problem(_, exc):
        return error(exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(HTTPException)
    async def http_error(_, exc):
        return error(exc.status_code, "NOT_FOUND" if exc.status_code == 404 else "BAD_REQUEST", "找不到指定資源" if exc.status_code == 404 else "請求無法處理")

    @app.exception_handler(RequestValidationError)
    async def invalid(_, exc):
        return error(422, "VALIDATION_ERROR", "請檢查欄位格式",
                     [{"field": str(e["loc"][-1]), "message": "欄位格式錯誤"} for e in exc.errors()])

    @app.exception_handler(sqlite3.IntegrityError)
    async def constraint(_, exc):
        if exc.sqlite_errorname == "SQLITE_CONSTRAINT_UNIQUE":
            field = {"projects.code": "code", "ai_agents.code": "code", "tasks.task_code": "task_code"}.get(str(exc).split(": ")[-1])
            return error(409, "DUPLICATE", "代碼已存在", [{"field": field, "message": "代碼已存在"}] if field else [])
        return error(422, "VALIDATION_ERROR", "欄位不符合資料約束，請檢查格式與關聯")

    @app.exception_handler(sqlite3.OperationalError)
    async def db_unavailable(_, exc):
        return error(503, "DB_UNAVAILABLE", "資料庫暫時無法使用")

    @app.exception_handler(Exception)
    async def unexpected(_, exc):
        return error(500, "INTERNAL_ERROR", "系統暫時無法完成操作")

    @app.middleware("http")
    async def request_log(request, call_next):
        started = time.monotonic()
        response = await call_next(request)
        logger = getattr(app.state, "request_log", None)
        if logger is not None:
            route = getattr(request.scope.get("route"), "path", None) or "(unmatched)"
            method = request.method if request.method in {"GET", "POST", "PATCH", "OPTIONS", "HEAD"} else "OTHER"
            logger.info("%s %s %s %.1fms", method, route, response.status_code, (time.monotonic()-started)*1000)
        return response

    def read(func):
        with connection(db_path, read_only=True) as conn:
            return func(conn)

    def write(func):
        with connection(db_path) as conn, transaction(conn):
            return func(conn)

    @app.get(PREFIX + "/health")
    def health(request: Request):
        result = read(lambda c: c.execute("PRAGMA quick_check").fetchone()[0])
        if result != "ok":
            raise s.Problem(503, "DB_UNAVAILABLE", "資料庫檢查失敗")
        data = dict(status="ok", app_version=VERSION, schema_version=len(CHECKSUMS),
                    db_path=str(db_path), sqlite_version=sqlite3.sqlite_version)
        nonce = request.headers.get("x-studio-challenge", "")
        if instance and re.fullmatch(r"[0-9a-f]{64}", nonce):
            data["instance_proof"] = hmac.digest(instance.encode(), nonce.encode(), "sha256").hex()
        return data

    @app.get(PREFIX + "/dashboard")
    def get_dashboard():
        return read(dashboard)

    @app.get(PREFIX + "/modules")
    def modules():
        return [dict(id=key, name=name, description=desc, status=status,
                     blocked_reason="G3B-03 BLOCKED，NSA-G3B-DEF-01～03 未解除" if status == "blocked" else "",
                     capabilities=["任務管理", "工程證據", "驗收紀錄"])
                for key, name, desc, status in MODULES]

    def register(resource):
        def collection(request: Request):
            return read(lambda c: page(c, resource, request.query_params))
        app.add_api_route(f"{PREFIX}/{resource}", collection, methods=["GET"], name=f"list_{resource}")
        def create(request: Request):
            action = s.approval if resource == "approvals" else lambda c, b: s.create(c, resource, b)
            return write(lambda c: action(c, request.state.body))
        app.add_api_route(f"{PREFIX}/{resource}", create, methods=["POST"], status_code=201, name=f"create_{resource}")
        if resource not in ("approvals", "evidence"):
            def patch(key: int, request: Request):
                return write(lambda c: s.edit(c, resource, key, request.state.body))
            app.add_api_route(f"{PREFIX}/{resource}/{{key}}", patch, methods=["PATCH"], name=f"edit_{resource}")
        def detail(key: int):
            def data(conn):
                record = s.get(conn, resource, key)
                if resource == "projects":
                    record.update(project_stats(conn, key))
                if resource == "tasks":
                    project = s.get(conn, "projects", record["project_id"])
                    record["project"] = {k: project[k] for k in ("id", "code", "name", "status")}
                    record["assignee"] = s.get(conn, "agents", record["assignee_agent_id"]) if record["assignee_agent_id"] else None
                    record["open_blockers"] = s.rows(conn, "SELECT * FROM blockers WHERE task_id=? AND status IN ('open','mitigating') ORDER BY id", (key,))
                    latest = s.rows(conn, "SELECT * FROM approvals WHERE task_id=? ORDER BY id DESC LIMIT 1", (key,))
                    record["latest_approval"] = latest[0] if latest else None
                    record["allowed_transitions"] = s.allowed_transitions(record) if project["status"] != "archived" else []
                return record
            return read(data)
        app.add_api_route(f"{PREFIX}/{resource}/{{key}}", detail, methods=["GET"], name=f"get_{resource}")

    for resource in ("projects", "tasks", "agents", "blockers", "evidence", "approvals"):
        register(resource)

    def add_action(path, action, readonly=False):
        def handler(key: int, request: Request):
            runner = read if readonly else write
            return runner(lambda c: action(c, key, request.state.body))
        app.add_api_route(PREFIX + path, handler, methods=["POST"], name=path.replace("/", "_"))

    def comment(conn, key, body):
        task = s.get(conn, "tasks", key)
        s.project_open(conn, task["project_id"])
        fields = s.validate(body, ("summary", "content"), ("summary",))
        if len(fields["summary"]) > 2000 or len(fields.get("content", "")) > 20000:
            s.fail("備註內容過長", "summary")
        return s.event(conn, task, "comment", fields["summary"], {"content": fields.get("content", "")})

    add_action("/projects/{key}/archive", s.archive)
    add_action("/projects/{key}/unarchive", lambda c, k, b: s.archive(c, k, b, undo=True))
    add_action("/tasks/{key}/transition", s.transition)
    add_action("/tasks/{key}/comments", comment)
    add_action("/tasks/{key}/instructions/preview", lambda c, k, b: s.instructions(c, k, b, evidence_limit=settings(c)["evidence_limit"]), True)
    add_action("/tasks/{key}/instructions/issue", lambda c, k, b: s.instructions(c, k, b, issue=True))
    add_action("/blockers/{key}/close", s.close_blocker)
    add_action("/evidence/{key}/void", s.void_evidence)

    @app.get(PREFIX + "/tasks/{key}/events")
    def events(key: int, request: Request):
        def data(conn):
            s.get(conn, "tasks", key)
            return page(conn, "task_events", request.query_params, ("task_id", key))
        return read(data)

    @app.get(PREFIX + "/settings")
    def get_settings():
        return read(settings)

    @app.patch(PREFIX + "/settings")
    def set_settings(request: Request):
        body = request.state.body
        for key, value in body.items():
            if key not in DEFAULTS or type(value) is not type(DEFAULTS[key]) or key == "evidence_limit" and not 1 <= value <= 10:
                s.fail("設定值無效")
        def save(conn):
            for key, value in body.items():
                conn.execute("INSERT INTO app_settings VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at",
                             (key, json.dumps(value), now()))
            return settings(conn)
        return write(save)

    @app.get(PREFIX + "/system/info")
    def info():
        def integrity(conn):
            check(conn, full=True)
            return "ok"
        return dict(app_version=VERSION, python_version=platform.python_version(), sqlite_version=sqlite3.sqlite_version,
                    schema_version=len(CHECKSUMS), db_path=str(db_path), db_size=db_path.stat().st_size,
                    integrity=read(integrity), address=f"127.0.0.1:{port}")

    @app.get(PREFIX + "/system/backups")
    def backups():
        safe_path(backup_dir)
        records = []
        for path in sorted(backup_dir.glob("studio-????????-??????.json"), reverse=True):
            safe_path(path)
            records.append(json.loads(path.read_text(encoding="utf-8")))
        return {"items": records}

    @app.post(PREFIX + "/system/backups")
    def make_backup():
        safe_path(backup_dir)
        return read(lambda c: backup(c, backup_dir))

    @app.post(PREFIX + "/system/backups/{filename}/verify")
    def verify_backup(filename: str):
        if not re.fullmatch(r"studio-\d{8}-\d{6}\.sqlite3", filename, re.ASCII):
            s.fail("備份檔名格式不符", "filename")
        target = backup_dir / filename
        metadata = target.with_suffix(".json")
        safe_path(target)
        safe_path(metadata)
        if not target.is_file() or not metadata.is_file():
            s.fail("找不到備份檔", code="NOT_FOUND", status=404)
        record = json.loads(metadata.read_text(encoding="utf-8"))
        digest = sha256(target.read_bytes()).hexdigest()
        if digest != record["sha256"] or target.stat().st_size != record["size"]:
            s.conflict("BACKUP_MISMATCH", "備份大小或 SHA-256 不符")
        with connection(target, read_only=True) as conn:
            check(conn, full=True)
        return dict(record, integrity="ok", verified=True)

    @app.post(PREFIX + "/system/shutdown")
    def shutdown(request: Request):
        token = request.headers.get("x-studio-instance", "")
        browser = request.headers.get("origin") in origins and request.state.body.get("confirmed") is True
        if not (browser or instance and hmac.compare_digest(instance, token)):
            raise s.Problem(403, "FORBIDDEN_ORIGIN", "未確認停止服務的來源")
        server = getattr(app.state, "server", None)
        if server is None:
            raise s.Problem(503, "DB_UNAVAILABLE", "服務控制尚未就緒")
        server.should_exit = True
        return {"status": "stopping"}

    @app.get("/{path:path}", include_in_schema=False)
    def static(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        if path.startswith("assets/"):
            target = (dist / path).resolve()
            if not target.is_relative_to(dist.resolve()) or not target.is_file():
                raise HTTPException(404)
        else:
            target = dist / "index.html"
            if not target.is_file():
                raise HTTPException(404)
        return FileResponse(target, headers={"Cache-Control": "no-cache"})
    return app
