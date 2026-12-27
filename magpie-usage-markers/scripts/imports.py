#!/usr/bin/env python3
"""The failures of the CLI's second section (“not through magpie”) that come from ZCode, made plannable.

magpie reads ZCode's ~/.zcode/cli/db/db.sqlite and counts an assistant message whose data JSON has an "error" key
as one failure. Stripping that key, and nothing else, makes magpie skip the message: the message, its parts and
ZCode's own bookkeeping (model_usage, turn_usage) stay, tokens and cost do not change. Only ZCode is handled here;
the other agents' session files are off limits.

usage:
  imports.py plan [today|7d|30d|all] [--out zcode-targets.json] [--home DIR] [--db PATH]
        the ZCode rows the CLI's CSV counts as failures of that period, located in the database
  imports.py apply PLAN --backup ROWS.json [--db PATH]     strip "error" from every planned message; their rows go to ROWS.json first
  imports.py restore ROWS.json [--db PATH]                 put the saved rows back
  imports.py cache --plan PLAN | --rows ROWS.json [--home DIR] [--drop]
        show, or drop, magpie's import cache of those sessions: the file sha256("<db path>#<session id>").gob
        under ~/.cache/magpie/calls-v*/. magpie keeps a parse until the session's message count or newest
        time_updated changes, so after an in-place edit the cache has to go, or magpie goes on showing the old count.

--home DIR and --db PATH are for a rehearsal on copies (run.sh does that); by default the live ones are used.
"""
import glob, hashlib, json, os, sqlite3, subprocess, sys, time
sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I may keep this folder off sys.path
import scan

USAGE = ('usage:',
         '  imports.py plan [today|7d|30d|all] [--out zcode-targets.json] [--home DIR] [--db PATH]',
         '  imports.py apply PLAN --backup ROWS.json [--db PATH]',
         '  imports.py restore ROWS.json [--db PATH]',
         '  imports.py cache (--plan PLAN | --rows ROWS.json) [--home DIR] [--drop]')
OPTS = ('--out', '--backup', '--home', '--db', '--plan', '--rows')


def die(msg):
    sys.exit('ABORT: ' + msg)


def open_db(path):
    db = sqlite3.connect(path, timeout=15, isolation_level=None)  # ZCode may be writing: wait for it instead of failing
    db.execute('PRAGMA busy_timeout=15000')
    return db


def nums(x):
    if isinstance(x, dict):
        return sum(nums(v) for v in x.values())
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def dump(d):
    return json.dumps(d, ensure_ascii=False, separators=(',', ':'))


def stripped(d):
    return {k: v for k, v in d.items() if k != 'error'}


def write_rows(db, changes):
    """compare-and-swap every (id, new data, current data) in one transaction; anything short of all of them rolls back"""
    n = 0
    db.execute('BEGIN IMMEDIATE')
    try:
        for mid, new, cur in changes:
            n += db.execute('update message set data=? where id=? and data=?', (new, mid, cur)).rowcount
        if n != len(changes):
            raise RuntimeError
        db.execute('COMMIT')
    except BaseException:
        try:
            db.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        die('%d of %d rows matched; rolled back, nothing changed' % (n, len(changes)))
    for mid, new, _ in changes:
        if db.execute('select data from message where id=?', (mid,)).fetchone()[0] != new:
            die('post-write verification failed for %s' % mid)
    return n


def plan(period, out, home, db_path):
    db = open_db(db_path)
    targets, skipped = [], []
    for r in scan.import_errors(period, home):
        if r['agent'].lower() != 'zcode':
            skipped.append({k: r[k] for k in ('time', 'agent', 'session', 'error_message')})
            continue
        when = scan.epoch(r['time'])
        found = []
        for sid in ('sess_' + r['session'], 'session_' + r['session']):
            for mid, tc, tu, data in db.execute('select id, time_created, time_updated, data from message where session_id=?', (sid,)):
                d = json.loads(data)
                done = (d.get('time') or {}).get('completed') or (d.get('time') or {}).get('created')
                if d.get('role') == 'assistant' and 'error' in d and done and abs(done / 1000 - when) <= 1:
                    found.append((mid, sid, tc, tu, data, d))
        if len(found) != 1:
            die('CSV row %s: %d assistant messages with an error end at that second in session %s; cannot tell which one magpie counts'
                % (r['time'], len(found), r['session'][:8]))
        mid, sid, tc, tu, data, d = found[0]
        e = d['error']
        targets.append({
            'id': mid, 'session_id': sid, 'time_updated': tu, 'sha16': hashlib.sha256(data.encode()).hexdigest()[:16],
            'time': r['time'], 'model': d.get('modelId'), 'tokens': nums(d.get('tokens')), 'cost': nums(d.get('cost')),
            'error': ('%s: %s' % (e.get('name'), e.get('data', {}).get('message')) if isinstance(e, dict) else str(e))[:120],
        })
    json.dump({'db': os.path.abspath(db_path), 'period': period, 'made': time.strftime('%Y-%m-%dT%H:%M:%S'),
               'targets': targets, 'skipped': skipped}, open(out, 'w'), ensure_ascii=False, indent=1)
    print('%s: %d ZCode message(s) to strip for %s; %d row(s) of other agents left alone' % (out, len(targets), period, len(skipped)))
    print('%-25s  %-16s  %7s  %6s  %-14s  %s' % ('time', 'model', 'tokens', 'cost', 'message', 'error'))
    for t in targets:
        print('%-25s  %-16s  %7d  %6s  %-14s  %s' % (t['time'], t['model'], t['tokens'], t['cost'] or 0, t['id'][:14], scan.red(t['error'])[:80]))
    for s in skipped:
        print('left alone  %s  %-14s  %s' % (s['time'], s['agent'], scan.red(s['error_message'])[:80]))
    print('tokens and cost of the stripped messages stay in the totals; ZCode only loses the “已取消” marker on that reply')
    print('next: bash run.sh go OUT_DIR targets.json %s   (or add it as the last argument of check / apply)' % out)


