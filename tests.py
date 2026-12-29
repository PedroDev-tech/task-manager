import os
import tempfile
import time
import unittest
from datetime import date, timedelta
from unittest.mock import patch

_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["DATABASE_URL"] = f"sqlite:///{_db_path}"
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-task-manager-1234567890")
os.environ.setdefault("FLASK_DEBUG", "0")

import app as app_module  # noqa: E402
from app import User, app, db, Task  # noqa: E402
from werkzeug.security import check_password_hash, generate_password_hash  # noqa: E402


def tearDownModule():
    if os.path.exists(_db_path):
        os.unlink(_db_path)


class AuthenticatedTestCase(unittest.TestCase):
    username = "owner@example.test"
    password = "correct horse battery staple"

    def setUp(self):
        app.config.update(TESTING=True, SESSION_IDLE_TIMEOUT=60, _SCHEMA_READY=False)
        app_module._login_attempts.clear()
        self.client = app.test_client()
        with app.app_context():
            db.session.remove()
            db.drop_all()
            db.create_all()
            db.session.add(
                User(
                    username=self.username,
                    password_hash=generate_password_hash(self.password),
                )
            )
            db.session.commit()
        self.login_client(self.client)

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()
        app.config["_SCHEMA_READY"] = False

    def csrf_token(self, client=None):
        client = client or self.client
        with client.session_transaction() as current_session:
            token = current_session.get("_csrf_token")
        if token:
            return token
        client.get("/login")
        with client.session_transaction() as current_session:
            return current_session["_csrf_token"]

    def login_client(self, client, username=None, password=None):
        client.get("/login")
        response = client.post(
            "/login",
            data={
                "username": username or self.username,
                "password": password or self.password,
                "csrf_token": self.csrf_token(client),
            },
        )
        self.assertEqual(response.status_code, 302)
        return response

    def post(self, path, data=None, **kwargs):
        payload = dict(data or {})
        payload.setdefault("csrf_token", self.csrf_token())
        return self.client.post(path, data=payload, **kwargs)

    def post_json(self, path, payload=None, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.setdefault("X-CSRF-Token", self.csrf_token())
        return self.client.post(path, json=payload or {}, headers=headers, **kwargs)

    def put_json(self, path, payload=None, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.setdefault("X-CSRF-Token", self.csrf_token())
        return self.client.put(path, json=payload or {}, headers=headers, **kwargs)

    def delete(self, path, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.setdefault("X-CSRF-Token", self.csrf_token())
        return self.client.delete(path, headers=headers, **kwargs)

    def create_task(self, **kwargs):
        data = {"title": "Estudar", "priority": "media", "status": "pendente"}
        data.update(kwargs)
        return self.post("/create", data, follow_redirects=True)


class TaskManagerTestCase(AuthenticatedTestCase):

    def test_home_renders(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Task Manager", response.get_data(as_text=True))

    def test_create_and_list(self):
        self.create_task(title="Comprar leite")
        response = self.client.get("/tasks")
        self.assertIn("Comprar leite", response.get_data(as_text=True))

    def test_create_requires_title(self):
        self.post("/create", {"title": ""}, follow_redirects=True)
        with app.app_context():
            self.assertEqual(Task.query.count(), 0)

    def test_invalid_date_is_rejected(self):
        self.post(
            "/create",
            data={"title": "Tarefa", "due_date": "2020-13-99"},
            follow_redirects=True,
        )
        with app.app_context():
            self.assertEqual(Task.query.count(), 0)

    def test_edit_updates_task(self):
        self.create_task(title="Antigo")
        with app.app_context():
            task_id = Task.query.first().id
        self.post(
            f"/edit/{task_id}",
            data={"title": "Novo", "priority": "alta", "status": "pendente"},
            follow_redirects=True,
        )
        with app.app_context():
            task = db.session.get(Task, task_id)
            self.assertEqual(task.title, "Novo")
            self.assertEqual(task.priority, "alta")

    def test_toggle_status(self):
        self.create_task(title="Alternar")
        with app.app_context():
            task_id = Task.query.first().id
        self.post(f"/toggle/{task_id}", follow_redirects=True)
        with app.app_context():
            self.assertEqual(db.session.get(Task, task_id).status, "concluida")

    def test_delete_task(self):
        self.create_task(title="Remover")
        with app.app_context():
            task_id = Task.query.first().id
        self.post(f"/delete/{task_id}", follow_redirects=True)
        with app.app_context():
            self.assertIsNone(db.session.get(Task, task_id))

    def test_status_filter(self):
        self.create_task(title="PendenteX", status="pendente")
        self.create_task(title="ConcluidaX", status="concluida")
        html = self.client.get("/tasks?status=pendentes").get_data(as_text=True)
        self.assertIn("PendenteX", html)
        self.assertNotIn("ConcluidaX", html)

    def test_pagination(self):
        for i in range(10):
            self.create_task(title=f"Tarefa {i}")
        html = self.client.get("/tasks").get_data(as_text=True)
        self.assertIn("page=2", html)

    def test_language_switch(self):
        en = self.client.get("/?lang=en").get_data(as_text=True)
        self.assertIn("Organize your tasks.", en)
        pt = self.client.get("/?lang=pt").get_data(as_text=True)
        self.assertIn("Organize suas tarefas.", pt)

    def test_api_list_empty(self):
        response = self.client.get("/api/tasks")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["tasks"], [])
        self.assertEqual(data["total"], 0)

    def test_api_crud(self):
        created = self.post_json("/api/tasks", {"title": "Via API", "priority": "alta"})
        self.assertEqual(created.status_code, 201)
        payload = created.get_json()
        self.assertEqual(payload["title"], "Via API")
        task_id = payload["id"]

        fetched = self.client.get(f"/api/tasks/{task_id}")
        self.assertEqual(fetched.status_code, 200)

        updated = self.put_json(f"/api/tasks/{task_id}", {"status": "concluida"})
        self.assertEqual(updated.get_json()["status"], "concluida")

        deleted = self.delete(f"/api/tasks/{task_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get(f"/api/tasks/{task_id}").status_code, 404)

    def test_api_create_requires_title(self):
        response = self.post_json("/api/tasks", {})
        self.assertEqual(response.status_code, 400)


class SecurityTestCase(AuthenticatedTestCase):
    def test_login_page_has_logo_and_password_toggle(self):
        client = app.test_client()
        response = client.get("/login")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("task-manager-logo.png", html)
        self.assertIn('id="passwordToggle"', html)
        self.assertIn('name="csrf_token"', html)

    def test_private_routes_require_login(self):
        client = app.test_client()
        private_pages = (
            "/tasks",
            "/create",
            "/kanban",
            "/insights",
            "/calendar",
            "/ai",
            "/reminders",
            "/notifications",
            "/uploads/not-found.txt",
        )
        for path in private_pages:
            response = client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertIn("/login", response.location, path)
        response = client.post("/notify/overdue")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.location)
        for path in ("/api/tasks", "/api/notifications", "/api/command-palette?q=x"):
            self.assertEqual(client.get(path).status_code, 401, path)

    def test_login_correct_and_incorrect_credentials(self):
        client = app.test_client()
        client.get("/login")
        token = self.csrf_token(client)
        failed = client.post(
            "/login",
            data={"username": self.username, "password": "wrong password", "csrf_token": token},
        )
        self.assertEqual(failed.status_code, 401)
        self.assertIn("Usuário ou senha inválidos", failed.get_data(as_text=True))
        successful = client.post(
            "/login",
            data={"username": self.username, "password": self.password, "csrf_token": token},
        )
        self.assertEqual(successful.status_code, 302)
        with client.session_transaction() as current_session:
            self.assertEqual(current_session["username"], self.username)

    def test_logout_invalidates_session(self):
        token = self.csrf_token()
        response = self.client.post("/logout", data={"csrf_token": token})
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as current_session:
            self.assertNotIn("user_id", current_session)
        self.assertEqual(self.client.get("/tasks").status_code, 302)

    def test_session_expires_after_inactivity(self):
        with self.client.session_transaction() as current_session:
            current_session["_last_activity"] = time.time() - app.config["SESSION_IDLE_TIMEOUT"] - 1
        response = self.client.get("/tasks")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.location)
        with self.client.session_transaction() as current_session:
            self.assertNotIn("user_id", current_session)

    def test_login_attempts_are_rate_limited(self):
        client = app.test_client()
        client.get("/login")
        token = self.csrf_token(client)
        for _ in range(app_module.LOGIN_MAX_ATTEMPTS):
            response = client.post(
                "/login",
                data={"username": self.username, "password": "wrong password", "csrf_token": token},
            )
            self.assertEqual(response.status_code, 401)
        blocked = client.post(
            "/login",
            data={"username": self.username, "password": self.password, "csrf_token": token},
        )
        self.assertEqual(blocked.status_code, 429)

    def test_csrf_protects_mutating_requests(self):
        login_client = app.test_client()
        login_client.get("/login")
        self.assertEqual(
            login_client.post(
                "/login",
                data={"username": self.username, "password": self.password},
            ).status_code,
            400,
        )
        response = self.client.post("/create", data={"title": "Sem CSRF"})
        self.assertEqual(response.status_code, 400)
        with app.app_context():
            self.assertEqual(Task.query.count(), 0)
        response = self.client.post("/api/tasks", json={"title": "Sem CSRF"})
        self.assertEqual(response.status_code, 400)

    def test_api_token_is_header_only_and_keeps_integrations_working(self):
        with patch.object(app_module, "API_TOKEN", "test-api-token"):
            client = app.test_client()
            self.assertEqual(client.get("/api/tasks").status_code, 401)
            self.assertEqual(client.get("/api/tasks?token=test-api-token").status_code, 401)
            authorized = client.get(
                "/api/tasks", headers={"X-API-Token": "test-api-token"}
            )
            self.assertEqual(authorized.status_code, 200)
            created = client.post(
                "/api/tasks",
                json={"title": "Token API"},
                headers={"X-API-Token": "test-api-token"},
            )
            self.assertEqual(created.status_code, 201)

    def test_session_cookie_and_frontend_do_not_expose_secrets(self):
        previous_secure = app.config["SESSION_COOKIE_SECURE"]
        app.config["SESSION_COOKIE_SECURE"] = True
        try:
            client = app.test_client()
            client.get("/login")
            response = client.post(
                "/login",
                data={
                    "username": self.username,
                    "password": self.password,
                    "csrf_token": self.csrf_token(client),
                },
            )
        finally:
            app.config["SESSION_COOKIE_SECURE"] = previous_secure
        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertIn("Secure", cookie)
        with patch.object(app_module, "AI_API_KEY", "ai-secret-not-for-html"), patch.object(
            app_module, "API_TOKEN", "api-secret-not-for-html"
        ):
            html = self.client.get("/tasks").get_data(as_text=True)
        self.assertNotIn("ai-secret-not-for-html", html)
        self.assertNotIn("api-secret-not-for-html", html)

    def test_no_default_admin_is_created(self):
        with app.app_context():
            User.query.delete()
            db.session.commit()
            app.config["_SCHEMA_READY"] = False
        client = app.test_client()
        response = client.get("/login")
        self.assertEqual(response.status_code, 200)
        self.assertIn("conta administrativa ainda", response.get_data(as_text=True))
        with app.app_context():
            self.assertEqual(User.query.count(), 0)

    def test_password_is_stored_as_a_hash(self):
        with app.app_context():
            user = User.query.one()
            self.assertNotIn(self.password, user.password_hash)
            self.assertTrue(check_password_hash(user.password_hash, self.password))

    def test_existing_sqlite_data_survives_schema_setup(self):
        with app.app_context():
            db.session.add(Task(title="Dado preservado"))
            db.session.commit()
            app.config["_SCHEMA_READY"] = False
        response = self.client.get("/tasks")
        self.assertEqual(response.status_code, 200)
        with app.app_context():
            self.assertEqual(Task.query.filter_by(title="Dado preservado").count(), 1)

    def test_authenticated_password_change_invalidates_old_session(self):
        new_password = "new secure password 123"
        self.assertEqual(self.client.get("/account/password").status_code, 200)
        response = self.post(
            "/account/password",
            {
                "current_password": self.password,
                "new_password": new_password,
                "confirm_password": new_password,
            },
        )
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as current_session:
            self.assertNotIn("user_id", current_session)
        client = app.test_client()
        client.get("/login")
        token = self.csrf_token(client)
        old = client.post(
            "/login",
            data={"username": self.username, "password": self.password, "csrf_token": token},
        )
        self.assertEqual(old.status_code, 401)
        new = client.post(
            "/login",
            data={"username": self.username, "password": new_password, "csrf_token": token},
        )
        self.assertEqual(new.status_code, 302)


class AiChatTestCase(AuthenticatedTestCase):
    def chat(self, message):
        response = self.post_json("/api/ai/chat", {"message": message})
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def add_task(self, **kwargs):
        data = {"title": "Tarefa", "priority": "media", "status": "pendente"}
        data.update(kwargs)
        with app.app_context():
            db.session.add(Task(**data))
            db.session.commit()

    def test_greeting_is_conversational(self):
        answer = self.chat("Oi")
        self.assertIn("resumo", answer["reply"].lower())
        with app.app_context():
            self.assertEqual(Task.query.count(), 0)

    def test_small_talk_does_not_create_tasks(self):
        answer = self.chat("obrigado!")
        self.assertTrue(any(word in answer["reply"].lower() for word in ("nada", "imagina", "disposição")))
        with app.app_context():
            self.assertEqual(Task.query.count(), 0)

    def test_follow_up_uses_conversation_context(self):
        self.add_task(title="Pagar aluguel", priority="alta")
        listing = self.chat("minhas pendentes")
        self.assertIn("Pagar aluguel", listing["reply"])
        detail = self.chat("detalhes da primeira")
        self.assertIn("Pagar aluguel", detail["reply"])
        self.assertIn("prioridade", detail["reply"].lower())

    def test_negated_create_does_not_create_task(self):
        self.chat("não quero criar tarefa")
        with app.app_context():
            self.assertEqual(Task.query.count(), 0)

    def test_chat_creates_task(self):
        answer = self.chat("criar tarefa estudar python amanhã")
        self.assertTrue(answer.get("created_task_id"))
        with app.app_context():
            self.assertEqual(Task.query.count(), 1)
            task = db.session.get(Task, answer["created_task_id"])
            self.assertEqual(task.title, "estudar python")
            self.assertEqual(task.due_date, date.today() + timedelta(days=1))

    def test_chat_asks_for_missing_title(self):
        answer = self.chat("criar tarefa")
        self.assertIn("título", answer["reply"].lower())
        with app.app_context():
            self.assertEqual(Task.query.count(), 0)
        created = self.chat("comprar café")
        self.assertTrue(created.get("created_task_id"))

    def test_delete_requires_confirmation(self):
        self.add_task(title="Apagar isso")
        asked = self.chat("apagar tarefa Apagar isso")
        self.assertIn("sim", asked["reply"].lower())
        with app.app_context():
            self.assertEqual(Task.query.count(), 1)
        confirmed = self.chat("sim")
        self.assertIn("exclu", confirmed["reply"].lower())
        with app.app_context():
            self.assertEqual(Task.query.count(), 0)

    def test_unknown_question_has_honest_fallback(self):
        answer = self.chat("qual é a capital da França?")
        self.assertIn("não sei", answer["reply"].lower())
        self.assertEqual(answer["mode"], "local")
        with app.app_context():
            self.assertEqual(Task.query.count(), 0)

    @patch("app.AI_API_KEY", "test-key")
    @patch("app.ai_remote_reply", return_value="Paris é a capital da França.")
    def test_remote_model_reply(self, _remote):
        answer = self.chat("qual é a capital da França?")
        self.assertEqual(answer["reply"], "Paris é a capital da França.")
        self.assertEqual(answer["mode"], "api")

    @patch("app.AI_API_KEY", "test-key")
    @patch("app.ai_remote_reply", return_value=None)
    def test_remote_failure_uses_local_fallback(self, _remote):
        answer = self.chat("qual é a capital da França?")
        self.assertIn("não sei", answer["reply"].lower())
        self.assertEqual(answer["mode"], "api")

    def test_clear_conversation(self):
        self.chat("Oi")
        response = self.post_json("/api/ai/chat/clear", {})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["ok"])
        self.assertIn("resumo", self.chat("oi").get("reply", "").lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
