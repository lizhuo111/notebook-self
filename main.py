import json
import sqlite3
from src.config import Config
from src.storage import Storage
from src.crawler.downloader import Downloader
from src.pipeline.engine import OpenAIWhisperProvider, OpenAIGPTProvider

def sync():
    Config.init_dirs()
    db = Storage()

    # Load subscriptions (Simple implementation)
    with open("subscriptions.json", "r") as f:
        subs = json.load(f)["subscriptions"]

    # Clear old subscriptions from DB or just add them?
    # For MVP, let's ensure we only process what's in subscriptions.json.
    # A simple way is to handle the URLs directly.

    asr = OpenAIWhisperProvider()
    llm = OpenAIGPTProvider()

    for url in subs:
        print(f"Processing {url}...")
        try:
            # We need a task_id for Downloader.
            # Let's generate one or use hash of URL.
            import hashlib
            task_id = hashlib.md5(url.encode()).hexdigest()[:8]

            title, audio_path = Downloader.download_audio(url, task_id)

            # Since we bypassed FFmpeg, audio_path might be .m4a
            # Whisper handles m4a just fine.
            transcript = asr.transcribe(audio_path)
            summary = llm.summarize(transcript)

            # Store in DB
            db.add_task(url)
            # Update
            # Get internal id
            with sqlite3.connect("data/app.db") as conn:
                cursor = conn.execute("SELECT id FROM tasks WHERE url = ?", (url,))
                row = cursor.fetchone()
                db.update_task_status(row[0], "completed", transcript, summary, title)

            print(f"Done: {title}")
        except Exception as e:
            print(f"Error processing {url}: {e}")

if __name__ == "__main__":
    sync()
