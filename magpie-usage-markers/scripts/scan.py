#!/usr/bin/env python3
"""List what magpie counts as “N 次失败” (errors) and “N 次重试后成功” (retries).

usage:
  scan.py [today|7d|30d|all]   counted records of a period with their line numbers (default: all)
  scan.py --drop [PERIOD]      prove it: drop one candidate line at a time in an isolated copy
                               and watch the CLI counters move (about 0.1 s per candidate)

Read-only. Reads ~/.config/magpie/usage.jsonl unless --file PATH is given.
Never prints the `host` field: it carries the account identifier.
For the live file it also lists what the second CLI section (not through magpie) counts as failures,
taken from the CSV: those rows have source=log and error=true.
"""
import calendar, collections, csv, datetime, io, json, os, re, shutil, subprocess, sys, tempfile

MAGPIE = '/Applications/magpie.app/Contents/MacOS/magpie'
LIVE = os.path.expanduser('~/.config/magpie/usage.jsonl')
PERIODS = ('today', '7d', '30d', 'all')
TOK = ('in', 'out', 'cache_read', 'cache_write', 'reasoning')
EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
TS = re.compile(r'^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d+))?([+-])(\d\d):?(\d\d)$')


def die(msg):
    sys.exit('ABORT: ' + msg)


def red(s):
    return EMAIL.sub('<acct>', str(s)).replace('\n', ' ')


def epoch(t):
    m = TS.match(t)
    if not m:
        die('cannot parse t=%r' % t)
    y, mo, d, h, mi, s, frac, sign, oh, om = m.groups()
    e = calendar.timegm((int(y), int(mo), int(d), int(h), int(mi), int(s), 0, 0, 0))
    if frac:
        e += int(frac[:6].ljust(6, '0')) / 1e6
    return e - (1 if sign == '+' else -1) * (int(oh) * 3600 + int(om) * 60)


def today():
    return datetime.date.today().isoformat()


def in_period(t, period):
    # today / 7d / 30d are calendar based: local midnight, and the midnight 6 or 29 days back
    day = t[:10]
    if period == 'today':
        return day == today()
    if period in ('7d', '30d'):
        start = datetime.date.today() - datetime.timedelta(days=int(period[:-1]) - 1)
        return day >= start.isoformat()
    return True


def hidden_since(settings):
    """清除用量 does not delete anything: it stores a timestamp and magpie ignores every record older than it."""
    try:
        marks = json.load(open(settings)).get('usageCleared') or []
    except (OSError, ValueError):
        return None
    ats = [m.get('at') for m in marks if isinstance(m, dict) and isinstance(m.get('at'), (int, float))]
    return max(ats) / 1000 if ats else None


def tokens(d):
    return sum(d.get(k) or 0 for k in TOK)


def is_error(d):
    # what magpie's “N 次失败” counts, verified line by line with --drop
    if not d.get('err'):
        return False
    if d.get('status') == 499 or 'canceled the request' in str(d['err']):
        return False  # the agent canceled the request
    if d.get('rejected'):
        return False  # magpie refused to send it (quota window used up)
    if d.get('handed_on'):
        return False  # a failed try that magpie retried itself
    return d.get('kind') != 'model_list'


def is_retry(d):
    return (d.get('tries') or 0) > 1 and not d.get('err')


def uncounted_class(d):
    if d.get('status') == 499 or 'canceled the request' in str(d.get('err')):
        return 'canceled 499'
    return 'rejected' if d.get('rejected') else 'handed_on' if d.get('handed_on') else 'model_list'


def cli_counts(home, period):
    """(errors, retries) of the two sections the CLI prints: through magpie, then “not through magpie” (imports)."""
    env = dict(os.environ, HOME=home)
    out = subprocess.run([MAGPIE, 'usage', period], env=env, stdin=subprocess.DEVNULL,
                         capture_output=True, text=True).stdout.split('\n')
    def pair(text):
        num = lambda word: (lambda m: int(m.group(1).replace(',', '')) if m else 0)(re.search(r'(\d[\d,]*) ' + word, text))
        return num(r'errors?\b'), num(r'answered on a retr\w+')
    imports = [i for i, l in enumerate(out) if l.startswith('not through magpie')]
    return pair(out[1]) + (pair(out[imports[0] + 2]) if imports else (0, 0))  # +2: title, totals, then the errors line


