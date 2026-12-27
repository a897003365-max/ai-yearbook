"""Read local chat events without modifying them. No network or external packages."""
import argparse
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime
from pathlib import Path


def timestamp(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000 if value > 10**11 else value)
    dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt


def db(path):
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)


def newest(home, prefix):
    versions = []
    for file in home.glob(prefix + '_*.sqlite'):
        version = file.stem[len(prefix)+1:]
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
    text = re.sub(r'(?i)(?:bearer\s+|(?:api[_-]?key|token|secret|password|密码|口令|验证码)\s*[=:：]\s*)\S+', '[凭据]', text)
    text = re.sub(r'[A-Za-z0-9+/=_-]{24,}|\d{7,}', '[已隐藏]', text)
    return text.strip()


def clean(text):
    text = text.strip()
    if text.startswith(('Automation:', '<heartbeat', '<codex_delegation', 'STARWORK',
                        '<turn_aborted', '<subagent', '<task_notification', '<skill>',
                        'The user just ended their realtime session', '<permissions instructions>')):
        return ''
    if text.startswith('<realtime_delegation>'):
        match = re.search(r'<input>(.*?)</input>', text, re.S)
        return scrub(match[1]) if match else ''
    text = re.split(r'## My request(?: for Codex)?:|</in-app-browser-context>|</environment_context>', text)[-1]
    if text.startswith(('# AGENTS.md instructions', '<environment_context>', '# Files mentioned by the user:')):
        return ''
    return scrub(text)


def primary_text(text):
    """Conservative corpus for frequency counts. Retain other material for review."""
    text = re.sub(r'```.*?```', '', text, flags=re.S)
    if len(text) > 1200 or re.search(r'\d\d:\d\d:\d\d|\d\d:\d\d\s+|^\s*(?:Role:|你是一位|你是一个|<|#|\{|请执行以下|转写|会议纪要)', text):
        return ''
    return '\n'.join(s for s in text.splitlines() if not s.lstrip().startswith(('>', '|', '[')))


def read_index(home):
    path = newest(home, 'state')
    if not path:
        return {}
    with closing(db(path)) as conn:
        conn.row_factory = sqlite3.Row
        cols = {r[1] for r in conn.execute('pragma table_info(threads)')}
        fields = [k for k in ('id','source','created_at','updated_at','tokens_used','cwd','creator_account_id') if k in cols]
        return {r['id']:dict(r) for r in conn.execute('select '+','.join(fields)+' from threads')}


def sql_events(home, index, excluded, warnings):
    path = newest(home,'thread_history')
    if not path:
        return
    with closing(db(path)) as conn:
        conn.execute('BEGIN')
        ids = (index.keys() if index else [r[0] for r in conn.execute(
            "select distinct thread_id from thread_items where item_type='userMessage'")])
        for tid in ids:
            if tid in excluded:
                continue
            for time,key,kind,raw in conn.execute(
                "select created_at_ms,turn_id,item_type,item_json from thread_items "
                "where thread_id=? and item_type in ('userMessage','agentMessage') order by rollout_ordinal",(tid,)):
                try:
                    v = json.loads(raw)
                    if kind=='userMessage':
                        text='\n'.join(c.get('text','') for c in v['content'] if c.get('type')=='text')
                        yield tid,key,time,'user',text
                    elif v.get('phase')!='commentary':
                        yield tid,key,time,'assistant',v.get('text','')
                except (KeyError,ValueError,TypeError,AttributeError):
                    warnings['数据库消息无法解析']+=1


def file_events(file, excluded, projects, warnings):
    tid = None
    key = None
    ordinal = 0
    with file.open('rb') as stream:
        for line in stream:
            if not any(x in line for x in (b'session_meta',b'task_started',b'turn_context',b'user_message',b'agent_message')):
                continue
            try:
                event=json.loads(line)
                p=event['payload']
                kind=event.get('type')
                if kind=='session_meta':
                    tid=p.get('id')
                    if not tid or tid in excluded or not human_source(p.get('source')):
                        return
                    projects.setdefault(tid,p.get('cwd') or '')
                elif kind=='turn_context' or (kind=='event_msg' and p.get('type')=='task_started'):
                    key=p.get('turn_id')
                elif tid and kind=='event_msg' and p.get('type') in ('user_message','agent_message'):
                    if p.get('phase')=='commentary':
                        continue
                    role='user' if p['type']=='user_message' else 'assistant'
                    if role=='user':
                        ordinal+=1
                    yield tid,p.get('turn_id') or key or f'{tid}:{ordinal}',event['timestamp'],role,p.get('message','')
            except (ValueError,KeyError,TypeError,AttributeError):
                warnings['历史文件部分记录无法解析']+=1


def inputs(file, warnings):
    with file.open(encoding='utf-8-sig') as stream:
        for i,line in enumerate(stream,1):
            if not line.strip():
                continue
            try:
                r=json.loads(line)
                platform=r.get('source','codex')
                if platform not in ('codex','chatgpt','agent') or not r['thread'] or not r['turn']:
                    raise ValueError
                if not isinstance(r['user'],str) or not isinstance(r.get('reply',''),str):
                    raise ValueError
                timestamp(r['time'])
                yield platform,str(r['thread']),str(r['turn']),r['time'],r['user'],r.get('reply','')
            except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
                warnings['补充记录格式错误']+=1


