"""Compile evidence-backed notes into one self-contained HTML yearbook."""
import argparse
import json
import os
import re
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from history import primary_text

TEMPLATE = Path(__file__).resolve().parents[1] / 'assets/yearbook.html'
GAP = '现有对话不足以确认这一项。'

PLATFORM_NAMES = {
    'codex': 'Codex',
    'claude-code': 'Claude Code',
    'antigravity': 'Antigravity',
    'gemini-cli': 'Gemini CLI',
    'cursor': 'Cursor',
    'chatgpt': 'ChatGPT',
    'claude': 'Claude',
    'deepseek': 'DeepSeek',
    'opencode': 'OpenCode',
    'agent': 'AI 助手',
    'custom': '自定义记录',
}

PRIVACY_RE = re.compile(
    r'/Users/|/home/|[a-zA-Z]:[\\/]+Users[\\/]+|[\w.+-]+@[\w.-]+\.[\w]+|\d{11,}|(?:sk-|ghp_|sk_)[A-Za-z0-9_-]{16,}',
    re.IGNORECASE,
)


def display_name(slug):
    key = str(slug or '').strip().lower()
    return PLATFORM_NAMES.get(key, key.replace('-', ' ').replace('_', ' ').title() or 'AI')


def require(test, message):
    if not test:
        raise ValueError(message)


def empty_page(label):
    return dict(label=label, title='', text=[], aside='', refs=[])


def skeleton():
    return dict(
        name='我',
        latin='PERSONAL',
        assistantLabel='AI 吐槽',
        signature='年度回顾 · AI',
        scope='',
        omit=[],
        excludeWordsFrom=[],
        groups={},
        asides=[''] * 6,
        interests=[],
        intro='',
        taskNote='',
        thesis='',
        themes=[],
        moments=[],
        months=[dict(text='', aside='', refs=[]) for _ in range(12)],
        career=[empty_page(n) for n in ['工作全景', '代表实践', '方法变化', '时间取舍', '尚未解决']],
        life=[empty_page(n) for n in ['日常生活', '重要关系', '兴趣探索']],
        insights=[empty_page(n) for n in ['判断方式', '学习习惯', '协作方式', '容易忽略的事']],
        letter=[],
        letterRefs=[],
        afterword='',
    )


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sentences(value):
    if isinstance(value, str):
        value = [value]
    require(isinstance(value, list) and all(isinstance(x, str) for x in value), '正文需要纯文本或纯文本数组')
    return [x.strip() for x in value if x.strip()]


