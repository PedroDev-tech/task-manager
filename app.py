from datetime import datetime, date, timedelta
from flask import Flask, abort, render_template, request, redirect, url_for, flash, session, jsonify, Response
from flask_sqlalchemy import SQLAlchemy
from i18n import LANGUAGES, DEFAULT_LANGUAGE, DATE_FORMATS, translate
from hmac import compare_digest
from urllib.parse import urlsplit
import os
import re
import secrets
import threading
import time
import uuid
import csv
import io
import json
from functools import wraps
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from flask import send_from_directory

app = Flask(__name__)
SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise RuntimeError(
        "SECRET_KEY must be configured in the environment before starting Task Manager."
    )
if len(SECRET_KEY) < 32:
    raise RuntimeError("SECRET_KEY must contain at least 32 characters.")

def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.lower() not in ("0", "false", "no", "off", "")


app.config["SECRET_KEY"] = SECRET_KEY
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite:///tasks.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_FOLDER"] = os.environ.get("UPLOAD_FOLDER", os.path.join(os.path.dirname(__file__), "uploads"))
app.config["MAX_CONTENT_LENGTH"] = int(os.environ.get("MAX_CONTENT_LENGTH", str(5 * 1024 * 1024)))
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = env_bool("SESSION_COOKIE_SECURE", False)
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(
    minutes=max(5, int(os.environ.get("SESSION_IDLE_TIMEOUT_MINUTES", "30") or 30))
)
app.config["SESSION_IDLE_TIMEOUT"] = int(app.config["PERMANENT_SESSION_LIFETIME"].total_seconds())
VALID_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "gif", "txt", "doc", "docx", "zip"}

SMTP_HOST = os.environ.get("SMTP_HOST", "localhost")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "25"))
SMTP_USERNAME = os.environ.get("SMTP_USERNAME")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD")
SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "0").lower() not in ("0", "false", "no")
NOTIFY_EMAIL = os.environ.get("NOTIFY_EMAIL", SMTP_USERNAME or "admin@localhost")
MAIL_MODE = os.environ.get("MAIL_MODE", "console").lower()
AUTO_REMINDERS = os.environ.get("AUTO_REMINDERS", "0").lower() not in ("0", "false", "no")
AUTO_REMINDERS_MINUTES = int(os.environ.get("AUTO_REMINDERS_MINUTES", "60") or 60)
REMINDER_DAYS_BEFORE = int(os.environ.get("REMINDER_DAYS_BEFORE", "1") or 1)

db = SQLAlchemy(app)


def get_model_or_404(model, primary_key):
    instance = db.session.get(model, primary_key)
    if instance is None:
        abort(404)
    return instance


VALID_LANGUAGES = {code for code, _ in LANGUAGES}
VALID_TAGS_SEPARATOR = ","
VALID_PRIORITIES = ("alta", "media", "baixa")
VALID_STATUSES = ("pendente", "em_andamento", "concluida")
VALID_RECURRENCES = ("nenhuma", "diaria", "semanal", "mensal")
PER_PAGE = 8
AUTH_REQUIRED = True
API_TOKEN = os.environ.get("API_TOKEN", "")
LOGIN_MAX_ATTEMPTS = max(3, int(os.environ.get("LOGIN_MAX_ATTEMPTS", "5") or 5))
LOGIN_RATE_WINDOW = max(60, int(os.environ.get("LOGIN_RATE_WINDOW_SECONDS", "300") or 300))
LOGIN_LOCKOUT = max(60, int(os.environ.get("LOGIN_LOCKOUT_SECONDS", "900") or 900))
MIN_PASSWORD_LENGTH = max(12, int(os.environ.get("MIN_PASSWORD_LENGTH", "12") or 12))
_login_attempts = {}
_login_attempts_lock = threading.Lock()

# Optional external model (OpenAI-compatible API). Without a key, the assistant
# uses the local conversational engine.
AI_API_KEY = os.environ.get("AI_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
AI_BASE_URL = os.environ.get("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
AI_MODEL = os.environ.get("AI_MODEL", "gpt-4o-mini")
AI_TIMEOUT = int(os.environ.get("AI_TIMEOUT", "15") or 15)
CHAT_HISTORY_LIMIT = 12


def get_lang():
    return session.get("lang", DEFAULT_LANGUAGE)


def t(key, **kwargs):
    text = translate(get_lang(), key)
    return text.format(**kwargs) if kwargs else text


def admin_account_count():
    return User.query.count()


def admin_account_configured():
    return admin_account_count() == 1


def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    if not admin_account_configured():
        return None
    return db.session.get(User, uid)


def generate_csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def safe_next_url(target):
    if not target:
        return None
    parsed = urlsplit(target)
    if parsed.scheme or parsed.netloc or not target.startswith("/") or target.startswith("//"):
        return None
    return target


def login_rate_key():
    return request.remote_addr or "unknown"


def login_rate_remaining(key):
    now = time.monotonic()
    with _login_attempts_lock:
        state = _login_attempts.get(key)
        if not state:
            return 0
        if state["blocked_until"] > now:
            return max(1, int(state["blocked_until"] - now))
        state["timestamps"] = [
            stamp for stamp in state["timestamps"] if now - stamp < LOGIN_RATE_WINDOW
        ]
        if not state["timestamps"]:
            _login_attempts.pop(key, None)
        return 0


def record_login_failure(key):
    now = time.monotonic()
    with _login_attempts_lock:
        state = _login_attempts.setdefault(
            key, {"timestamps": [], "blocked_until": 0.0}
        )
        state["timestamps"] = [
            stamp for stamp in state["timestamps"] if now - stamp < LOGIN_RATE_WINDOW
        ]
        state["timestamps"].append(now)
        if len(state["timestamps"]) >= LOGIN_MAX_ATTEMPTS:
            state["blocked_until"] = now + LOGIN_LOCKOUT


def clear_login_failures(key):
    with _login_attempts_lock:
        _login_attempts.pop(key, None)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user():
            if not admin_account_configured():
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Administrator account is not configured"}), 503
                return redirect(url_for("login", next=request.path))
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required"}), 401
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def valid_api_token_request():
    token = request.headers.get("X-API-Token", "")
    return bool(API_TOKEN and token and compare_digest(token, API_TOKEN))


def api_auth_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if API_TOKEN:
            if not valid_api_token_request():
                return jsonify({"error": "Invalid or missing API token"}), 401
        elif not current_user():
            return jsonify({"error": "Authentication required"}), 401
        return view(*args, **kwargs)
    return wrapped


def log_activity(task_id, action, detail=""):
    db.session.add(Activity(task_id=task_id, action=action, detail=detail))


def notify(message, kind="info"):
    db.session.add(Notification(message=message, kind=kind))


def next_due_date(due, recurrence):
    if not due or recurrence not in ("diaria", "semanal", "mensal"):
        return None
    if recurrence == "diaria":
        return due + timedelta(days=1)
    if recurrence == "semanal":
        return due + timedelta(days=7)
    # mensal
    month = due.month + 1
    year = due.year + (month - 1) // 12
    month = ((month - 1) % 12) + 1
    day = min(due.day, 28)
    # try keep same day when possible
    for d in range(due.day, 27, -1):
        try:
            return due.replace(year=year, month=month, day=d)
        except ValueError:
            continue
    return due.replace(year=year, month=month, day=day)


def parse_bool(value):
    return str(value).lower() in ("1", "true", "yes", "on")


def parse_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def parse_subtasks(raw):
    items = []
    if not raw:
        return items
    for line in raw.replace("\r", "").split("\n"):
        title = line.strip()
        if title:
            items.append(title[:200])
    return items


@app.before_request
def apply_language():
    lang = request.args.get("lang")
    if lang in VALID_LANGUAGES:
        session["lang"] = lang


@app.context_processor
def inject_i18n():
    def lang_url(target):
        args = request.args.to_dict()
        args["lang"] = target
        endpoint = request.endpoint or "index"
        return url_for(endpoint, **(request.view_args or {}), **args)

    unread = 0
    try:
        unread = Notification.query.filter_by(read=False).count()
    except Exception:
        unread = 0
    return {
        "t": t,
        "lang": get_lang(),
        "languages": LANGUAGES,
        "lang_url": lang_url,
        "date_format": DATE_FORMATS.get(get_lang(), DATE_FORMATS[DEFAULT_LANGUAGE]),
        "current_user": current_user(),
        "auth_required": AUTH_REQUIRED,
        "admin_configured": admin_account_configured(),
        "csrf_token": generate_csrf_token,
        "min_password_length": MIN_PASSWORD_LENGTH,
        "unread_notifications": unread,
        "valid_statuses": VALID_STATUSES,
        "valid_priorities": VALID_PRIORITIES,
        "valid_recurrences": VALID_RECURRENCES,
    }


def parse_due_date(value):
    """Return (date, ok). Empty value -> (None, True); invalid -> (None, False)."""
    if not value:
        return None, True
    try:
        return datetime.strptime(value, "%Y-%m-%d").date(), True
    except (ValueError, TypeError):
        return None, False



def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in VALID_EXTENSIONS


def parse_tags(value):
    if not value:
        return []
    names = []
    seen = set()
    for raw in value.split(","):
        name = raw.strip()
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        names.append(name)
    return names


def get_or_create_tag(name):
    tag = Tag.query.filter_by(name=name).first()
    if tag is None:
        tag = Tag(name=name)
        db.session.add(tag)
        db.session.flush()
    return tag


def save_attachments(task, files):
    saved = 0
    for f in files or []:
        if not f or not f.filename:
            continue
        if not allowed_file(f.filename):
            continue
        original = f.filename
        safe = secure_filename(original)
        unique = f"{uuid.uuid4().hex}_{safe or 'file'}"
        f.save(os.path.join(app.config["UPLOAD_FOLDER"], unique))
        db.session.add(Attachment(task_id=task.id, filename=original, stored_name=unique))
        saved += 1
    return saved


def send_overdue_emails():
    import smtplib
    from email.message import EmailMessage

    host = SMTP_HOST
    port = SMTP_PORT
    username = SMTP_USERNAME
    password = SMTP_PASSWORD
    use_tls = SMTP_USE_TLS
    recipient = NOTIFY_EMAIL
    if MAIL_MODE == "smtp":
        if not recipient:
            return False, "Destinatario ausente (NOTIFY_EMAIL)."
        if not host:
            return False, "SMTP nao configurado (SMTP_HOST ausente)."

    today = date.today()
    overdue = Task.query.filter(Task.due_date < today, Task.status != "concluida").all()
    if not overdue:
        return True, "Nenhuma tarefa atrasada."

    lines = ["Tarefas atrasadas:", ""]
    for task in overdue:
        lines.append(f"- {task.title} — prazo {task.due_date.strftime('%Y-%m-%d')} ({task.priority})")
    body = "\n".join(lines)

    if MAIL_MODE != "smtp":
        print("NOTIFICACAO (console):\n" + body)
        return True, f"Modo console: {len(overdue)} tarefa(s) atrasada(s) registrada(s); configure SMTP/MAIL_MODE=smtp para envio real."

    msg = EmailMessage()
    msg["Subject"] = "Tarefas atrasadas - Task Manager"
    msg["From"] = username or "task-manager@localhost"
    msg["To"] = recipient
    msg.set_content(body)

    try:
        if use_tls:
            with smtplib.SMTP(host, port) as server:
                server.starttls()
                if username and password:
                    server.login(username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port) as server:
                if username and password:
                    server.login(username, password)
                server.send_message(msg)
        return True, f"E-mail enviado para {recipient} ({len(overdue)} tarefa(s))."
    except Exception as exc:
        return False, f"Falha ao enviar e-mail: {exc}"

def task_stats():
    """Compute all dashboard counters in a single aggregated query."""
    today = date.today()
    row = db.session.query(
        db.func.count(Task.id),
        db.func.sum(db.case((Task.status == "pendente", 1), else_=0)),
        db.func.sum(db.case((Task.status == "em_andamento", 1), else_=0)),
        db.func.sum(db.case((Task.status == "concluida", 1), else_=0)),
        db.func.sum(
            db.case(
                (db.and_(Task.due_date.isnot(None), Task.due_date < today, Task.status != "concluida"), 1),
                else_=0,
            )
        ),
    ).one()
    total, pending, in_progress, done, overdue = (value or 0 for value in row)
    return {"total": total, "pending": pending, "in_progress": in_progress, "done": done, "overdue": overdue}


def ensure_schema():
    """Lightweight migration for existing SQLite DB."""
    db.create_all()
    # add missing columns to tasks for existing DBs
    cols = {row[1] for row in db.session.execute(db.text("PRAGMA table_info(tasks)")).fetchall()}
    if "recurrence" not in cols:
        db.session.execute(db.text("ALTER TABLE tasks ADD COLUMN recurrence VARCHAR(10) NOT NULL DEFAULT 'nenhuma'"))
        db.session.commit()


task_tags = db.Table(
    "task_tags",
    db.Column("task_id", db.Integer, db.ForeignKey("tasks.id"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("tags.id"), primary_key=True),
)


class Tag(db.Model):
    __tablename__ = "tags"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), unique=True, nullable=False)


class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Attachment(db.Model):
    __tablename__ = "attachments"
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id"), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)


class Subtask(db.Model):
    __tablename__ = "subtasks"
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id"), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    done = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)


class Comment(db.Model):
    __tablename__ = "comments"
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id"), nullable=False)
    author = db.Column(db.String(80), default="user")
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)


