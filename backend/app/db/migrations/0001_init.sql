CREATE TABLE schema_migrations (
    version    INTEGER PRIMARY KEY CHECK (version > 0),
    name       TEXT NOT NULL,
    checksum   TEXT NOT NULL CHECK (length(checksum) = 64),
    applied_at TEXT NOT NULL
);

CREATE TABLE app_settings (
    key        TEXT PRIMARY KEY CHECK (length(key) BETWEEN 1 AND 80),
    value_json TEXT NOT NULL CHECK (json_valid(value_json)),
    updated_at TEXT NOT NULL
);

CREATE TABLE ai_agents (
    id                  INTEGER PRIMARY KEY,
    code                TEXT NOT NULL UNIQUE
                        CHECK (length(code) BETWEEN 2 AND 40 AND code NOT GLOB '*[^a-z0-9_]*'),
    display_name        TEXT NOT NULL CHECK (length(trim(display_name)) BETWEEN 1 AND 60),
    instruction_profile TEXT NOT NULL
                        CHECK (instruction_profile IN ('local_executor', 'chat_reviewer', 'human')),
    role_description    TEXT NOT NULL DEFAULT '' CHECK (length(role_description) <= 2000),
    is_active           INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    sort_order          INTEGER NOT NULL DEFAULT 100,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    version             INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE TABLE projects (
    id             INTEGER PRIMARY KEY,
    code           TEXT NOT NULL UNIQUE
                   CHECK (length(code) BETWEEN 2 AND 40 AND code NOT GLOB '*[^A-Za-z0-9_-]*'),
    name           TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
    description    TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 20000),
    status         TEXT NOT NULL DEFAULT 'active'
                   CHECK (status IN ('planning', 'active', 'paused', 'completed', 'archived')),
    priority       TEXT NOT NULL DEFAULT 'P2' CHECK (priority IN ('P0', 'P1', 'P2', 'P3')),
    workspace_path TEXT NOT NULL DEFAULT '' CHECK (length(workspace_path) <= 260),
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    version        INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE TABLE tasks (
    id                  INTEGER PRIMARY KEY,
    project_id          INTEGER NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_code           TEXT UNIQUE
                        CHECK (task_code IS NULL OR (length(task_code) BETWEEN 1 AND 60
                               AND task_code NOT GLOB '*[^A-Za-z0-9_-]*')),
    title               TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 200),
    description         TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 20000),
    acceptance_criteria TEXT NOT NULL DEFAULT '' CHECK (length(acceptance_criteria) <= 20000),
    scope_allowed       TEXT NOT NULL DEFAULT '' CHECK (length(scope_allowed) <= 10000),
    scope_forbidden     TEXT NOT NULL DEFAULT '' CHECK (length(scope_forbidden) <= 10000),
    deliverables        TEXT NOT NULL DEFAULT '' CHECK (length(deliverables) <= 10000),
    stop_conditions     TEXT NOT NULL DEFAULT '' CHECK (length(stop_conditions) <= 10000),
    assignee_agent_id   INTEGER REFERENCES ai_agents(id) ON DELETE RESTRICT,
    priority            TEXT NOT NULL DEFAULT 'P2' CHECK (priority IN ('P0', 'P1', 'P2', 'P3')),
    status              TEXT NOT NULL DEFAULT 'todo'
                        CHECK (status IN ('todo', 'in_progress', 'review', 'done', 'blocked', 'cancelled')),
    status_before_block TEXT
                        CHECK (status_before_block IS NULL
                               OR status_before_block IN ('todo', 'in_progress', 'review')),
    verification_result TEXT NOT NULL DEFAULT 'NOT_VERIFIED'
                        CHECK (verification_result IN ('PASS', 'PASS_LIMITED', 'FAIL', 'ERROR',
                                                       'SKIP', 'BLOCKED', 'NOT_VERIFIED')),
    due_date            TEXT CHECK (due_date IS NULL OR date(due_date) IS due_date),
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    version             INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    UNIQUE (project_id, id),
    CHECK ((status = 'blocked') = (status_before_block IS NOT NULL)),
    CHECK (status != 'done' OR verification_result IN ('PASS', 'PASS_LIMITED', 'SKIP'))
);

