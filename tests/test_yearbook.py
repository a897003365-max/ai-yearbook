"""End-to-end tests for multi-platform ai-yearbook collector and builder."""
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'ai-yearbook' / 'scripts'
HISTORY = SCRIPTS / 'history.py'
BUILD = SCRIPTS / 'build.py'
YEAR = 2026


def run_script(script, *args):
    return subprocess.run(
        [sys.executable, '-B', str(script), *map(str, args)],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
    )


def create_codex_fixture(base: Path):
    home = base / 'codex'
    home.mkdir(parents=True)
    # state_1.sqlite
    state_db = home / 'state_1.sqlite'
    conn = sqlite3.connect(state_db)
    conn.execute(
        'CREATE TABLE threads (id TEXT PRIMARY KEY, source TEXT, created_at TEXT, updated_at TEXT, tokens_used INTEGER, cwd TEXT, creator_account_id TEXT)'
    )
    conn.execute(
        'INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?)',
        ('cx-1', 'vscode', '2026-02-10T10:00:00Z', '2026-02-10T10:15:00Z', 1000, '/proj/shared', 'acct-1'),
    )
    conn.execute(
        'INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?)',
        ('cx-sub', 'subagent', '2026-02-11T10:00:00Z', '2026-02-11T10:05:00Z', 9999, '/proj/shared', 'acct-1'),
    )
    conn.commit()
    conn.close()

    # thread_history_1.sqlite
    hist_db = home / 'thread_history_1.sqlite'
    conn = sqlite3.connect(hist_db)
    conn.execute(
        'CREATE TABLE thread_items (thread_id TEXT, rollout_ordinal INTEGER, created_at_ms INTEGER, turn_id TEXT, item_type TEXT, item_json TEXT)'
    )
    conn.execute(
        'INSERT INTO thread_items VALUES (?, ?, ?, ?, ?, ?)',
        (
            'cx-1',
            1,
            1770717600000,  # 2026-02-10T10:00:00Z
            'cx-turn-1',
            'userMessage',
            json.dumps({'content': [{'type': 'text', 'text': '帮我优化数据库索引和查询性能'}]}),
        ),
    )
    conn.execute(
        'INSERT INTO thread_items VALUES (?, ?, ?, ?, ?, ?)',
        (
            'cx-1',
            2,
            1770717660000,
            'cx-turn-1',
            'agentMessage',
            json.dumps({'text': '已建议添加联合索引并检查执行计划。'}),
        ),
    )
    conn.execute(
        'INSERT INTO thread_items VALUES (?, ?, ?, ?, ?, ?)',
        (
            'cx-sub',
            1,
            1770804000000,
            'cx-sub-turn',
            'userMessage',
            json.dumps({'content': [{'type': 'text', 'text': '子代理消息不应出现'}]}),
        ),
    )
    conn.commit()
    conn.close()

    # sessions/*.jsonl fallback thread not in sqlite
    sess_dir = home / 'sessions' / '2026' / '03'
    sess_dir.mkdir(parents=True)
    with (sess_dir / 'cx-2.jsonl').open('w', encoding='utf-8') as f:
        f.write(json.dumps({'type': 'session_meta', 'payload': {'id': 'cx-2', 'source': 'cli', 'cwd': '/proj/cli'}}) + '\n')
        f.write(
            json.dumps(
                {
                    'type': 'event_msg',
                    'timestamp': '2026-03-05T09:00:00Z',
                    'payload': {'type': 'user_message', 'turn_id': 'cx-turn-2', 'message': '整理一下命令行参数和索引脚本'},
                }
            )
            + '\n'
        )
        f.write(
            json.dumps(
                {
                    'type': 'event_msg',
                    'timestamp': '2026-03-05T09:01:00Z',
                    'payload': {'type': 'agent_message', 'turn_id': 'cx-turn-2', 'message': '已经给出参数整理方案。'},
                }
            )
            + '\n'
        )
    return home