class Activity(db.Model):
    __tablename__ = "activities"
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id"), nullable=True)
    action = db.Column(db.String(50), nullable=False)
    detail = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.now)


class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    message = db.Column(db.String(255), nullable=False)
    kind = db.Column(db.String(30), default="info")
    read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)


class FocusSession(db.Model):
    __tablename__ = "focus_sessions"
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id"), nullable=True)
    minutes = db.Column(db.Integer, nullable=False, default=25)
    kind = db.Column(db.String(20), default="focus")  # focus/break
    completed = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

    task = db.relationship("Task", backref=db.backref("focus_sessions", lazy="dynamic"))


class Task(db.Model):
    __tablename__ = "tasks"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    priority = db.Column(db.String(10), nullable=False, default="media")
    status = db.Column(db.String(15), nullable=False, default="pendente")
    recurrence = db.Column(db.String(10), nullable=False, default="nenhuma")
    due_date = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    tags = db.relationship("Tag", secondary=task_tags, backref=db.backref("tasks", lazy="dynamic"))
    attachments = db.relationship("Attachment", backref="task", lazy="dynamic", cascade="all, delete-orphan")
    subtasks = db.relationship("Subtask", backref="task", lazy="dynamic", cascade="all, delete-orphan", order_by="Subtask.id")
    comments = db.relationship("Comment", backref="task", lazy="dynamic", cascade="all, delete-orphan", order_by="Comment.created_at.desc()")
    activities = db.relationship("Activity", backref="task", lazy="dynamic", cascade="all, delete-orphan", order_by="Activity.created_at.desc()")

    @property
    def is_overdue(self):
        return bool(self.due_date and self.due_date < date.today() and self.status != "concluida")

    @property
    def is_due_today(self):
        return self.due_date == date.today() and self.status != "concluida"

    @property
    def subtask_progress(self):
        total = self.subtasks.count()
        if total == 0:
            return {"total": 0, "done": 0, "percent": 0}
        done = self.subtasks.filter_by(done=True).count()
        return {"total": total, "done": done, "percent": int((done / total) * 100)}

    @property
    def urgency_score(self):
        score = {"alta": 300, "media": 200, "baixa": 100}.get(self.priority, 100)
        if self.due_date:
            delta = (self.due_date - date.today()).days
            if delta < 0:
                score += 1000 + min(abs(delta), 365)
            elif delta == 0:
                score += 500
            else:
                score += max(0, 100 - min(delta, 100))
        return score

    def to_dict(self):
        progress = self.subtask_progress
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "priority": self.priority,
            "status": self.status,
            "recurrence": self.recurrence,
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "is_overdue": self.is_overdue,
            "is_due_today": self.is_due_today,
            "tags": [tag.name for tag in self.tags],
            "attachments": [{"id": a.id, "filename": a.filename, "url": f"/uploads/{a.stored_name}"} for a in self.attachments],
            "subtasks": [{"id": s.id, "title": s.title, "done": s.done} for s in self.subtasks],
            "subtask_progress": progress,
            "comments": [{"id": c.id, "author": c.author, "body": c.body, "created_at": c.created_at.isoformat()} for c in self.comments.limit(20)],
        }


@app.route("/")
def index():
    return render_template("home.html")


def build_task_query(args):
    status_filter = args.get("status", "todas")
    priority_filter = args.get("priority", "todas")
    tag_filter = args.get("tag", "").strip()
    search = args.get("search", "").strip()
    sort = args.get("sort", "created_desc")
    due_from = args.get("due_from", "").strip()
    due_to = args.get("due_to", "").strip()
    has_attachment = args.get("has_attachment", "").strip()
    no_due = args.get("no_due", "").strip()
    recurrence_filter = args.get("recurrence", "todas").strip()
    view = args.get("view", "list")

    query = Task.query
    today = date.today()

    if status_filter == "pendentes":
        query = query.filter(Task.status == "pendente")
    elif status_filter == "em_andamento":
        query = query.filter(Task.status == "em_andamento")
    elif status_filter == "concluidas":
        query = query.filter(Task.status == "concluida")
    elif status_filter == "atrasadas":
        query = query.filter(Task.due_date < today, Task.status != "concluida")
    elif status_filter == "hoje":
        query = query.filter(Task.due_date == today, Task.status != "concluida")

    if priority_filter in VALID_PRIORITIES:
        query = query.filter(Task.priority == priority_filter)
    if recurrence_filter in VALID_RECURRENCES:
        query = query.filter(Task.recurrence == recurrence_filter)
    if tag_filter:
        query = query.filter(Task.tags.any(Tag.name == tag_filter))
    if no_due == "1":
        query = query.filter(Task.due_date.is_(None))
    if has_attachment == "1":
        query = query.filter(Task.attachments.any())
    elif has_attachment == "0":
        query = query.filter(~Task.attachments.any())

    df, ok_df = parse_due_date(due_from)
    dt, ok_dt = parse_due_date(due_to)
    if ok_df and df:
        query = query.filter(Task.due_date.isnot(None), Task.due_date >= df)
    if ok_dt and dt:
        query = query.filter(Task.due_date.isnot(None), Task.due_date <= dt)

    if search:
        like = f"%{search}%"
        query = query.filter(db.or_(Task.title.ilike(like), Task.description.ilike(like)))

    sort_map = {
        "created_desc": (Task.created_at.desc(),),
        "created_asc": (Task.created_at.asc(),),
        "due_asc": (Task.due_date.asc().nullslast(), Task.created_at.desc()),
        "due_desc": (Task.due_date.desc().nullslast(), Task.created_at.desc()),
        "priority_desc": (db.case((Task.priority == "alta", 1), (Task.priority == "media", 2), (Task.priority == "baixa", 3)), Task.created_at.desc()),
        "urgency": None,
    }
    if sort == "urgency":
        # urgency = overdue/due-soon + priority; emulate in SQL coarsely then stable by due
        urgency = db.case((Task.due_date.is_(None), 0), (Task.due_date < today, 1000), (Task.due_date == today, 500), else_=100)
        prio = db.case((Task.priority == "alta", 300), (Task.priority == "media", 200), else_=100)
        query = query.order_by((urgency + prio).desc(), Task.due_date.asc().nullslast(), Task.created_at.desc())
    else:
        query = query.order_by(*sort_map.get(sort, (Task.created_at.desc(),)), Task.id.desc())

    filters = {
        "status_filter": status_filter,
        "priority_filter": priority_filter,
        "tag_filter": tag_filter,
        "search": search,
        "sort": sort,
        "due_from": due_from,
        "due_to": due_to,
        "has_attachment": has_attachment,
        "no_due": no_due,
        "recurrence_filter": recurrence_filter,
        "view": view,
    }
    return query, filters


@app.route("/tasks")
@login_required
def tasks():
    # persist/restore filters for convenience
    filter_keys = ["status","priority","tag","search","sort","due_from","due_to","has_attachment","no_due","recurrence","view"]
    args = request.args.to_dict()
    if request.args.get("reset"):
        session.pop("task_filters", None)
        return redirect(url_for("tasks"))
    if any(k in args for k in filter_keys):
        session["task_filters"] = {k: args.get(k, "") for k in filter_keys if args.get(k) is not None}
    elif session.get("task_filters"):
        saved = {k:v for k,v in session.get("task_filters",{}).items() if v}
        if saved:
            return redirect(url_for("tasks", **saved))
    query, filters = build_task_query(request.args)
    page = request.args.get("page", 1, type=int)
    pagination = query.paginate(page=page, per_page=PER_PAGE, error_out=False)
    all_tags = Tag.query.order_by(Tag.name.asc()).all()
    # simple dashboard chart data
    status_counts = {
        "pendente": Task.query.filter_by(status="pendente").count(),
        "em_andamento": Task.query.filter_by(status="em_andamento").count(),
        "concluida": Task.query.filter_by(status="concluida").count(),
    }
    priority_counts = {p: Task.query.filter_by(priority=p).count() for p in VALID_PRIORITIES}
    completion_pct = 0
    stats = task_stats()
    if stats["total"]:
        completion_pct = int((stats["done"] / stats["total"]) * 100)
    matching_task_ids = query.with_entities(Task.id).order_by(None)
    upcoming_tasks = (
        Task.query
        .filter(
            Task.due_date.isnot(None),
            Task.status != "concluida",
            Task.due_date >= date.today(),
            Task.id.in_(matching_task_ids),
        )
        .order_by(
            Task.due_date.asc(),
            db.case((Task.priority == "alta", 1), (Task.priority == "media", 2), else_=3).asc(),
        )
        .limit(5)
        .all()
    )
    recent_activities = (
        Activity.query
        .filter(Activity.task_id.in_(matching_task_ids))
        .order_by(Activity.created_at.desc())
        .limit(6)
        .all()
    )
    return render_template(
        "tasks.html",
        tasks=pagination.items,
        pagination=pagination,
        all_tags=all_tags,
        status_counts=status_counts,
        priority_counts=priority_counts,
        completion_pct=completion_pct,
        upcoming_tasks=upcoming_tasks,
        recent_activities=recent_activities,
        **stats,
        **filters,
    )