def apply(plan_path, backup, db_path):
    targets = json.load(open(plan_path))['targets']
    if not targets:
        print('imports: the plan has no ZCode rows; nothing to strip')
        return
    if not backup:
        die('apply needs --backup ROWS.json: the rows go there before anything is changed')
    if os.path.exists(backup):
        die('%s already exists; an earlier backup is never overwritten' % backup)
    db = open_db(db_path)
    changes, rows = [], []
    for t in targets:
        row = db.execute('select session_id, time_created, time_updated, data from message where id=?', (t['id'],)).fetchone()
        if row is None:
            die('message %s is gone from %s' % (t['id'], db_path))
        sid, tc, tu, data = row
        if hashlib.sha256(data.encode()).hexdigest()[:16] != t['sha16']:
            die('message %s is not the row the plan was made for (it changed since imports.py plan ran)' % t['id'])
        d = json.loads(data)
        if d.get('role') != 'assistant' or 'error' not in d:
            die('message %s is not an assistant message with an error' % t['id'])
        if dump(d) != data:
            die('message %s: its data does not re-serialize byte for byte, so removing one key would rewrite it all; not touching it' % t['id'])
        changes.append((t['id'], dump(stripped(d)), data))
        rows.append({'id': t['id'], 'session_id': sid, 'time_created': tc, 'time_updated': tu, 'data': data})
    fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump({'db': os.path.abspath(db_path), 'table': 'message', 'taken': time.strftime('%Y-%m-%dT%H:%M:%S'), 'rows': rows},
                  f, ensure_ascii=False, indent=1)
    n = write_rows(db, changes)
    print('imports: stripped "error" from %d message(s) in %s; their original rows are in %s' % (n, db_path, backup))


def restore(backup, db_path):
    b = json.load(open(backup))
    if b.get('table') != 'message':
        die('%s is not a backup of message rows' % backup)
    db = open_db(db_path)
    changes = []
    for r in b['rows']:
        cur = db.execute('select data from message where id=?', (r['id'],)).fetchone()
        if cur is None:
            die('message %s is gone; cannot put its error back' % r['id'])
        if cur[0] == r['data']:
            continue
        if json.loads(cur[0]) != stripped(json.loads(r['data'])):
            die('message %s is no longer the stripped row; not touching it' % r['id'])
        changes.append((r['id'], r['data'], cur[0]))
    if not changes:
        print('imports: the %d row(s) of %s are already the original ones' % (len(b['rows']), backup))
        return
    n = write_rows(db, changes)
    print('imports: put the error back on %d message(s) in %s' % (n, db_path))


def cache(sessions, home, db_path, drop, live):
    if not sessions:
        print('no sessions to look up')
        return
    if drop and live and subprocess.run(['pgrep', '-x', 'magpie'], capture_output=True).returncode == 0:
        die('magpie is running: it may still hold the old parse and write it back. run.sh drops the cache inside its restart')
        die('magpie is running: it may still hold the old parse and write it back. run.sh drops the cache inside its restart')
    dirs = sorted(glob.glob(os.path.join(home, '.cache', 'magpie', 'calls-v*')))
    if not dirs:
        print('no import cache under %s' % home)
    for sid in sessions:
        h = hashlib.sha256(('%s#%s' % (os.path.normpath(db_path), sid)).encode()).hexdigest()
        for d in dirs:
            found = []
            for ext in ('.gob', '.rev'):
                p = os.path.join(d, h + ext)
                if os.path.exists(p):
                    st = os.stat(p)
                    if drop:
                        os.remove(p)
                    found.append('%s%s, %d bytes, %s%s' % (h[:12], ext, st.st_size,
                                                          time.strftime('%m-%d %H:%M', time.localtime(st.st_mtime)), ' dropped' if drop else ''))
            print('cache  %s  %s' % (sid[:13], ', '.join(found) or 'none'))
    if not drop:
        print('(the cache is what magpie parsed last time; drop it after an in-place edit of the database)')


def main():
    args = sys.argv[1:]
    usage = lambda: die('usage:\n' + '\n'.join(USAGE))
    if not args or args[0] not in ('plan', 'apply', 'restore', 'cache'):
        usage()
    mode, args = args[0], args[1:]
    opts, rest, drop = {}, [], False
    while args:
        a = args.pop(0)
        if a == '--drop':
            drop = True
        elif a in OPTS and args:
            opts[a] = args.pop(0)
        else:
            rest.append(a)
    home = os.path.abspath(opts['--home']) if opts.get('--home') else os.path.expanduser('~')
    db_path = os.path.abspath(opts.get('--db') or os.path.join(home, '.zcode', 'cli', 'db', 'db.sqlite'))

    if mode == 'plan':
        if len(rest) > 1 or (rest and rest[0] not in scan.PERIODS):
            usage()
        plan(rest[0] if rest else 'all', os.path.abspath(opts.get('--out') or 'zcode-targets.json'), home, db_path)
    elif mode == 'apply':
        if not rest:
            usage()
        apply(rest[0], opts.get('--backup'), db_path)
    elif mode == 'restore':
        if not rest:
            usage()
        restore(rest[0], db_path)
    else:
        src = opts.get('--plan') or opts.get('--rows')
        if not src or (opts.get('--plan') and opts.get('--rows')):
            usage()
        b = json.load(open(src))
        cache(sorted({t['session_id'] for t in (b['targets'] if 'targets' in b else b['rows'])}), home, db_path, drop,
              live=not opts.get('--home'))


if __name__ == '__main__':
    main()