def import_errors(period, home=None):
    """CSV rows of the second CLI section (“not through magpie”, the agents' own requests) that count as failures."""
    env = dict(os.environ, HOME=home or os.path.expanduser('~'))
    out = subprocess.run([MAGPIE, 'usage', '--csv', period], env=env, stdin=subprocess.DEVNULL,
                         capture_output=True, text=True).stdout
    return [r for r in csv.DictReader(io.StringIO(out)) if r['source'] == 'log' and r['error'] == 'true']


def load(path):
    data = open(path, 'rb').read()
    if not data.endswith(b'\n') or b'\r' in data:
        die('unexpected line endings in ' + path)
    return data.split(b'\n')[:-1]


def drop_test(lines, settings, period, floor):
    iso = tempfile.mkdtemp(prefix='magpie-iso.')
    os.chmod(iso, 0o700)
    home = os.path.join(iso, 'home')
    cfg = os.path.join(home, '.config', 'magpie')
    os.makedirs(cfg)
    shutil.copy(settings, os.path.join(cfg, 'settings.json')) if os.path.exists(settings) else \
        open(os.path.join(cfg, 'settings.json'), 'w').write('{}')
    usage = os.path.join(cfg, 'usage.jsonl')
    write = lambda ls: open(usage, 'wb').write(b'\n'.join(ls) + b'\n')
    try:
        write(lines)
        base = cli_counts(home, period)
        print('baseline (%s): %d errors · %d retries' % ((period,) + base[:2]))
        for i, l in enumerate(lines, 1):
            d = json.loads(l)
            if not (d.get('err') or (d.get('tries') or 0) > 1):
                continue
            if floor is not None and epoch(d['t']) < floor:
                continue
            if not in_period(d['t'], period):
                continue
            write(lines[:i - 1] + lines[i:])
            c = cli_counts(home, period)
            what = ('COUNTED as 失败' if c[0] < base[0] else 'COUNTED as 重试后成功' if c[1] < base[1]
                    else 'not counted')
            print('  line %d  %s  status %s  tries %s  -> errors %d, retries %d: %s'
                  % (i, d['t'][5:19], d.get('status'), d.get('tries') or '-', c[0], c[1], what))
    finally:
        shutil.rmtree(iso, ignore_errors=True)