def ai_suggest_task(title, description="", lang="pt"):
    """Lightweight local assistant: suggests priority, due date, tags, subtasks and description."""
    text = f"{title} {description}".lower()
    pt = lang == "pt"

    # priority
    priority = "media"
    high_kw = ["urgente", "asap", "hoje", "imediat", "agora", "crítico", "critico", "atras", "bug", "erro", "falha", "pagar", "venc"]
    low_kw = ["ideia", "quando der", "algum dia", "opcional", "ler", "estudar", "pesquisar", "maybe", "someday"]
    if any(k in text for k in high_kw):
        priority = "alta"
    elif any(k in text for k in low_kw):
        priority = "baixa"

    # due date suggestion
    today = date.today()
    due = None
    if any(k in text for k in ["hoje", "today"]):
        due = today
    elif any(k in text for k in ["amanhã", "amanha", "tomorrow"]):
        due = today + timedelta(days=1)
    elif any(k in text for k in ["semana", "week"]):
        due = today + timedelta(days=7)
    elif any(k in text for k in ["mês", "mes", "month"]):
        due = today + timedelta(days=30)
    elif priority == "alta":
        due = today + timedelta(days=1)
    elif priority == "media":
        due = today + timedelta(days=3)

    # tags
    tag_map = {
        "trabalho": ["trabalho", "reuni", "cliente", "projeto", "relat", "email", "meeting", "work", "report"],
        "pessoal": ["pessoal", "casa", "fam", "compr", "personal", "home"],
        "estudo": ["estud", "ler", "curso", "prova", "aula", "learn", "study", "read"],
        "saude": ["saude", "saúde", "medic", "exerc", "academ", "health", "doctor"],
        "financeiro": ["pagar", "conta", "boleto", "dinheiro", "fatura", "budget", "invoice"],
        "urgente": ["urgente", "asap", "imediat", "crit"],
    }
    tags = []
    for tag, kws in tag_map.items():
        if any(k in text for k in kws):
            tags.append(tag)
    if not tags:
        tags = ["geral"] if pt else ["general"]

    # subtasks
    base = (title or "").strip() or ("Tarefa" if pt else "Task")
    if any(k in text for k in ["relat", "report", "document"]):
        subs = ["Levantar informações", "Escrever rascunho", "Revisar e finalizar"] if pt else ["Gather information", "Write draft", "Review and finalize"]
    elif any(k in text for k in ["reuni", "meeting"]):
        subs = ["Definir pauta", "Preparar materiais", "Confirmar participantes"] if pt else ["Define agenda", "Prepare materials", "Confirm participants"]
    elif any(k in text for k in ["bug", "erro", "falha", "fix"]):
        subs = ["Reproduzir o problema", "Implementar correção", "Testar e validar"] if pt else ["Reproduce issue", "Implement fix", "Test and validate"]
    elif any(k in text for k in ["compr", "buy"]):
        subs = ["Listar itens", "Comparar preços", "Concluir compra"] if pt else ["List items", "Compare prices", "Complete purchase"]
    elif any(k in text for k in ["estud", "study", "ler", "read"]):
        subs = ["Separar material", "Estudar em blocos", "Revisar pontos principais"] if pt else ["Gather material", "Study in blocks", "Review key points"]
    else:
        subs = [f"Planejar: {base}", f"Executar: {base}", f"Revisar resultado"] if pt else [f"Plan: {base}", f"Do: {base}", "Review result"]

    # improved description
    if description.strip():
        improved = description.strip()
    else:
        if pt:
            improved = f"Objetivo: {base}.\nPróximo passo: definir a primeira ação e concluir com revisão."
        else:
            improved = f"Goal: {base}.\nNext step: define the first action and finish with a review."

    # recurrence suggestion
    recurrence = "nenhuma"
    if any(k in text for k in ["todo dia", "diari", "daily"]):
        recurrence = "diaria"
    elif any(k in text for k in ["toda semana", "semanal", "weekly"]):
        recurrence = "semanal"
    elif any(k in text for k in ["todo mês", "mensal", "monthly"]):
        recurrence = "mensal"

    return {
        "title": title,
        "priority": priority,
        "due_date": due.isoformat() if due else "",
        "tags": tags,
        "subtasks": subs,
        "description": improved,
        "recurrence": recurrence,
        "summary": ("Sugestão gerada com base no título/descrição." if pt else "Suggestion generated from title/description."),
    }


@app.route("/api/ai/suggest", methods=["POST"])
@login_required
def api_ai_suggest():
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or request.form.get("title") or "").strip()
    description = (data.get("description") or request.form.get("description") or "").strip()
    if not title:
        return jsonify({"error": t("flash.title_required")}), 400
    suggestion = ai_suggest_task(title, description, get_lang())
    return jsonify(suggestion)


def _normalize_chat_text(value):
    import unicodedata
    text = str(value or "").strip().lower()
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def _chat_history(incoming=None):
    """Use the browser history when it is longer than the session history."""
    stored = session.get("ai_chat_history") or []
    if not isinstance(stored, list):
        stored = []
    clean_stored = [
        {"role": m["role"], "text": m["text"][:2000]}
        for m in stored
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("text"), str)
    ]
    clean_incoming = []
    if isinstance(incoming, list):
        for m in incoming[:CHAT_HISTORY_LIMIT]:
            if not isinstance(m, dict):
                continue
            role = m.get("role")
            text = m.get("text", m.get("content"))
            if role in ("user", "assistant") and isinstance(text, str) and text.strip():
                clean_incoming.append({"role": role, "text": text.strip()[:2000]})
    history = clean_incoming if len(clean_incoming) > len(clean_stored) else clean_stored
    return history[-CHAT_HISTORY_LIMIT:]


def _remember_chat(role, text):
    history = session.get("ai_chat_history") or []
    if not isinstance(history, list):
        history = []
    history.append({"role": role, "text": str(text)[:2000]})
    session["ai_chat_history"] = history[-CHAT_HISTORY_LIMIT:]


def _chat_context():
    ctx = session.get("ai_chat_context")
    return ctx if isinstance(ctx, dict) else {}


def _set_chat_context(ctx):
    session["ai_chat_context"] = ctx


def _chat_stats():
    today = date.today()
    return {
        "pending": Task.query.filter(Task.status != "concluida").count(),
        "done": Task.query.filter_by(status="concluida").count(),
        "overdue": Task.query.filter(Task.due_date < today, Task.status != "concluida").count(),
        "due_today": Task.query.filter(Task.due_date == today, Task.status != "concluida").count(),
    }


def _chat_pick(options, seed):
    return options[seed % len(options)]


def _chat_resolve_task(phrase, ctx):
    """Resolve a task by name, ordinal ('a segunda'), or the last listed tasks."""
    ids = [i for i in ctx.get("last_task_ids", []) if isinstance(i, int)]
    candidates = []
    for task_id in ids:
        task = db.session.get(Task, task_id)
        if task is not None:
            candidates.append(task)
    if not candidates:
        candidates = Task.query.order_by(Task.created_at.desc()).limit(12).all()
    if not candidates:
        return None

    folded = _normalize_chat_text(phrase).strip(" .,;:!?\"'")
    if not folded or folded in ("isso", "essa", "este", "esta", "ele", "ela", "aquele", "aquela", "this", "that", "it"):
        return candidates[0]
    if folded.isdigit():
        idx = int(folded) - 1
        return candidates[idx] if 0 <= idx < len(candidates) else None
    for prefix, idx in (("primeir", 0), ("segund", 1), ("terceir", 2), ("quart", 3), ("ultim", -1)):
        if prefix in folded:
            return candidates[idx]
    words = [w for w in re.split(r"\s+", folded) if len(w) > 2 and w not in ("tarefa", "task", "para", "pra")]
    best, best_score = None, 0
    for task in candidates:
        title = _normalize_chat_text(task.title)
        score = sum(1 for word in words if word in title)
        if folded and (folded in title or title in folded):
            score += 3
        if score > best_score:
            best, best_score = task, score
    return best if best_score else None


def _chat_create_task(title, lang, hint=None):
    """Create a task from the conversation using the local suggestion engine."""
    original = str(title or "").strip()
    cleaned = re.sub(
        r"[\s,:-]+(hoje|amanhã|amanha|today|tomorrow|nesta semana|na próxima semana|next week)\s*$",
        "", original, flags=re.IGNORECASE,
    ).strip(" .,;:!?\"'")[:200]
    title = cleaned or original[:200]
    if not title:
        return None
    sug = ai_suggest_task(hint or original, "", lang)
    due, _ = parse_due_date(sug.get("due_date", ""))
    task = Task(
        title=title,
        description=sug.get("description", ""),
        priority=sug.get("priority", "media"),
        status="pendente",
        recurrence=sug.get("recurrence", "nenhuma"),
        due_date=due,
    )
    db.session.add(task)
    for tag in sug.get("tags", []):
        task.tags.append(get_or_create_tag(tag))
    for subtask in sug.get("subtasks", []):
        task.subtasks.append(Subtask(title=subtask, done=False))
    db.session.commit()
    return {"task": task, "suggestion": sug}


