"""Standard-library input for private reviews. Only open explicit sources."""
from collections import Counter, defaultdict
from datetime import datetime
import json
import os
from pathlib import Path
import re

from _native import FORMATS, messages
from _sources import read_threads as codex_threads, timestamp


def source_path(raw):
    path = Path(os.path.abspath(Path(raw).expanduser()))
    if path.resolve(strict=True) != path:
        raise ValueError("输入不能通过符号链接或目录联接访问，请明确指定实际路径。")
    return path


def prepare(args):
    if not (args.agent or args.input or args.codex):
        raise ValueError("请明确指定 --input 文件或 --agent 类型 目录，不会自动读取本机历史。")
    args.exclude_thread.extend(x for key in (
        "CODEX_THREAD_ID", "CLAUDE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID",
    ) if (x := os.environ.get(key)))
    if args.codex:
        args.agent.append(("codex", args.codex))
    args.codex = None
    dirs = []
    for platform, raw in args.agent:
        if platform not in (*FORMATS, "codex"):
            raise ValueError("不支持的会话目录类型，请使用 --input 导入通用 JSONL。")
        root = source_path(raw)
        if not root.is_dir() or args.out.is_relative_to(root):
            raise ValueError("请指定会话根目录，并在源目录外新建私人输出目录。")
        if platform == "codex":
            if args.codex:
                raise ValueError("请只指定一个 codex 根目录。")
            args.codex = root
        elif (platform, root) not in dirs:
            dirs.append((platform, root))
    args.agent = dirs
    args.input = list(dict.fromkeys(source_path(p) for p in args.input))
    if any(not p.is_file() for p in args.input):
        raise ValueError("--input 需要一个 JSONL 文件。")
    if (dirs or args.input) and (args.store or args.archive != "both"):
        raise ValueError("--store / --archive 仅用于单独扫描 codex 目录。")
    args.store = args.store or ["jsonl", "sqlite"]


def export_rows(path, zone, gaps):
    """Accept single messages, paired turns, or the sibling collector's events.jsonl."""
    with path.open("rb") as stream:
        for line, raw in enumerate(stream, 1):
            if not raw.strip():
                continue
            try:
                item = json.loads(raw)
                if not isinstance(item, dict):
                    raise ValueError
                src = item.get("source") or item.get("platform") or "custom"
                if not isinstance(src, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", src):
                    raise ValueError
                tid = item["thread"]
                if type(tid) not in (int, str) or not str(tid).strip():
                    raise ValueError
                if item.get("isSidechain") or item.get("isMeta") or item.get("automated") or src in {"automation", "subagent"}:
                    gaps["non_user_events_skipped"] += 1
                    continue
                at = item["time"]
                # events.jsonl uses local wall time and anonymous per-run identifiers.
                exported = "ref" in item and "platform" in item
                if exported and isinstance(at, str):
                    dt = datetime.fromisoformat(at.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        at = dt.replace(tzinfo=zone).isoformat()
                        gaps["local_time_assumed"] += 1
                if "role" in item:
                    if item["role"] not in ("user", "assistant") or item.get("phase") == "commentary":
                        gaps["non_dialogue_skipped"] += 1
                        continue
                    parts = [(item["role"], item["text"])]
                    msgid = item.get("id")
                else:
                    parts = [("user", item["user"]), ("assistant", item.get("reply", ""))]
                    msgid = item["ref"] if exported else item.get("turn")
                if not all(isinstance(text, str) for _, text in parts) or not parts[0][1].strip():
                    raise ValueError
                if msgid is not None and type(msgid) not in (str, int):
                    raise ValueError
                for role, text in parts:
                    if text.strip():
                        yield src, (str(tid), at, role, text, str(path), line, msgid)
            except (ValueError, KeyError, TypeError):
                gaps["invalid_lines"] += 1


def read_threads(args, start, stop, gaps):
    if args.codex:
        for tid, rec, rows, missing, issues in codex_threads(args, start, stop, gaps):
            yield tid, dict(rec, platform="codex"), rows, missing, issues

    def selected():
        for path in args.input:
            yield from export_rows(path, start.tzinfo, gaps)
        for platform, root in args.agent:
            if args.source and platform not in args.source:
                continue
            for event in messages(platform, root, gaps):
                yield platform, event

    grouped = defaultdict(list)
    seen = {}
    for src, (tid, raw, role, text, filename, pos, msgid) in selected():
        tid = str(tid)
        if tid in args.exclude_thread or (args.thread and tid not in args.thread) or (args.source and src not in args.source):
            continue
        at = timestamp(raw, start.tzinfo)
        if at is None:
            gaps["undated_messages"] += 1
            continue
        if not start <= at < stop or role not in ("user", "assistant") or not text.strip():
            continue
        if msgid not in (None, ""):
            key = (src, tid, role, str(msgid))
            if key in seen:
                if seen[key] != (at, text):
                    raise ValueError("同来源同会话的消息编号冲突，请核对导出文件。")
                gaps["duplicate_copies"] += 1
                continue
            seen[key] = at, text
        grouped[src, tid].append((at, role, text, filename, pos))
    if not grouped and not args.codex:
        gaps["no_matching_messages"] += 1
    for (src, tid), rows in grouped.items():
        rows.sort(key=lambda row: row[0])
        yield tid, {"source": src, "platform": src, "archive": None}, rows, set(), Counter()