def collect(args):
    today=date.today()
    year=args.year
    until=min(today,date(year,12,31))
    if year>today.year:
        raise ValueError('指定年份尚未开始')
    home=args.home.expanduser()
    warnings=Counter()
    index={}
    if not args.input_only:
        try:
            index=read_index(home)
        except (OSError,sqlite3.Error,KeyError):
            warnings['会话索引不可用']+=1
    excluded={k for k,r in index.items() if not human_source(r.get('source'))}
    excluded.update(args.exclude)
    excluded.add(os.getenv('CODEX_THREAD_ID',''))
    accounts={r['creator_account_id'] for r in index.values() if r.get('creator_account_id')}
    if len(accounts)>1:
        active=index.get(os.getenv('CODEX_THREAD_ID'),{}).get('creator_account_id')
        if not active:
            raise ValueError('本地索引包含多个账号，无法确认归属。请使用限定本人范围的记录输入。')
        excluded.update(k for k,r in index.items() if r.get('creator_account_id')!=active)
        warnings['已限定当前账号，归属不明的记录已跳过']+=1
    projects={k:v.get('cwd') or '' for k,v in index.items()}
    turns={}
    replies={}
    repeated=set()
    covered=set()
    def add(platform,tid,key,time,role,text):
        if not key or tid in excluded or not text:
            return
        try:
            moment=timestamp(time)
        except (ValueError,TypeError,OSError,OverflowError):
            warnings['缺少有效时间']+=1
            return
        token=(platform,key)
        if role=='assistant':
            if token in turns and turns[token][1]==tid:
                replies[token]=scrub(text)
            return
        text=clean(text)
        if not text:
            return
        if platform=='codex':
            covered.add(tid)
        if token in turns:
            previous=turns[token]
            if tid!=previous[1] and platform=='codex':
                repeated.update((tid,previous[1]))
            if moment>=previous[0]:
                return
            replies.pop(token,None)
        turns[token]=(moment,tid,text)
    if not args.input_only:
        try:
            for event in sql_events(home,index,excluded,warnings):
                add('codex',*event)
        except (sqlite3.Error,OSError) as exc:
            warnings['本地数据库未完整读取，尝试历史文件']+=1
        skip=covered|excluded
        for path in (home/'sessions',home/'archived_sessions'):
            for f in sorted(path.rglob('*.jsonl')):
                try:
                    for event in file_events(f,skip,projects,warnings):
                        add('codex',*event)
                except OSError:
                    warnings['历史文件不可读']+=1
    for file in args.input:
        for platform,tid,key,time,user,reply in inputs(file,warnings):
            add(platform,tid,key,time,'user',user)
            if reply and (platform,key) not in replies:
                add(platform,tid,key,time,'assistant',reply)
    events=sorted((dt,src,tid,key,text) for (src,key),(dt,tid,text) in turns.items() if dt.year==year and dt.date()<=until)
    if not events:
        raise ValueError('未发现指定年份的可读对话。可使用当前 Agent 的历史工具，按说明提供逐轮记录。'+str(dict(warnings)))
    rows=[]
    project_ids={}
    thread_ids={}
    catalog={}
    ids=set()
    for dt,src,tid,key,text in events:
        if src=='codex':
            ids.add(tid)
        folder=projects.get(tid,'')
        proj=project_ids.setdefault(folder,'P'+str(len(project_ids)+1)) if folder else ''
        alias=thread_ids.setdefault((src,tid),'T'+str(len(thread_ids)+1))
        record={'ref':'R'+str(len(rows)+1),'time':dt.isoformat(timespec='seconds'),'thread':alias,
                'platform':src,'project':proj,'user':text,'reply':replies.get((src,key),'')}
        rows.append(record)
        overview=catalog.setdefault(alias,{'project':proj,'source':src,'first':record['ref'],'date':str(dt.date()),'sample':text[:72],'count':0})
        overview.update(last=record['ref'],end=str(dt.date()),count=overview['count']+1)
    tokens=0
    skipped=0
    for tid in ids:
        row=index.get(tid,{})
        try:
            eligible=(timestamp(row['created_at']).year==year and timestamp(row['updated_at']).year==year
                      and tid not in repeated and int(row['tokens_used'])>0)
        except (KeyError,ValueError,TypeError,OverflowError,OSError):
            eligible=False
        if eligible:
            tokens+=int(row['tokens_used'])
        else:
            skipped+=1
    counts=Counter(r['platform'] for r in rows)
    details={'year':year,'until':str(until),'localStart':str(events[0][0].date()),
             'localEnd':str(events[-1][0].date()),'counts':counts,'sessions':len(catalog),
             'gpt':len({x['thread'] for x in rows if x['platform']=='chatgpt'}) or None,
             'tokens':tokens or None,'tokenSkipped':skipped,'warnings':warnings}
    args.out.mkdir(mode=0o700,parents=True,exist_ok=False)
    def write(name,lines):
        with (args.out/name).open('x',encoding='utf8') as f:
            for item in lines:
                f.write(json.dumps(item,ensure_ascii=False)+'\n')
    write('events.jsonl',rows)
    write('catalog.jsonl',({'thread':alias,**info} for alias,info in catalog.items()))
    write('coverage.json',[details])
    print(json.dumps(details,ensure_ascii=False))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--year',type=int,default=date.today().year)
    cli.add_argument('--home',type=Path,default=Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex'))
    cli.add_argument('--out',type=Path,required=True)
    cli.add_argument('--exclude',action='append',default=[])
    cli.add_argument('--input',type=Path,action='append',default=[])
    cli.add_argument('--input-only',action='store_true')
    try:
        collect(cli.parse_args())
    except (OSError,ValueError) as exc:
        sys.exit(str(exc))
