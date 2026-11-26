import sqlite3
from datetime import datetime

class Storage:
    def __init__(self, db_path="data/app.db"):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE,
                    title TEXT,
                    status TEXT,
                    transcript TEXT,
                    summary TEXT,
                    created_at TIMESTAMP
                )
            """)

    def add_task(self, url):
        with sqlite3.connect(self.db_path) as conn:
            try:
                conn.execute(
                    "INSERT INTO tasks (url, status, created_at) VALUES (?, ?, ?)",
                    (url, "pending", datetime.now())
                )
            except sqlite3.IntegrityError:
                pass # Already exists

    def get_pending_tasks(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("SELECT id, url FROM tasks WHERE status = 'pending'")
            return cursor.fetchall()

    def update_task_status(self, task_id, status, transcript=None, summary=None, title=None):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE tasks SET status = ?, transcript = ?, summary = ?, title = ? WHERE id = ?",
                (status, transcript, summary, title, task_id)
            )