def main():
    args, rest, path, drop = sys.argv[1:], [], LIVE, False
    while args:
        a = args.pop(0)
        if a == '--drop':
            drop = True
        elif a == '--file':
            path = os.path.abspath(args.pop(0))
        else:
            rest.append(a)
    period = rest[0] if rest else 'all'
    if len(rest) > 1 or period not in PERIODS:
        die('usage: scan.py [today|7d|30d|all] [--drop] [--file PATH]')

    lines = load(path)
    recs = [(i, json.loads(l)) for i, l in enumerate(lines, 1)]
    settings = os.path.join(os.path.dirname(path), 'settings.json')
    floor = hidden_since(settings) if os.path.exists(settings) else None
    if drop:
        drop_test(lines, settings, period, floor)
        return
    vis = [(i, d) for i, d in recs if floor is None or epoch(d['t']) >= floor]

    print('file %s: %d records, %s .. %s' % (path, len(lines), recs[0][1]['t'][:19], recs[-1][1]['t'][:19]))
    if floor is not None:
        print('hidden by the 清除用量 marker (settings.json usageCleared): %d records older than %s'
              % (len(recs) - len(vis), datetime.datetime.fromtimestamp(floor).strftime('%Y-%m-%d %H:%M:%S')))
    print('%-6s %-18s %s' % ('', 'scan: errors · retries', 'magpie CLI: through magpie | not through magpie (imports)'))
    bad = []
    for p in PERIODS:
        mine = (sum(1 for _, d in vis if is_error(d) and in_period(d['t'], p)),
                sum(1 for _, d in vis if is_retry(d) and in_period(d['t'], p)))
        if path == LIVE:
            ref = cli_counts(os.path.expanduser('~'), p)
            print('%-6s %-18s %d · %d   |   %d · %d' % ((p, '%d · %d' % mine) + ref))
            if mine != ref[:2]:
                bad.append('%s scan %d · %d, CLI %d · %d' % ((p,) + mine + ref[:2]))
        else:
            print('%-6s %-18s   |   (n/a for a copy)' % (p, '%d · %d' % mine))
    if bad:
        print('!! the CLI header disagrees through magpie (%s): magpie changed what it counts or how it prints; '
              'trust the header and re-check is_error / is_retry with --drop' % '; '.join(bad))
    if path != LIVE:
        print('(the CLI reference is only read for the live file; use --drop to check another copy)')
    else:
        rows2 = import_errors(period)
        ref2 = cli_counts(os.path.expanduser('~'), period)[2]
        n1 = sum(1 for _, d in vis if is_error(d) and in_period(d['t'], period))
        print('\n== counted as 失败 in %s, second section (not through magpie; the agents\' own requests): %d'
              % (period, len(rows2)))
        if len(rows2) != ref2:
            print('!! the CLI header says %d: magpie changed what it counts; trust the header and re-check is_error' % ref2)
        print('%-25s  %-14s  %-20s  %7s  %-9s  %-24s  %s' % ('time', 'agent', 'model', 'ms', 'session', 'error_type', 'error_message'))
        for r in rows2:
            print('%-25s  %-14s  %-20s  %7s  %-9s  %-24s  %s' % (
                r['time'], r['agent'], r['model'], r['duration_ms'], r['session'][:8], r['error_type'], red(r['error_message'])[:70]))
        print('== the overview card adds both sections up: 「%d 次失败」= %d (through magpie) + %d (not through magpie)'
              % (n1 + len(rows2), n1, len(rows2)))
        if any(r['agent'].lower() == 'zcode' for r in rows2):
            print('   the ZCode rows: python3 -I imports.py plan %s locates them in ~/.zcode/cli/db/db.sqlite' % period)
        if any(r['agent'].lower() != 'zcode' for r in rows2):
            print('   rows of other agents come from their own session files, which this skill does not touch')

    per_day = collections.OrderedDict()
    for _, d in vis:
        slot = per_day.setdefault(d['t'][:10], [0, 0])
        slot[0] += is_error(d)
        slot[1] += is_retry(d)
    print('per day (errors·retries): ' + '  '.join('%s %d·%d' % (k, v[0], v[1]) for k, v in per_day.items() if v != [0, 0]))

    errs = [(i, d) for i, d in vis if is_error(d) and in_period(d['t'], period)]
    rets = [(i, d) for i, d in vis if is_retry(d) and in_period(d['t'], period)]
    hdr = '%6s  %-14s  %-14s  %-21s  %-19s  %4s  %5s  %-14s  %-9s  %s'
    row = lambda i, d: '%6d  %-14s  %-14s  %-21s  %-19s  %4s  %5s  %-14s  %-9s  %s' % (
        i, d['t'][5:19], d.get('agent'), d.get('model'), d.get('kind') or '-', d.get('status'),
        d.get('tries') or '-', d.get('route_id') or '-', '%d/%d/%d' % (d.get('in') or 0, d.get('out') or 0, d.get('cache_read') or 0),
        red((d.get('err') or '')[:90]))
    print('\n== counted as 失败 in %s: %d' % (period, len(errs)))
    print(hdr % ('line', 'time', 'agent', 'model', 'kind', 'stat', 'tries', 'route_id', 'in/out/cr', 'err'))
    for i, d in errs:
        print(row(i, d))
    print('\n== counted as 重试后成功 in %s: %d' % (period, len(rets)))
    print(hdr % ('line', 'time', 'agent', 'model', 'kind', 'stat', 'tries', 'route_id', 'in/out/cr', 'err'))
    for i, d in rets:
        print(row(i, d))

    routes = sorted({d.get('route_id') for _, d in errs + rets if d.get('route_id')})
    if routes:
        print('\n== every line of the routes involved (one request = one route_id; Codex re-sends get a new one)')
        for r in routes:
            for i, d in recs:
                if d.get('route_id') == r:
                    role = ('first try, handed on' if d.get('handed_on') else 'final, tries %s' % d['tries'] if d.get('tries')
                            else 'error' if d.get('err') else 'ok')
                    print('%6d  %-14s  route %s  %4s  %-20s  %s' % (i, d['t'][5:19], r, d.get('status'), role, red((d.get('err') or '')[:60])))

    others = collections.Counter(uncounted_class(d) for _, d in vis if d.get('err') and not is_error(d) and in_period(d['t'], period))
    print('\n== error records magpie does not count in %s: %s' % (period, dict(others) or 'none'))
    silent = [i for i, d in vis if d.get('retried_ms') and not d.get('tries') and in_period(d['t'], period)]
    print('== retried_ms but no tries (not counted: silent resends, or a `tries` field removed by an earlier edit): %s'
          % (silent or 'none'))


if __name__ == '__main__':
    main()
