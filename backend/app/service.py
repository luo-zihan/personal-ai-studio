from hashlib import sha256
import json
import re

from .db import now

RESULTS = ("PASS", "PASS_LIMITED", "FAIL", "ERROR", "SKIP", "BLOCKED", "NOT_VERIFIED")
COMPLETE = RESULTS[:2] + ("SKIP",)
MUTABLE = ("todo", "in_progress", "review")
TRANSITIONS = {
    "todo": ("in_progress", "cancelled", "blocked"),
    "in_progress": ("todo", "review", "cancelled", "blocked"),
    "review": ("in_progress", "done", "cancelled", "blocked"),
    "blocked": ("cancelled",),
    "done": ("in_progress",),
    "cancelled": ("todo",),
}
SECRET = re.compile(
    r"(?:sk-(?:ant-)?|ghp_|github_pat_|xox[bp]-)[a-z0-9_-]{8,}"
    r"|AKIA[A-Z0-9]{16}|\bBearer\s+\S{8,}|-----BEGIN [^\r\n]*PRIVATE KEY-----"
    r"|\b(?:password|passwd|api[_-]?key|token|secret)\s*[:=]\s*\S{8,}", re.I
)
FIELDS = {
    "projects": "code name description status priority workspace_path",
    "tasks": "project_id task_code title description acceptance_criteria scope_allowed scope_forbidden deliverables stop_conditions assignee_agent_id priority due_date",
    "blockers": "project_id task_id kind title description severity blocks_task owner mitigation",
    "evidence": "project_id task_id evidence_type title content reference sha256 result source_agent_id recorded_by",
    "agents": "code display_name instruction_profile role_description is_active sort_order",
}
REQUIRED = {
    "projects": ("code", "name"), "tasks": ("project_id", "title"),
    "blockers": ("project_id", "kind", "title", "severity"),
    "evidence": ("project_id", "evidence_type", "title", "result"),
    "agents": ("code", "display_name", "instruction_profile"),
}
INTS = {"project_id", "task_id", "assignee_agent_id", "source_agent_id", "reviewer_agent_id", "blocks_task", "sort_order", "is_active", "expected_version", "agent_id"}
NULLABLE = {"task_id", "task_code", "due_date", "assignee_agent_id", "source_agent_id", "reviewer_agent_id", "sha256"}
class Problem(Exception):
    def __init__(self, status, code, message, field=None):
        self.status, self.code, self.message = status, code, message
        self.details = [{"field": field, "message": message}] if field else []

def fail(message="請檢查欄位內容", field=None, code="VALIDATION_ERROR", status=422):
    raise Problem(status, code, message, field)

def conflict(code="INVALID_TRANSITION", message="目前狀態無法進行此操作"):
    fail(message, code=code, status=409)

def scan(value, field="body"):
    if isinstance(value, str) and SECRET.search(value):
        fail("欄位疑似含有憑證，請移除後再送出", field, "SECRET_DETECTED")
    if isinstance(value, dict):
        for key, item in value.items():
            scan(item, key if key in KNOWN_FIELDS else "body")
    if isinstance(value, list):
        for item in value:
            scan(item, field)

def validate(body, allowed, required=()):
    if set(body) - set(allowed):
        fail("包含不支援的欄位")
    for field in required:
        if field not in body or body[field] is None or isinstance(body[field], str) and not body[field].strip():
            fail("請填寫此欄位", field)
    fields = {}
    for field, value in body.items():
        if value is None and field in NULLABLE:
            fields[field] = None
        elif field in INTS and type(value) is int:
            if (field.endswith("_id") or field == "expected_version") and not 0 < value < 2**63:
                fail("識別碼或版本超出範圍", field)
            if not -(2**63) <= value < 2**63:
                fail("數值超出範圍", field)
            fields[field] = value
        elif field not in INTS and isinstance(value, str):
            fields[field] = value.strip() if field not in ("text", "content") else value
        else:
            fail("欄位格式錯誤", field)
    if fields.get("task_code") and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}", fields["task_code"]):
        fail("任務代碼須以英數字開頭，並使用英數字、連字號或底線", "task_code")
    return fields

