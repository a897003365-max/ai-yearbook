import importlib.util
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / 'annual-review' / 'scripts' / '_native.py'
spec = importlib.util.spec_from_file_location('_native', SCRIPT)
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)
TIME = '2026-01-01T00:01:00+08:00'


class NativeMessages(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'client'
        self.gaps = Counter()

    def write(self, relative, *entries):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('\n'.join(json.dumps(row) for row in entries), encoding='utf-8')
        return str(path)

    def read(self, platform):
        return list(native.messages(platform, self.root, self.gaps))

    def test_claude_filters_subagents_tools_and_automatic_prompts(self):
        prompt = dict(type='user', uuid='u', sessionId='s', timestamp=TIME, message={'content': '写一句'})
        answer = dict(type='assistant', timestamp=TIME, message={'content': [
            {'type': 'thinking', 'text': 'hidden'}, {'type': 'text', 'text': '正文'},
            {'type': 'tool_use', 'text': 'hidden'}]})
        path = self.write('projects/p/s.jsonl', dict(prompt, isMeta=True), dict(prompt, isSidechain=True),
                          dict(prompt, message={'content': '<task-notification>skip'}),
                          dict(prompt, message={'content': [{'type': 'tool_result', 'text': 'skip'}]}),
                          prompt, answer)
        self.write('projects/p/agent-01.jsonl', prompt)
        self.write('projects/p/s/subagents/a.jsonl', prompt)
        self.assertEqual(self.read('claude-code'), [
            ('s', TIME, 'user', '写一句', path, 5, 'u'), ('s', TIME, 'assistant', '正文', path, 6, None)])
        self.assertFalse(self.gaps)

    def test_gemini_json_and_jsonl_keep_real_positions(self):
        prompt = dict(type='user', id='u1', timestamp=TIME, content=[{'text': 'request'}])
        reply = dict(type='gemini', timestamp=TIME, content=[{'thought': True, 'text': 'omit'}, {'text': 'ok'}])
        log = self.write('tmp/p/chats/log.jsonl', {'sessionId': 'first'}, {'$set': {}}, prompt, reply)
        doc = self.write('history/p/chats/log.json', {'sessionId': 'second', 'messages': [prompt, reply]})
        self.write('tmp/p/scratch/other.jsonl', prompt)
        self.assertCountEqual(self.read('gemini-cli'), [
            ('first', TIME, 'user', 'request', log, 3, 'u1'), ('first', TIME, 'assistant', 'ok', log, 4, None),
            ('second', TIME, 'user', 'request', doc, 1, 'u1'), ('second', TIME, 'assistant', 'ok', doc, 2, None)])

    def test_pi_skips_bad_lines_but_keeps_later_records(self):
        entry = dict(type='message', timestamp=TIME, id='mid', message={'role': 'user', 'content': 'ok'})
        path = self.write('sessions/p/chat.jsonl', dict(type='session', id='session'), [],
                          dict(entry, timestamp=None), dict(entry, message={'role': 'toolResult', 'content': 'omit'}))
        with Path(path).open('ab') as stream:
            stream.write(b'\n{bad\n' + json.dumps(entry).encode())
        self.assertEqual(self.read('pi'), [('session', TIME, 'user', 'ok', path, 6, 'mid')])
        self.assertEqual(self.gaps, {'pi:invalid_record': 1, 'pi:missing_time': 1, 'pi:invalid_json': 1})

    def test_workbuddy_selects_human_queries(self):
        def ask(text):
            return dict(type='message', sessionId='s', role='user', timestamp=TIME, content=text)
        path = self.write('projects/p/log.jsonl', ask('<user_info>skip</user_info><user_query>Hi</user_query>extra'),
                          ask('<user_rules>skip</user_rules>hello'), ask('<task-notification>skip</task-notification>'))
        self.assertEqual(self.read('workbuddy'), [
            ('s', TIME, 'user', 'Hi', path, 1, None), ('s', TIME, 'user', 'hello', path, 2, None)])

    def test_kimi_only_committed_assistant_messages_in_human_turns(self):
        user = {'type': 'turn.prompt', 'input': 'hello', 'time': TIME}
        part = {'type': 'context.append_loop_event', 'event': {
            'type': 'content.part', 'part': {'type': 'text', 'text': 'partial'}}}
        answer = {'type': 'agent.message.appended', 'time': TIME, 'message': {'message': {
            'role': 'assistant', 'content': [{'type': 'think', 'text': 'skip'}, {'type': 'text', 'text': 'ok'}]}}}
        bot = dict(user, origin={'kind': 'agent'})
        path = self.write('sessions/p/t/a/main/wire.jsonl', answer, user, part, answer, bot, answer, user, part)
        self.write('sessions/p/t/a/child/wire.jsonl', user)
        self.assertEqual(self.read('kimi-code'), [
            ('t', TIME, 'user', 'hello', path, 2, None), ('t', TIME, 'assistant', 'ok', path, 4, None),
            ('t', TIME, 'user', 'hello', path, 7, None)])
        self.assertEqual(self.gaps, {'kimi-code:stream_only_parts': 1})

    def test_cline_uses_message_timestamps_and_document_position(self):
        doc = {'sessionId': 's', 'messages': [
            {'ts': 0, 'role': 'system', 'content': 'skip'},
            {'ts': 1_767_196_860_000, 'role': 'user', 'content': [{'type': 'input_text', 'text': 'test'}]}]}
        path = self.write('data/sessions/p/chat.messages.json', doc)
        self.write('data/sessions/p/index.json', doc)
        self.assertEqual(self.read('cline'), [('s', 1_767_196_860_000, 'user', 'test', path, 2, None)])

    def test_external_file_and_directory_links_are_ignored(self):
        real = Path(self.write('../outside/test.jsonl', dict(type='user', timestamp=TIME, message={'content': 'x'})))
        projects = self.root / 'projects'
        (projects / 'p').mkdir(parents=True)
        try:
            (projects / 'linked').symlink_to(real.parent, target_is_directory=True)
            (projects / 'p' / 'linked.jsonl').symlink_to(real)
        except OSError as exc:
            self.skipTest(f'Symlink creation unavailable: {exc}')
        self.assertEqual(self.read('claude-code'), [])
        self.assertEqual(self.gaps, {'claude-code:links': 2})


if __name__ == '__main__':
    unittest.main()