def ai_remote_reply(message, history, lang):
    """Reply through an OpenAI-compatible chat API; None when unavailable."""
    if not AI_API_KEY:
        return None
    import urllib.request
    try:
        tasks = Task.query.order_by(Task.created_at.desc()).limit(30).all()
        task_context = [
            {
                "id": task.id,
                "title": task.title,
                "priority": task.priority,
                "status": task.status,
                "due_date": task.due_date.isoformat() if task.due_date else None,
                "tags": [tag.name for tag in task.tags],
                "overdue": task.is_overdue,
            }
            for task in tasks
        ]
        task_json = json.dumps(task_context, ensure_ascii=False)
        if lang == "pt":
            system = (
                "Você é o assistente conversacional do aplicativo Task Manager. "
                "Responda sempre em Português do Brasil, de forma natural, simpática e objetiva (no máximo 3 parágrafos curtos). "
                "Use o contexto de tarefas abaixo para responder perguntas sobre elas. "
                "Para criar, editar ou excluir tarefas, confirme a intenção em linguagem natural ou indique os botões do app. "
                "Use '-' para listas e **negrito** com moderação. "
                f"Hoje é {date.today().isoformat()}.\nTarefas: {task_json}"
            )
        else:
            system = (
                "You are the conversational assistant of the Task Manager app. "
                "Always reply in English, naturally, friendly and concisely (at most 3 short paragraphs). "
                "Use the task context below to answer questions about them. "
                "For creating, editing or deleting tasks, ask for confirmation or point to the app buttons. "
                "Use '-' for lists and **bold** sparingly. "
                f"Today is {date.today().isoformat()}.\nTasks: {task_json}"
            )
        messages = [{"role": "system", "content": system}]
        messages += [{"role": m["role"], "content": m["text"]} for m in history[-10:]]
        messages.append({"role": "user", "content": message})
        payload = json.dumps({"model": AI_MODEL, "messages": messages, "temperature": 0.7}).encode("utf-8")
        req = urllib.request.Request(
            f"{AI_BASE_URL}/chat/completions",
            data=payload,
            headers={"Authorization": f"Bearer {AI_API_KEY}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=AI_TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
        return (data["choices"][0]["message"]["content"] or "").strip() or None
    except Exception:
        return None


def ai_chat_reply(message, lang="pt", history=None):
    """Context-aware conversation: natural chat, task actions and optional model replies."""
    import re
    pt = lang == "pt"
    raw = str(message or "").strip()
    folded = _normalize_chat_text(raw)
    past = _chat_history(history)
    ctx = _chat_context()
    stats = _chat_stats()
    seed = sum(ord(ch) for ch in raw) + len(past)
    question = raw.endswith("?") or folded.startswith(("como ", "como faco", "posso ", "poderia ", "o que e ", "what is ", "how do "))
    negated = bool(re.match(r"^(nao|dont|don t|never)\b", folded))

    def result(text, extra=None):
        out = {"reply": text, "stats": stats}
        if extra:
            out.update(extra)
        return out

    yes = bool(re.match(r"^(sim|s|ok|pode|claro|com certeza|confirmo|faz|cria|yes|y|go|vai)\b", folded))
    no = bool(re.match(r"^(nao|n|cancela|cancelar|esquece|deixa|no)\b", folded))

    # Pending confirmation: delete a task.
    if ctx.get("pending_delete") is not None:
        task_id = ctx.pop("pending_delete")
        task = db.session.get(Task, task_id)
        if yes:
            if task:
                title = task.title
                db.session.delete(task)
                db.session.commit()
                _set_chat_context(ctx)
                return result(f'Pronto, excluí a tarefa "{title}".' if pt else f'Done, I deleted the task "{title}".', {"action": "delete"})
            _set_chat_context(ctx)
            return result("Essa tarefa não existe mais." if pt else "That task no longer exists.")
        if no:
            _set_chat_context(ctx)
            return result("Tudo bem, não excluí nada." if pt else "Alright, I didn't delete anything.")
        ctx["pending_delete"] = task_id
        _set_chat_context(ctx)
        return result("Quer que eu exclua essa tarefa? Responda **sim** ou **não**." if pt else "Should I delete that task? Reply **yes** or **no**.", {"awaiting": "delete"})

    # Pending confirmation: finish a task whose title was missing.
    if "pending_create" in ctx:
        pending_title = ctx.pop("pending_create")
        if no:
            _set_chat_context(ctx)
            return result("Tudo bem, não criei nenhuma tarefa." if pt else "Alright, I didn't create a task.")
        if pending_title and yes:
            created = _chat_create_task(pending_title, lang)
            _set_chat_context(ctx)
            if created:
                ctx["last_task_ids"] = [created["task"].id]
                _set_chat_context(ctx)
                return result(
                    f'Criei a tarefa "{created["task"].title}".' if pt else f'Created the task "{created["task"].title}".',
                    {"suggestion": created["suggestion"], "created_task_id": created["task"].id, "action": "create"},
                )
        elif not pending_title and not question:
            created = _chat_create_task(raw, lang)
            _set_chat_context(ctx)
            if created:
                ctx["last_task_ids"] = [created["task"].id]
                _set_chat_context(ctx)
                return result(
                    f'Criei a tarefa "{created["task"].title}".' if pt else f'Created the task "{created["task"].title}".',
                    {"suggestion": created["suggestion"], "created_task_id": created["task"].id, "action": "create"},
                )
        else:
            _set_chat_context(ctx)

    # Create a task straight from the conversation.
    create_match = None
    if not question and not negated:
        create_match = re.search(
            r"\b(crie|criar|cria|adicione|adicionar|adiciona|add|nova tarefa|new task)\b[\s:;-]*"
            r"(?:(?:uma|um|a|an)\s+)?(?:(?:nova|new)\s+)?(?:tarefa|task)?[\s:;-]*"
            r"(?:(?:de|para|pra|sobre|about)\s+)?(.+)",
            raw, re.IGNORECASE,
        )
    if create_match or (not question and not negated and re.fullmatch(r"(crie|criar|cria|adicione|adicionar|adiciona|add|nova tarefa|new task)", folded)):
        title = create_match.group(2).strip() if create_match else ""
        if _normalize_chat_text(title) in ("tarefa", "task", "uma tarefa", "a task", "nova tarefa", "new task"):
            title = ""
        if not title:
            ctx["pending_create"] = ""
            _set_chat_context(ctx)
            return result("Claro! Qual é o título da tarefa?" if pt else "Sure! What's the task title?", {"awaiting": "task_title"})
        created = _chat_create_task(title, lang)
        if created:
            task = created["task"]
            ctx["last_task_ids"] = [task.id]
            _set_chat_context(ctx)
            prio = {"alta": "alta", "media": "média", "baixa": "baixa"}.get(task.priority, task.priority)
            if pt:
                reply = (f'Criei a tarefa "{task.title}" com prioridade {prio}. '
                         f'Adicionei {len(created["suggestion"].get("tags", []))} tag(s) e '
                         f'{len(created["suggestion"].get("subtasks", []))} subtarefa(s) sugeridas.')
            else:
                reply = (f'Created task "{task.title}" with {prio} priority. '
                         f'Added {len(created["suggestion"].get("tags", []))} tags and '
                         f'{len(created["suggestion"].get("subtasks", []))} suggested subtasks.')
            return result(reply, {"suggestion": created["suggestion"], "created_task_id": task.id, "action": "create"})

    # Delete asks for confirmation before changing data.
    if not question and not negated and re.search(r"\b(apagar|apaga|excluir|exclui|remover|remove|delete|deleta)\b", folded) and "tag" not in folded and "etiqueta" not in folded:
        m = re.search(r"(?:apagar|apaga|excluir|exclui|remover|remove|delete|deleta)\s+(?:a\s+)?(?:tarefa\s+)?(.+)", raw, re.IGNORECASE)
        task = _chat_resolve_task(m.group(1) if m else "", ctx)
        if task:
            ctx["pending_delete"] = task.id
            ctx["last_task_ids"] = [task.id]
            _set_chat_context(ctx)
            return result(
                f'Você quer que eu exclua "{task.title}"? Responda **sim** ou **não**.' if pt else f'Should I delete "{task.title}"? Reply **yes** or **no**.',
                {"awaiting": "delete"},
            )
        return result("Não encontrei essa tarefa. Quer ver suas pendentes?" if pt else "I couldn't find that task. Want to see your pending tasks?")

    # Complete a task.
    if (not question and not negated and re.search(r"\b(concluir|conclua|finalizar|finalize|done|complete|completar)\b", folded)
            and not re.search(r"\b(quant|concluidas|completed)\b", folded)):
        m = re.search(r"(?:concluir|conclua|finalizar|finalize|done|complete|completar)\s+(?:a\s+)?(?:tarefa\s+)?(.+)", raw, re.IGNORECASE)
        task = _chat_resolve_task(m.group(1) if m else "", ctx)
        if task:
            task.status = "concluida"
            task.updated_at = datetime.now()
            db.session.commit()
            ctx["last_task_ids"] = [task.id]
            _set_chat_context(ctx)
            return result(f'Marquei "{task.title}" como concluída. Bom trabalho!' if pt else f'Marked "{task.title}" as done. Nice work!', {"action": "complete"})
        return result("Não encontrei essa tarefa. Quer ver suas pendentes?" if pt else "I couldn't find that task. Want to see your pending tasks?")

    # Change priority of a task.
    prio_match = re.search(r"\b(alta|media|baixa|high|medium|low)\b", folded)
    if not question and prio_match and re.search(r"\b(prioridade|prioriza|muda|altera|coloca|marca|set)\b", folded):
        phrase = re.sub(r"\b(alta|media|baixa|high|medium|low|prioridade|para|como|de|muda|altera|marca|coloca)\b", " ", raw, flags=re.IGNORECASE)
        task = _chat_resolve_task(phrase, ctx)
        if task:
            value = {"high": "alta", "medium": "media", "low": "baixa"}.get(prio_match.group(1), prio_match.group(1))
            task.priority = value if value in VALID_PRIORITIES else "media"
            task.updated_at = datetime.now()
            db.session.commit()
            ctx["last_task_ids"] = [task.id]
            _set_chat_context(ctx)
            return result(f'Prioridade de "{task.title}" alterada para {task.priority}.' if pt else f'Priority of "{task.title}" set to {task.priority}.', {"action": "update"})

    # Overview and counters.
    if any(k in folded for k in ("resumo", "visao geral", "overview", "como estou", "balanco", "relatorio", "status", "quantas tarefas", "quantos", "progresso", "andamento")):
        if pt:
            reply = (f"Você tem {stats['pending']} tarefa(s) pendente(s) e {stats['done']} concluída(s). "
                     f"{stats['overdue']} estão atrasadas e {stats['due_today']} vencem hoje. "
                     + ("Quer que eu sugira por onde começar?" if stats["pending"] else "Tudo em dia!"))
        else:
            reply = (f"You have {stats['pending']} pending task(s) and {stats['done']} completed. "
                     f"{stats['overdue']} are overdue and {stats['due_today']} are due today. "
                     + ("Want me to suggest where to start?" if stats["pending"] else "All caught up!"))
        return result(reply)

    # Overdue and due today.
    if "atrasad" in folded or "overdue" in folded:
        tasks = Task.query.filter(Task.due_date < date.today(), Task.status != "concluida").order_by(Task.due_date).limit(8).all()
        ctx["last_task_ids"] = [task.id for task in tasks]
        _set_chat_context(ctx)
        if not tasks:
            return result("Nenhuma tarefa atrasada. Ótimo!" if pt else "No overdue tasks. Nice work!")
        head = "Tarefas atrasadas:" if pt else "Overdue tasks:"
        lines = [f"- {x.title} ({x.due_date.strftime('%d/%m')})" for x in tasks]
        return result(head + "\n" + "\n".join(lines))

    if "hoje" in folded or "today" in folded:
        tasks = Task.query.filter(Task.due_date == date.today(), Task.status != "concluida").all()
        ctx["last_task_ids"] = [task.id for task in tasks]
        _set_chat_context(ctx)
        if not tasks:
            return result("Nenhuma tarefa com prazo para hoje." if pt else "No tasks due today.")
        head = "Com prazo para hoje:" if pt else "Due today:"
        return result(head + "\n" + "\n".join(f"- {x.title}" for x in tasks[:8]))

    # What to do next.
    if any(k in folded for k in ("o que faco", "por onde", "qual tarefa", "proxima", "sugira", "sugestao", "comecar", "prioridade", "foco", "next", "what should", "recommend")):
        candidates = Task.query.filter(Task.status != "concluida").all()
        candidates.sort(key=lambda x: x.urgency_score, reverse=True)
        if not candidates:
            return result("Não há tarefas pendentes no momento." if pt else "There are no pending tasks right now.")
        nxt = candidates[0]
        ctx["last_task_ids"] = [nxt.id]
        _set_chat_context(ctx)
        why = []
        if nxt.is_overdue:
            why.append("atrasada" if pt else "overdue")
        if nxt.priority == "alta":
            why.append("prioridade alta" if pt else "high priority")
        if nxt.due_date:
            why.append(f"prazo {nxt.due_date.strftime('%d/%m')}" if pt else f"due {nxt.due_date.strftime('%m/%d')}")
        reason = (" por ser " + ", ".join(why)) if why else ""
        reply = (f"Comece por \"{nxt.title}\"{reason}. " if pt else f"Start with \"{nxt.title}\"{reason}. ")
        reply += (f"Restam {stats['pending']} tarefa(s) pendente(s)." if pt else f"{stats['pending']} pending task(s) remain.")
        return result(reply)

    # Explaining a previous suggestion keeps the conversation flowing.
    if folded.startswith(("por que", "pq ", "why")) and ctx.get("last_task_ids"):
        task = db.session.get(Task, ctx["last_task_ids"][0])
        if task:
            if pt:
                detail = f'"{task.title}" tem prioridade {task.priority}'
                detail += f" e prazo {task.due_date.strftime('%d/%m')}" if task.due_date else " e nenhum prazo definido"
                return result(detail + ". É a opção mais urgente agora.")
            detail = f'"{task.title}" has {task.priority} priority'
            detail += f" and is due on {task.due_date.strftime('%m/%d')}" if task.due_date else " and has no due date"
            return result(detail + ". That's why I picked it.")

    # Details about a task mentioned before.
    if any(k in folded for k in ("detalhe", "conte mais", "fala mais", "sobre isso", "sobre ela", "tell me more", "details", "e a primeira", "e a segunda")):
        task = _chat_resolve_task(raw, ctx)
        if task:
            progress = task.subtask_progress
            if pt:
                reply = (f'**{task.title}**\n- Status: {task.status}\n- Prioridade: {task.priority}\n'
                         f'- Prazo: {task.due_date.strftime("%d/%m/%Y") if task.due_date else "sem prazo"}\n'
                         f'- Tags: {", ".join(tag.name for tag in task.tags) or "nenhuma"}\n'
                         f'- Subtarefas: {progress["done"]}/{progress["total"]}')
            else:
                reply = (f'**{task.title}**\n- Status: {task.status}\n- Priority: {task.priority}\n'
                         f'- Due: {task.due_date.strftime("%Y-%m-%d") if task.due_date else "no due date"}\n'
                         f'- Tags: {", ".join(tag.name for tag in task.tags) or "none"}\n'
                         f'- Subtasks: {progress["done"]}/{progress["total"]}')
            ctx["last_task_ids"] = [task.id]
            _set_chat_context(ctx)
            return result(reply)

    # Search.
    if re.search(r"\b(busca|buscar|procura|procurar|search)\b", folded):
        term = re.sub(r".*(?:buscar|busca|procura|procurar|search|por)\s+", "", raw, flags=re.IGNORECASE).strip()
        if term:
            like = f"%{term}%"
            tasks = Task.query.filter(db.or_(Task.title.ilike(like), Task.description.ilike(like))).limit(8).all()
            ctx["last_task_ids"] = [task.id for task in tasks]
            _set_chat_context(ctx)
            if not tasks:
                return result(f'Não encontrei tarefas com "{term}".' if pt else f'No tasks found for "{term}".')
            return result(("Resultados:" if pt else "Results:") + "\n" + "\n".join(f"- {x.title}" for x in tasks))

    # Pending list.
    if any(k in folded for k in ("pendente", "listar", "minhas tarefas", "o que tenho", "my tasks", "list tasks", "tarefas", "quais tarefas", "tudo que tenho")):
        tasks = Task.query.filter(Task.status != "concluida").all()
        tasks.sort(key=lambda x: x.urgency_score, reverse=True)
        ctx["last_task_ids"] = [task.id for task in tasks[:8]]
        _set_chat_context(ctx)
        if not tasks:
            return result("Nenhuma tarefa pendente. Você está em dia!" if pt else "No pending tasks. You're all caught up!")
        head = "Tarefas pendentes (mais urgentes primeiro):" if pt else "Pending tasks (most urgent first):"
        return result(head + "\n" + "\n".join(f"- {x.title}" for x in tasks[:8]))

    if any(k in folded for k in ("concluidas", "finalizadas", "done", "completed", "completed tasks")):
        return result(f"Você já concluiu {stats['done']} tarefa(s)." if pt else f"You've completed {stats['done']} task(s).")

    # Small talk and help.
    if any(k in folded for k in ("oi", "ola", "hello", "hi", "hey", "bom dia", "boa tarde", "boa noite", "e ai")):
        greeting = _chat_pick(
            ["Olá! Como posso te ajudar hoje?", "Oi! Estou por aqui para cuidar das suas tarefas.", "Olá de novo! O que vemos hoje?"],
            seed,
        ) if pt else _chat_pick(
            ["Hi! How can I help today?", "Hey! I'm here to help with your tasks.", "Hi again! What's on your mind?"],
            seed,
        )
        return result(greeting + (" Posso dar um resumo, sugerir o próximo passo ou criar tarefas." if pt else " I can summarize, suggest a next step or create tasks."))

    if any(k in folded for k in ("como vai", "como esta", "tudo bem", "how are you", "como vamos")):
        return result(_chat_pick(
            ["Tou bem! Aqui organizando suas tarefas. E você?", "Tudo ótimo por aqui! Pronto para ajudar.", "Bem, obrigado por perguntar! E aí, tudo bem?"],
            seed,
        ) if pt else _chat_pick(
            ["I'm doing well! Keeping track of your tasks. How about you?", "Great, thanks for asking! Ready to help.", "All good here! What can I do for you?"],
            seed,
        ))

    if any(k in folded for k in ("obrigad", "valeu", "thanks", "thank you", "agrade")):
        return result(_chat_pick(
            ["De nada! Se precisar, é só chamar.", "Por nada! Estou à disposição.", "Imagina! Qualquer coisa, me avise."],
            seed,
        ) if pt else _chat_pick(
            ["You're welcome! Just ask if you need anything else.", "Happy to help!", "Anytime!"],
            seed,
        ))

    if any(k in folded for k in ("ate mais", "tchau", "bye", "goodbye", "flw")):
        return result("Até mais! Volte quando precisar." if pt else "Goodbye! Come back anytime.")

    if any(k in folded for k in ("ajuda", "help", "o que voce", "o que faz", "como funciona", "comandos", "options")):
        if pt:
            reply = ("Posso ajudar com:\n"
                     "• Resumo das tarefas (\"como estou?\")\n"
                     "• Lista de pendentes (\"o que tenho que fazer?\")\n"
                     "• Prioridade do momento (\"o que faço agora?\")\n"
                     "• Detalhes e busca de tarefas\n"
                     "• Criar, concluir ou excluir tarefas por conversa")
        else:
            reply = ("I can help with:\n"
                     "• Task summary (\"how am I doing?\")\n"
                     "• Pending list (\"what do I have to do?\")\n"
                     "• What to focus on now (\"what should I do next?\")\n"
                     "• Task details and search\n"
                     "• Creating, completing or deleting tasks by chat")
        return result(reply)

    if any(k in folded for k in ("quem e voce", "seu nome", "voce e humano", "are you human", "what is your name", "who are you")):
        return result(
            "Sou o assistente virtual do Task Manager. Não sou humano, mas sei bastante sobre suas tarefas!" if pt else "I'm the Task Manager virtual assistant. Not human, but I know a lot about your tasks!"
        )

    if "que horas" in folded or "what time" in folded:
        return result(f"Agora são {datetime.now().strftime('%H:%M')}." if pt else f"It's {datetime.now().strftime('%H:%M')} now.")
    if "que dia" in folded or "qual a data" in folded or "what date" in folded:
        return result(f"Hoje é {date.today().strftime('%d/%m/%Y')}." if pt else f"Today is {date.today().isoformat()}.")

    if any(k in folded for k in ("piada", "joke")):
        return result(_chat_pick(
            ["Por que o livro foi ao psicólogo? Tinha muitos problemas de capa.", "O que o café disse para a tarefa? Vamos, você está atrasada!"],
            seed,
        ) if pt else ["Why did the task go to therapy? It had too many unresolved issues.", "I'd tell you a joke about deadlines, but it's too late."][seed % 2])

    if folded in ("ok", "okay", "beleza", "blz", "entendi", "certo", "combino", "sure", "got it", "all right"):
        return result("Combinado! Quer que eu faça algo com essas tarefas?" if pt else "Got it! Want me to do something with those tasks?")

    # Open-ended conversation: use the configured model when available.
    remote = ai_remote_reply(raw, past, lang)
    if remote:
        return result(remote, {"mode": "api"})

    # Without a model, only treat task-like sentences as task ideas.
    task_like = bool(re.match(
        r"^(preciso|tenho que|lembrar|lembre|estudar|pagar|comprar|ligar|enviar|escrever|revisar|organizar|planejar|agendar|call|email|buy|pay|study|review|send|schedule)\b",
        folded,
    ))
    if task_like:
        sug = ai_suggest_task(raw, "", lang)
        if pt:
            reply = (f'Posso transformar "{raw}" em uma tarefa. Sugiro prioridade '
                     f'{ {"baixa": "baixa", "media": "média", "alta": "alta"}.get(sug["priority"], sug["priority"]) }, '
                     f'tags {", ".join(sug["tags"])} e {len(sug["subtasks"])} subtarefas. '
                     f'Diga "criar tarefa {raw}" para eu criar.')
        else:
            reply = (f'I can turn "{raw}" into a task. I suggest {sug["priority"]} priority, '
                     f'tags {", ".join(sug["tags"])} and {len(sug["subtasks"])} subtasks. '
                     f'Say "create task {raw}" to add it.')
        return result(reply, {"suggestion": sug})

    return result(
        "Ainda não sei responder isso sem ajuda de um modelo externo. Posso falar sobre suas tarefas, dar um resumo, sugerir o próximo passo ou criar tarefas."
        if pt else
        "I can't answer that without an external model. I can talk about your tasks, give a summary, suggest a next step or create tasks."
    )


@app.route("/ai")
@login_required
def ai_chat():
    return render_template("ai_chat.html")


@app.route("/api/ai/chat", methods=["POST"])
@login_required
def api_ai_chat():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    if not message:
        return jsonify({"error": t("ai.chat.empty")}), 400
    answer = ai_chat_reply(message, get_lang(), history=data.get("history"))
    _remember_chat("user", message)
    _remember_chat("assistant", answer.get("reply", ""))
    answer.setdefault("mode", "api" if AI_API_KEY else "local")
    return jsonify(answer)


@app.route("/api/ai/chat/clear", methods=["POST"])
@login_required
def api_ai_chat_clear():
    session.pop("ai_chat_history", None)
    session.pop("ai_chat_context", None)
    return jsonify({"ok": True})


def save_task_from_form(task, form, files=None, creating=False):
    task.title = form.get("title", "").strip()
    task.description = form.get("description", "").strip()
    priority = form.get("priority", "media")
    task.priority = priority if priority in VALID_PRIORITIES else "media"
    status = form.get("status", "pendente")
    task.status = status if status in VALID_STATUSES else "pendente"
    recurrence = form.get("recurrence", "nenhuma")
    task.recurrence = recurrence if recurrence in VALID_RECURRENCES else "nenhuma"
    due_date, ok = parse_due_date(form.get("due_date", ""))
    if not ok:
        return False, "flash.invalid_date"
    task.due_date = due_date
    task.tags = []
    for name in parse_tags(form.get("tags", "")):
        task.tags.append(get_or_create_tag(name))
    # subtasks (one per line) - replace on edit for simplicity
    if form.get("subtasks") is not None:
        if not creating:
            for s in list(task.subtasks):
                db.session.delete(s)
        for title in parse_subtasks(form.get("subtasks", "")):
            db.session.add(Subtask(task=task, title=title, done=False))
    if files:
        save_attachments(task, files)
    return True, None


@app.route("/create", methods=["GET", "POST"])
@login_required
def create():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        if not title:
            flash(t("flash.title_required"), "error")
            return redirect(url_for("create"))
        task = Task(title=title)
        db.session.add(task)
        db.session.flush()
        ok, err = save_task_from_form(task, request.form, request.files.getlist("attachments"), creating=True)
        if not ok:
            db.session.rollback()
            flash(t(err), "error")
            return redirect(url_for("create"))
        log_activity(task.id, "created", f"Task '{task.title}' created")
        notify(f"Nova tarefa: {task.title}", "success")
        db.session.commit()
        flash(t("flash.created"), "success")
        return redirect(url_for("task_detail", task_id=task.id) if request.form.get("save_and_view") else url_for("tasks"))
    return render_template("form.html", task=None, action="create")


def maybe_create_recurrence(task):
    if task.status != "concluida" or task.recurrence not in ("diaria", "semanal", "mensal"):
        return None
    next_due = next_due_date(task.due_date, task.recurrence)
    if not next_due:
        return None
    # avoid duplicate same title/due/status pending
    exists = Task.query.filter_by(title=task.title, due_date=next_due, status="pendente", recurrence=task.recurrence).first()
    if exists:
        return None
    clone = Task(title=task.title, description=task.description, priority=task.priority,
                 status="pendente", recurrence=task.recurrence, due_date=next_due)
    db.session.add(clone)
    db.session.flush()
    for tag in task.tags:
        clone.tags.append(tag)
    for st in task.subtasks:
        db.session.add(Subtask(task=clone, title=st.title, done=False))
    log_activity(clone.id, "recurrence_created", f"Auto-created from task {task.id}")
    return clone


@app.route("/edit/<int:task_id>", methods=["GET", "POST"])
@login_required
def edit(task_id):
    task = get_model_or_404(Task, task_id)
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        if not title:
            flash(t("flash.title_required"), "error")
            return redirect(url_for("edit", task_id=task_id))
        before = (task.status, task.priority, task.due_date, task.recurrence)
        task.title = title
        ok, err = save_task_from_form(task, request.form, request.files.getlist("attachments"), creating=False)
        if not ok:
            db.session.rollback()
            flash(t(err), "error")
            return redirect(url_for("edit", task_id=task_id))
        task.updated_at = datetime.now()
        changes = []
        if before[0] != task.status: changes.append(f"status:{before[0]}->{task.status}")
        if before[1] != task.priority: changes.append(f"priority:{before[1]}->{task.priority}")
        if before[2] != task.due_date: changes.append(f"due:{before[2]}->{task.due_date}")
        if before[3] != task.recurrence: changes.append(f"recurrence:{before[3]}->{task.recurrence}")
        log_activity(task.id, "updated", ", ".join(changes) or "Task edited")
        if task.status == "concluida":
            maybe_create_recurrence(task)
        db.session.commit()
        flash(t("flash.updated"), "success")
        return redirect(url_for("task_detail", task_id=task.id))
    return render_template("form.html", task=task, action="edit")


@app.route("/task/<int:task_id>")
@login_required
def task_detail(task_id):
    task = get_model_or_404(Task, task_id)
    activities = task.activities.limit(30).all()
    comments = task.comments.limit(50).all()
    return render_template("task_detail.html", task=task, activities=activities, comments=comments)


@app.route("/toggle/<int:task_id>", methods=["POST"])
@login_required
def toggle(task_id):
    task = get_model_or_404(Task, task_id)
    if task.status == "concluida":
        task.status = "pendente"
    else:
        task.status = "concluida"
    task.updated_at = datetime.now()
    log_activity(task.id, "status_changed", f"Status set to {task.status}")
    if task.status == "concluida":
        maybe_create_recurrence(task)
        notify(f"Tarefa concluída: {task.title}", "success")
    db.session.commit()
    status_map = {"pendente": "status.pending", "em_andamento": "status.in_progress", "concluida": "status.done"}
    flash(t("flash.marked", status=t(status_map.get(task.status, "status.pending"))), "success")
    return redirect(request.referrer or url_for("tasks"))


@app.route("/task/<int:task_id>/status/<status>", methods=["POST"])
@login_required
def set_status(task_id, status):
    task = get_model_or_404(Task, task_id)
    if status not in VALID_STATUSES:
        flash(t("flash.invalid_status"), "error")
        return redirect(request.referrer or url_for("tasks"))
    task.status = status
    task.updated_at = datetime.now()
    log_activity(task.id, "status_changed", f"Status set to {status}")
    if status == "concluida":
        maybe_create_recurrence(task)
    db.session.commit()
    flash(t("flash.updated"), "success")
    return redirect(request.referrer or url_for("task_detail", task_id=task.id))


@app.route("/delete/<int:task_id>", methods=["POST"])
@login_required
def delete(task_id):
    task = get_model_or_404(Task, task_id)
    for att in task.attachments:
        try:
            os.remove(os.path.join(app.config["UPLOAD_FOLDER"], att.stored_name))
        except OSError:
            pass
    title = task.title
    db.session.delete(task)
    log_activity(None, "deleted", f"Task '{title}' deleted")
    db.session.commit()
    flash(t("flash.deleted"), "success")
    return redirect(url_for("tasks"))


@app.route("/bulk", methods=["POST"])
@login_required
def bulk_action():
    ids = request.form.getlist("task_ids", type=int)
    action = request.form.get("action", "")
    if not ids:
        flash(t("flash.bulk_none"), "error")
        return redirect(request.referrer or url_for("tasks"))
    tasks_q = Task.query.filter(Task.id.in_(ids)).all()
    count = 0
    for task in tasks_q:
        if action == "complete":
            if task.status != "concluida":
                task.status = "concluida"; task.updated_at = datetime.now(); maybe_create_recurrence(task); count += 1
        elif action == "pending":
            task.status = "pendente"; task.updated_at = datetime.now(); count += 1
        elif action == "in_progress":
            task.status = "em_andamento"; task.updated_at = datetime.now(); count += 1
        elif action == "delete":
            for att in task.attachments:
                try: os.remove(os.path.join(app.config["UPLOAD_FOLDER"], att.stored_name))
                except OSError: pass
            db.session.delete(task); count += 1
        elif action == "priority" and request.form.get("priority") in VALID_PRIORITIES:
            task.priority = request.form["priority"]; task.updated_at = datetime.now(); count += 1
        elif action == "add_tag":
            for name in parse_tags(request.form.get("tag", "")):
                tag = get_or_create_tag(name)
                if tag not in task.tags: task.tags.append(tag)
            task.updated_at = datetime.now(); count += 1
    if action != "delete":
        log_activity(None, "bulk_action", f"{action} on {count} tasks")
    db.session.commit()
    flash(t("flash.bulk_done", count=count), "success")
    return redirect(request.referrer or url_for("tasks"))


@app.route("/task/<int:task_id>/subtasks", methods=["POST"])
@login_required
def add_subtask(task_id):
    task = get_model_or_404(Task, task_id)
    title = (request.form.get("title") or "").strip()
    if title:
        db.session.add(Subtask(task_id=task.id, title=title[:200]))
        log_activity(task.id, "subtask_added", title)
        db.session.commit()
    return redirect(url_for("task_detail", task_id=task.id))


@app.route("/subtasks/<int:subtask_id>/toggle", methods=["POST"])
@login_required
def toggle_subtask(subtask_id):
    sub = get_model_or_404(Subtask, subtask_id)
    sub.done = not sub.done
    log_activity(sub.task_id, "subtask_toggled", f"{sub.title}: {'done' if sub.done else 'open'}")
    db.session.commit()
    return redirect(request.referrer or url_for("task_detail", task_id=sub.task_id))


@app.route("/subtasks/<int:subtask_id>/delete", methods=["POST"])
@login_required
def delete_subtask(subtask_id):
    sub = get_model_or_404(Subtask, subtask_id)
    tid = sub.task_id
    db.session.delete(sub)
    log_activity(tid, "subtask_deleted", sub.title)
    db.session.commit()
    return redirect(request.referrer or url_for("task_detail", task_id=tid))


@app.route("/task/<int:task_id>/comments", methods=["POST"])
@login_required
def add_comment(task_id):
    task = get_model_or_404(Task, task_id)
    body = (request.form.get("body") or "").strip()
    author = (request.form.get("author") or (current_user().username if current_user() else "user")).strip() or "user"
    if body:
        db.session.add(Comment(task_id=task.id, author=author[:80], body=body[:2000]))
        log_activity(task.id, "comment_added", f"{author}: {body[:80]}")
        db.session.commit()
    return redirect(url_for("task_detail", task_id=task.id))


@app.route("/comments/<int:comment_id>/delete", methods=["POST"])
@login_required
def delete_comment(comment_id):
    comment = get_model_or_404(Comment, comment_id)
    tid = comment.task_id
    db.session.delete(comment)
    db.session.commit()
    return redirect(request.referrer or url_for("task_detail", task_id=tid))


@app.route("/kanban")
@login_required
def kanban():
    tasks_q = Task.query.order_by(Task.due_date.asc().nullslast(), Task.created_at.desc()).all()
    columns = {"pendente": [], "em_andamento": [], "concluida": []}
    for task in tasks_q:
        columns.setdefault(task.status, []).append(task)
    stats = task_stats()
    return render_template("kanban.html", columns=columns, **stats)


@app.route("/kanban/move/<int:task_id>", methods=["POST"])
@login_required
def kanban_move(task_id):
    task = get_model_or_404(Task, task_id)
    status = request.form.get("status") or (request.get_json(silent=True) or {}).get("status")
    if status not in VALID_STATUSES:
        if request.is_json or request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"error": "invalid status"}), 400
        flash(t("flash.invalid_status"), "error")
        return redirect(url_for("kanban"))
    old = task.status
    task.status = status
    task.updated_at = datetime.now()
    log_activity(task.id, "status_changed", f"{old} -> {status}")
    if status == "concluida":
        maybe_create_recurrence(task)
    db.session.commit()
    if request.is_json or request.headers.get("X-Requested-With") == "fetch":
        return jsonify({"ok": True, "id": task.id, "status": status})
    flash(t("kanban.moved"), "success")
    return redirect(url_for("kanban"))