CREATE TABLE blockers (
    id          INTEGER PRIMARY KEY,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id     INTEGER,
    kind        TEXT NOT NULL CHECK (kind IN ('blocker', 'risk')),
    title       TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 200),
    description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 20000),
    severity    TEXT NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    status      TEXT NOT NULL DEFAULT 'open'
                CHECK (status IN ('open', 'mitigating', 'resolved', 'accepted')),
    blocks_task INTEGER NOT NULL DEFAULT 0 CHECK (blocks_task IN (0, 1)),
    owner       TEXT NOT NULL DEFAULT '' CHECK (length(owner) <= 60),
    mitigation  TEXT NOT NULL DEFAULT '' CHECK (length(mitigation) <= 10000),
    resolution  TEXT NOT NULL DEFAULT '' CHECK (length(resolution) <= 10000),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    closed_at   TEXT,
    version     INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    FOREIGN KEY (project_id, task_id) REFERENCES tasks(project_id, id) ON DELETE RESTRICT,
    CHECK (blocks_task = 0 OR (kind = 'blocker' AND task_id IS NOT NULL)),
    CHECK (status != 'accepted' OR kind = 'risk'),
    CHECK ((status IN ('resolved', 'accepted')) = (closed_at IS NOT NULL)),
    CHECK (status NOT IN ('resolved', 'accepted') OR length(trim(resolution)) > 0)
);

CREATE TABLE evidence (
    id              INTEGER PRIMARY KEY,
    project_id      INTEGER NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id         INTEGER,
    evidence_type   TEXT NOT NULL CHECK (evidence_type IN ('test_report', 'command_output', 'log', 'diff',
                                         'screenshot_ref', 'document_ref', 'review_note', 'other')),
    title           TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 200),
    content         TEXT NOT NULL DEFAULT '' CHECK (length(content) <= 200000),
    reference       TEXT NOT NULL DEFAULT '' CHECK (length(reference) <= 500),
    sha256          TEXT CHECK (sha256 IS NULL OR (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*')),
    result          TEXT NOT NULL CHECK (result IN ('PASS', 'PASS_LIMITED', 'FAIL', 'ERROR',
                                                    'SKIP', 'BLOCKED', 'NOT_VERIFIED')),
    source_agent_id INTEGER REFERENCES ai_agents(id) ON DELETE RESTRICT,
    recorded_by     TEXT NOT NULL DEFAULT '使用者' CHECK (length(trim(recorded_by)) BETWEEN 1 AND 60),
    created_at      TEXT NOT NULL,
    voided_at       TEXT,
    void_reason     TEXT NOT NULL DEFAULT '' CHECK (length(void_reason) <= 2000),
    FOREIGN KEY (project_id, task_id) REFERENCES tasks(project_id, id) ON DELETE RESTRICT,
    CHECK (length(content) > 0 OR length(reference) > 0),
    CHECK ((voided_at IS NULL) = (length(trim(void_reason)) = 0))
);

CREATE TABLE approvals (
    id                INTEGER PRIMARY KEY,
    project_id        INTEGER NOT NULL,
    task_id           INTEGER NOT NULL,
    result            TEXT NOT NULL CHECK (result IN ('PASS', 'PASS_LIMITED', 'FAIL', 'ERROR', 'SKIP', 'BLOCKED')),
    reviewer          TEXT NOT NULL CHECK (length(trim(reviewer)) BETWEEN 1 AND 60),
    reviewer_agent_id INTEGER REFERENCES ai_agents(id) ON DELETE RESTRICT,
    summary           TEXT NOT NULL CHECK (length(trim(summary)) BETWEEN 1 AND 20000),
    conditions        TEXT NOT NULL DEFAULT '' CHECK (length(conditions) <= 10000),
    evidence_ids_json TEXT NOT NULL DEFAULT '[]'
                      CHECK (json_valid(evidence_ids_json) AND json_type(evidence_ids_json) = 'array'),
    created_at        TEXT NOT NULL,
    FOREIGN KEY (project_id, task_id) REFERENCES tasks(project_id, id) ON DELETE RESTRICT,
    CHECK (result != 'PASS_LIMITED' OR length(trim(conditions)) > 0)
);

CREATE TABLE task_events (
    id           INTEGER PRIMARY KEY,
    project_id   INTEGER NOT NULL,
    task_id      INTEGER NOT NULL,
    event_type   TEXT NOT NULL CHECK (event_type IN ('created', 'updated', 'status_changed',
                    'blocker_opened', 'blocker_closed', 'instruction_issued', 'evidence_added',
                    'evidence_voided', 'approval_recorded', 'comment')),
    from_status  TEXT,
    to_status    TEXT,
    actor        TEXT NOT NULL DEFAULT '使用者' CHECK (length(trim(actor)) BETWEEN 1 AND 60),
    agent_id     INTEGER REFERENCES ai_agents(id) ON DELETE RESTRICT,
    summary      TEXT NOT NULL DEFAULT '' CHECK (length(summary) <= 2000),
    payload_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(payload_json) AND length(payload_json) <= 210000),
    created_at   TEXT NOT NULL,
    FOREIGN KEY (project_id, task_id) REFERENCES tasks(project_id, id) ON DELETE RESTRICT,
    CHECK ((event_type = 'status_changed') = (from_status IS NOT NULL AND to_status IS NOT NULL))
);

