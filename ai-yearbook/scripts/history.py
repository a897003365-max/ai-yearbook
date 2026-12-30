"""Read local AI chat histories without modifying them. No network or external packages."""
import argparse
import json
import os
import platform as sys_platform
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

LOCAL_SOURCE_LABELS = {
    'codex': 'Codex',
    'claude-code': 'Claude Code',
    'antigravity': 'Antigravity',
    'gemini-cli': 'Gemini CLI',
    'cursor': 'Cursor',
}

PLATFORM_ALIASES = {
    'claude_code': 'claude-code',
    'claudecode': 'claude-code',
    'gemini_cli': 'gemini-cli',
    'geminicli': 'gemini-cli',
    'vscode-cursor': 'cursor',
}

EXCLUDE_ENV_VARS = (
    'CODEX_THREAD_ID',
    'CLAUDE_SESSION_ID',
    'ANTIGRAVITY_CONVERSATION_ID',
)

SKIP_PREFIXES = (
    'Automation:',
    '<heartbeat',
    '<codex_delegation',
    'STARWORK',
    '<turn_aborted',
    '<subagent',
    '<task_notification',
    '<task-notification',
    '<skill>',
    'The user just ended their realtime session',
    '<permissions instructions>',
    '<command-name>',
    '<local-command-stdout>',
    '<system-reminder>',
    '[plan review',
    '<BROWSER_HOST_FACTS',
)

SKIP_SPLIT_PREFIXES = (
    '# AGENTS.md instructions',
    '<environment_context>',
    '# Files mentioned by the user:',
)

SPLIT_RE = re.compile(
    r'## My request(?: for Codex)?:|</in-app-browser-context>|</environment_context>'
)


def normalize_platform(raw):
    slug = str(raw or '').strip().lower()
    slug = PLATFORM_ALIASES.get(slug, slug)
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,31}', slug):
        raise ValueError(f'无效的来源标识: {raw!r}')
    return slug


def default_cursor_home():
    system = sys_platform.system().lower()
    if system == 'windows':
        appdata = os.environ.get('APPDATA')
        base = Path(appdata) if appdata else Path.home() / 'AppData' / 'Roaming'
        return base / 'Cursor' / 'User'
    if system == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'Cursor' / 'User'
    xdg = os.environ.get('XDG_CONFIG_HOME')
    base = Path(xdg) if xdg else Path.home() / '.config'
    return base / 'Cursor' / 'User'


def resolve_source_homes(args):
    codex_home = args.codex_home or args.home or Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    claude_home = args.claude_home or Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
    antigravity_home = args.antigravity_home or Path(
        os.environ.get('ANTIGRAVITY_HOME') or Path.home() / '.gemini' / 'antigravity'
    )
    gemini_home = args.gemini_home or Path(os.environ.get('GEMINI_HOME') or Path.home() / '.gemini')
    cursor_home = args.cursor_home or default_cursor_home()
    return {
        'codex': codex_home.expanduser(),
        'claude-code': claude_home.expanduser(),
        'antigravity': antigravity_home.expanduser(),
        'gemini-cli': gemini_home.expanduser(),
        'cursor': cursor_home.expanduser(),
    }


def detect_source(source, home):
    if not home.exists():
        return False
    if source == 'codex':
        return bool(
            newest(home, 'state')
            or newest(home, 'thread_history')
            or (home / 'sessions').exists()
            or (home / 'archived_sessions').exists()
        )
    if source == 'claude-code':
        return (home / 'projects').exists()
    if source == 'antigravity':
        return (home / 'brain').exists()
    if source == 'gemini-cli':
        return (home / 'tmp').exists() or (home / 'history').exists()
    if source == 'cursor':
        return (home / 'globalStorage' / 'state.vscdb').exists() or (home / 'workspaceStorage').exists()
    return False


def list_sources(args):
    homes = resolve_source_homes(args)
    result = {}
    for source, label in LOCAL_SOURCE_LABELS.items():
        path = homes[source]
        result[source] = {
            'label': label,
            'path': str(path),
            'detected': detect_source(source, path),
        }
    return result


def parse_sources_arg(raw):
    text = (raw or 'auto').strip().lower()
    if text == 'auto':
        return list(LOCAL_SOURCE_LABELS.keys())
    selected = []
    for item in text.split(','):
        slug = normalize_platform(item)
        if slug not in LOCAL_SOURCE_LABELS:
            allowed = ', '.join(LOCAL_SOURCE_LABELS.keys())
            raise ValueError(f'未知的本地来源 {item!r}，可选: auto 或 {allowed}')
        if slug not in selected:
            selected.append(slug)
    if not selected:
        raise ValueError('未指定有效的本地来源')
    return selected


def timestamp(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000 if value > 10**11 else value)
    raw = str(value).strip()
    if raw.isdigit():
        num = int(raw)
        return datetime.fromtimestamp(num / 1000 if num > 10**11 else num)
    dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt


def in_range(value, year, until):
    try:
        dt = timestamp(value)
    except (ValueError, TypeError, OSError, OverflowError):
        return False
    return dt.year == year and dt.date() <= until


def db(path):
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)


def newest(home, prefix):
    versions = []
    for file in home.glob(prefix + '_*.sqlite'):
        version = file.stem[len(prefix) + 1:]
        if version.isdigit():
            versions.append((int(version), file))
    return max(versions)[1] if versions else None


def human_source(value):
    if isinstance(value, dict):
        return 'subagent' not in value and 'automation' not in value
    raw = str(value or '').lower()
    return raw != 'exec' and 'subagent' not in raw and 'automation' not in raw


def scrub(text):
    text = re.sub(r'(?i)(?:https?://|file://|/Users/|/home/|[a-z]:[\\/])\S+', '[地址]', text)
    text = re.sub(r'(?i)\b[\w.+-]+@[\w.-]+\.\w+', '[邮箱]', text)
    text = re.sub(
        r'(?i)(?:bearer\s+|(?:api[_-]?key|token|secret|password|密码|口令|验证码)\s*[=:：]\s*)\S+',
        '[凭据]',
        text,
    )
    text = re.sub(r'[A-Za-z0-9+/=_-]{24,}|\d{7,}', '[已隐藏]', text)
    return text.strip()


def clean(text):
    text = str(text or '').strip()
    if not text:
        return ''
    if text.startswith(SKIP_PREFIXES):
        return ''
    if text.startswith('<realtime_delegation>'):
        match = re.search(r'<input>(.*?)</input>', text, re.S)
        return scrub(match[1]) if match else ''
    text = SPLIT_RE.split(text)[-1].strip()
    if text.startswith(SKIP_SPLIT_PREFIXES):
        return ''
    return scrub(text)