@app.route("/insights")
@login_required
def insights():
    today = date.today()
    start_7 = today - timedelta(days=6)
    stats = task_stats()
    total = stats["total"] or 0
    completion_rate = int((stats["done"] / total) * 100) if total else 0

    # completed per day (last 7)
    completed_rows = db.session.query(
        db.func.date(Task.updated_at), db.func.count(Task.id)
    ).filter(Task.status == "concluida", db.func.date(Task.updated_at) >= start_7.isoformat()).group_by(db.func.date(Task.updated_at)).all()
    created_rows = db.session.query(
        db.func.date(Task.created_at), db.func.count(Task.id)
    ).filter(db.func.date(Task.created_at) >= start_7.isoformat()).group_by(db.func.date(Task.created_at)).all()
    completed_map = {str(k): v for k, v in completed_rows}
    created_map = {str(k): v for k, v in created_rows}
    days = []
    for i in range(7):
        d = start_7 + timedelta(days=i)
        key = d.isoformat()
        days.append({"label": d.strftime("%d/%m"), "key": key, "completed": completed_map.get(key, 0), "created": created_map.get(key, 0)})
    completed_7d = sum(d["completed"] for d in days)
    created_7d = sum(d["created"] for d in days)
    max_day = max([max(d["completed"], d["created"]) for d in days] + [1])

    # by priority / status
    priority_data = []
    for p in VALID_PRIORITIES:
        count = Task.query.filter_by(priority=p).count()
        priority_data.append({"key": p, "count": count, "pct": int((count * 100 / total)) if total else 0})
    status_data = []
    for s in VALID_STATUSES:
        count = Task.query.filter_by(status=s).count()
        status_data.append({"key": s, "count": count, "pct": int((count * 100 / total)) if total else 0})

    # top tags
    tag_rows = db.session.query(Tag.name, db.func.count(task_tags.c.task_id)).join(task_tags, Tag.id == task_tags.c.tag_id).group_by(Tag.id).order_by(db.func.count(task_tags.c.task_id).desc()).limit(6).all()
    max_tag = max([c for _, c in tag_rows] + [1])
    top_tags = [{"name": n, "count": c, "pct": int(c * 100 / max_tag)} for n, c in tag_rows]

    # focus sessions
    focus_minutes = db.session.query(db.func.coalesce(db.func.sum(FocusSession.minutes), 0)).filter(FocusSession.kind == "focus").scalar() or 0
    focus_today = db.session.query(db.func.coalesce(db.func.sum(FocusSession.minutes), 0)).filter(FocusSession.kind == "focus", db.func.date(FocusSession.created_at) == today.isoformat()).scalar() or 0
    focus_sessions_count = FocusSession.query.filter_by(kind="focus").count()

    # active streak (days in last 7 with any completion)
    streak = sum(1 for d in days if d["completed"] > 0)

    return render_template("insights.html", stats=stats, completion_rate=completion_rate,
                           days=days, completed_7d=completed_7d, created_7d=created_7d, max_day=max_day,
                           priority_data=priority_data, status_data=status_data, top_tags=top_tags,
                           focus_minutes=int(focus_minutes), focus_today=int(focus_today),
                           focus_sessions_count=focus_sessions_count, streak=streak)


