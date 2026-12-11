"""Owner-scoped application state. Never opens or rebuilds the market warehouse."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
from ..core.errors import ApiError


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


class PrivateStore:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            if db.execute('PRAGMA user_version').fetchone()[0] > 3:
                raise RuntimeError('Unsupported application schema')
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript('''
                CREATE TABLE IF NOT EXISTS owners(
                    id TEXT PRIMARY KEY, credential_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS projects(
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES owners(id), title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active', revision INTEGER NOT NULL DEFAULT 0,
                    payload TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS projects_owner ON projects(owner_id, updated_at);
                CREATE TABLE IF NOT EXISTS memories(
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES owners(id),
                    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
                    scope TEXT NOT NULL CHECK(scope IN ('project','user')), category TEXT NOT NULL,
                    content TEXT NOT NULL, source TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
                    expires_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    CHECK((scope='project' AND project_id IS NOT NULL) OR (scope='user' AND project_id IS NULL)));
                CREATE INDEX IF NOT EXISTS memories_scope ON memories(owner_id,project_id);
                CREATE TABLE IF NOT EXISTS tasks(
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES owners(id),
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL, goal TEXT NOT NULL, state_version INTEGER NOT NULL,
                    status TEXT NOT NULL, arguments TEXT NOT NULL, idempotency_key TEXT NOT NULL,
                    result TEXT, error_code TEXT, evaluation TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    UNIQUE(project_id,idempotency_key));
                CREATE TABLE IF NOT EXISTS spans(
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES owners(id),
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, event TEXT NOT NULL);
            ''')
            if 'last_project_id' not in {row['name'] for row in db.execute('PRAGMA table_info(owners)')}:
                db.execute('ALTER TABLE owners ADD COLUMN last_project_id TEXT')
            columns={row['name'] for row in db.execute('PRAGMA table_info(owners)')}
            for name in ('email','display_name','full_name','gender','current_location','avatar'):
                if name not in columns:db.execute(f'ALTER TABLE owners ADD COLUMN {name} TEXT')
            if 'city_id' not in {row['name'] for row in db.execute('PRAGMA table_info(projects)')}:
                db.execute("ALTER TABLE projects ADD COLUMN city_id TEXT NOT NULL DEFAULT 'new_york'")
            db.executescript('''
                CREATE UNIQUE INDEX IF NOT EXISTS owners_email ON owners(email) WHERE email IS NOT NULL;
                CREATE TABLE IF NOT EXISTS identity_sessions(
                    credential_hash TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES owners(id), expires_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS wishlist(
                    owner_id TEXT NOT NULL REFERENCES owners(id), project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    listing_id TEXT NOT NULL, packet TEXT NOT NULL, saved_at TEXT NOT NULL, PRIMARY KEY(project_id,listing_id));
                CREATE TABLE IF NOT EXISTS images(
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES owners(id), project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    mime_type TEXT NOT NULL, filename TEXT NOT NULL, content BLOB NOT NULL, created_at TEXT NOT NULL);
            ''')
            db.execute('PRAGMA user_version=3')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def identity(self, credential):
        if not credential or len(credential) > 128:
            return None
        hashed = hashlib.sha256(credential.encode()).hexdigest()
        with self.connect() as db:
            row = db.execute('SELECT id FROM owners WHERE credential_hash=?', (hashed,)).fetchone()
            if not row:row=db.execute('SELECT owner_id AS id FROM identity_sessions WHERE credential_hash=? AND expires_at>?',(hashed,now())).fetchone()
        return row['id'] if row else None

    def profile(self, owner):
        with self.connect() as db:
            row=db.execute('SELECT id,email,display_name,full_name,gender,current_location,avatar FROM owners WHERE id=?',(owner,)).fetchone()
        return {**{key:row[key] or '' for key in ('full_name','gender','current_location')},
                'avatar':row['avatar'],'id':row['id'],'email':row['email'],'display_name':row['display_name'] or '',
                'avatar_initial':((row['display_name'] or row['email'] or '?')[0]).upper()}

    def update_profile(self, owner, profile):
        try:
            with self.connect() as db:
                updated = db.execute(
                    'UPDATE owners SET email=?,full_name=?,gender=?,current_location=?,avatar=? '
                    'WHERE id=? AND email IS NOT NULL',
                    (profile.email, profile.full_name.strip(), profile.gender.strip(),
                     profile.current_location.strip(), profile.avatar, owner))
                if not updated.rowcount:
                    raise ApiError(401, 'identity_required', 'Sign in to edit your profile.')
        except sqlite3.IntegrityError:
            raise ApiError(409, 'email_in_use', 'This email already belongs to another account.') from None
        return self.profile(owner)

    def email_identity(self,email,display_name,previous=None):
        from datetime import timedelta
        credential=secrets.token_urlsafe(32)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT id FROM owners WHERE email=?',(email,)).fetchone()
            if row:
                if row['id'] != previous:
                    raise ApiError(403, 'device_required', 'Use the original browser profile for this local demo.')
                owner = previous
            else:
                anonymous=db.execute('SELECT id FROM owners WHERE id=? AND email IS NULL',(previous,)).fetchone()
                owner=anonymous['id'] if anonymous else secrets.token_hex(16)
                if not anonymous:db.execute('INSERT INTO owners(id,credential_hash,created_at) VALUES(?,?,?)',(owner,hashlib.sha256(secrets.token_bytes(32)).hexdigest(),now()))
                db.execute('UPDATE owners SET email=? WHERE id=?',(email,owner))
            if display_name is not None:db.execute('UPDATE owners SET display_name=? WHERE id=?',(display_name,owner))
            db.execute('INSERT INTO identity_sessions VALUES(?,?,?)',(hashlib.sha256(credential.encode()).hexdigest(),owner,(datetime.now(timezone.utc)+timedelta(days=180)).isoformat()))
        return credential,self.profile(owner)

    def revoke_identity_session(self,credential):
        if credential:
            with self.connect() as db:db.execute('DELETE FROM identity_sessions WHERE credential_hash=?',(hashlib.sha256(credential.encode()).hexdigest(),))

    def create_identity(self):
        credential, owner = secrets.token_urlsafe(32), secrets.token_hex(16)
        with self.connect() as db:
            db.execute('INSERT INTO owners(id,credential_hash,created_at) VALUES(?,?,?)', (owner, hashlib.sha256(credential.encode()).hexdigest(), now()))
        return credential, owner

    @staticmethod
    def _project(db, owner, project_id):
        row = db.execute('SELECT * FROM projects WHERE id=? AND owner_id=?', (project_id, owner)).fetchone()
        if not row:
            raise ApiError(404, 'project_not_found', 'The project does not exist or does not belong to the current identity.')
        return row

    @staticmethod
    def project_view(row, payload=False):
        result = {key:row[key] for key in ('id','title','status','revision','created_at','updated_at')}
        result.update(city_id=row['city_id'],city='New York',state='New York',map_point={'x':799.43,'y':205.64},location_precision='city')
        if payload:
            result['payload'] = json.loads(row['payload'])
        return result

    def create_project(self, owner, title, payload):
        project_id, stamp = secrets.token_hex(16), now()
        with self.connect() as db:
            db.execute('INSERT INTO projects(id,owner_id,title,payload,created_at,updated_at) VALUES(?,?,?,?,?,?)',
                       (project_id, owner, title, encode(payload), stamp, stamp))
        return self.project(owner, project_id, payload=True)

    def projects(self, owner):
        with self.connect() as db:
            return [self.project_view(row) for row in db.execute('''SELECT * FROM projects WHERE owner_id=?
                ORDER BY (id=(SELECT last_project_id FROM owners WHERE id=?)) DESC,updated_at DESC,id''',(owner,owner))]

    def set_active_project(self, owner, project_id):
        with self.connect() as db:
            self._project(db,owner,project_id)
            db.execute('UPDATE owners SET last_project_id=? WHERE id=?',(project_id,owner))

    def project(self, owner, project_id, payload=False):
        with self.connect() as db:
            return self.project_view(self._project(db, owner, project_id), payload)

    def save_project(self, owner, project_id, revision, payload, *, title=None, status=None):
        with self.connect() as db:
            row = self._project(db, owner, project_id)
            if row['revision'] != revision:
                raise ApiError(409, 'project_conflict', 'The project was updated in another session. Reopen it and try again.')
            db.execute('UPDATE projects SET payload=?,title=?,status=?,revision=revision+1,updated_at=? WHERE id=? AND owner_id=?',
                       (encode(payload),title or row['title'],status or row['status'],now(),project_id,owner))
        return self.project(owner, project_id, payload=True)

    def delete_project(self, owner, project_id):
        with self.connect() as db:
            self._project(db, owner, project_id)
            db.execute('DELETE FROM projects WHERE id=? AND owner_id=?', (project_id,owner))

    def export_project(self, owner, project_id):
        # One read transaction keeps the requirement revision, memory and tasks coherent.
        with self.connect() as db:
            db.execute('BEGIN')
            project = self.project_view(self._project(db,owner,project_id),payload=True)
            memories = [dict(row) for row in db.execute('''SELECT * FROM memories WHERE owner_id=?
                AND ((scope='user' AND project_id IS NULL) OR project_id=?)
                AND (expires_at IS NULL OR expires_at>?) ORDER BY created_at,id''',(owner,project_id,now()))]
            tasks = []
            for row in db.execute('SELECT * FROM tasks WHERE owner_id=? AND project_id=? ORDER BY created_at DESC',(owner,project_id)):
                item = dict(row)
                for name in ('arguments','result','evaluation'):
                    item[name] = json.loads(item[name]) if item[name] else None
                tasks.append(item)
            return project,memories,tasks

    def memories(self, owner, project_id=None):
        with self.connect() as db:
            if project_id:
                self._project(db, owner, project_id)
            rows = db.execute('''SELECT * FROM memories WHERE owner_id=? AND
                ((scope='user' AND project_id IS NULL) OR project_id=?) AND
                (expires_at IS NULL OR expires_at>?) ORDER BY created_at,id''', (owner,project_id,now()))
            return [dict(row) for row in rows]

    def put_memory(self, owner, body, *, source='explicit_user'):
        from ..memory.rules import sensitive
        if sensitive(body.content):
            raise ApiError(422,'memory_sensitive','Memories cannot store sensitive information such as addresses, contact details, IDs, income or account numbers.')
        with self.connect() as db:
            if body.project_id:
                self._project(db,owner,body.project_id)
            memory_id, stamp = secrets.token_hex(16), now()
            db.execute('''INSERT INTO memories(id,owner_id,project_id,scope,category,content,source,expires_at,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?)''',(memory_id,owner,body.project_id,body.scope,body.category,body.content,
                    source,body.expires_at.isoformat() if body.expires_at else None,stamp,stamp))
            row = dict(db.execute('SELECT * FROM memories WHERE id=?', (memory_id,)).fetchone())
        return row

    def change_memory(self, owner, memory_id, revision, content=None, delete=False):
        from ..memory.rules import sensitive
        if not delete and sensitive(content):
            raise ApiError(422,'memory_sensitive','Memories cannot store sensitive information such as addresses, contact details, IDs, income or account numbers.')
        with self.connect() as db:
            row = db.execute('SELECT * FROM memories WHERE id=? AND owner_id=?',(memory_id,owner)).fetchone()
            if not row:
                raise ApiError(404,'memory_not_found','Memory not found.')
            if revision != row['revision']:
                raise ApiError(409,'memory_conflict','The memory was updated. Please reload it.')
            if delete:
                db.execute('DELETE FROM memories WHERE id=? AND owner_id=?',(memory_id,owner))
                return None
            db.execute('UPDATE memories SET content=?,revision=revision+1,updated_at=? WHERE id=? AND owner_id=?',
                       (content,now(),memory_id,owner))
            return dict(db.execute('SELECT * FROM memories WHERE id=? AND owner_id=?',(memory_id,owner)).fetchone())

    def task(self, owner, task_id):
        with self.connect() as db:
            row = db.execute('SELECT * FROM tasks WHERE id=? AND owner_id=?',(task_id,owner)).fetchone()
        if not row:
            raise ApiError(404,'task_not_found','Task not found.')
        result = dict(row)
        for name in ('arguments','result','evaluation'):
            result[name] = json.loads(result[name]) if result[name] else None
        return result

    def recover_interrupted(self):
        """Single-process service startup only; never automatically replay a task."""
        with self.connect() as db:
            db.execute("UPDATE tasks SET status='interrupted',error_code='service_restarted',updated_at=? WHERE status='running'",(now(),))

    def had_listing_search(self, owner, project_id):
        """Recover the search stage for projects saved before it was recorded explicitly."""
        with self.connect() as db:
            return db.execute("""
                SELECT 1 FROM tasks, json_each(tasks.result, '$.steps') AS step
                WHERE owner_id=? AND project_id=? AND kind='advisor_turn'
                  AND json_extract(step.value, '$.tool_name') IN ('search_listing_pages','query_candidate_inventory')
                  AND json_extract(step.value, '$.status')='success' LIMIT 1
                """, (owner, project_id)).fetchone() is not None

    def chat_tasks(self, owner, project_id, messages, *, latest):
        """Only materialize results for this page, plus recent jobs without a reply."""
        ids = {m['task_id'] for m in messages if m.get('task_id')}
        with self.connect() as db:
            if latest:
                ids.update(row[0] for row in db.execute(
                    "SELECT id FROM tasks WHERE owner_id=? AND project_id=? AND kind IN ('advisor_turn','place_watch') "
                    "ORDER BY created_at DESC, rowid DESC LIMIT 100", (owner, project_id)))
            if not ids:
                return []
            rows = db.execute(
                "SELECT id, project_id, kind, status, result FROM tasks WHERE owner_id=? AND project_id=? "
                "AND kind IN ('advisor_turn','place_watch') AND id IN (SELECT value FROM json_each(?)) "
                "ORDER BY created_at DESC, rowid DESC", (owner, project_id, encode(list(ids))))
            return [{**dict(row), 'result':json.loads(row['result']) if row['result'] else None} for row in rows]

    def tasks(self, owner, project_id):
        self.project(owner,project_id)
        with self.connect() as db:
            ids = [row[0] for row in db.execute('SELECT id FROM tasks WHERE project_id=? AND owner_id=? ORDER BY created_at DESC',(project_id,owner))]
        return [self.task(owner,task_id) for task_id in ids]

    def create_task(self, owner, project_id, body):
        with self.connect() as db:
            self._project(db,owner,project_id)
            old = db.execute('SELECT id FROM tasks WHERE owner_id=? AND project_id=? AND idempotency_key=?',
                             (owner,project_id,body.idempotency_key)).fetchone()
            if old:
                task_id = old[0]
            else:
                task_id, stamp = secrets.token_hex(16), now()
                db.execute('''INSERT INTO tasks(id,owner_id,project_id,kind,goal,state_version,status,arguments,idempotency_key,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,'pending',?,?,?,?)''',(task_id,owner,project_id,body.kind,body.goal,body.state_version,
                        encode(body.arguments),body.idempotency_key,stamp,stamp))
        task = self.task(owner,task_id)
        if (task['kind'],task['goal'],task['state_version'],task['arguments']) != (body.kind,body.goal,body.state_version,body.arguments):
            raise ApiError(409,'idempotency_conflict','This request ID is already used by another task.')
        return task

    def transition(self, owner, task_id, expected, status, *, result=None, error_code=None):
        with self.connect() as db:
            changed = db.execute('UPDATE tasks SET status=?,result=?,error_code=?,updated_at=? WHERE id=? AND owner_id=? AND status=?',
                (status,encode(result) if result is not None else None,error_code,now(),task_id,owner,expected)).rowcount
            if not changed:
                raise ApiError(409,'task_conflict','The task status changed. Please reload it.')
        return self.task(owner,task_id)

    def evaluate_task(self, owner, task_id, passed, note, *, source='user'):
        task = self.task(owner,task_id)
        if task['status'] != 'completed':
            raise ApiError(409,'task_not_completed','Only completed tasks can be rated.')
        value = {'passed':passed,'source':source,'note':note,'recorded_at':now()}
        with self.connect() as db:
            db.execute('UPDATE tasks SET evaluation=?,updated_at=? WHERE id=? AND owner_id=?',(encode(value),now(),task_id,owner))
        return self.task(owner,task_id)

    def record_span(self, owner, project_id, task_id, event):
        task = self.task(owner,task_id)
        if task['project_id'] != project_id:
            raise ApiError(404,'task_not_found','Task not found.')
        with self.connect() as db:
            db.execute('INSERT INTO spans VALUES(?,?,?,?,?)',(event['span_id'],owner,project_id,task_id,encode(event)))

    def spans(self, owner, project_id):
        self.project(owner,project_id)
        with self.connect() as db:
            return [json.loads(row[0]) for row in db.execute('SELECT event FROM spans WHERE owner_id=? AND project_id=?',(owner,project_id))]
