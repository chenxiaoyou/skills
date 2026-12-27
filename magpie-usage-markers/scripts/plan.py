#!/usr/bin/env python3
"""Build targets.json: the lines of usage.jsonl to delete or trim so magpie stops counting them.

usage:
  plan.py --all [today|7d|30d|all] [--out targets.json]   every counted 失败 / 重试后成功 of the period
  plan.py LINE... [--out targets.json]                     only these lines
  --file PATH      the log to plan for (default ~/.config/magpie/usage.jsonl)
  --settings PATH  where to read usageCleared (default: settings.json next to the log)

Rules, the same as in the earlier edits:
  失败 record without tokens or cost   del     the line goes; token and cost totals cannot change
  失败 record with tokens or cost      err     the line stays, only "err" goes (and "tries" with it)
  重试后成功 record                    tries   the line stays, only "tries" goes
  failed first tries (handed_on) of every route in the plan follow the 失败 rule:
                                      not counted, but they are the failure's debris
Review the table, remove the entries for markers that should stay, then run edit.py.
"""
import calendar, collections, datetime, hashlib, json, os, re, sys

LIVE = os.path.expanduser('~/.config/magpie/usage.jsonl')
PERIODS = ('today', '7d', '30d', 'all')
TOK = ('in', 'out', 'cache_read', 'cache_write', 'reasoning')
TS = re.compile(r'^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d+))?([+-])(\d\d):?(\d\d)$')


def die(msg):
    sys.exit('ABORT: ' + msg)


def epoch(t):
    m = TS.match(t)
    if not m:
        die('cannot parse t=%r' % t)
    y, mo, d, h, mi, s, frac, sign, oh, om = m.groups()
    e = calendar.timegm((int(y), int(mo), int(d), int(h), int(mi), int(s), 0, 0, 0))
    if frac:
        e += int(frac[:6].ljust(6, '0')) / 1e6
    return e - (1 if sign == '+' else -1) * (int(oh) * 3600 + int(om) * 60)


def in_period(t, period):
    day = t[:10]
    if period == 'today':
        return day == datetime.date.today().isoformat()
    if period in ('7d', '30d'):
        start = datetime.date.today() - datetime.timedelta(days=int(period[:-1]) - 1)
        return day >= start.isoformat()
    return True


def hidden_since(settings):
    try:
        marks = json.load(open(settings)).get('usageCleared') or []
    except (OSError, ValueError):
        return None
    ats = [m.get('at') for m in marks if isinstance(m, dict) and isinstance(m.get('at'), (int, float))]
    return max(ats) / 1000 if ats else None


def tokens(d):
    return sum(d.get(k) or 0 for k in TOK)


def has_cost(d):
    return bool(d.get('cost_usd') or d.get('credits'))


def is_error(d):
    if not d.get('err'):
        return False
    if d.get('status') == 499 or 'canceled the request' in str(d['err']):
        return False
    if d.get('rejected') or d.get('handed_on'):
        return False
    return d.get('kind') != 'model_list'


def is_retry(d):
    return (d.get('tries') or 0) > 1 and not d.get('err')


def role(d):
    if is_error(d):
        return '失败'
    if is_retry(d):
        return '重试后成功'
    return '首试失败 handed_on (not counted)' if d.get('handed_on') else 'error (not counted)'


def action_for(d):
    if is_retry(d):
        return 'tries'
    return 'err' if tokens(d) or has_cost(d) else 'del'


def main():
    args = sys.argv[1:]
    opts = {'--out': 'targets.json', '--file': LIVE, '--settings': None}
    pick_all, period, wanted = False, 'all', []
    while args:
        a = args.pop(0)
        if a == '--all':
            pick_all = True
        elif a in opts:
            opts[a] = args.pop(0)
        elif a in PERIODS:
            period = a
        elif a.isdigit():
            wanted.append(int(a))
        else:
            die('unknown argument %r' % a)
    if not pick_all and not wanted:
        die('give --all or line numbers (scan.py lists them)')

    path = os.path.abspath(opts['--file'])
    raw = open(path, 'rb').read()
    if not raw.endswith(b'\n') or b'\r' in raw:
        die('unexpected line endings')
    raw = raw.split(b'\n')[:-1]
    recs = [(i, json.loads(l)) for i, l in enumerate(raw, 1)]
    by_line = dict(recs)
    settings = opts['--settings'] or os.path.join(os.path.dirname(path), 'settings.json')
    floor = hidden_since(settings) if os.path.exists(settings) else None
    visible = lambda d: floor is None or epoch(d['t']) >= floor

    if pick_all:
        selected = {i for i, d in recs if (is_error(d) or is_retry(d)) and in_period(d['t'], period) and visible(d)}
    else:
        selected = set(wanted)
        for i in sorted(selected):
            d = by_line.get(i)
            if d is None:
                die('line %d does not exist (the log has %d lines)' % (i, len(recs)))
            if not (d.get('err') or (d.get('tries') or 0) > 1):
                die('line %d is neither a failure nor a retry' % i)
    routes = {d.get('route_id') for i, d in recs if i in selected and d.get('route_id')}
    for i, d in recs:  # debris: the other failed tries of every route in the plan
        if i not in selected and d.get('route_id') in routes and d.get('err'):
            selected.add(i)

    plan = []
    for i, d in recs:
        if i in selected:
            plan.append({
                'line': i, 'action': action_for(d), 'sha16': hashlib.sha256(raw[i - 1]).hexdigest()[:16],
                'role': role(d), 't': d['t'][:19], 'agent': d.get('agent'), 'model': d.get('model'),
                'status': d.get('status'), 'route_id': d.get('route_id'),
                'in': d.get('in') or 0, 'out': d.get('out') or 0, 'cache_read': d.get('cache_read') or 0,
                'err': str(d.get('err') or '')[:120],
            })
    out = os.path.abspath(opts['--out'])
    json.dump(plan, open(out, 'w'), ensure_ascii=False, indent=1)

    acts = collections.Counter(p['action'] for p in plan)
    print('%s: %d lines for %s -> del %d, err %d, tries %d'
          % (out, len(plan), 'period ' + period if pick_all else 'the lines given', acts['del'], acts['err'], acts['tries']))
    print('%6s  %-5s  %-14s  %-14s  %-21s  %4s  %5s  %-14s  %-16s  %s'
          % ('line', 'act', 'time', 'agent', 'model', 'stat', 'tries', 'route_id', 'in/out/cr', 'role'))
    for p in plan:
        d = by_line[p['line']]
        print('%6d  %-5s  %-14s  %-14s  %-21s  %4s  %5s  %-14s  %-16s  %s'
              % (p['line'], p['action'], p['t'][5:], p['agent'], p['model'], p['status'], d.get('tries') or '-',
                 p['route_id'] or '-', '%d/%d/%d' % (p['in'], p['out'], p['cache_read']), p['role']))
    if pick_all:
        errs = sum(1 for i, d in recs if is_error(d) and in_period(d['t'], period) and visible(d))
        rets = sum(1 for i, d in recs if is_retry(d) and in_period(d['t'], period) and visible(d))
        print('markers of %s: 失败 %d, 重试后成功 %d; the plan covers %d and %d'
              % (period, errs, rets, sum(1 for p in plan if p['role'] == '失败'), sum(1 for p in plan if p['role'] == '重试后成功')))
    print('next: python3 -I edit.py dry %s' % out)


if __name__ == '__main__':
    main()