@app.route("/api/command-palette")
@login_required
def api_command_palette():
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"tasks": []})
    like = f"%{q}%"
    tasks_q = Task.query.filter(db.or_(Task.title.ilike(like), Task.description.ilike(like))).order_by(Task.updated_at.desc()).limit(8).all()
    return jsonify({"tasks": [{"id": t.id, "title": t.title, "status": t.status, "priority": t.priority, "url": url_for('task_detail', task_id=t.id)} for t in tasks_q]})


@app.route("/api/focus", methods=["POST"])
@login_required
def api_focus_log():
    data = request.get_json(silent=True) or {}
    minutes = parse_int(data.get("minutes"), 25) or 25
    minutes = max(1, min(minutes, 180))
    kind = data.get("kind") if data.get("kind") in ("focus", "break") else "focus"
    task_id = parse_int(data.get("task_id"))
    task = db.session.get(Task, task_id) if task_id else None
    session_row = FocusSession(task_id=task.id if task else None, minutes=minutes, kind=kind, completed=True)
    db.session.add(session_row)
    if task:
        log_activity(task.id, "focus_session", f"{minutes} min ({kind})")
    db.session.commit()
    today = date.today()
    focus_today = db.session.query(db.func.coalesce(db.func.sum(FocusSession.minutes), 0)).filter(FocusSession.kind == "focus", db.func.date(FocusSession.created_at) == today.isoformat()).scalar() or 0
    return jsonify({"ok": True, "focus_today": int(focus_today)})


