import sqlite3
import sys
import io

# 确保控制台输出编码为 UTF-8
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from rich.console import Console

def list_summaries():
    console = Console()
    try:
        with sqlite3.connect("data/app.db") as conn:
            # 明确指定使用utf-8读取数据库(SQLite本身存储为UTF-8)
            conn.text_factory = str
            cursor = conn.execute("SELECT title, url, summary FROM tasks WHERE status = 'completed'")
            rows = cursor.fetchall()
    except Exception as e:
        console.print(f"[bold red]数据库读取错误:[/bold red] {e}")
        return

    for title, url, summary in rows:
        console.print(f"[bold green]标题:[/bold green] {title}")
        console.print(f"[bold blue]来源:[/bold blue] {url}")
        console.print(f"[bold yellow]核心观点:[/bold yellow]\n{summary}\n" + "-"*40)

if __name__ == "__main__":
    list_summaries()