-- 不可變稽核
CREATE TRIGGER task_events_no_update BEFORE UPDATE ON task_events
BEGIN SELECT RAISE(ABORT, 'task_events are immutable'); END;
CREATE TRIGGER task_events_no_delete BEFORE DELETE ON task_events
BEGIN SELECT RAISE(ABORT, 'task_events are immutable'); END;
CREATE TRIGGER approvals_no_update BEFORE UPDATE ON approvals
BEGIN SELECT RAISE(ABORT, 'approvals are immutable'); END;
CREATE TRIGGER approvals_no_delete BEFORE DELETE ON approvals
BEGIN SELECT RAISE(ABORT, 'approvals are immutable'); END;
CREATE TRIGGER evidence_no_delete BEFORE DELETE ON evidence
BEGIN SELECT RAISE(ABORT, 'evidence cannot be deleted; void it instead'); END;
CREATE TRIGGER evidence_void_only BEFORE UPDATE ON evidence
WHEN NEW.id IS NOT OLD.id OR OLD.voided_at IS NOT NULL OR NEW.voided_at IS NULL
  OR NEW.project_id IS NOT OLD.project_id OR NEW.task_id IS NOT OLD.task_id
  OR NEW.evidence_type IS NOT OLD.evidence_type OR NEW.title IS NOT OLD.title
  OR NEW.content IS NOT OLD.content OR NEW.reference IS NOT OLD.reference
  OR NEW.sha256 IS NOT OLD.sha256 OR NEW.result IS NOT OLD.result
  OR NEW.source_agent_id IS NOT OLD.source_agent_id OR NEW.recorded_by IS NOT OLD.recorded_by
  OR NEW.created_at IS NOT OLD.created_at
BEGIN SELECT RAISE(ABORT, 'evidence can only be voided once'); END;
CREATE TRIGGER projects_no_delete BEFORE DELETE ON projects
BEGIN SELECT RAISE(ABORT, 'projects cannot be deleted; archive instead'); END;
CREATE TRIGGER tasks_no_delete BEFORE DELETE ON tasks
BEGIN SELECT RAISE(ABORT, 'tasks cannot be deleted; cancel instead'); END;

CREATE INDEX ix_tasks_project_status ON tasks(project_id, status);
CREATE INDEX ix_tasks_status_updated ON tasks(status, updated_at);
CREATE INDEX ix_tasks_assignee       ON tasks(assignee_agent_id);
CREATE INDEX ix_blockers_open        ON blockers(status, severity);
CREATE INDEX ix_blockers_task        ON blockers(task_id, status);
CREATE INDEX ix_evidence_task        ON evidence(task_id, created_at);
CREATE INDEX ix_approvals_task       ON approvals(task_id, id);
CREATE INDEX ix_events_task          ON task_events(task_id, id);
CREATE INDEX ix_events_created       ON task_events(created_at);