KNOWN_FIELDS = set(" ".join(FIELDS.values()).split()) | {"summary", "conditions", "unverified_items", "resolution", "reason", "text", "reviewer", "to_status", "confirm_code"}
def table(resource):
    return "ai_agents" if resource == "agents" else resource

def rows(conn, sql, params=()):
    return [dict(r) for r in conn.execute(sql, params)]

def get(conn, resource, key):
    result = conn.execute(f"SELECT * FROM {table(resource)} WHERE id=?", (key,)).fetchone()
    if result is None:
        fail("找不到指定紀錄", code="NOT_FOUND", status=404)
    return dict(result)

def insert(conn, resource, values):
    names = ",".join(values)
    placeholders = ",".join("?" for _ in values)
    cur = conn.execute(f"INSERT INTO {table(resource)} ({names}) VALUES ({placeholders})", tuple(values.values()))
    return get(conn, resource, cur.lastrowid)

def update(conn, resource, key, values, versioned=True):
    values = dict(values)
    if versioned:
        values["updated_at"] = now()
    assignments = ",".join(f"{name}=?" for name in values)
    if versioned:
        assignments += ",version=version+1"
    conn.execute(f"UPDATE {table(resource)} SET {assignments} WHERE id=?", (*values.values(), key))
    return get(conn, resource, key)

def current(conn, resource, key, body):
    record = get(conn, resource, key)
    if type(body.get("expected_version")) is not int or record["version"] != body["expected_version"]:
        conflict("VERSION_CONFLICT", "資料版本已變更，請重新載入")
    return record

def project_open(conn, key):
    project = get(conn, "projects", key)
    if project["status"] == "archived":
        conflict("PROJECT_ARCHIVED", "此專案已封存")
    return project

def event(conn, task, kind, summary="", payload=None, source=None, destination=None, agent=None):
    return insert(conn, "task_events", {
        "project_id": task["project_id"], "task_id": task["id"], "event_type": kind,
        "summary": summary[:2000], "payload_json": json.dumps(payload or {}, ensure_ascii=False, separators=(",", ":")),
        "from_status": source, "to_status": destination, "agent_id": agent, "created_at": now(),
    })

def active_agent(conn, key):
    agent = get(conn, "agents", key)
    if not agent["is_active"]:
        fail("代理已停用", "assignee_agent_id")
    return agent

def create(conn, resource, body):
    fields = validate(body, FIELDS[resource].split(), REQUIRED[resource])
    if resource == "projects" and fields.get("status") == "archived":
        conflict(message="請使用專案封存流程")
    if "project_id" in fields:
        project_open(conn, fields["project_id"])
    task = get(conn, "tasks", fields["task_id"]) if fields.get("task_id") else None
    if task and task["project_id"] != fields["project_id"]:
        fail("任務不屬於此專案", "task_id")
    if fields.get("assignee_agent_id"):
        active_agent(conn, fields["assignee_agent_id"])
    fields["created_at"] = now()
    if resource != "evidence":
        fields["updated_at"] = fields["created_at"]
    if resource == "blockers" and fields.get("blocks_task"):
        if not task or fields["kind"] != "blocker":
            fail("阻塞任務必須指定任務及阻塞類型", "task_id")
        if task["status"] in ("done", "cancelled"):
            conflict()
    if resource == "evidence" and not (fields.get("content", "").strip() or fields.get("reference")):
        fail("請填寫證據內容或參考位置", "content")
    record = insert(conn, resource, fields)
    if resource == "tasks":
        event(conn, record, "created", "建立任務")
    if resource == "blockers" and task:
        event(conn, task, "blocker_opened", record["title"], {"blocker_id": record["id"]})
        if record["blocks_task"] and task["status"] in MUTABLE:
            set_status(conn, task, "blocked", prior=task["status"])
    if resource == "evidence" and task:
        event(conn, task, "evidence_added", record["title"], {"evidence_id": record["id"]})
    return record