def create_claude_fixture(base: Path):
    home = base / 'claude'
    proj = home / 'projects' / 'demo-app'
    sub = proj / 'subagents'
    sub.mkdir(parents=True)

    main_file = proj / 'cc-1.jsonl'
    lines = [
        {
            'type': 'user',
            'sessionId': 'cc-1',
            'uuid': 'cc-u-1',
            'timestamp': '2026-04-12T08:00:00Z',
            'cwd': '/proj/shared',
            'message': {'role': 'user', 'content': [{'type': 'text', 'text': '重构认证模块并排查索引瓶颈'}]},
        },
        {
            'type': 'user',
            'sessionId': 'cc-1',
            'uuid': 'cc-tool-only',
            'timestamp': '2026-04-12T08:01:00Z',
            'message': {'role': 'user', 'content': [{'type': 'tool_result', 'content': 'ok'}]},
        },
        {
            'type': 'user',
            'sessionId': 'cc-1',
            'uuid': 'cc-sidechain',
            'isSidechain': True,
            'timestamp': '2026-04-12T08:02:00Z',
            'message': {'role': 'user', 'content': 'sidechain 不应计入'},
        },
        {
            'type': 'assistant',
            'sessionId': 'cc-1',
            'uuid': 'cc-a-1a',
            'timestamp': '2026-04-12T08:03:00Z',
            'message': {
                'id': 'msg-dup-1',
                'role': 'assistant',
                'content': [{'type': 'text', 'text': '初稿'}],
                'usage': {'input_tokens': 100, 'output_tokens': 50, 'cache_creation_input_tokens': 20, 'cache_read_input_tokens': 30},
            },
        },
        # Duplicate message.id should be deduplicated (keep max = 200)
        {
            'type': 'assistant',
            'sessionId': 'cc-1',
            'uuid': 'cc-a-1b',
            'timestamp': '2026-04-12T08:03:05Z',
            'message': {
                'id': 'msg-dup-1',
                'role': 'assistant',
                'content': [{'type': 'text', 'text': '已完成认证模块拆分和单元测试说明。'}],
                'usage': {'input_tokens': 100, 'output_tokens': 50, 'cache_creation_input_tokens': 20, 'cache_read_input_tokens': 30},
            },
        },
    ]
    main_file.write_text('\n'.join(json.dumps(x, ensure_ascii=False) for x in lines) + '\n', encoding='utf-8')

    # Subagent file must be ignored
    (sub / 'agent-abc.jsonl').write_text(
        json.dumps(
            {
                'type': 'user',
                'sessionId': 'cc-sub',
                'uuid': 'cc-sub-u',
                'timestamp': '2026-04-12T09:00:00Z',
                'message': {'content': '子代理不应计入'},
            },
            ensure_ascii=False,
        )
        + '\n',
        encoding='utf-8',
    )
    return home


def create_antigravity_fixture(base: Path):
    home = base / 'antigravity'
    # Human conversation
    log_dir = home / 'brain' / 'ag-conv-1' / '.system_generated' / 'logs'
    log_dir.mkdir(parents=True)
    lines = [
        {
            'type': 'USER_INPUT',
            'source': 'USER_EXPLICIT',
            'step_index': 1,
            'created_at': '2026-05-20T06:00:00Z',
            'content': '设计一份跨平台迁移方案并核对数据库索引',
        },
        {
            'type': 'SYSTEM_MESSAGE',
            'source': 'SYSTEM',
            'step_index': 2,
            'created_at': '2026-05-20T06:00:05Z',
            'content': '系统消息不应计入',
        },
        {
            'type': 'PLANNER_RESPONSE',
            'source': 'MODEL',
            'step_index': 3,
            'created_at': '2026-05-20T06:00:30Z',
            'content': '已整理出跨平台迁移清单与验证步骤。',
            'input_tokens': 300,
            'output_tokens': 120,
            'cache_read_tokens': 80,
        },
    ]
    (log_dir / 'transcript.jsonl').write_text(
        '\n'.join(json.dumps(x, ensure_ascii=False) for x in lines) + '\n', encoding='utf-8'
    )

    # Subagent-only brain dir (no USER_EXPLICIT) -> tokens must NOT be counted
    sub_dir = home / 'brain' / 'ag-sub-only' / '.system_generated' / 'logs'
    sub_dir.mkdir(parents=True)
    sub_lines = [
        {
            'type': 'SYSTEM_MESSAGE',
            'source': 'SYSTEM',
            'step_index': 1,
            'created_at': '2026-05-21T06:00:00Z',
            'content': '内部消息',
        },
        {
            'type': 'PLANNER_RESPONSE',
            'source': 'MODEL',
            'step_index': 2,
            'created_at': '2026-05-21T06:00:10Z',
            'content': '子代理输出',
            'input_tokens': 5000,
            'output_tokens': 5000,
            'cache_read_tokens': 5000,
        },
    ]
    (sub_dir / 'transcript.jsonl').write_text(
        '\n'.join(json.dumps(x, ensure_ascii=False) for x in sub_lines) + '\n', encoding='utf-8'
    )
    return home


