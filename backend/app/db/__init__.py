from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import json
import sqlite3
import stat

MIGRATIONS = Path(__file__).with_name("migrations")
CHECKSUMS = (
    "54028c42bbf0e350dc36986c977f1081e8e805a3aa2c03ca88ca317b5a5aaa59",
    "7fc9ce3a33ab5dc9359371f7b539332e1c48ff531331c4309e444037676dd979",
)
TAIPEI = timezone(timedelta(hours=8))

def now():
    return datetime.now(TAIPEI).isoformat(timespec="milliseconds")

def safe_path(path):
    for component in (path, *path.parents):
        try:
            info = component.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise RuntimeError("資料路徑包含重新解析點")

@contextmanager
def connection(path, read_only=False):
    if path != ":memory:":
        safe_path(path)
        for suffix in ("-journal", "-wal", "-shm"):
            safe_path(path.with_name(path.name + suffix))
    address = path.as_uri() + "?mode=ro" if read_only else path
    conn = sqlite3.connect(address, isolation_level=None, uri=read_only, timeout=5)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        if not conn.execute("PRAGMA foreign_keys").fetchone()[0]:
            raise RuntimeError("SQLite 外鍵檢查無法啟用")
        yield conn
    finally:
        conn.close()

@contextmanager
def transaction(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise

def scalar(conn, sql):
    return conn.execute(sql).fetchone()[0]

def schema(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
    )]

def check(conn, full=False):
    pragma = "integrity_check" if full else "quick_check"
    if [r[0] for r in conn.execute(f"PRAGMA {pragma}")] != ["ok"] or conn.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("資料庫完整性檢查失敗")

def apply(conn, migrations):
    for version, name, digest, sql in migrations:
        pending = ""
        for line in sql.splitlines(keepends=True):
            pending += line
            if sqlite3.complete_statement(pending):
                conn.execute(pending)
                pending = ""
        if pending.strip():
            raise RuntimeError("遷移 SQL 未完整結束")
        conn.execute("INSERT INTO schema_migrations VALUES(?,?,?,?)", (version, name, digest, now()))
        conn.execute(f"PRAGMA user_version={version}")

def initialize(path, backup_dir):
    migrations = []
    files = sorted(MIGRATIONS.glob("*.sql"))
    if len(files) != len(CHECKSUMS):
        raise RuntimeError("遷移檔數不符")
    for version, (file, expected) in enumerate(zip(files, CHECKSUMS), 1):
        data = file.read_bytes().replace(b"\r\n", b"\n")
        if not file.name.startswith(f"{version:04d}_") or sha256(data).hexdigest() != expected:
            raise RuntimeError("遷移檔 checksum 不符")
        migrations.append((version, file.name, expected, data.decode("utf-8")))
    with connection(path) as conn, connection(":memory:") as reference, transaction(conn):
        version = scalar(conn, "PRAGMA user_version")
        if version > len(migrations):
            raise RuntimeError("AHEAD：資料庫版本高於程式")
        apply(reference, migrations[:version])
        if schema(conn) != schema(reference):
            raise RuntimeError("DRIFT：資料庫結構與遷移不符")
        if version:
            rows = conn.execute("SELECT version,name,checksum FROM schema_migrations ORDER BY version")
            if [tuple(r) for r in rows] != [m[:3] for m in migrations[:version]]:
                raise RuntimeError("DRIFT：遷移紀錄不符")
        check(conn, full=True)
        if 0 < version < len(migrations):
            with connection(path, read_only=True) as reader:
                backup(reader, backup_dir)
        apply(conn, migrations[version:])
        apply(reference, migrations[version:])
        if schema(conn) != schema(reference):
            raise RuntimeError("遷移後結構不符")
        check(conn)

def backup(conn, directory):
    directory.mkdir(parents=True, exist_ok=True)
    name = datetime.now(TAIPEI).strftime("studio-%Y%m%d-%H%M%S.sqlite3")
    target = directory / name
    partial = target.with_suffix(".partial.sqlite3")
    metadata = target.with_suffix(".json")
    safe_path(target)
    safe_path(metadata)
    try:
        with partial.open("xb"):
            pass
        with connection(partial) as copy:
            conn.backup(copy)
            check(copy, full=True)
            if (schema(conn) != schema(copy) or list(conn.iterdump()) != list(copy.iterdump())
                    or scalar(conn, "PRAGMA user_version") != scalar(copy, "PRAGMA user_version")):
                raise RuntimeError("備份快照驗證失敗")
            version = scalar(copy, "PRAGMA user_version")
        digest = sha256(partial.read_bytes()).hexdigest()
        record = dict(file_name=name, size=partial.stat().st_size, sha256=digest,
                      schema_version=version, created_at=now())
        if metadata.exists():
            raise FileExistsError(name)
        partial.rename(target)
        with metadata.open("x", encoding="utf-8") as output:
            json.dump(record, output, ensure_ascii=False)
        return record
    except (OSError, RuntimeError, sqlite3.Error):
        try:
            with target.with_suffix(".failure.json").open("x", encoding="utf-8") as output:
                json.dump({"file_name": name, "created_at": now(), "error": "BACKUP_FAILED"}, output)
        except OSError:
            pass
        raise