def edit(conn, resource, key, body):
    record = current(conn, resource, key, body)
    allowed = set(FIELDS[resource].split()) - {"project_id", "task_id", "code", "kind", "blocks_task"}
    if resource == "blockers":
        allowed.add("status")
        if record["status"] not in ("open", "mitigating"):
            conflict()
    fields = validate(body, allowed | {"expected_version"})
    fields.pop("expected_version")
    if resource == "projects":
        project_open(conn, key)
        if fields.get("status") == "archived":
            conflict(message="請使用專案封存流程")
    if resource in ("tasks", "blockers"):
        project_open(conn, record["project_id"])
    if resource == "blockers" and "status" in fields and fields["status"] != "mitigating":
        conflict(message="請使用結案流程")
    if fields.get("assignee_agent_id"):
        active_agent(conn, fields["assignee_agent_id"])
    result = update(conn, resource, key, fields)
    if resource == "tasks":
        event(conn, result, "updated", "更新任務", {"fields": sorted(fields)})
    if resource == "blockers" and record["task_id"]:
        event(conn, get(conn, "tasks", record["task_id"]), "updated", "更新阻塞", {"blocker_id": key})
    return result

def archive(conn, key, body, undo=False):
    fields = validate(body, ("expected_version",) if undo else ("expected_version", "confirm_code"))
    record = current(conn, "projects", key, fields)
    if undo:
        if record["status"] != "archived":
            conflict()
        return update(conn, "projects", key, {"status": "active"})
    if fields.get("confirm_code") != record["code"]:
        fail("請輸入正確的專案代碼", "confirm_code")
    if record["status"] == "archived":
        conflict()
    if conn.execute("SELECT 1 FROM tasks WHERE project_id=? AND status IN ('in_progress','review') LIMIT 1", (key,)).fetchone():
        conflict("HAS_ACTIVE_TASKS", "專案仍有進行中或待驗收任務")
    return update(conn, "projects", key, {"status": "archived"})

def set_status(conn, task, target, reason="", prior=None):
    fields = {"status": target, "status_before_block": prior}
    if task["status"] == "done":
        fields["verification_result"] = "NOT_VERIFIED"
    result = update(conn, "tasks", task["id"], fields)
    event(conn, task, "status_changed", reason, source=task["status"], destination=target)
    return result

def allowed_transitions(task):
    return [target for target in TRANSITIONS[task["status"]]
            if (target != "review" or task["acceptance_criteria"].strip())
            and (target != "done" or task["verification_result"] in COMPLETE)]

def transition(conn, key, body):
    task = current(conn, "tasks", key, body)
    project_open(conn, task["project_id"])
    fields = validate({k: v for k, v in body.items() if k != "blocker"},
                      ("to_status", "expected_version", "reason"), ("to_status",))
    target = fields["to_status"]
    if target not in allowed_transitions(task):
        conflict()
    if target == "blocked":
        details = body.get("blocker")
        if not isinstance(details, dict):
            fail("請填寫阻塞內容", "blocker")
        details = validate(details, ("title", "description", "severity"), ("title", "severity"))
        create(conn, "blockers", dict(details, project_id=task["project_id"], task_id=key, kind="blocker", blocks_task=1))
        return get(conn, "tasks", key)
    reason = fields.get("reason", "")
    if (target == "cancelled" or task["status"] in ("done", "cancelled", "review") and target != "done") and not reason:
        fail("請填寫轉換理由", "reason")
    if task["status"] == "cancelled" and conn.execute(
        "SELECT 1 FROM blockers WHERE task_id=? AND blocks_task=1 AND status IN ('open','mitigating')", (key,)
    ).fetchone():
        conflict(message="請先解除仍存在的阻塞")
    return set_status(conn, task, target, reason)