@app.route("/service-worker.js")
def service_worker():
    response = send_from_directory(app.static_folder, "service-worker.js", mimetype="application/javascript")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Service-Worker-Allowed"] = "/"
    return response


@app.route("/calendar")
@login_required
def calendar_view():
    month_str = request.args.get("month")
    today = date.today()
    if month_str:
        try:
            year, month = [int(x) for x in month_str.split("-")]
            first = date(year, month, 1)
        except Exception:
            first = date(today.year, today.month, 1)
    else:
        first = date(today.year, today.month, 1)
    # month bounds
    if first.month == 12:
        next_month = date(first.year + 1, 1, 1)
    else:
        next_month = date(first.year, first.month + 1, 1)
    prev_month = date(first.year - 1, 12, 1) if first.month == 1 else date(first.year, first.month - 1, 1)
    tasks_in_month = (
        Task.query
        .filter(Task.due_date.isnot(None), Task.due_date >= first, Task.due_date < next_month)
        .order_by(
            Task.due_date.asc(),
            db.case((Task.priority == "alta", 1), (Task.priority == "media", 2), else_=3).asc(),
        )
        .all()
    )
    by_day = {}
    for task in tasks_in_month:
        by_day.setdefault(task.due_date.day, []).append(task)
    import calendar as cal
    weeks = cal.Calendar(firstweekday=0).monthdayscalendar(first.year, first.month)
    return render_template("calendar.html", first=first, prev_month=prev_month, next_month=next_month, weeks=weeks, by_day=by_day, today=today)


@app.route("/calendar/reschedule/<int:task_id>", methods=["POST"])
@login_required
def calendar_reschedule(task_id):
    task = get_model_or_404(Task, task_id)
    due_date, ok = parse_due_date(request.form.get("due_date", ""))
    if not ok:
        flash(t("flash.invalid_date"), "error")
    else:
        task.due_date = due_date
        task.updated_at = datetime.now()
        log_activity(task.id, "rescheduled", f"Due date set to {due_date}")
        db.session.commit()
        flash(t("flash.updated"), "success")
    return redirect(request.referrer or url_for("calendar_view"))


@app.route("/export.csv")
@login_required
def export_csv():
    query, _ = build_task_query(request.args)
    tasks_list = query.all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id","title","description","priority","status","recurrence","due_date","tags","subtasks_done","subtasks_total","created_at"])
    for task in tasks_list:
        p = task.subtask_progress
        writer.writerow([task.id, task.title, task.description, task.priority, task.status, task.recurrence,
                         task.due_date.isoformat() if task.due_date else "", ";".join(tg.name for tg in task.tags),
                         p["done"], p["total"], task.created_at.isoformat()])
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition":"attachment; filename=tasks.csv"})


@app.route("/export.json")
@login_required
def export_json():
    query, _ = build_task_query(request.args)
    tasks_list = query.all()
    return Response(json.dumps([t.to_dict() for t in tasks_list], ensure_ascii=False, indent=2),
                    mimetype="application/json", headers={"Content-Disposition":"attachment; filename=tasks.json"})


@app.route("/import", methods=["POST"])
@login_required
def import_tasks():
    file = request.files.get("file")
    if not file or not file.filename:
        flash(t("flash.import_invalid"), "error")
        return redirect(url_for("tasks"))
    name = file.filename.lower()
    count = 0
    try:
        if name.endswith(".json"):
            payload = json.load(file.stream)
            items = payload if isinstance(payload, list) else payload.get("tasks", [])
        elif name.endswith(".csv"):
            stream = io.StringIO(file.stream.read().decode("utf-8-sig"))
            items = list(csv.DictReader(stream))
        else:
            flash(t("flash.import_invalid"), "error")
            return redirect(url_for("tasks"))
        for item in items:
            title = (item.get("title") or "").strip()
            if not title: continue
            due_date, ok = parse_due_date(item.get("due_date"))
            if not ok: due_date = None
            task = Task(
                title=title[:200],
                description=(item.get("description") or "")[:5000],
                priority=item.get("priority") if item.get("priority") in VALID_PRIORITIES else "media",
                status=item.get("status") if item.get("status") in VALID_STATUSES else "pendente",
                recurrence=item.get("recurrence") if item.get("recurrence") in VALID_RECURRENCES else "nenhuma",
                due_date=due_date,
            )
            db.session.add(task); db.session.flush()
            tags = item.get("tags") or []
            if isinstance(tags, str): tags = tags.replace(";", ",").split(",")
            for nm in parse_tags(",".join([str(x) for x in tags])):
                task.tags.append(get_or_create_tag(nm))
            count += 1
        log_activity(None, "imported", f"Imported {count} tasks")
        db.session.commit()
        flash(t("flash.imported", count=count), "success")
    except Exception:
        db.session.rollback()
        flash(t("flash.import_invalid"), "error")
    return redirect(url_for("tasks"))


@app.route("/notifications")
@login_required
def notifications():
    items = Notification.query.order_by(Notification.created_at.desc()).limit(100).all()
    return render_template("notifications.html", notifications=items)