def write_new(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink()
            raise
    try:
        os.link(temp, path)
    except FileExistsError:
        temp.unlink()
        raise ValueError('目标已存在，请另选新文件名')
    except OSError:
        if path.exists():
            temp.unlink()
            raise ValueError('目标已存在，请另选新文件名')
        os.replace(temp, path)
        return
    temp.unlink()


def load(folder):
    meta = read_json(folder / 'coverage.json')
    with (folder / 'events.jsonl').open(encoding='utf8') as f:
        events = [json.loads(line) for line in f]
    require(len(events) == sum(meta['counts'].values()), '记录与覆盖清单不一致，请重新采集')
    return meta, events


def measurements(events):
    daily = Counter()
    hours = Counter()
    threads = Counter()
    short = Counter()
    for e in events:
        dt = datetime.fromisoformat(e['time'])
        daily[dt.strftime('%m%d')] += 1
        hours[dt.hour] += 1
        threads[e['thread']] += 1
        if 1 < len(e['user']) <= 10 and re.fullmatch(r'[\u4e00-\u9fff]+', e['user']):
            short[e['user']] += 1
    return daily, hours, threads, short


def build(meta, events, draft):
    year = meta['year']
    known = {e['thread'] for e in events} | {e['ref'] for e in events}
    omit = set(draft['omit'])
    notwords = set(draft['excludeWordsFrom'])
    require((omit | notwords) <= known, '排除清单含无效的会话或轮次编号')
    filtered = [e for e in events if e['ref'] not in omit and e['thread'] not in omit]
    require(filtered, '没有能归属到本人的记录')
    lookup = {e['ref']: e for e in filtered}
    sample = filtered
    daily, hours, threads, _ = measurements(sample)
    require(sum(daily.values()) == len(sample), '按日统计有误')

    def cited(refs, tag, minimum=1):
        require(
            isinstance(refs, list) and len(set(refs)) >= minimum and set(refs) <= lookup.keys(),
            f'{tag} 的引用不足、已排除或不存在',
        )
        return [lookup[x] for x in dict.fromkeys(refs)]

    def dates(evidence):
        return sorted({e['time'][:10] for e in evidence})

    # Every counted conversation is assigned to at most one subject.
    groups = []
    used = set()
    for label, keys in draft['groups'].items():
        require(isinstance(keys, list) and keys and set(keys) <= threads.keys(), f'分类 {label} 含无效会话')
        require(len(set(keys)) == len(keys) and not (set(keys) & used), f'分类 {label} 重复计数')
        used.update(keys)
        groups.append([label, sum(threads[k] for k in keys)])
    if threads.keys() - used and groups:
        groups.append(['未分类', sum(n for t, n in threads.items() if t not in used)])
    require(not groups or sum(g[1] for g in groups) == len(sample), '任务分组轮次不匹配')

    corpus = [primary_text(e['user']) for e in sample if e['thread'] not in notwords and e['ref'] not in notwords]
    stats = {
        'tasks': groups,
        'taskNote': sentences(draft['taskNote']),
        'thesis': draft['thesis'],
        'themes': [],
        'interests': [],
        'moments': [],
        'asides': draft['asides'],
        'intro': draft['intro'],
    }
    require(len(stats['asides']) == 6 and all(isinstance(x, str) for x in stats['asides']), '需按六页顺序提供吐槽，允许空字符串')
    for item in draft['themes']:
        evidence = cited(item['refs'], item['title'], 2)
        require(len(dates(evidence)) >= 2, f"重复主题 {item['title']} 需要跨日期依据")
        terms = []
        for word in dict.fromkeys(item['words']):
            require(
                1 < len(word) <= 14 and word not in ('我觉得', '内容', '视频', '然后', '就是', '帮我', '可以', '这个'),
                '替换缺乏区分度的关键词',
            )
            count = sum(t.casefold().count(word.casefold()) for t in corpus)
            require(count > 0, f'词频材料中未找到 {word}，请换词或留空')
            terms.append([word, count])
        stats['themes'].append([item['title'], terms, sentences(item['text'])])
    stats['wordNote'] = '按用户短消息中的实际出现次数统计，剔除已识别的长材料、引用和模板。'
    for item in draft['interests']:
        evidence = cited(item['refs'], item['label'])
        stats['interests'].append([item['label'], item['title'], ' · '.join(dates(evidence)[:3]), sentences(item['text'])])
    for item in draft['moments']:
        cited(item['refs'], item['title'])
        stats['moments'].append([item['value'], item['title'], sentences(item['text'])])
    for pos, key in enumerate(['interests', 'tasks', 'themes', 'moments'], 2):
        if not stats[key]:
            stats['asides'][pos] = ''
    if not stats['themes']:
        stats.update(thesis='现有记录不足以确认重复出现的思考主题。', wordNote='')

    platform_counts = Counter(e['platform'] for e in sample)
    platform_sessions = {p: len({e['thread'] for e in sample if e['platform'] == p}) for p in platform_counts}
    platforms_info = [
        {'id': p, 'name': display_name(p), 'turns': n, 'sessions': platform_sessions[p]}
        for p, n in platform_counts.most_common()
    ]
    source_label = (
        ' · '.join(p['name'] for p in platforms_info[:3]) + (' 等' if len(platforms_info) > 3 else '')
        if platforms_info
        else '年度对话记录'
    )
    sessions_total = len({e['thread'] for e in sample})
    tokens_by_source = meta.get('tokensBySource') or {}
    tokens_total = None if omit else meta.get('tokens')
    missing_platform_tokens = len(platforms_info) > 1 and any(
        p['id'] not in tokens_by_source for p in platforms_info
    )
    partial_tokens = bool(meta.get('tokenSkipped')) or missing_platform_tokens

    scale = [
        ['对话总轮次', f'{len(sample):,} 轮'],
        ['历史会话数', f'{sessions_total:,} 个'],
        ['已核实 Token 小计' if partial_tokens else '累计 Token', f'{tokens_total:,}' if tokens_total else '暂无记录'],
    ]
    if len(platforms_info) > 1:
        breakdown = ' · '.join(f"{p['name']} {p['turns']} 轮" for p in platforms_info)
        scale.append(['覆盖工具', breakdown])

    assistant_label = str(draft.get('assistantLabel') or 'AI 吐槽').strip() or 'AI 吐槽'
    signature = str(draft.get('signature') or '年度回顾 · AI').strip() or '年度回顾 · AI'

    report = {
        'name': draft['name'].strip() or '我',
        'latin': draft.get('latin', 'PERSONAL'),
        'assistantLabel': assistant_label,
        'signature': signature,
        'sourceLabel': source_label,
        'platforms': platforms_info,
        'sessions': sessions_total,
        'scale': scale,
        'year': year,
        'until': meta['until'],
        'since': min(e['time'][:10] for e in sample),
        'activity': dict(daily),
        'stats': stats,
        'peakHour': '、'.join(f'{h:02d}:00–{h+1:02d}:00' for h, n in sorted(hours.items()) if n == max(hours.values())),
        'gpt': len({e['thread'] for e in filtered if e['platform'] == 'chatgpt'}) or None,
        'tokens': tokens_total,
        'partialTokens': partial_tokens,
        'months': [],
        'basis': [],
        'isLocal': False,
    }

    notes = [f"覆盖来源：{source_label}，可见记录 {report['since']} 至 {max(e['time'][:10] for e in sample)}，按本地日期去重。"]
    if meta.get('tokenSkipped') and not omit:
        notes.append(f"有 {meta['tokenSkipped']} 个会话缺少可核实的年度用量或涉及分支，已跳过其 Token。")
    elif missing_platform_tokens and not omit and tokens_total:
        notes.append('部分来源缺少可核实的 Token 字段，当前仅展示已核实小计。')
    if omit:
        notes.append('已剔除归属不明的记录，无法重新拆分的 Token 留空。')
    if meta.get('warnings'):
        notes.append('部分资料读取受限。' + '、'.join(meta['warnings']) + '。')
    if draft.get('scope'):
        notes.append(draft['scope'])
    report['scope'] = ''.join(notes)

    require(len(draft['months']) == 12, '月份数组需要正好十二项')
    for m, item in enumerate(draft['months'], 1):
        if not item['text']:
            report['months'].append(['', ''])
            continue
        group = cited(item['refs'], f'{m}月')
        require(m <= int(meta['until'][5:7]) and any(int(e['time'][5:7]) == m for e in group), f'{m}月缺当月依据')
        report['months'].append([item['text'], item['aside']])

    for section, limit in [('career', 5), ('life', 3), ('insights', 4)]:
        entries = []
        captions = []
        for item in draft[section]:
            paragraphs = sentences(item['text'])
            if not paragraphs:
                continue
            evidence = cited(item['refs'], item['label'])
            when = dates(evidence)
            if section == 'insights':
                independent = [
                    e
                    for e in evidence
                    if not re.match(
                        r'^(?:自评|我的自我评价|我觉得自己|我认为自己|我给自己打|我希望自己|我感觉自己|我自认为)',
                        e['user'],
                    )
                ]
                require(
                    len({e['user'] for e in independent}) >= 2
                    and len(dates(independent)) >= 2
                    and len({e['thread'] for e in independent}) >= 2,
                    '请用不同会话中的可核实行为支持观察，移除主观自述和重复引用',
                )
                when = dates(independent)
            require(item['title'].strip() and item['label'].strip(), '请补充小节标题')
            captions.append('对话日期　' + ' · '.join(when[:4]) + (' 等' if len(when) > 4 else ''))
            entries.append([item['label'], item['title'], paragraphs, item['aside']])
        require(len(entries) <= limit, f'{section} 超出页面数')
        report[section] = entries or [['记录范围', '记录范围', [GAP], '']]
        report['basis'].append(captions or [''])

    report['letter'] = sentences(draft['letter'])
    cited(draft['letterRefs'], '来信')
    require(report['letter'], '请写完年度来信')
    report['afterword'] = draft['afterword']

    public_text = json.dumps({k: v for k, v in report.items() if k != 'tokens'}, ensure_ascii=False, allow_nan=False)
    require(not PRIVACY_RE.search(public_text), '请去除潜在的个人标识、路径或凭据')
    require(
        not re.search(
            r'自我评分|自评.{0,6}分|自我评价.{0,6}分|满意度评分|给自己打.{0,6}分|自称.{0,8}所以|用户认为自己|用户觉得自己',
            public_text,
        ),
        '删除主观自评和打分，仅保留可核实的事情',
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--init', action='store_true')
    mode.add_argument('--out', type=Path)
    mode.add_argument('--facts', action='store_true')
    args = parser.parse_args()
    meta, events = load(args.folder)
    path = args.folder / 'draft.json'
    if args.init or args.facts:
        if args.init:
            write_new(path, json.dumps(skeleton(), ensure_ascii=False, indent=2))
        omit = set(read_json(path)['omit'])
        sample = [e for e in events if e['ref'] not in omit and e['thread'] not in omit]
        days, hours, threads, short = measurements(sample)
        print(
            json.dumps(
                {
                    'turns': len(sample),
                    'days': len(days),
                    'platforms': dict(Counter(e['platform'] for e in sample)),
                    'peakDates': days.most_common(5),
                    'hours': hours,
                    'threads': threads.most_common(8),
                    'repeated': [(t, n) for t, n in short.most_common(12) if n > 1],
                },
                ensure_ascii=False,
            )
        )
        return
    report = build(meta, events, read_json(path))
    require(args.out.suffix.lower() == '.html', '输出文件需以 .html 结尾')
    tpl = TEMPLATE.read_text(encoding='utf8')
    require(tpl.count('__YEARBOOK_DATA__') == 1, '模板不完整')
    data = json.dumps(report, ensure_ascii=False, allow_nan=False)
    data = data.replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')
    write_new(args.out, tpl.replace('__YEARBOOK_DATA__', data))
    print('完成', args.out, '统计轮数', sum(report['activity'].values()))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as exc:
        sys.exit('未生成年报，请检查资料和 draft.json。' + str(exc))