def close_blocker(conn, key, body):
    record = current(conn, "blockers", key, body)
    project_open(conn, record["project_id"])
    fields = validate(body, ("expected_version", "status", "resolution"), ("status", "resolution"))
    status = fields["status"]
    if record["status"] not in ("open", "mitigating") or status not in ("resolved", "accepted") or status == "accepted" and record["kind"] != "risk":
        conflict()
    result = update(conn, "blockers", key, {"status": status, "resolution": fields["resolution"], "closed_at": now()})
    if record["task_id"]:
        task = get(conn, "tasks", record["task_id"])
        event(conn, task, "blocker_closed", fields["resolution"], {"blocker_id": key})
        if record["blocks_task"] and task["status"] == "blocked" and not conn.execute(
            "SELECT 1 FROM blockers WHERE task_id=? AND blocks_task=1 AND status IN ('open','mitigating')", (task["id"],)
        ).fetchone():
            result["restored_status"] = set_status(conn, task, task["status_before_block"])["status"]
    return result

def void_evidence(conn, key, body):
    record = get(conn, "evidence", key)
    project_open(conn, record["project_id"])
    reason = validate(body, ("reason",), ("reason",))["reason"]
    if record["voided_at"]:
        conflict(message="證據已作廢")
    result = update(conn, "evidence", key, {"void_reason": reason, "voided_at": now()}, False)
    if record["task_id"]:
        event(conn, get(conn, "tasks", record["task_id"]), "evidence_voided", reason, {"evidence_id": key})
    return result

def approval(conn, body):
    fields = validate({k: v for k, v in body.items() if k not in ("evidence_ids", "human_approved")},
                      ("project_id", "task_id", "result", "reviewer", "reviewer_agent_id", "summary", "conditions", "unverified_items"),
                      ("task_id", "result", "reviewer", "summary"))
    task = get(conn, "tasks", fields["task_id"])
    project_open(conn, task["project_id"])
    if task["status"] not in ("in_progress", "review", "blocked"):
        conflict()
    if fields.get("project_id", task["project_id"]) != task["project_id"]:
        fail("任務不屬於此專案", "project_id")
    result = fields["result"]
    if result not in RESULTS[:-1]:
        fail("請選擇驗收結果", "result")
    unverified = fields.pop("unverified_items", "")
    if result == "PASS_LIMITED":
        if not fields.get("conditions"):
            fail("請填寫限定範圍", "conditions")
        if not unverified:
            fail("請填寫未驗證事項", "unverified_items")
        fields["conditions"] = f"限定範圍：{fields['conditions']}\n未驗證事項：{unverified}"
    if result == "SKIP" and (body.get("human_approved") is not True or not fields.get("conditions")):
        fail("SKIP 需要不適用理由及人工核准", "conditions")
    ids = body.get("evidence_ids", [])
    if not isinstance(ids, list) or len(ids) > 100 or any(type(i) is not int or not 0 < i < 2**63 for i in ids):
        fail("引用證據格式錯誤", "evidence_ids")
    if result in RESULTS[:2] and not ids:
        fail("請至少引用一筆證據", "evidence_ids", "EVIDENCE_REQUIRED")
    for key in ids:
        row = conn.execute("SELECT task_id,voided_at FROM evidence WHERE id=?", (key,)).fetchone()
        if not row or row[0] != task["id"] or row[1]:
            fail("引用必須是同任務且未作廢的證據", "evidence_ids")
    fields.update(project_id=task["project_id"], evidence_ids_json=json.dumps(list(dict.fromkeys(ids))), created_at=now())
    record = insert(conn, "approvals", fields)
    update(conn, "tasks", task["id"], {"verification_result": result})
    event(conn, task, "approval_recorded", fields["summary"], {
        "approval_id": record["id"], "result": result, "human_approved": result == "SKIP"
    })
    return record