def create_gemini_fixture(base: Path):
    home = base / 'gemini'
    c1 = home / 'tmp' / 'proj1' / 'chats'
    c2 = home / 'tmp' / 'proj2' / 'chats'
    c1.mkdir(parents=True)
    c2.mkdir(parents=True)

    # Modern JSONL with $set patch lines
    jsonl_lines = [
        {'sessionId': 'gm-1', 'projectHash': 'hash-p1', 'startTime': '2026-06-01T07:00:00Z', 'lastUpdated': '2026-06-01T07:00:00Z'},
        {'id': 'gm-u-1', 'type': 'user', 'timestamp': '2026-06-01T07:00:00Z', 'content': '帮我分析静态站点构建性能'},
        {'$set': {'lastUpdated': '2026-06-01T07:00:05Z'}},
        {
            'id': 'gm-a-1',
            'type': 'gemini',
            'timestamp': '2026-06-01T07:00:10Z',
            'content': '主要耗时在图片压缩与重复打包。',
            'tokens': {'input': 100, 'output': 40, 'cached': 10, 'thoughts': 50},
        },
    ]
    (c1 / 'session-1.jsonl').write_text(
        '\n'.join(json.dumps(x, ensure_ascii=False) for x in jsonl_lines) + '\n', encoding='utf-8'
    )

    # Classic JSON format
    classic = {
        'sessionId': 'gm-2',
        'projectHash': 'hash-p2',
        'startTime': '2026-07-02T07:00:00Z',
        'messages': [
            {'id': 'gm-u-2', 'type': 'user', 'timestamp': '2026-07-02T07:00:00Z', 'content': '晚上做番茄炒蛋怎么控制火候'},
            {
                'id': 'gm-a-2',
                'type': 'gemini',
                'timestamp': '2026-07-02T07:00:15Z',
                'content': '先滑蛋盛出，再炒番茄出汁回锅。',
                'tokens': {'total': 150},
            },
        ],
    }
    (c2 / 'session-2.json').write_text(json.dumps(classic, ensure_ascii=False), encoding='utf-8')
    return home


