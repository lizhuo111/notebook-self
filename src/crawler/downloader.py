import yt_dlp
import os
from src.config import Config

class Downloader:
    @staticmethod
    def download_audio(url, task_id):
        output_template = os.path.join(Config.AUDIO_DIR, f"{task_id}.%(ext)s")
        ydl_opts = {
            'format': 'bestaudio/best',
            'outtmpl': output_template,
            # 使用本地导出的 cookies.txt 文件进行鉴权，解决 DPAPI 权限问题
            'cookiefile': 'cookies.txt',
            'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            # Find the actual extension downloaded
            ext = info.get('ext', 'm4a')
            return info.get('title'), os.path.join(Config.AUDIO_DIR, f"{task_id}.{ext}")
