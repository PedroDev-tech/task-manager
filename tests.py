import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import patch

_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["DATABASE_URL"] = f"sqlite:///{_db_path}"

from app import app, db, Task  # noqa: E402


def tearDownModule():
    if os.path.exists(_db_path):
        os.unlink(_db_path)


class TaskManagerTestCase(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True)
        self.client = app.test_client()
        with app.app_context():
            db.drop_all()
            db.create_all()

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def create_task(self, **kwargs):
        data = {"title": "Estudar", "priority": "media", "status": "pendente"}
        data.update(kwargs)
        return self.client.post("/create", data=data, follow_redirects=True)

    def test_home_renders(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Task Manager", response.get_data(as_text=True))

    def test_create_and_list(self):
        self.create_task(title="Comprar leite")
        response = self.client.get("/tasks")
        self.assertIn("Comprar leite", response.get_data(as_text=True))

    def test_create_requires_title(self):
        self.client.post("/create", data={"title": ""}, follow_redirects=True)
        with app.app_context():
            self.assertEqual(Task.query.count(), 0)

    def test_invalid_date_is_rejected(self):
        self.client.post(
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
        self.client.post(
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
        self.client.post(f"/toggle/{task_id}", follow_redirects=True)
        with app.app_context():
            self.assertEqual(db.session.get(Task, task_id).status, "concluida")

    def test_delete_task(self):
        self.create_task(title="Remover")
        with app.app_context():
            task_id = Task.query.first().id
        self.client.post(f"/delete/{task_id}", follow_redirects=True)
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
        self.assertIn("Organize your day with clarity", en)
        pt = self.client.get("/?lang=pt").get_data(as_text=True)
        self.assertIn("Organize o seu dia", pt)

    def test_api_list_empty(self):
        response = self.client.get("/api/tasks")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["tasks"], [])
        self.assertEqual(data["total"], 0)

    def test_api_crud(self):
        created = self.client.post("/api/tasks", json={"title": "Via API", "priority": "alta"})
        self.assertEqual(created.status_code, 201)
        payload = created.get_json()
        self.assertEqual(payload["title"], "Via API")
        task_id = payload["id"]

        fetched = self.client.get(f"/api/tasks/{task_id}")
        self.assertEqual(fetched.status_code, 200)

        updated = self.client.put(f"/api/tasks/{task_id}", json={"status": "concluida"})
        self.assertEqual(updated.get_json()["status"], "concluida")

        deleted = self.client.delete(f"/api/tasks/{task_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get(f"/api/tasks/{task_id}").status_code, 404)

    def test_api_create_requires_title(self):
        response = self.client.post("/api/tasks", json={})
        self.assertEqual(response.status_code, 400)


class AiChatTestCase(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True)
        self.client = app.test_client()
        with app.app_context():
            db.drop_all()
            db.create_all()

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def chat(self, message):
        response = self.client.post("/api/ai/chat", json={"message": message})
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
        response = self.client.post("/api/ai/chat/clear", json={})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["ok"])
        self.assertIn("resumo", self.chat("oi").get("reply", "").lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