@app.route("/notifications/read", methods=["POST"])
@login_required
def notifications_read():
    Notification.query.filter_by(read=False).update({"read": True})
    db.session.commit()
    return redirect(request.referrer or url_for("notifications"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(safe_next_url(request.args.get("next")) or url_for("tasks"))
    configured = admin_account_configured()
    if request.method == "POST":
        if not configured:
            flash(t("flash.admin_not_configured"), "error")
            return render_template("login.html", admin_configured=False), 503
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        rate_key = login_rate_key()
        remaining = login_rate_remaining(rate_key)
        if remaining:
            flash(t("flash.login_rate_limited"), "error")
            return render_template("login.html", admin_configured=True), 429
        user = User.query.filter(db.func.lower(User.username) == username.casefold()).first()
        valid_password = False
        if user:
            try:
                valid_password = user.check_password(password)
            except (TypeError, ValueError):
                valid_password = False
        if valid_password:
            clear_login_failures(rate_key)
            # Clear the pre-authentication session to prevent session fixation.
            session.clear()
            session.permanent = True
            session["user_id"] = user.id
            session["username"] = user.username
            session["_last_activity"] = time.time()
            session["_csrf_token"] = secrets.token_urlsafe(32)
            flash(t("flash.logged_in"), "success")
            nxt = safe_next_url(request.args.get("next")) or url_for("tasks")
            return redirect(nxt)
        record_login_failure(rate_key)
        flash(t("flash.login_failed"), "error")
        return render_template("login.html", admin_configured=True), 401
    return render_template("login.html", admin_configured=configured)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash(t("flash.logged_out"), "success")
    return redirect(url_for("index"))


@app.route("/account/password", methods=["GET", "POST"])
@login_required
def account_password():
    user = current_user()
    if request.method == "POST":
        current_password = request.form.get("current_password") or ""
        new_password = request.form.get("new_password") or ""
        confirmation = request.form.get("confirm_password") or ""
        if not user or not user.check_password(current_password):
            flash(t("flash.password_current_invalid"), "error")
            return render_template("change_password.html"), 400
        if len(new_password) < MIN_PASSWORD_LENGTH:
            flash(t("flash.password_too_short", length=MIN_PASSWORD_LENGTH), "error")
            return render_template("change_password.html"), 400
        if new_password != confirmation:
            flash(t("flash.password_mismatch"), "error")
            return render_template("change_password.html"), 400
        user.password_hash = generate_password_hash(new_password)
        db.session.commit()
        session.clear()
        flash(t("flash.password_changed"), "success")
        return redirect(url_for("login"))
    return render_template("change_password.html")


@app.route("/api/tasks", methods=["GET"])
@api_auth_required
def api_tasks():
    query, _ = build_task_query(request.args)
    page = parse_int(request.args.get("page"))
    per_page = parse_int(request.args.get("per_page"))
    if page and per_page:
        per_page = max(1, min(per_page, 100))
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)
        return {"tasks": [task.to_dict() for task in pagination.items], "page": page, "pages": pagination.pages, "total": pagination.total}
    tasks_list = query.all()
    return {"tasks": [task.to_dict() for task in tasks_list], "total": len(tasks_list)}


@app.route("/api/tasks/<int:task_id>", methods=["GET"])
@api_auth_required
def api_task(task_id):
    task = get_model_or_404(Task, task_id)
    data = task.to_dict()
    data["activities"] = [{"id": a.id, "action": a.action, "detail": a.detail, "created_at": a.created_at.isoformat()} for a in task.activities.limit(50)]
    return data


@app.route("/api/tasks", methods=["POST"])
@api_auth_required
def api_create_task():
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    if not title:
        return {"error": "O campo 'title' é obrigatorio."}, 400
    priority = data.get("priority", "media")
    if priority not in VALID_PRIORITIES:
        return {"error": f"priority deve ser um de {VALID_PRIORITIES}."}, 400
    status = data.get("status", "pendente")
    if status not in VALID_STATUSES:
        return {"error": f"status deve ser um de {VALID_STATUSES}."}, 400
    recurrence = data.get("recurrence", "nenhuma")
    if recurrence not in VALID_RECURRENCES:
        return {"error": f"recurrence deve ser um de {VALID_RECURRENCES}."}, 400
    due_date, ok = parse_due_date(data.get("due_date"))
    if not ok:
        return {"error": "due_date deve estar no formato YYYY-MM-DD."}, 400
    task = Task(title=title, description=data.get("description", "") or "", priority=priority, status=status, recurrence=recurrence, due_date=due_date)
    db.session.add(task); db.session.flush()
    tags = data.get("tags", [])
    if isinstance(tags, str): tags = tags.split(",")
    for name in parse_tags(",".join([str(x) for x in tags])):
        task.tags.append(get_or_create_tag(name))
    for st in data.get("subtasks", []) or []:
        st_title = (st.get("title") if isinstance(st, dict) else str(st)).strip()
        if st_title:
            db.session.add(Subtask(task=task, title=st_title[:200], done=bool(st.get("done")) if isinstance(st, dict) else False))
    log_activity(task.id, "created", "Created via API")
    db.session.commit()
    return task.to_dict(), 201


@app.route("/api/tasks/<int:task_id>", methods=["PUT", "PATCH"])
@api_auth_required
def api_update_task(task_id):
    task = get_model_or_404(Task, task_id)
    data = request.get_json(silent=True) or {}
    if "title" in data:
        title = (data.get("title") or "").strip()
        if not title:
            return {"error": "O título é obrigatório."}, 400
        task.title = title
    if "description" in data:
        task.description = data.get("description") or ""
    if "priority" in data:
        if data["priority"] not in VALID_PRIORITIES:
            return {"error": "Prioridade inválida."}, 400
        task.priority = data["priority"]
    if "status" in data:
        if data["status"] not in VALID_STATUSES:
            return {"error": "Status inválido."}, 400
        task.status = data["status"]
    if "recurrence" in data:
        if data["recurrence"] not in VALID_RECURRENCES:
            return {"error": "Recorrência inválida."}, 400
        task.recurrence = data["recurrence"]
    if "due_date" in data:
        due_date, ok = parse_due_date(data.get("due_date"))
        if not ok:
            return {"error": "Data inválida. Use o formato YYYY-MM-DD."}, 400
        task.due_date = due_date
    if "tags" in data:
        task.tags = []
        raw = data["tags"]
        names = raw if isinstance(raw, list) else str(raw).split(",")
        for name in parse_tags(",".join([str(x) for x in names])):
            task.tags.append(get_or_create_tag(name))
    if "subtasks" in data:
        for s in list(task.subtasks):
            db.session.delete(s)
        for st in data.get("subtasks") or []:
            st_title = (st.get("title") if isinstance(st, dict) else str(st)).strip()
            if st_title:
                db.session.add(Subtask(task=task, title=st_title[:200], done=bool(st.get("done")) if isinstance(st, dict) else False))
    task.updated_at = datetime.now()
    log_activity(task.id, "updated", "Updated via API")
    if task.status == "concluida":
        maybe_create_recurrence(task)
    db.session.commit()
    return task.to_dict()


@app.route("/api/tasks/<int:task_id>", methods=["DELETE"])
@api_auth_required
def api_delete_task(task_id):
    task = get_model_or_404(Task, task_id)
    db.session.delete(task)
    db.session.commit()
    return {"deleted": task_id}


@app.route("/api/tasks/bulk", methods=["POST"])
@api_auth_required
def api_bulk():
    data = request.get_json(silent=True) or {}
    ids = data.get("ids") or []
    action = data.get("action")
    tasks_q = Task.query.filter(Task.id.in_(ids)).all()
    count = 0
    for task in tasks_q:
        if action == "complete":
            task.status = "concluida"; count += 1
        elif action == "delete":
            db.session.delete(task); count += 1
        elif action == "set_priority" and data.get("priority") in VALID_PRIORITIES:
            task.priority = data["priority"]; count += 1
    db.session.commit()
    return {"ok": True, "count": count}


@app.route("/api/notifications", methods=["GET"])
@api_auth_required
def api_notifications():
    items = Notification.query.order_by(Notification.created_at.desc()).limit(50).all()
    return {"notifications": [{"id": n.id, "message": n.message, "kind": n.kind, "read": n.read, "created_at": n.created_at.isoformat()} for n in items]}

@app.route("/uploads/<path:filename>")
@login_required
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(app.static_folder, "task-manager-logo.png", mimetype="image/png")


@app.route("/attachments/<int:attachment_id>/delete", methods=["POST"])
@login_required
def delete_attachment(attachment_id):
    attachment = get_model_or_404(Attachment, attachment_id)
    task_id = attachment.task_id
    try:
        os.remove(os.path.join(app.config["UPLOAD_FOLDER"], attachment.stored_name))
    except OSError:
        pass
    db.session.delete(attachment)
    db.session.commit()
    flash(t("flash.attachment_deleted"), "success")
    return redirect(url_for("edit", task_id=task_id))


@app.route("/notify/overdue", methods=["POST"])
@login_required
def notify_overdue():
    ok, message = send_overdue_emails()
    flash(message, "success" if ok else "error")
    return redirect(url_for("tasks"))

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)



def send_reminder_emails(days_before=1):
    today = date.today()
    upcoming = today + timedelta(days=days_before)
    due_soon = Task.query.filter(Task.due_date == upcoming, Task.status != "concluida").all()
    overdue = Task.query.filter(Task.due_date < today, Task.status != "concluida").all()
    tasks = due_soon + overdue
    if not tasks:
        return True, "Nenhuma tarefa para lembrete."

    lines = ["Lembretes de tarefas:", ""]
    if due_soon:
        lines.append("Vencem em breve:")
        for task in due_soon:
            lines.append(f"- {task.title} — prazo {task.due_date.strftime('%Y-%m-%d')} ({task.priority})")
    if overdue:
        lines.append("")
        lines.append("Atrasadas:")
        for task in overdue:
            lines.append(f"- {task.title} — prazo {task.due_date.strftime('%Y-%m-%d')} ({task.priority})")
    body = "\n".join(lines)

    if MAIL_MODE != "smtp":
        print("LEMBRETE (console):\n" + body)
        return True, f"Modo console: {len(tasks)} lembrete(s) registrado(s)."

    import smtplib
    from email.message import EmailMessage
    host = SMTP_HOST
    port = SMTP_PORT
    username = SMTP_USERNAME
    password = SMTP_PASSWORD
    use_tls = SMTP_USE_TLS
    recipient = NOTIFY_EMAIL
    if not recipient:
        return False, "Destinatario ausente (NOTIFY_EMAIL)."
    if not host:
        return False, "SMTP nao configurado (SMTP_HOST ausente)."

    msg = EmailMessage()
    msg["Subject"] = "Lembretes de tarefas - Task Manager"
    msg["From"] = username or "task-manager@localhost"
    msg["To"] = recipient
    msg.set_content(body)

    try:
        if use_tls:
            with smtplib.SMTP(host, port) as server:
                server.starttls()
                if username and password:
                    server.login(username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port) as server:
                if username and password:
                    server.login(username, password)
                server.send_message(msg)
        return True, f"E-mail de lembrete enviado para {recipient} ({len(tasks)} tarefa(s))."
    except Exception as exc:
        return False, f"Falha ao enviar lembrete: {exc}"



@app.route("/reminders", methods=["GET", "POST"])
@login_required
def reminders():
    if request.method == "POST":
        days = request.form.get("days", 1, type=int)
        if days is None:
            days = REMINDER_DAYS_BEFORE
        ok, message = send_reminder_emails(days)
        flash(message, "success" if ok else "error")
        return redirect(url_for("reminders"))
    return render_template("reminders.html", mail_mode=os.environ.get("MAIL_MODE", "console").lower(),
                           auto_reminders=AUTO_REMINDERS, auto_reminders_minutes=AUTO_REMINDERS_MINUTES)


def generate_due_notifications():
    """Create in-app notifications for overdue/due-soon tasks (idempotent per day)."""
    today = date.today()
    soon = today + timedelta(days=1)
    candidates = Task.query.filter(Task.status != "concluida", Task.due_date.isnot(None)).all()
    created = 0
    for task in candidates:
        if task.due_date < today:
            msg = f"Atrasada: {task.title} ({task.due_date.isoformat()})"
            kind = "danger"
        elif task.due_date in (today, soon):
            msg = f"Prazo próximo: {task.title} ({task.due_date.isoformat()})"
            kind = "warning"
        else:
            continue
        exists = Notification.query.filter(Notification.message == msg, db.func.date(Notification.created_at) == today).first()
        if not exists:
            db.session.add(Notification(message=msg, kind=kind))
            created += 1
    if created:
        db.session.commit()
    return created


def maybe_run_auto_reminders():
    """Optional background-safe automatic reminders. Runs at most once per interval."""
    if not AUTO_REMINDERS:
        return
    now = datetime.now()
    last = app.config.get("_LAST_AUTO_REMINDER_AT")
    interval = timedelta(minutes=max(5, AUTO_REMINDERS_MINUTES))
    if last and (now - last) < interval:
        return
    # mark first to avoid duplicate sends under concurrent requests
    app.config["_LAST_AUTO_REMINDER_AT"] = now
    try:
        send_reminder_emails(REMINDER_DAYS_BEFORE)
    except Exception:
        # don't break requests because of reminder transport issues
        pass


@app.before_request
def ensure_db_and_notifications():
    # run lightweight setup once per process
    if not app.config.get("_SCHEMA_READY"):
        with app.app_context():
            ensure_schema()
        app.config["_SCHEMA_READY"] = True
    endpoint = request.endpoint or ""
    if endpoint.startswith("static") or endpoint in {"favicon", "service_worker", "index", "login"}:
        return
    if not current_user():
        return
    try:
        generate_due_notifications()
        maybe_run_auto_reminders()
    except Exception:
        db.session.rollback()


@app.before_request
def enforce_session_security():
    endpoint = request.endpoint or ""
    if session.get("user_id"):
        user = current_user()
        if user is None:
            session.clear()
        else:
            now = time.time()
            last_activity = session.get("_last_activity")
            if last_activity is not None and now - float(last_activity) > app.config["SESSION_IDLE_TIMEOUT"]:
                session.clear()
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Session expired"}), 401
                flash(t("flash.session_expired"), "error")
                return redirect(url_for("login", next=request.path))
            session.permanent = True
            session["_last_activity"] = now

    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    if endpoint == "login":
        needs_csrf = True
    elif valid_api_token_request():
        needs_csrf = False
    elif current_user():
        needs_csrf = True
    else:
        # Unauthenticated private requests are rejected by their route
        # decorators; CSRF validation is not useful before authentication.
        needs_csrf = False
    if not needs_csrf:
        return

    expected = session.get("_csrf_token")
    supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not expected or not supplied or not compare_digest(str(supplied), str(expected)):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Invalid or missing CSRF token"}), 400
        abort(400, description="Invalid or missing CSRF token")


@app.after_request
def apply_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if not request.path.startswith("/static/") and request.endpoint not in {"favicon", "service_worker"}:
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("Pragma", "no-cache")
    if request.is_secure:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


if __name__ == "__main__":
    with app.app_context():
        ensure_schema()
    debug = env_bool("FLASK_DEBUG", False)
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    app.run(debug=debug, host=host, port=port)
