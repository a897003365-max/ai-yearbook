"""Read native chat bodies only, beneath one explicitly selected client root."""
import json
import re


_PATHS = {
    'claude-code': ('projects/*/*.jsonl',),
    'gemini-cli': ('tmp/*/chats/*.jsonl', 'tmp/*/chats/*.json',
                   'history/*/chats/*.jsonl', 'history/*/chats/*.json'),
    'pi': ('sessions/*/*.jsonl',),
    'workbuddy': ('projects/*/*.jsonl',),
    'kimi-code': ('sessions/*/*/*/main/wire.jsonl',),
    'cline': ('data/sessions/*/*.messages.json', 'data/sessions/*/messages.json'),
}
FORMATS = tuple(_PATHS)

_CONTEXT = re.compile(
    r'<(user_info|system_reminder|system-reminder|conversation_summary|user_rules|rules|'
    r'agent_notification|task-notification|environment_details|context_summary|user_context)>'
    r'.*?</\1>', re.S)
_AUTO = ('Automation:', '<task-notification>', '<task_notification>', '<command-name>',
         '<local-command-stdout>', '<local-command-caveat>', '<system-reminder>', '<subagent')


def _files(folder, pattern, platform, gaps):
    # Check each directory before descent. Windows junctions can be non-symlinks.
    name, _, rest = pattern.partition('/')
    try:
        paths = sorted(folder.glob(name))
    except OSError:
        gaps[f'{platform}:unreadable'] += 1
        return
    for path in paths:
        if path.name == 'subagents' or (not rest and path.name.startswith('agent-')):
            continue
        try:
            if path.is_symlink() or path.resolve(strict=True) != path:
                gaps[f'{platform}:links'] += 1
            elif rest and path.is_dir():
                yield from _files(path, rest, platform, gaps)
            elif not rest and path.is_file():
                yield path
        except (OSError, RuntimeError):
            gaps[f'{platform}:unreadable'] += 1


def _lines(stream, platform, gaps):
    for n, line in enumerate(stream, 1):
        if not line.strip():
            continue
        try:
            yield n, json.loads(line)
        except ValueError:
            gaps[f'{platform}:invalid_json'] += 1


def _text(content):
    if isinstance(content, str):
        return content.strip()
    blocks = content if isinstance(content, list) else [content]
    return '\n'.join(
        block['text'] for block in blocks
        if isinstance(block, dict) and not block.get('thought')
        and block.get('type', 'text') in ('text', 'input_text', 'output_text')
        and isinstance(block.get('text'), str)
    ).strip()


def _identifier(value):
    return str(value) if type(value) in (str, int) and value != '' else None


def _obj(value):
    return value if isinstance(value, dict) else {}


def _read(platform, path, stream, gaps):
    tid = path.parent.name if path.name == 'messages.json' else path.stem
    if path.suffix.lower() == '.json':
        doc = json.load(stream)
        if not isinstance(doc, dict) or not isinstance(doc.get('messages'), list):
            gaps[f'{platform}:invalid_record'] += 1
            return
        tid = _identifier(doc.get('sessionId')) or tid
        rows = enumerate(doc['messages'], 1)
    else:
        rows = _lines(stream, platform, gaps)

    if platform == 'kimi-code':
        tid = path.parents[2].name
    human_turn = False
    automated = set()
    pending_parts = 0
    for n, row in rows:
        if not isinstance(row, dict):
            gaps[f'{platform}:invalid_record'] += 1
            continue
        kind = row.get('type')
        skip = row.get('isSidechain') or row.get('isMeta') or row.get('isCompactSummary')
        if skip and platform != 'kimi-code':
            continue
        ts = row.get('timestamp')
        mid = _identifier(row.get('id'))
        if platform in ('claude-code', 'gemini-cli', 'workbuddy'):
            tid = _identifier(row.get('sessionId')) or tid
        if platform == 'claude-code':
            if kind not in ('user', 'assistant'):
                continue
            role, body = kind, _obj(row.get('message'))
            if body.get('role', kind) != kind:
                continue
            mid = _identifier(row.get('uuid'))
        elif platform == 'gemini-cli':
            role, body = 'assistant' if kind in ('model', 'gemini') else kind, row
        elif platform == 'pi':
            if kind == 'session':
                tid = mid or tid
            if kind != 'message':
                continue
            body = _obj(row.get('message'))
            role = body.get('role')
        elif platform == 'workbuddy':
            if kind != 'message':
                continue
            role, body = row.get('role'), row
        elif platform == 'cline':
            ts = row.get('ts')
            role, body = row.get('role'), row
        elif platform == 'kimi-code':
            ts = row.get('time')
            if kind == 'turn.prompt':
                # Even an ignored prompt closes the previous human turn.
                human_turn = False
                if pending_parts:
                    gaps['kimi-code:stream_only_parts'] += pending_parts
                    pending_parts = 0
                origin = _obj(row.get('origin', {'kind': 'user'}))
                if skip or origin.get('kind') not in ('user', 'human'):
                    continue
                role, body = 'user', {'content': row.get('input')}
            elif skip or not human_turn:
                continue
            elif kind == 'agent.message.appended':
                body = _obj(_obj(row.get('message')).get('message'))
                if body.get('role') != 'assistant':
                    continue
                role = 'assistant'
            else:
                if kind == 'context.append_loop_event':
                    event = _obj(row.get('event'))
                    part = _obj(event.get('part'))
                    if event.get('type') == 'content.part' and part.get('type') == 'text' and not part.get('thought'):
                        pending_parts += 1
                continue
        if role not in ('user', 'assistant') or body.get('thought'):
            continue
        text = _text(body.get('content'))
        if platform == 'workbuddy' and role == 'user':
            text = _CONTEXT.sub('', text).strip()
            queries = re.findall(r'<user_query>(.*?)</user_query>', text, re.S)
            if queries:
                text = '\n'.join(queries).strip()
        if not text:
            continue
        if role == 'user':
            if text.startswith(_AUTO) or row.get('automated'):
                automated.add(tid)
                continue
            automated.discard(tid)
        elif tid in automated:
            continue
        if type(ts) not in (str, int, float) or ts == '':
            gaps[f'{platform}:missing_time'] += 1
            continue
        if platform == 'kimi-code':
            human_turn = True
            pending_parts = 0
        yield tid, ts, role, text, str(path), n, mid
    if pending_parts:
        gaps['kimi-code:stream_only_parts'] += pending_parts


def messages(platform, root, gaps):
    """Yield thread, original time, role, text, path, 1-based source position and ID."""
    root = root.resolve()
    for pattern in _PATHS[platform]:
        for path in _files(root, pattern, platform, gaps):
            try:
                with path.open('rb') as stream:
                    yield from _read(platform, path, stream, gaps)
            except OSError:
                gaps[f'{platform}:unreadable'] += 1
            except ValueError:
                gaps[f'{platform}:invalid_json'] += 1
