#!/usr/bin/env python3
"""Prove the editing scripts on synthetic records: what scan.py counts and plan.py decides, the text surgery of
edit.py, and that an edit rolls back byte for byte. Reads no live file and never calls magpie; run it after
touching anything in scripts/ (exit status 0 when every check passes).

usage: selftest.py
"""
import datetime, json, os, shutil, subprocess, sys, tempfile
sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I may keep this folder off sys.path
import edit, plan, scan, why

S = os.path.dirname(os.path.abspath(__file__))
EOF = 'Post "https://chatgpt.com/backend-api/codex/responses": EOF'
fails, total = [], [0]


def check(name, ok, out=''):
    total[0] += 1
    if not ok:
        fails.append(name)
        print('FAIL  %s\n      %s' % (name, out.strip()[-600:]))


def dies(fn, *a):
    """true when fn(*a) aborts (sys.exit) instead of returning"""
    try:
        fn(*a)
    except SystemExit:
        return True
    return False


def run(*args):
    r = subprocess.run([sys.executable, '-I'] + list(args), capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def rec(second, fields=None):
    """one gateway record a minute apart; `in` and `out` are Python keywords, so the fields come as a dict"""
    d = {'t': '2026-12-27T23:%02d:00+08:00' % second, 'agent': 'codex', 'model': 'gpt-test', 'status': 200,
         'in': 0, 'out': 0, 'cache_read': 0, 'route_id': 'r%d' % second}
    d.update(fields or {})
    return (json.dumps(d, ensure_ascii=False, separators=(',', ':')) + '\n').encode()


def log():
    """10 records: magpie counts 4 失败 and 1 重试后成功; line 10 is the debris of line 8's route"""
    return [
        rec(0, {'in': 100, 'out': 20}),
        rec(1, {'status': 502, 'err': EOF}),                                                     # 失败, nothing spent
        rec(2, {'status': 502, 'tries': 3, 'err': EOF}),                                          # gave up after 3 tries: still 失败
        rec(3, {'err': 'ChatGPT: connection lost mid-reply (unexpected EOF)', 'usage_unknown': True}),   # 失败, usage unknown
        rec(4, {'status': 499, 'err': 'the agent canceled the request'}),                          # not counted
        rec(5, {'kind': 'composer_predictions', 'in': 510, 'out': 56, 'cache_read': 167736,         # 失败 that carried usage
                'err': 'prediction: no {"suggestion"} in the model\'s answer, so Codex got none: hi'}),
        rec(6, {'in': 100, 'out': 20}),
        rec(7, {'tries': 2, 'retried_ms': 900, 'in': 100, 'out': 20, 'route_id': 'r8'}),           # 重试后成功
        rec(8, {'route_id': 'r9'}),
        rec(9, {'status': 502, 'handed_on': True, 'err': EOF, 'route_id': 'r8'}),                  # r8's failed first try
    ]


def counting():
    """every shape a record can have: what scan.py counts it as, what edit.py totals, what plan.py would do with it"""
    shapes = [
        ({'err': EOF, 'status': 502}, (1, 0), 'del'),
        ({'err': EOF, 'status': 502, 'tries': 3}, (1, 0), 'del'),
        ({'err': 'ChatGPT: connection lost mid-reply (unexpected EOF)', 'usage_unknown': True}, (1, 0), 'del'),
        ({'err': EOF, 'in': 5}, (1, 0), 'err'),
        ({'err': EOF, 'credits': 3}, (1, 0), 'err'),
        ({'err': EOF, 'status': 499}, (0, 0), None),
        ({'err': 'the agent canceled the request'}, (0, 0), None),
        ({'err': EOF, 'rejected': True}, (0, 0), None),
        ({'err': EOF, 'handed_on': True}, (0, 0), None),
        ({'err': 'fetching its list again failed', 'kind': 'model_list'}, (0, 0), None),
        ({'tries': 2}, (0, 1), 'tries'),
        ({'tries': 5}, (0, 1), 'tries'),
        ({'tries': 1}, (0, 0), None),
        ({}, (0, 0), None),
    ]
    for d, counted, action in shapes:
        line = json.dumps(d)
        got = (scan.is_error(d), scan.is_retry(d))
        act = plan.action_for(d) if action else None
        check('counted %d·%d, action %s: %s' % (counted + (action,) + (line,)),
              got == counted and act == action and edit.left([line]) == list(counted),
              'got %s, action %s, left %s' % (got, act, edit.left([line])))


def readings():
    table = {
        'ChatGPT: connection lost mid-reply (unexpected EOF)': 'link',
        'ChatGPT: connection lost mid-reply (codex websocket: the connection went silent (no pong))': 'link',
        EOF: 'link',
        'OpenAI: Post "https://chatgpt.com/backend-api/codex/images/edits": EOF': 'link',
        'write tcp 127.0.0.1:55384->127.0.0.1:7890: write: broken pipe': 'local proxy',
        'OpenAI: Post "https://chatgpt.com/backend-api/codex/images/edits": read tcp 127.0.0.1:55384->127.0.0.1:7890: '
        'read: connection reset by peer': 'local proxy',
        'ChatGPT: {"message":"Our servers are currently overloaded. Please try again later.","type":"service_unavailable_error"}': 'server',
        'StatusServiceRestart': 'server',
        'refused the WebSocket': 'server',
        'prediction: no {"suggestion"} in the model\'s answer, so Codex got none: hi': 'model format',
        'something never seen before': 'unknown',
    }
    for e, bucket in table.items():
        check('reads as %s: %s' % (bucket, e[:70]), why.cause({'err': e})[0] == bucket, why.cause({'err': e})[0])
    spent = {'in': 510, 'out': 56, 'cache_read': 167736}
    for name, ds, want in (
            ('nothing spent', [{'err': EOF}, {'err': EOF}], 'none, 0 token and no cost on every one'),
            ('usage on a failed try', [{'err': EOF}, dict(err=EOF, **spent)], '1 of 2 carry usage (in 510 · out 56 · cache_read 167736)'),
            ('usage_unknown', [{'err': EOF, 'usage_unknown': True}], '1 of 1 carry usage_unknown'),
            ('cost in dollars and credits', [{'err': EOF, 'cost_usd': 0.5, 'credits': 7}], '1 of 1 carry usage (in 0 · out 0 · cache_read 0 · $0.50 · 7 credits)')):
        line = why.usage(ds)
        check('usage line, %s' % name, want in line, line)


def surgery():
    """edit.py cuts one key out of a one-line JSON record and leaves every other byte alone"""
    enc = lambda d: json.dumps(d, separators=(',', ':')).encode()
    t = lambda n: '2026-12-27T23:00:%02d+08:00' % n
    full = [
        {'t': t(0), 'agent': 'codex', 'err': 'Post "x": EOF'},              # err last: the comma before it goes too
        {'err': 'boom', 't': t(1), 'agent': 'codex'},                       # err first: the comma after it goes too
        {'t': t(2), 'err': 'a \\', 'tries': 3, 'agent': 'codex'},           # a backslash at the end of the value
        {'t': t(3), 'agent': 'codex\u00e9', 'model': '中文', 'tries': 2},    # non-ASCII text, written as \u escapes
        {'t': t(4), 'err': 'x "tries": 9', 'tries': 2, 'agent': 'codex'},   # "tries": inside a string is not the key
    ]
    lines = [enc(d) for d in full]
    want = [enc({k: v for k, v in d.items() if k not in ('err', 'tries')}) for d in full]
    by_line = {i: {'action': 'tries' if i == 4 else 'err', 'sha16': edit.sha(l)[:16]} for i, l in enumerate(lines, 1)}
    kept, removed, ndel = edit.transform(lines, by_line)
    check('strip cuts err / tries out and every other byte stays', kept == want and removed == sum(map(len, lines)) - sum(map(len, want)) and ndel == 0,
          '%r' % kept)
    check('a line whose hash is not the planned one aborts', dies(edit.transform, lines, {1: dict(by_line[1], sha16='0' * 16)}))
    gone = [enc({'t': t(5), 'err': EOF}), enc({'t': t(6), 'err': EOF, 'in': 5})]
    check('del takes a failed line without usage', edit.transform(lines + gone[:1], {6: {'action': 'del'}})[:1] == (lines,))
    check('del refuses a line with tokens', dies(edit.transform, lines + gone, {6: {'action': 'del'}, 7: {'action': 'del'}}))
    check('del refuses a line that did not fail', dies(edit.transform, lines, {4: {'action': 'del'}}))
    check('a plan that names a line outside the log aborts', dies(edit.transform, lines, {6: {'action': 'del'}}))


def roundtrip():
    """plan.py -> edit.py dry / apply -> traffic appended -> rollback: the file comes back byte for byte"""
    T = tempfile.mkdtemp(prefix='magpie-selftest.')
    os.chmod(T, 0o700)
    try:
        base = log()
        path, targets, bak = [os.path.join(T, n) for n in ('usage.jsonl', 'targets.json', 'usage.jsonl.before-edit-1')]
        put = lambda p, ls: open(p, 'wb').write(b''.join(ls))
        get = lambda p: open(p, 'rb').read()
        left_of = lambda data: edit.left(data.split(b'\n')[:-1])
        put(path, base); put(bak, base)
        rc, out = run(S + '/plan.py', '--all', 'all', '--file', path, '--settings', os.path.join(T, 'no-settings.json'), '--out', targets)
        p = json.load(open(targets))
        check('plan.py: every marker of the period, debris included, each with its action',
              rc == 0 and [(x['line'], x['action']) for x in p] == [(2, 'del'), (3, 'del'), (4, 'del'), (6, 'err'), (8, 'tries'), (10, 'del')], out)
        check('plan.py: the hash of every planned line is in the plan', all(x['sha16'] == edit.sha(base[x['line'] - 1][:-1])[:16] for x in p))
        rc, out = run(S + '/edit.py', 'dry', '--file', path, targets)
        check('edit.py dry: counts and writes nothing',
              rc == 0 and get(path) == b''.join(base)
              and 'counted on the planned lines before the edit: 4 errors · 1 retries' in out      # the debris line (10) is not counted
              and 'remaining counted after the edit: 0 errors · 0 retries' in out, out)
        rc, out = run(S + '/edit.py', 'apply', '--file', path, targets)
        after = get(path)
        check('edit.py apply: 4 lines gone, 2 trimmed, nothing counted any more', rc == 0 and after.count(b'\n') == 6 and left_of(after) == [0, 0], out)
        appended = [rec(20, {'in': 7}), rec(21, {'status': 502, 'err': EOF})]
        put(path, [after] + appended)
        rc, out = run(S + '/edit.py', 'rollback', '--file', path, bak, targets)
        back = get(path)
        check('rollback: the planned lines are back and what was appended since stays',
              rc == 0 and back == b''.join(base + appended) and left_of(back) == [5, 1], out)
        put(path, base[:1] + base[3:])   # a log that lost lines in some other way
        other = get(path)
        rc, out = run(S + '/edit.py', 'rollback', '--file', path, bak, targets)
        check('rollback refuses a log that is not the edited backup plus appended lines, and leaves it alone', rc != 0 and get(path) == other, out)
        rc, out = run(S + '/plan.py', '99', '--file', path, '--out', targets)
        check('plan.py refuses a line that does not exist', rc != 0, out)
        rc, out = run(S + '/plan.py', '5', '--file', path, '--out', targets)   # line 5 of that file is a clean record
        check('plan.py refuses a line that is neither a failure nor a retry', rc != 0, out)
    finally:
        shutil.rmtree(T, ignore_errors=True)


def time_and_lines():
    a, b = scan.epoch('2026-12-27T22:23:16+08:00'), scan.epoch('2026-12-27T14:23:16+00:00')
    today = datetime.date.today().isoformat()
    check('scan.epoch: the offset is honoured, fractions added', a == b and abs(scan.epoch('2026-12-27T22:23:16.5+08:00') - a - 0.5) < 1e-6)
    check('scan.in_period: calendar days',
          scan.in_period(today + 'T00:00:05+00:00', 'today') and scan.in_period(today + 'T00:00:05+00:00', '7d')
          and scan.in_period('2020-01-01T00:00:00+00:00', 'all') and not scan.in_period('2020-01-01T00:00:00+00:00', '30d'))
    T = tempfile.mkdtemp(prefix='magpie-selftest.')
    os.chmod(T, 0o700)
    try:
        p = os.path.join(T, 'usage.jsonl')
        open(p, 'wb').write(b'{}')
        check('scan.load refuses a file without a final newline', dies(scan.load, p))
        open(p, 'wb').write(b'{}\r\n')
        check('scan.load refuses CR line endings', dies(scan.load, p))
    finally:
        shutil.rmtree(T, ignore_errors=True)


def main():
    counting(); readings(); surgery(); roundtrip(); time_and_lines()
    if fails:
        sys.exit('selftest FAILED: %d of %d checks (%s)' % (len(fails), total[0], '; '.join(fails)))
    print('selftest passed: %d checks; nothing live was read or written' % total[0])


if __name__ == '__main__':
    main()
