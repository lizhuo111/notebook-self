"""知乎某用户的回答 / 文章导出为 txt。

用法示例:
    # 0) 只探测数量，确认 Cookie 有效
    python -m src.crawler.zhihu_export --user https://www.zhihu.com/people/xxxx --cookie-file zhihu_cookie.txt --dry-run

    # 1) 正式抓取（回答 + 文章），每篇一个 txt + 合并 txt
    python -m src.crawler.zhihu_export --user xxxx --cookie-file zhihu_cookie.txt --out data/zhihu

Cookie 获取: 浏览器登录知乎 -> F12 -> Network -> 任意请求 -> Request Headers -> Cookie，
把整行 Cookie 存成文本文件（至少需要 z_c0），或直接用 --cookie "z_c0=..."。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from html.parser import HTMLParser
from typing import Dict, Iterable, List, Optional
from urllib.parse import unquote, urlparse, parse_qs, quote

import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0"
)

API_BASE = "https://www.zhihu.com/api/v4/members/{token}/{kind}"

INCLUDE = {
    "answers": ",".join(
        [
            "data[*].content",
            "data[*].voteup_count",
            "data[*].comment_count",
            "data[*].created_time",
            "data[*].updated_time",
            "data[*].url",
            "data[*].question.title",
            "data[*].question.id",
        ]
    ),
    "articles": ",".join(
        [
            "data[*].content",
            "data[*].title",
            "data[*].voteup_count",
            "data[*].comment_count",
            "data[*].created",
            "data[*].updated",
            "data[*].url",
        ]
    ),
}

LABEL = {"answers": "回答", "articles": "文章"}


# --------------------------------------------------------------------------
# HTML -> 纯文本
# --------------------------------------------------------------------------
class ZhihuHtmlToText(HTMLParser):
    """把知乎富文本 HTML 转成可读纯文本，保留段落、列表、引用、图片与链接。"""

    BLOCK_TAGS = {
        "p", "div", "section", "article", "br", "tr", "hr",
        "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "figure", "figcaption",
        "ul", "ol", "li", "table", "pre",
    }
    SKIP_TAGS = {"script", "style", "noscript", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: List[str] = []
        self._buf: List[str] = []
        self._skip_depth = 0
        self._link_href: Optional[str] = None
        self._link_text: List[str] = []
        self._list_depth = 0
        self._quote_depth = 0
        self._bullet_done = False

    # -- 内部工具 --
    def _flush(self, force: bool = False) -> None:
        text = re.sub(r"[ \t\u00a0\u3000]+", " ", "".join(self._buf)).strip()
        self._buf.clear()
        if text:
            prefix = ""
            if self._list_depth:
                indent = "  " * max(0, self._list_depth - 1)
                prefix += indent + ("  " if self._bullet_done else "- ")
                self._bullet_done = True
            if self._quote_depth:
                prefix += "> " * self._quote_depth
            self.lines.append(prefix + text)
        elif force and self.lines and self.lines[-1] != "":
            self.lines.append("")

    @staticmethod
    def _clean_href(href: str) -> str:
        if not href:
            return ""
        if "link.zhihu.com" in href:
            target = parse_qs(urlparse(href).query).get("target")
            if target:
                return unquote(target[0])
        return href

    # -- HTMLParser 回调 --
    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        attr = dict(attrs)
        if tag == "img":
            src = attr.get("data-original") or attr.get("data-actualsrc") or attr.get("src") or ""
            if src.startswith("//"):
                src = "https:" + src
            if src:
                self._flush()
                self.lines.append(f"[图片] {src}")
            return
        if tag == "a":
            self._link_href = self._clean_href(attr.get("href", ""))
            self._link_text = []
            return
        if tag in ("ul", "ol"):
            self._flush()
            self._list_depth += 1
            return
        if tag == "blockquote":
            self._flush(force=True)
            self._quote_depth += 1
            return
        if tag == "li":
            self._flush()
            self._bullet_done = False
            return
        if tag in self.BLOCK_TAGS:
            self._flush(force=tag in ("p", "div", "section", "figure", "pre"))

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag == "a":
            text = "".join(self._link_text).strip()
            href = self._link_href or ""
            if href and text and href not in text and not href.startswith("https://www.zhihu.com/people/"):
                self._buf.append(f" ({href})")
            elif not text and href:
                self._buf.append(href)
            self._link_href = None
            self._link_text = []
            return
        if tag in ("ul", "ol"):
            self._flush()
            self._list_depth = max(0, self._list_depth - 1)
            return
        if tag == "blockquote":
            self._flush()
            self._quote_depth = max(0, self._quote_depth - 1)
            return
        if tag in self.BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._skip_depth:
            return
        self._buf.append(data)
        if self._link_href is not None:
            self._link_text.append(data)

    def text(self) -> str:
        self._flush()
        out: List[str] = []
        blank = False
        for line in self.lines:
            if not line.strip():
                if not blank:
                    out.append("")
                blank = True
            else:
                out.append(line.rstrip())
                blank = False
        return "\n".join(out).strip()


def html_to_text(html: str) -> str:
    if not html:
        return ""
    parser = ZhihuHtmlToText()
    try:
        parser.feed(html)
        parser.close()
        return parser.text()
    except Exception:  # 解析失败时退化为粗暴去标签
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


# --------------------------------------------------------------------------
# 抓取
# --------------------------------------------------------------------------
def resolve_token(user: str) -> str:
    user = user.strip()
    m = re.search(r"zhihu\.com/people/([^/?#]+)", user)
    if m:
        return unquote(m.group(1))
    m = re.search(r"zhihu\.com/org/([^/?#]+)", user)
    if m:
        return unquote(m.group(1))
    return user.rstrip("/")


def sanitize(name: str, limit: int = 80) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", name or "未命名")
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name[:limit] or "未命名").strip(" .")


def fmt_ts(ts) -> str:
    try:
        return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return "-"


class ZhihuClient:
    def __init__(self, cookie: str, delay: float = 1.5, retries: int = 4):
        self.s = requests.Session()
        self.s.headers.update(
            {
                "User-Agent": UA,
                "Cookie": cookie.strip(),
                "Referer": "https://www.zhihu.com/",
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "x-requested-with": "fetch",
            }
        )
        self.delay = delay
        self.retries = retries

    def get_json(self, url: str) -> dict:
        if url.startswith("http://"):
            url = "https://" + url[len("http://"):]
        last_err = ""
        for attempt in range(1, self.retries + 1):
            try:
                resp = self.s.get(url, timeout=30)
            except requests.RequestException as exc:
                last_err = f"网络错误: {exc}"
                time.sleep(self.delay * attempt * 2)
                continue

            if resp.status_code == 200:
                try:
                    data = resp.json()
                except ValueError:
                    raise RuntimeError(f"返回内容不是 JSON（可能被风控）：{resp.text[:200]}")
                if isinstance(data, dict) and data.get("error"):
                    code = data["error"].get("code")
                    msg = data["error"].get("message", "")
                    if code in (10001, 10002) or "验证" in str(msg):
                        raise RuntimeError(
                            f"知乎要求人机验证（code={code}, msg={msg}）。"
                            "请在浏览器里打开知乎滑动一次验证后重新导出 Cookie。"
                        )
                    raise RuntimeError(f"接口返回错误 code={code} msg={msg}")
                return data

            if resp.status_code in (401, 403):
                hint = (
                    "Cookie 无效或已过期，请重新从浏览器复制（关键字段 z_c0）。"
                    if resp.status_code == 401
                    else "被拒绝（403）：多为 Cookie 失效/缺少字段，或该接口需要 x-zse-96 签名。"
                )
                raise RuntimeError(f"HTTP {resp.status_code} - {hint} 响应片段: {resp.text[:160]}")
            if resp.status_code == 404:
                raise RuntimeError("HTTP 404：用户不存在，或该用户没有这类内容（token 拼写有误？）")

            last_err = f"HTTP {resp.status_code}"
            time.sleep(self.delay * attempt * 2)
        raise RuntimeError(f"重试 {self.retries} 次仍失败：{last_err}")

    def iter_items(self, token: str, kind: str, start_offset: int = 0) -> Iterable[dict]:
        # 用 profile 页做 Referer，缺省 Referer 会触发 602 AuthenticationInvalidClient
        self.s.headers["Referer"] = f"https://www.zhihu.com/people/{token}/{kind}"

        def build(offset: int) -> str:
            # 自己拼 https 地址：接口返回的 paging.next 是 http://，跳转中会丢 Cookie
            return API_BASE.format(token=token, kind=kind) + (
                f"?include={INCLUDE[kind]}&offset={offset}&limit=20&sort_by=created"
            )

        offset = start_offset
        page = 0
        while True:
            data = self.get_json(build(offset))
            items = data.get("data") or []
            paging = data.get("paging") or {}
            page += 1
            print(
                f"  [{LABEL[kind]}] 第 {page} 页: {len(items)} 条 "
                f"(offset={offset}, 共 {paging.get('totals', '?')})"
            )
            for it in items:
                yield it
            if paging.get("is_end", True) or not items:
                break
            offset += len(items)
            time.sleep(self.delay)

    def profile_name(self, token: str) -> str:
        try:
            data = self.get_json(
                f"https://www.zhihu.com/api/v4/members/{token}?include=name,headline,"
                "answer_count,articles_count"
            )
            self.answer_count = data.get("answer_count")
            self.articles_count = data.get("articles_count")
            return data.get("name") or token
        except Exception as exc:
            print(f"  [!] 获取用户信息失败（不影响导出）：{exc}")
            return token

    def search_user(self, name: str) -> str:
        """按昵称搜用户，返回 url_token。"""
        data = self.get_json(
            f"https://www.zhihu.com/api/v4/search_v3?t=people&q={quote(name)}&limit=20"
        )
        cands: List[tuple] = []
        for wrap in data.get("data") or []:
            obj = wrap.get("object") or wrap
            author = obj.get("author") or {}
            nm = obj.get("name") or author.get("name")
            tk = obj.get("url_token") or author.get("url_token")
            if nm and tk:
                cands.append((nm, tk))
        for nm, tk in cands:
            if nm == name:
                print(f"  按昵称精确匹配到：{nm} -> {tk}")
                return tk
        if cands:
            nm, tk = cands[0]
            print(f"  [!] 没有完全同名的账号，取最接近的：{nm} -> {tk}")
            return tk
        raise RuntimeError(f"搜不到昵称为「{name}」的用户")

    def full_content(self, answer_id) -> str:
        """部分回答在列表接口里是截断的，用详情接口补全。"""
        try:
            data = self.get_json(
                f"https://www.zhihu.com/api/v4/answers/{answer_id}?include=content"
            )
            return data.get("content") or ""
        except Exception as exc:
            print(f"  [!] 正文补全失败 answer_id={answer_id}: {exc}")
            return ""


def build_block(kind: str, item: dict, index: int) -> Dict[str, str]:
    """把一条接口数据整理成 {filename, header, body}。"""
    if kind == "answers":
        question = item.get("question") or {}
        title = (question.get("title") or "无标题问题").strip()
        qid = question.get("id", "")
        aid = item.get("id", "")
        url = item.get("url") or (f"https://www.zhihu.com/question/{qid}/answer/{aid}" if qid else "")
        created = fmt_ts(item.get("created_time") or item.get("created"))
        updated = fmt_ts(item.get("updated_time") or item.get("updated"))
        head = [
            f"问题：{title}",
            f"链接：{url}",
            f"类型：回答",
            f"创建：{created}    更新：{updated}",
            f"赞同：{item.get('voteup_count', '-')}    评论：{item.get('comment_count', '-')}",
            "",
            "-" * 60,
            "",
        ]
        name = f"{index:04d}_{sanitize(title)}.txt"
    else:
        title = (item.get("title") or "无标题文章").strip()
        url = item.get("url") or f"https://zhuanlan.zhihu.com/p/{item.get('id', '')}"
        created = fmt_ts(item.get("created") or item.get("created_time"))
        updated = fmt_ts(item.get("updated") or item.get("updated_time"))
        head = [
            f"标题：{title}",
            f"链接：{url}",
            f"类型：专栏文章",
            f"创建：{created}    更新：{updated}",
            f"赞同：{item.get('voteup_count', '-')}    评论：{item.get('comment_count', '-')}",
            "",
            "-" * 60,
            "",
        ]
        name = f"{index:04d}_{sanitize(title)}.txt"

    content_html = item.get("content") or ""
    body = html_to_text(content_html)
    if not body.strip():
        body = "[正文为空：可能需要登录/付费（盐选专栏），或该内容已被删除]"
    return {"filename": name, "header": "\n".join(head), "body": body, "title": title, "url": url}


def export(
    user: str,
    cookie: str,
    out_dir: str,
    kinds: List[str],
    delay: float,
    dry_run: bool,
    overwrite: bool,
    per_item: bool = False,
    by_name: bool = False,
) -> Dict[str, int]:
    client = ZhihuClient(cookie, delay=delay)
    token = client.search_user(user) if by_name else resolve_token(user)
    print(f"用户 token: {token}")
    name = client.profile_name(token)
    print(f"用户名: {name}")
    if dry_run:
        name = token

    root = os.path.join(out_dir, sanitize(name, 60))
    if not dry_run:
        os.makedirs(root, exist_ok=True)
    stats: Dict[str, int] = {}

    for kind in kinds:
        label = LABEL[kind]
        print(f"\n=== {label} ===")
        target_dir = os.path.join(root, "answers" if kind == "answers" else "articles")
        if per_item and not dry_run:
            os.makedirs(target_dir, exist_ok=True)

        merged_parts: List[str] = []
        seen = set()
        count = 0
        skipped = 0
        index = 0
        try:
            for item in client.iter_items(token, kind):
                item_id = item.get("id")
                if item_id in seen:
                    continue
                seen.add(item_id)
                index += 1
                if dry_run:
                    count += 1
                    continue
                # 列表接口里正文可能被截断，改用详情接口取全文
                if kind == "answers" and item.get("content_need_truncated"):
                    full = client.full_content(item.get("id"))
                    if full:
                        item["content"] = full
                        time.sleep(self_delay(delay))
                block = build_block(kind, item, index)
                text = f"{block['header']}\n{block['body']}\n"

                if per_item:
                    path = os.path.join(target_dir, block["filename"])
                    if os.path.exists(path) and not overwrite:
                        skipped += 1
                        with open(path, "r", encoding="utf-8") as fh:
                            merged_parts.append(fh.read())
                        count += 1
                        continue
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(text)
                merged_parts.append(text)
                count += 1
                if count % 20 == 0:
                    print(f"    已处理 {count} 条...")
        except KeyboardInterrupt:
            print("\n  [!] 手动中断，已完成部分已保存。")
        except Exception as exc:
            print(f"  [!] 抓取出错：{exc}")
            if merged_parts and not dry_run:
                _write_merged(root, name, kind, merged_parts, partial=True)
            stats[kind] = count
            return stats

        if not dry_run and merged_parts:
            _write_merged(root, name, kind, merged_parts, partial=False)
        print(f"  {label}完成：{count} 条" + (f"（其中 {skipped} 条为已存在跳过）" if skipped else ""))
        stats[kind] = count

    print("\n---- 汇总 ----")
    print(f"用户名: {name}")
    print(f"输出目录: {os.path.abspath(root)}")
    for kind, n in stats.items():
        print(f"  {LABEL[kind]}: {n} 条")
    return stats


def self_delay(delay: float) -> float:
    return max(0.4, delay * 0.6)


def _write_merged(root: str, name: str, kind: str, parts: List[str], partial: bool) -> None:
    label = LABEL[kind]
    suffix = "_部分" if partial else ""
    path = os.path.join(root, f"{sanitize(name, 40)}_{label}{suffix}.txt")
    header = [
        f"《{name}》知乎{label}全集",
        f"导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"共 {len(parts)} 篇",
        "说明：内容抓自知乎公开页面，仅供个人阅读存档；版权归原作者所有，请勿转载或商用。",
        "",
        "=" * 70,
        "",
    ]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(header))
        for i, part in enumerate(parts, 1):
            fh.write(f"\n\n{'#' * 70}\n# 第 {i} 篇\n{'#' * 70}\n\n")
            fh.write(part.strip() + "\n")
    size_mb = os.path.getsize(path) / 1024 / 1024
    print(f"  合集文件: {path}（{size_mb:.2f} MB）")


def load_cookie(cookie: Optional[str], cookie_file: Optional[str]) -> str:
    if cookie:
        return cookie
    if cookie_file:
        with open(cookie_file, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    env = os.environ.get("ZHIHU_COOKIE")
    if env:
        return env
    raise SystemExit("缺少 Cookie：请用 --cookie 或 --cookie-file（或设置环境变量 ZHIHU_COOKIE）")


def main(argv: Optional[List[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="导出知乎用户的回答/文章为 txt")
    ap.add_argument("--user", required=True, help="用户主页链接或 url_token；配合 --by-name 时填昵称")
    ap.add_argument("--by-name", action="store_true", help="把 --user 当作昵称，自动搜索 url_token")
    ap.add_argument("--cookie", help="Cookie 字符串，如 'z_c0=xxx; d_c0=yyy'")
    ap.add_argument("--cookie-file", help="存放 Cookie 的文本文件路径")
    ap.add_argument("--out", default=os.path.join("data", "zhihu"), help="输出根目录")
    ap.add_argument("--kinds", default="answers,articles", help="answers,articles")
    ap.add_argument("--delay", type=float, default=1.5, help="翻页间隔秒数")
    ap.add_argument("--per-item", action="store_true", help="额外为每篇生成单独的 txt")
    ap.add_argument("--dry-run", action="store_true", help="只统计条数，不写文件")
    ap.add_argument("--overwrite", action="store_true", help="配合 --per-item 时覆盖已存在的单篇文件")
    args = ap.parse_args(argv)

    kinds = [k.strip() for k in args.kinds.split(",") if k.strip() in INCLUDE]
    if not kinds:
        raise SystemExit("--kinds 只能是 answers / articles")

    export(
        user=args.user,
        cookie=load_cookie(args.cookie, args.cookie_file),
        out_dir=args.out,
        kinds=kinds,
        delay=args.delay,
        dry_run=args.dry_run,
        overwrite=args.overwrite,
        per_item=args.per_item,
        by_name=args.by_name,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