def create_cursor_fixture(base: Path):
    home = base / 'cursor'
    gdir = home / 'globalStorage'
    gdir.mkdir(parents=True)
    gdb = gdir / 'state.vscdb'
    conn = sqlite3.connect(gdb)
    conn.execute('CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value TEXT)')
    comp = {
        'composerId': 'cur-1',
        'createdAt': 1785902400000,  # 2026-08-05T04:00:00Z
        'fullConversationHeadersOnly': [{'bubbleId': 'b1', 'type': 1}, {'bubbleId': 'b2', 'type': 2}],
    }
    conn.execute('INSERT INTO cursorDiskKV VALUES (?, ?)', ('composerData:cur-1', json.dumps(comp)))
    conn.execute(
        'INSERT INTO cursorDiskKV VALUES (?, ?)',
        ('bubbleId:cur-1:b1', json.dumps({'type': 1, 'text': '补全表格导出的边界测试', 'createdAt': '2026-08-05T04:00:00Z'})),
    )
    conn.execute(
        'INSERT INTO cursorDiskKV VALUES (?, ?)',
        (
            'bubbleId:cur-1:b2',
            json.dumps(
                {
                    'type': 2,
                    'text': '已补充空表与超大数字用例。',
                    'createdAt': '2026-08-05T04:00:20Z',
                    'tokenCount': {'inputTokens': 210, 'outputTokens': 90},
                }
            ),
        ),
    )
    conn.commit()
    conn.close()

    # Legacy workspaceStorage ItemTable
    wdir = home / 'workspaceStorage' / 'ws-1'
    wdir.mkdir(parents=True)
    (wdir / 'workspace.json').write_text(json.dumps({'folder': 'file:///proj/legacy'}), encoding='utf-8')
    wdb = wdir / 'state.vscdb'
    conn = sqlite3.connect(wdb)
    conn.execute('CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value TEXT)')
    chatdata = {
        'tabs': [
            {
                'tabId': 'cur-legacy-1',
                'lastSendTime': 1788580800000,  # 2026-09-05T04:00:00Z
                'bubbles': [
                    {'id': 'lb1', 'type': 'user', 'text': '把老项目依赖升级到兼容版本'},
                    {'id': 'lb2', 'type': 'ai', 'text': '已列出需升级的包与风险。'},
                ],
            }
        ]
    }
    conn.execute('INSERT INTO ItemTable VALUES (?, ?)', ('workbench.panel.aichat.view.aichat.chatdata', json.dumps(chatdata)))
    conn.commit()
    conn.close()
    return home


def create_custom_input(base: Path):
    file = base / 'custom.jsonl'
    rows = [
        {
            'source': 'deepseek',
            'thread': 'ds-1',
            'turn': 'ds-turn-1',
            'time': '2026-10-03T10:00:00+08:00',
            'user': '比较几种本地全文检索索引方案',
            'reply': '对比了 SQLite FTS5 与倒排索引方案。',
            'project': '/proj/search',
            'tokens': 400,
        },
        {
            'source': 'opencode',
            'thread': 'oc-1',
            'turn': 'oc-turn-1',
            'time': '2026-11-04T11:00:00+08:00',
            'user': '写一个检查重复文件的命令行工具',
            'reply': '已给出基于 SHA-256 分组的方法。',
        },
    ]
    file.write_text('\n'.join(json.dumps(x, ensure_ascii=False) for x in rows) + '\n', encoding='utf-8')
    return file


class YearbookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.codex = create_codex_fixture(self.base)
        self.claude = create_claude_fixture(self.base)
        self.antigravity = create_antigravity_fixture(self.base)
        self.gemini = create_gemini_fixture(self.base)
        self.cursor = create_cursor_fixture(self.base)
        self.custom = create_custom_input(self.base)

    def tearDown(self):
        self.tmp.cleanup()

    def _source_args(self):
        return [
            '--codex-home', self.codex,
            '--claude-home', self.claude,
            '--antigravity-home', self.antigravity,
            '--gemini-home', self.gemini,
            '--cursor-home', self.cursor,
        ]

    def test_list_sources(self):
        res = run_script(HISTORY, '--list-sources', *self._source_args())
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        for key in ('codex', 'claude-code', 'antigravity', 'gemini-cli', 'cursor'):
            self.assertIn(key, data)
            self.assertTrue(data[key]['detected'], f'{key} should be detected')

    def test_multi_platform_collect_and_build(self):
        run_dir = self.base / 'run'
        res = run_script(
            HISTORY,
            '--year', YEAR,
            '--sources', 'auto',
            '--input', self.custom,
            '--out', run_dir,
            *self._source_args(),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        cov = json.loads((run_dir / 'coverage.json').read_text(encoding='utf-8'))
        events = [json.loads(line) for line in (run_dir / 'events.jsonl').read_text(encoding='utf-8').splitlines()]

        # Expected counts across all 7 platforms
        self.assertEqual(
            cov['counts'],
            {
                'codex': 2,
                'claude-code': 1,
                'antigravity': 1,
                'gemini-cli': 2,
                'cursor': 2,
                'deepseek': 1,
                'opencode': 1,
            },
        )
        self.assertEqual(cov['sessions'], 10)
        # Expected tokens:
        # codex: 1000 (cx-1 only; cx-2 has no index entry -> skipped)
        # claude-code: 200 (deduplicated msg-dup-1)
        # antigravity: 500 (300+120+80; ag-sub-only excluded)
        # gemini-cli: 200 (100+40+10+50) + 150 = 350
        # cursor: 300 (210+90; cur-legacy-1 missing token -> skipped)
        # deepseek: 400
        self.assertEqual(
            cov['tokensBySource'],
            {
                'codex': 1000,
                'claude-code': 200,
                'antigravity': 500,
                'gemini-cli': 350,
                'cursor': 300,
                'deepseek': 400,
            },
        )
        self.assertEqual(cov['tokens'], 2750)
        self.assertEqual(cov['tokenSkipped'], 2)

        # Ensure subagent/sidechain/system messages were filtered out
        all_user_text = '\n'.join(e['user'] for e in events)
        for forbidden in ('子代理消息不应出现', 'sidechain 不应计入', '子代理不应计入', '系统消息不应计入'):
            self.assertNotIn(forbidden, all_user_text)

        # Ensure build --init & --facts count all platforms (not Codex-only)
        res = run_script(BUILD, run_dir, '--init')
        self.assertEqual(res.returncode, 0, res.stderr)
        init_facts = json.loads(res.stdout)
        self.assertEqual(init_facts['turns'], 10)
        self.assertEqual(init_facts['platforms']['claude-code'], 1)
        self.assertEqual(init_facts['platforms']['deepseek'], 1)

        draft = json.loads((run_dir / 'draft.json').read_text(encoding='utf-8'))
        by_ref = {e['ref']: e for e in events}
        feb_ref = next(e['ref'] for e in events if e['time'].startswith('2026-02'))
        apr_ref = next(e['ref'] for e in events if e['time'].startswith('2026-04'))
        may_ref = next(e['ref'] for e in events if e['time'].startswith('2026-05'))
        jul_ref = next(e['ref'] for e in events if e['time'].startswith('2026-07'))
        oct_ref = next(e['ref'] for e in events if e['time'].startswith('2026-10'))
        assert by_ref[feb_ref]['thread'] != by_ref[apr_ref]['thread']

        draft.update(
            name='测试者',
            latin='TEST',
            assistantLabel='年度观察吐槽',
            signature='年度回顾 · 多平台 AI',
            scope='本地合成数据测试。',
            groups={'工程研发': [by_ref[feb_ref]['thread'], by_ref[apr_ref]['thread']]},
            taskNote='示例分组用于验证多平台会话合并统计。',
            thesis='多个工具中都反复出现了索引与检索问题。',
            themes=[
                {
                    'title': '索引与检索优化',
                    'words': ['索引'],
                    'text': ['在不同工具里多次排查了查询与索引方案。'],
                    'refs': [feb_ref, may_ref, oct_ref],
                }
            ],
            interests=[
                {
                    'label': '家常做饭',
                    'title': '番茄炒蛋怎么控制火候？',
                    'text': ['在非工作话题中询问过火候顺序。'],
                    'refs': [jul_ref],
                }
            ],
            moments=[
                {
                    'value': '10 轮',
                    'title': '跨平台合成记录',
                    'text': '覆盖七个来源的合成样本。',
                    'refs': [feb_ref],
                }
            ],
            asides=['', '', '做饭和写代码一样讲究先后顺序。', '', '索引出现频率很高。', ''],
            letter=['测试者，这一年的记录跨了多个工具。', '从数据库索引到番茄炒蛋，都留在了时间线上。'],
            letterRefs=[feb_ref, jul_ref],
            afterword='先有可核实记录，再谈总结。',
        )
        draft['months'][1] = {'text': '讨论了数据库索引优化。', 'aside': '索引是老熟人。', 'refs': [feb_ref]}
        draft['months'][3] = {'text': '进行了认证模块重构。', 'aside': '', 'refs': [apr_ref]}
        draft['career'][0] = {
            'label': '跨端实践',
            'title': '多工具协作',
            'text': ['在不同工具中分别推进了数据库与认证模块任务。'],
            'aside': '',
            'refs': [feb_ref, apr_ref],
        }
        draft['insights'][0] = {
            'label': '持续排查',
            'title': '反复关注索引效率',
            'text': ['在二月与五月的不同会话里都提出了索引核对需求。'],
            'aside': '',
            'refs': [feb_ref, may_ref],
        }
        (run_dir / 'draft.json').write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding='utf-8')

        res = run_script(BUILD, run_dir, '--facts')
        self.assertEqual(res.returncode, 0, res.stderr)

        out_html = self.base / 'yearbook_2026.html'
        res = run_script(BUILD, run_dir, '--out', out_html)
        self.assertEqual(res.returncode, 0, res.stderr)
        html = out_html.read_text(encoding='utf-8')

        # Check no hardcoded Codex/ChatGPT UI labels remain
        stripped = re.sub(r'data:[a-zA-Z0-9/+.-]+;base64,[A-Za-z0-9+/=]+', '[BASE64]', html)
        for bad in ('ChatGPT 官方吐槽', 'Codex 对话总轮次', '年度回顾 · Codex', '轮 Codex 对话'):
            self.assertNotIn(bad, stripped)

        # Verify injected JSON payload
        m = re.search(r'const report=(\{.*?\});', html)
        self.assertIsNotNone(m)
        payload = json.loads(m.group(1))
        self.assertEqual(payload['assistantLabel'], '年度观察吐槽')
        self.assertEqual(payload['signature'], '年度回顾 · 多平台 AI')
        self.assertEqual(payload['sessions'], 10)
        self.assertEqual(payload['tokens'], 2750)
        self.assertTrue(payload['partialTokens'])
        scale_keys = [row[0] for row in payload['scale']]
        self.assertIn('覆盖工具', scale_keys)
        self.assertIn('对话总轮次', scale_keys)

        # Verify overwriting existing file is blocked
        res_dup = run_script(BUILD, run_dir, '--out', out_html)
        self.assertNotEqual(res_dup.returncode, 0)

        # Verify Windows path leak is rejected by build.py privacy check
        draft['scope'] = r'泄露测试 C:\Users\alice\secret.txt'
        (run_dir / 'draft.json').write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding='utf-8')
        bad_html = self.base / 'should_fail.html'
        res_leak = run_script(BUILD, run_dir, '--out', bad_html)
        self.assertNotEqual(res_leak.returncode, 0)
        self.assertIn('个人标识', res_leak.stderr)
        self.assertFalse(bad_html.exists())

    def test_input_only_and_default_labels(self):
        run_dir = self.base / 'run_input'
        res = run_script(HISTORY, '--year', YEAR, '--input', self.custom, '--input-only', '--out', run_dir)
        self.assertEqual(res.returncode, 0, res.stderr)
        cov = json.loads((run_dir / 'coverage.json').read_text(encoding='utf-8'))
        self.assertEqual(cov['counts'], {'deepseek': 1, 'opencode': 1})
        self.assertEqual(cov['tokens'], 400)

        res = run_script(BUILD, run_dir, '--init')
        self.assertEqual(res.returncode, 0, res.stderr)
        draft = json.loads((run_dir / 'draft.json').read_text(encoding='utf-8'))
        # Simulate legacy draft without assistantLabel/signature
        draft.pop('assistantLabel', None)
        draft.pop('signature', None)
        draft['letter'] = ['你好，这是仅使用外部导出的测试信。']
        draft['letterRefs'] = ['R1']
        (run_dir / 'draft.json').write_text(json.dumps(draft, ensure_ascii=False), encoding='utf-8')

        out_html = self.base / 'input_only.html'
        res = run_script(BUILD, run_dir, '--out', out_html)
        self.assertEqual(res.returncode, 0, res.stderr)
        html = out_html.read_text(encoding='utf-8')
        m = re.search(r'const report=(\{.*?\});', html)
        self.assertIsNotNone(m)
        payload = json.loads(m.group(1))
        self.assertEqual(payload['assistantLabel'], 'AI 吐槽')
        self.assertEqual(payload['signature'], '年度回顾 · AI')
        self.assertEqual(payload['sourceLabel'], 'DeepSeek · OpenCode')


if __name__ == '__main__':
    unittest.main()