def extract_text(content):
    """Extract plain text from string or list of structured content blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        kind = str(content.get('type') or '').lower()
        if kind in ('tool_result', 'tool_use', 'thinking', 'redacted_thinking', 'image', 'input_image'):
            return ''
        text = content.get('text')
        return text if isinstance(text, str) else ''
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                if block.strip():
                    parts.append(block)
            elif isinstance(block, dict):
                kind = str(block.get('type') or '').lower()
                if kind in ('tool_result', 'tool_use', 'thinking', 'redacted_thinking', 'image', 'input_image'):
                    continue
                if kind in ('', 'text', 'input_text', 'output_text'):
                    text = block.get('text')
                    if isinstance(text, str) and text.strip():
                        parts.append(text)
        return '\n'.join(parts)
    return ''


def primary_text(text):
    """Conservative corpus for frequency counts. Retain other material for review."""
    text = re.sub(r'```.*?```', '', text, flags=re.S)
    if len(text) > 1200 or re.search(
        r'\d\d:\d\d:\d\d|\d\d:\d\d\s+|^\s*(?:Role:|你是一位|你是一个|<|#|\{|请执行以下|转写|会议纪要)',
        text,
    ):
        return ''
    return '\n'.join(s for s in text.splitlines() if not s.lstrip().startswith(('>', '|', '[')))


def safe_int(value):
    try:
        num = int(value or 0)
        return num if num > 0 else 0
    except (ValueError, TypeError):
        return 0


def read_codex_index(home):
    path = newest(home, 'state')
    if not path:
        return {}
    with closing(db(path)) as conn:
        conn.row_factory = sqlite3.Row
        cols = {r[1] for r in conn.execute('pragma table_info(threads)')}
        fields = [
            k for k in ('id', 'source', 'created_at', 'updated_at', 'tokens_used', 'cwd', 'creator_account_id')
            if k in cols
        ]
        if 'id' not in fields:
            return {}
        return {r['id']: dict(r) for r in conn.execute('select ' + ','.join(fields) + ' from threads')}


def codex_sql_events(home, index, excluded, warnings):
    path = newest(home, 'thread_history')
    if not path:
        return
    with closing(db(path)) as conn:
        conn.execute('BEGIN')
        ids = (
            index.keys()
            if index
            else [
                r[0]
                for r in conn.execute("select distinct thread_id from thread_items where item_type='userMessage'")
            ]
        )
        for tid in ids:
            if tid in excluded:
                continue
            for time, key, kind, raw in conn.execute(
                "select created_at_ms,turn_id,item_type,item_json from thread_items "
                "where thread_id=? and item_type in ('userMessage','agentMessage') order by rollout_ordinal",
                (tid,),
            ):
                try:
                    v = json.loads(raw)
                    if kind == 'userMessage':
                        text = '\n'.join(c.get('text', '') for c in v['content'] if c.get('type') == 'text')
                        yield tid, key, time, 'user', text
                    elif v.get('phase') != 'commentary':
                        yield tid, key, time, 'assistant', v.get('text', '')
                except (KeyError, ValueError, TypeError, AttributeError):
                    warnings['Codex 数据库消息无法解析'] += 1


def codex_file_events(file, excluded, projects, warnings):
    tid = None
    key = None
    ordinal = 0
    with file.open('rb') as stream:
        for line in stream:
            if not any(
                x in line for x in (b'session_meta', b'task_started', b'turn_context', b'user_message', b'agent_message')
            ):
                continue
            try:
                event = json.loads(line)
                p = event['payload']
                kind = event.get('type')
                if kind == 'session_meta':
                    tid = p.get('id')
                    if not tid or tid in excluded or not human_source(p.get('source')):
                        return
                    if p.get('cwd'):
                        projects.setdefault(('codex', tid), p.get('cwd') or '')
                elif kind == 'turn_context' or (kind == 'event_msg' and p.get('type') == 'task_started'):
                    key = p.get('turn_id')
                elif tid and kind == 'event_msg' and p.get('type') in ('user_message', 'agent_message'):
                    if p.get('phase') == 'commentary':
                        continue
                    role = 'user' if p['type'] == 'user_message' else 'assistant'
                    if role == 'user':
                        ordinal += 1
                    yield tid, p.get('turn_id') or key or f'{tid}:{ordinal}', event['timestamp'], role, p.get('message', '')
            except (ValueError, KeyError, TypeError, AttributeError):
                warnings['Codex 历史文件部分记录无法解析'] += 1


def collect_codex(home, year, until, excluded, add, projects, warnings, sole_source=False):
    index = {}
    try:
        index = read_codex_index(home)
    except (OSError, sqlite3.Error, KeyError):
        warnings['Codex 会话索引不可用'] += 1

    local_excluded = set(excluded)
    local_excluded.update(k for k, r in index.items() if not human_source(r.get('source')))
    accounts = {r['creator_account_id'] for r in index.values() if r.get('creator_account_id')}
    if len(accounts) > 1:
        active = index.get(os.getenv('CODEX_THREAD_ID'), {}).get('creator_account_id')
        if not active:
            msg = 'Codex 索引包含多个账号，无法确认归属，已跳过 Codex。'
            if sole_source:
                raise ValueError('本地索引包含多个账号，无法确认归属。请使用限定本人范围的记录输入。')
            warnings[msg] += 1
            return {}, set()
        local_excluded.update(k for k, r in index.items() if r.get('creator_account_id') != active)
        warnings['Codex 已限定当前账号，归属不明的记录已跳过'] += 1

    for k, v in index.items():
        if v.get('cwd'):
            projects[('codex', k)] = v['cwd']

    covered = set()
    repeated = set()

    def add_codex(tid, key, time, role, text):
        if role == 'user' and tid not in local_excluded and text:
            covered.add(tid)
        prev_tid = add('codex', tid, key, time, role, text)
        if prev_tid and prev_tid != tid:
            repeated.update((tid, prev_tid))

    try:
        for event in codex_sql_events(home, index, local_excluded, warnings):
            add_codex(*event)
    except (sqlite3.Error, OSError):
        warnings['Codex 本地数据库未完整读取，尝试历史文件'] += 1

    skip = covered | local_excluded
    for path in (home / 'sessions', home / 'archived_sessions'):
        if not path.exists():
            continue
        for f in sorted(path.rglob('*.jsonl')):
            try:
                for event in codex_file_events(f, skip, projects, warnings):
                    add_codex(*event)
            except OSError:
                warnings['Codex 历史文件不可读'] += 1

    return index, repeated


def collect_claude_code(home, year, until, excluded, add, projects, warnings):
    root = home / 'projects'
    if not root.exists():
        return {}
    token_entries = defaultdict(dict)
    for file in sorted(root.rglob('*.jsonl')):
        parts = set(file.parts)
        if 'subagents' in parts or file.name.startswith('agent-'):
            continue
        active_key = {}
        ordinal = {}
        try:
            with file.open('r', encoding='utf-8', errors='replace') as stream:
                for i, line in enumerate(stream, 1):
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        warnings['Claude Code 部分记录无法解析'] += 1
                        continue
                    if not isinstance(obj, dict):
                        continue
                    if obj.get('isSidechain') or obj.get('isMeta'):
                        continue
                    tid = str(obj.get('sessionId') or file.stem)
                    if not tid or tid in excluded:
                        continue
                    cwd = obj.get('cwd')
                    if isinstance(cwd, str) and cwd:
                        projects.setdefault(('claude-code', tid), cwd)
                    kind = obj.get('type')
                    ts = obj.get('timestamp')
                    msg = obj.get('message') if isinstance(obj.get('message'), dict) else {}
                    if kind == 'user':
                        raw_text = extract_text(msg.get('content'))
                        if not raw_text.strip() or not ts:
                            continue
                        ordinal[tid] = ordinal.get(tid, 0) + 1
                        key = str(obj.get('uuid') or f'{tid}:{ordinal[tid]}')
                        if clean(raw_text):
                            active_key[tid] = key
                            add('claude-code', tid, key, ts, 'user', raw_text)
                    elif kind == 'assistant':
                        raw_text = extract_text(msg.get('content'))
                        if raw_text.strip() and tid in active_key and ts:
                            add('claude-code', tid, active_key[tid], ts, 'assistant', raw_text)
                        usage = msg.get('usage')
                        if isinstance(usage, dict) and ts and in_range(ts, year, until):
                            total = (
                                safe_int(usage.get('input_tokens'))
                                + safe_int(usage.get('output_tokens'))
                                + safe_int(usage.get('cache_creation_input_tokens'))
                                + safe_int(usage.get('cache_read_input_tokens'))
                            )
                            if total > 0:
                                msg_key = str(msg.get('id') or obj.get('uuid') or f'line:{i}')
                                prev = token_entries[tid].get(msg_key, 0)
                                if total > prev:
                                    token_entries[tid][msg_key] = total
        except OSError:
            warnings['Claude Code 历史文件不可读'] += 1
    return {tid: sum(vals.values()) for tid, vals in token_entries.items() if vals}


def collect_antigravity(home, year, until, excluded, add, projects, warnings):
    root = home / 'brain'
    if not root.exists():
        return {}
    token_entries = defaultdict(dict)
    for file in sorted(root.glob('*/.system_generated/logs/transcript.jsonl')):
        tid = file.parents[2].name
        if not tid or tid in excluded:
            continue
        active_key = None
        ordinal = 0
        try:
            with file.open('r', encoding='utf-8', errors='replace') as stream:
                for i, line in enumerate(stream, 1):
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        warnings['Antigravity 部分记录无法解析'] += 1
                        continue
                    if not isinstance(obj, dict):
                        continue
                    kind = obj.get('type')
                    ts = obj.get('created_at')
                    if kind == 'USER_INPUT':
                        src = obj.get('source')
                        if src not in (None, 'USER_EXPLICIT'):
                            continue
                        raw_text = extract_text(obj.get('content'))
                        if not raw_text.strip() or not ts:
                            continue
                        ordinal += 1
                        step = obj.get('step_index', ordinal)
                        key = f'{tid}:{step}'
                        if clean(raw_text):
                            active_key = key
                            add('antigravity', tid, key, ts, 'user', raw_text)
                    elif kind == 'PLANNER_RESPONSE':
                        raw_text = extract_text(obj.get('content'))
                        if raw_text.strip() and active_key and ts:
                            add('antigravity', tid, active_key, ts, 'assistant', raw_text)
                        if ts and in_range(ts, year, until):
                            total = (
                                safe_int(obj.get('input_tokens'))
                                + safe_int(obj.get('output_tokens'))
                                + safe_int(obj.get('cache_read_tokens'))
                            )
                            if total > 0:
                                step_key = str(obj.get('step_index', f'line:{i}'))
                                prev = token_entries[tid].get(step_key, 0)
                                if total > prev:
                                    token_entries[tid][step_key] = total
        except OSError:
            warnings['Antigravity 历史文件不可读'] += 1
    return {tid: sum(vals.values()) for tid, vals in token_entries.items() if vals}


def gemini_token_total(tokens_obj):
    if not isinstance(tokens_obj, dict):
        return 0
    total = safe_int(tokens_obj.get('total'))
    if total > 0:
        return total
    return (
        safe_int(tokens_obj.get('input'))
        + safe_int(tokens_obj.get('output'))
        + safe_int(tokens_obj.get('cached'))
        + safe_int(tokens_obj.get('thoughts'))
    )


def collect_gemini_cli(home, year, until, excluded, add, projects, warnings):
    roots = [home / 'tmp']
    if (home / 'history').exists():
        roots.append(home / 'history')
    token_entries = defaultdict(dict)
    seen_files = set()

    def process_message(tid, state, obj, idx, fallback_ts):
        kind = str(obj.get('type') or '').lower()
        ts = obj.get('timestamp') or fallback_ts
        if kind == 'user':
            raw_text = extract_text(obj.get('content'))
            if not raw_text.strip() or not ts:
                return
            state['ordinal'] += 1
            key = str(obj.get('id') or f"{tid}:{state['ordinal']}")
            if clean(raw_text):
                state['active_key'] = key
                add('gemini-cli', tid, key, ts, 'user', raw_text)
        elif kind in ('gemini', 'model', 'assistant'):
            raw_text = extract_text(obj.get('content'))
            if raw_text.strip() and state['active_key'] and ts:
                add('gemini-cli', tid, state['active_key'], ts, 'assistant', raw_text)
            if ts and in_range(ts, year, until):
                total = gemini_token_total(obj.get('tokens'))
                if total > 0:
                    msg_key = str(obj.get('id') or f'msg:{idx}')
                    prev = token_entries[tid].get(msg_key, 0)
                    if total > prev:
                        token_entries[tid][msg_key] = total

    for root in roots:
        if not root.exists():
            continue
        for pattern in ('chats/*.jsonl', 'chats/*.json'):
            for file in sorted(root.rglob(pattern)):
                resolved = file.resolve()
                if resolved in seen_files:
                    continue
                seen_files.add(resolved)
                project_hint = file.parent.parent.name if file.parent.name == 'chats' else ''
                try:
                    if file.suffix.lower() == '.jsonl':
                        tid = file.stem
                        fallback_ts = None
                        state = {'ordinal': 0, 'active_key': None}
                        with file.open('r', encoding='utf-8', errors='replace') as stream:
                            for i, line in enumerate(stream, 1):
                                if not line.strip():
                                    continue
                                try:
                                    obj = json.loads(line)
                                except ValueError:
                                    warnings['Gemini CLI 部分记录无法解析'] += 1
                                    continue
                                if not isinstance(obj, dict):
                                    continue
                                if 'sessionId' in obj and 'type' not in obj:
                                    tid = str(obj.get('sessionId') or tid)
                                    fallback_ts = obj.get('startTime') or fallback_ts
                                    proj = obj.get('projectHash') or project_hint
                                    if proj and tid not in excluded:
                                        projects.setdefault(('gemini-cli', tid), str(proj))
                                    continue
                                if '$set' in obj and 'type' not in obj:
                                    continue
                                if tid in excluded:
                                    continue
                                if project_hint:
                                    projects.setdefault(('gemini-cli', tid), project_hint)
                                process_message(tid, state, obj, i, fallback_ts)
                    else:
                        data = json.loads(file.read_text(encoding='utf-8', errors='replace'))
                        if not isinstance(data, dict):
                            continue
                        tid = str(data.get('sessionId') or file.stem)
                        if not tid or tid in excluded:
                            continue
                        proj = data.get('projectHash') or project_hint
                        if proj:
                            projects.setdefault(('gemini-cli', tid), str(proj))
                        fallback_ts = data.get('startTime')
                        state = {'ordinal': 0, 'active_key': None}
                        for i, msg in enumerate(data.get('messages') or [], 1):
                            if isinstance(msg, dict):
                                process_message(tid, state, msg, i, fallback_ts)
                except (OSError, ValueError):
                    warnings['Gemini CLI 历史文件无法解析'] += 1
    return {tid: sum(vals.values()) for tid, vals in token_entries.items() if vals}


def cursor_bubble_tokens(bubble):
    tc = bubble.get('tokenCount')
    if not isinstance(tc, dict):
        return 0
    return safe_int(tc.get('inputTokens')) + safe_int(tc.get('outputTokens'))


def cursor_bubble_ts(bubble, fallback_ts):
    ts = bubble.get('createdAt')
    if ts:
        return ts
    timing = bubble.get('timingInfo')
    if isinstance(timing, dict) and timing.get('clientRpcSendTime'):
        return timing['clientRpcSendTime']
    return fallback_ts


def collect_cursor(home, year, until, excluded, add, projects, warnings):
    token_entries = defaultdict(dict)
    covered_composers = set()
    seen_threads = set()
    threads_with_tokens = set()

    global_db = home / 'globalStorage' / 'state.vscdb'
    if global_db.exists():
        try:
            with closing(db(global_db)) as conn:
                tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
                if 'cursorDiskKV' in tables:
                    rows = conn.execute(
                        "select key, value from cursorDiskKV where key like 'composerData:%'"
                    ).fetchall()
                    for key, raw_val in rows:
                        if not raw_val:
                            continue
                        try:
                            comp = json.loads(raw_val)
                        except (ValueError, TypeError):
                            warnings['Cursor 会话元数据无法解析'] += 1
                            continue
                        if not isinstance(comp, dict):
                            continue
                        cid = str(comp.get('composerId') or key.split(':', 1)[-1])
                        if not cid or cid in excluded:
                            continue
                        covered_composers.add(cid)
                        fallback_ts = comp.get('createdAt')
                        bubbles = []
                        headers = comp.get('fullConversationHeadersOnly')
                        if isinstance(headers, list) and headers:
                            bubble_map = {}
                            for bk, bv in conn.execute(
                                'select key, value from cursorDiskKV where key like ?',
                                (f'bubbleId:{cid}:%',),
                            ):
                                if not bv:
                                    continue
                                bid = bk.rsplit(':', 1)[-1]
                                try:
                                    bobj = json.loads(bv)
                                except (ValueError, TypeError):
                                    continue
                                if isinstance(bobj, dict):
                                    bubble_map[bid] = bobj
                            for h in headers:
                                if not isinstance(h, dict):
                                    continue
                                bid = str(h.get('bubbleId') or '')
                                if bid in bubble_map:
                                    bubbles.append((bid, bubble_map[bid]))
                        elif isinstance(comp.get('conversation'), list):
                            for idx, bobj in enumerate(comp['conversation'], 1):
                                if isinstance(bobj, dict):
                                    bid = str(bobj.get('bubbleId') or f'inline:{idx}')
                                    bubbles.append((bid, bobj))
                        active_key = None
                        ordinal = 0
                        for bid, bobj in bubbles:
                            btype = bobj.get('type')
                            ts = cursor_bubble_ts(bobj, fallback_ts)
                            if not ts:
                                continue
                            if btype == 1:
                                raw_text = bobj.get('text') or bobj.get('rawText') or ''
                                if not isinstance(raw_text, str) or not raw_text.strip():
                                    continue
                                ordinal += 1
                                turn_key = f'{cid}:{bid}'
                                if clean(raw_text):
                                    active_key = turn_key
                                    seen_threads.add(cid)
                                    add('cursor', cid, turn_key, ts, 'user', raw_text)
                            elif btype == 2:
                                raw_text = bobj.get('text') or ''
                                if isinstance(raw_text, str) and raw_text.strip() and active_key:
                                    add('cursor', cid, active_key, ts, 'assistant', raw_text)
                                if in_range(ts, year, until):
                                    tok = cursor_bubble_tokens(bobj)
                                    if tok > 0:
                                        threads_with_tokens.add(cid)
                                        token_entries[cid][bid] = max(token_entries[cid].get(bid, 0), tok)
        except (sqlite3.Error, OSError):
            warnings['Cursor 全局数据库无法读取'] += 1

    ws_root = home / 'workspaceStorage'
    if ws_root.exists():
        for ws_db in sorted(ws_root.glob('*/state.vscdb')):
            proj_name = ''
            ws_json = ws_db.parent / 'workspace.json'
            if ws_json.exists():
                try:
                    wobj = json.loads(ws_json.read_text(encoding='utf-8', errors='replace'))
                    if isinstance(wobj, dict) and wobj.get('folder'):
                        proj_name = str(wobj['folder'])
                except (OSError, ValueError):
                    pass
            try:
                with closing(db(ws_db)) as conn:
                    tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
                    if 'ItemTable' not in tables:
                        continue
                    for item_key in (
                        'workbench.panel.aichat.view.aichat.chatdata',
                        'composer.composerData',
                    ):
                        row = conn.execute('select value from ItemTable where key=?', (item_key,)).fetchone()
                        if not row or not row[0]:
                            continue
                        try:
                            payload = json.loads(row[0])
                        except (ValueError, TypeError):
                            warnings['Cursor 工作区记录无法解析'] += 1
                            continue
                        if not isinstance(payload, dict):
                            continue
                        if item_key == 'workbench.panel.aichat.view.aichat.chatdata':
                            tabs = payload.get('tabs') or []
                            for tab in tabs:
                                if not isinstance(tab, dict):
                                    continue
                                tid = str(tab.get('tabId') or '')
                                if not tid or tid in excluded or tid in covered_composers:
                                    continue
                                if proj_name:
                                    projects.setdefault(('cursor', tid), proj_name)
                                fallback_ts = tab.get('lastSendTime') or tab.get('timestamp')
                                active_key = None
                                for idx, bobj in enumerate(tab.get('bubbles') or [], 1):
                                    if not isinstance(bobj, dict):
                                        continue
                                    ts = cursor_bubble_ts(bobj, fallback_ts)
                                    if not ts:
                                        continue
                                    btype = str(bobj.get('type') or '').lower()
                                    bid = str(bobj.get('id') or f'chat:{idx}')
                                    if btype in ('user', '1'):
                                        raw_text = bobj.get('text') or bobj.get('rawText') or ''
                                        if isinstance(raw_text, str) and raw_text.strip() and clean(raw_text):
                                            active_key = f'{tid}:{bid}'
                                            seen_threads.add(tid)
                                            add('cursor', tid, active_key, ts, 'user', raw_text)
                                    elif btype in ('ai', 'assistant', '2') and active_key:
                                        raw_text = bobj.get('text') or ''
                                        if isinstance(raw_text, str) and raw_text.strip():
                                            add('cursor', tid, active_key, ts, 'assistant', raw_text)
                        else:
                            for comp in payload.get('allComposers') or []:
                                if not isinstance(comp, dict):
                                    continue
                                cid = str(comp.get('composerId') or '')
                                if not cid or cid in excluded or cid in covered_composers:
                                    continue
                                if proj_name:
                                    projects.setdefault(('cursor', cid), proj_name)
                                fallback_ts = comp.get('createdAt') or comp.get('lastUpdatedAt')
                                active_key = None
                                for idx, bobj in enumerate(comp.get('conversation') or [], 1):
                                    if not isinstance(bobj, dict):
                                        continue
                                    ts = cursor_bubble_ts(bobj, fallback_ts)
                                    if not ts:
                                        continue
                                    btype = bobj.get('type')
                                    bid = str(bobj.get('bubbleId') or f'comp:{idx}')
                                    if btype == 1:
                                        raw_text = bobj.get('text') or bobj.get('rawText') or ''
                                        if isinstance(raw_text, str) and raw_text.strip() and clean(raw_text):
                                            active_key = f'{cid}:{bid}'
                                            seen_threads.add(cid)
                                            add('cursor', cid, active_key, ts, 'user', raw_text)
                                    elif btype == 2 and active_key:
                                        raw_text = bobj.get('text') or ''
                                        if isinstance(raw_text, str) and raw_text.strip():
                                            add('cursor', cid, active_key, ts, 'assistant', raw_text)
            except (sqlite3.Error, OSError):
                warnings['Cursor 工作区数据库无法读取'] += 1

    tokens_by_thread = {tid: sum(vals.values()) for tid, vals in token_entries.items() if vals}
    missing_token_threads = seen_threads - threads_with_tokens
    return tokens_by_thread, missing_token_threads


def read_inputs(file, warnings):
    with file.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
                if not isinstance(r, dict):
                    raise ValueError
                platform = normalize_platform(r.get('source') or 'custom')
                if not r.get('thread') or not r.get('turn'):
                    raise ValueError
                if not isinstance(r.get('user'), str) or not isinstance(r.get('reply', ''), str):
                    raise ValueError
                timestamp(r['time'])
                project = r.get('project') if isinstance(r.get('project'), str) else ''
                tokens = safe_int(r.get('tokens'))
                yield platform, str(r['thread']), str(r['turn']), r['time'], r['user'], r.get('reply', ''), project, tokens
            except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
                warnings['补充记录格式错误'] += 1


def collect(args):
    today = date.today()
    year = args.year
    until = min(today, date(year, 12, 31))
    if year > today.year:
        raise ValueError('指定年份尚未开始')

    homes = resolve_source_homes(args)
    selected_sources = [] if args.input_only else parse_sources_arg(args.sources)
    warnings = Counter()

    excluded = set(args.exclude)
    for var in EXCLUDE_ENV_VARS:
        val = os.getenv(var, '').strip()
        if val:
            excluded.add(val)

    projects = {}
    turns = {}
    replies = {}

    def add(platform, tid, key, time, role, text):
        if not key or tid in excluded or not text:
            return None
        try:
            moment = timestamp(time)
        except (ValueError, TypeError, OSError, OverflowError):
            warnings['缺少有效时间'] += 1
            return None
        token = (platform, key)
        if role == 'assistant':
            if token in turns and turns[token][1] == tid:
                replies[token] = scrub(text)
            return None
        cleaned = clean(text)
        if not cleaned:
            return None
        if token in turns:
            previous = turns[token]
            prev_tid = previous[1]
            if moment >= previous[0]:
                return prev_tid
            replies.pop(token, None)
            turns[token] = (moment, tid, cleaned)
            return prev_tid
        turns[token] = (moment, tid, cleaned)
        return None

    codex_index = {}
    codex_repeated = set()
    claude_tokens = {}
    antigravity_tokens = {}
    gemini_tokens = {}
    cursor_tokens = {}
    cursor_missing_tokens = set()
    input_tokens = defaultdict(int)

    sole_codex = selected_sources == ['codex']
    for src in selected_sources:
        home = homes[src]
        if not detect_source(src, home):
            continue
        if src == 'codex':
            codex_index, codex_repeated = collect_codex(
                home, year, until, excluded, add, projects, warnings, sole_source=sole_codex
            )
        elif src == 'claude-code':
            claude_tokens = collect_claude_code(home, year, until, excluded, add, projects, warnings)
        elif src == 'antigravity':
            antigravity_tokens = collect_antigravity(home, year, until, excluded, add, projects, warnings)
        elif src == 'gemini-cli':
            gemini_tokens = collect_gemini_cli(home, year, until, excluded, add, projects, warnings)
        elif src == 'cursor':
            cursor_tokens, cursor_missing_tokens = collect_cursor(home, year, until, excluded, add, projects, warnings)

    for file in args.input:
        for platform, tid, key, time, user, reply, project, tok in read_inputs(file, warnings):
            if project:
                projects.setdefault((platform, tid), project)
            add(platform, tid, key, time, 'user', user)
            if reply and (platform, key) not in replies:
                add(platform, tid, key, time, 'assistant', reply)
            if tok > 0 and in_range(time, year, until):
                input_tokens[(platform, tid, key)] = max(input_tokens[(platform, tid, key)], tok)

    events = sorted(
        (dt, src, tid, key, text)
        for (src, key), (dt, tid, text) in turns.items()
        if dt.year == year and dt.date() <= until
    )
    if not events:
        raise ValueError(
            '未发现指定年份的可读对话。可使用 --list-sources 检查本地来源，或通过 --input 提供逐轮 JSONL。'
            + str(dict(warnings))
        )

    rows = []
    project_ids = {}
    thread_ids = {}
    catalog = {}
    kept_threads = defaultdict(set)
    kept_turn_keys = set()

    for dt, src, tid, key, text in events:
        kept_threads[src].add(tid)
        kept_turn_keys.add((src, tid, key))
        folder = projects.get((src, tid), '')
        proj = project_ids.setdefault(folder, 'P' + str(len(project_ids) + 1)) if folder else ''
        alias = thread_ids.setdefault((src, tid), 'T' + str(len(thread_ids) + 1))
        record = {
            'ref': 'R' + str(len(rows) + 1),
            'time': dt.isoformat(timespec='seconds'),
            'thread': alias,
            'platform': src,
            'project': proj,
            'user': text,
            'reply': replies.get((src, key), ''),
        }
        rows.append(record)
        overview = catalog.setdefault(
            alias,
            {
                'project': proj,
                'source': src,
                'first': record['ref'],
                'date': str(dt.date()),
                'sample': text[:72],
                'count': 0,
            },
        )
        overview.update(last=record['ref'], end=str(dt.date()), count=overview['count'] + 1)

    tokens_by_source = {}
    skipped = 0

    if 'codex' in kept_threads:
        codex_total = 0
        for tid in kept_threads['codex']:
            row = codex_index.get(tid, {})
            try:
                eligible = (
                    timestamp(row['created_at']).year == year
                    and timestamp(row['updated_at']).year == year
                    and tid not in codex_repeated
                    and int(row['tokens_used']) > 0
                )
            except (KeyError, ValueError, TypeError, OverflowError, OSError):
                eligible = False
            if eligible:
                codex_total += int(row['tokens_used'])
            else:
                skipped += 1
        if codex_total > 0:
            tokens_by_source['codex'] = codex_total

    for src, tok_map in (
        ('claude-code', claude_tokens),
        ('antigravity', antigravity_tokens),
        ('gemini-cli', gemini_tokens),
        ('cursor', cursor_tokens),
    ):
        if src not in kept_threads:
            continue
        subtotal = 0
        for tid in kept_threads[src]:
            val = tok_map.get(tid, 0)
            if val > 0:
                subtotal += val
            elif src == 'cursor' and tid in cursor_missing_tokens:
                skipped += 1
        if subtotal > 0:
            tokens_by_source[src] = subtotal

    for (src, tid, key), tok in input_tokens.items():
        if (src, tid, key) in kept_turn_keys and tok > 0:
            tokens_by_source[src] = tokens_by_source.get(src, 0) + tok

    counts = dict(Counter(r['platform'] for r in rows))
    sessions_by_source = {src: len(tids) for src, tids in sorted(kept_threads.items())}
    sources_present = sorted(counts.keys())
    total_tokens = sum(tokens_by_source.values()) or None

    details = {
        'year': year,
        'until': str(until),
        'localStart': str(events[0][0].date()),
        'localEnd': str(events[-1][0].date()),
        'counts': counts,
        'sessions': len(catalog),
        'sessionsBySource': sessions_by_source,
        'sources': sources_present,
        'gpt': sessions_by_source.get('chatgpt') or None,
        'tokens': total_tokens,
        'tokensBySource': tokens_by_source,
        'tokenSkipped': skipped,
        'warnings': dict(warnings),
    }

    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)

    def write(name, lines):
        with (args.out / name).open('x', encoding='utf8') as f:
            for item in lines:
                f.write(json.dumps(item, ensure_ascii=False) + '\n')

    write('events.jsonl', rows)
    write('catalog.jsonl', ({'thread': alias, **info} for alias, info in catalog.items()))
    write('coverage.json', [details])
    print(json.dumps(details, ensure_ascii=False))


def build_parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--year', type=int, default=date.today().year)
    cli.add_argument('--out', type=Path)
    cli.add_argument(
        '--sources',
        default='auto',
        help='auto 或逗号分隔的来源: codex,claude-code,antigravity,gemini-cli,cursor',
    )
    cli.add_argument('--list-sources', action='store_true', help='仅探测本地存在的来源目录，不读取聊天内容')
    cli.add_argument('--home', type=Path, default=None, help='兼容旧参数的 Codex 目录覆盖')
    cli.add_argument('--codex-home', type=Path, default=None)
    cli.add_argument('--claude-home', type=Path, default=None)
    cli.add_argument('--antigravity-home', type=Path, default=None)
    cli.add_argument('--gemini-home', type=Path, default=None)
    cli.add_argument('--cursor-home', type=Path, default=None)
    cli.add_argument('--exclude', action='append', default=[])
    cli.add_argument('--input', type=Path, action='append', default=[])
    cli.add_argument('--input-only', action='store_true')
    return cli


if __name__ == '__main__':
    parser = build_parser()
    parsed = parser.parse_args()
    try:
        if parsed.list_sources:
            print(json.dumps(list_sources(parsed), ensure_ascii=False, indent=2))
            sys.exit(0)
        if not parsed.out:
            parser.error('必须指定 --out（或使用 --list-sources）')
        collect(parsed)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