def instructions(conn, key, body, issue=False, evidence_limit=5):
    task = get(conn, "tasks", key)
    project = get(conn, "projects", task["project_id"])
    fields = validate({k: v for k, v in body.items() if k != "include"}, ("agent_id", "text") if issue else ("agent_id",), ("agent_id", "text") if issue else ("agent_id",))
    agent = active_agent(conn, fields["agent_id"])
    if agent["instruction_profile"] == "human":
        fail("請選擇支援指令的代理", "agent_id")
    if issue:
        project_open(conn, task["project_id"])
        content = fields["text"]
        if len(content) > 50000:
            fail("指令不能超過 50,000 字元", "text")
        payload = {"agent_code": agent["code"], "template_version": 1, "text": content,
                   "text_sha256": sha256(content.encode()).hexdigest()}
        return event(conn, task, "instruction_issued", "記錄人工交接指令", payload, agent=agent["id"])
    include = body.get("include", {})
    keys = ("project_context", "open_blockers", "evidence_summary", "latest_approval")
    if not isinstance(include, dict) or set(include) - set(keys) or any(type(v) is not bool for v in include.values()):
        fail("附帶區塊格式錯誤", "include")
    local = agent["instruction_profile"] == "local_executor"
    role = agent["role_description"] or agent["display_name"]
    intro = f"你的角色是 {role}。"
    if not local:
        intro += "\n你無法存取本機檔案，請只依下列內容審查。"
    parts = [f"# {project['code']}｜{task['task_code'] or 'TASK-' + str(key)}", f"## 任務：{task['title']}", intro]
    if local:
        sections = [("一、工作區", project["workspace_path"])]
    else:
        sections = []
    scope = [f"允許：\n{task['scope_allowed']}" if task["scope_allowed"] else "",
             f"禁止：\n{task['scope_forbidden']}" if task["scope_forbidden"] else "",
             "- 禁止讀取、輸出或保存任何帳號憑證、Token 或密碼。"]
    sections += [
        ("二、背景", project["description"][:3000] if include.get("project_context") else ""),
        ("三、任務說明", task["description"]),
        ("四、授權範圍", "\n".join(filter(None, scope)) if local else ""),
        ("五、交付物", task["deliverables"] if local else "請回覆審查結果及依據。"),
        ("六、驗收標準", task["acceptance_criteria"]),
        ("七、安全停止條件", "\n".join(filter(None, (task["stop_conditions"], "- 需要超出授權範圍的操作時，立即停止並回報。"))) if local else ""),
    ]
    if include.get("open_blockers"):
        sections.append(("八、目前阻塞", "\n".join(f"- {r['title']}（{r['severity']}）" for r in rows(
            conn, "SELECT title,severity FROM blockers WHERE task_id=? AND status IN ('open','mitigating') ORDER BY id", (key,)))))
    if include.get("evidence_summary"):
        sections.append(("九、既有證據摘要", "\n".join(f"- {r['title']}（{r['result']}）{r['content'][:300]}" for r in rows(
            conn, "SELECT title,result,content FROM evidence WHERE task_id=? AND voided_at IS NULL ORDER BY id DESC LIMIT ?", (key,evidence_limit)))))
    if include.get("latest_approval"):
        latest = conn.execute("SELECT result,summary,conditions FROM approvals WHERE task_id=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
        if latest:
            sections.append(("最近驗收", f"{latest['result']}｜{latest['summary']}\n{latest['conditions']}".strip()))
    parts.extend(f"## {title}\n{content}" for title, content in sections if content.strip())
    parts.extend(["## 回報格式\n請以下列結果之一標示每項驗收：PASS、限定 PASS、FAIL、ERROR、SKIP、BLOCKED、NOT VERIFIED。\n未實際執行的項目必須標示 NOT VERIFIED，不得推測結果。",
                  f"---\n本指令由 Personal AI Studio 依任務版本時間 {task['updated_at']} 產生（範本 v1），屬人工交接。"])
    content = "\n\n".join(parts)
    scan(content, "text")
    warnings = []
    if not task["acceptance_criteria"].strip():
        warnings.append("尚未填寫驗收標準")
    if task["status"] == "blocked":
        warnings.append("任務目前為 BLOCKED")
    return {"text": content, "warnings": warnings, "template_version": 1}
