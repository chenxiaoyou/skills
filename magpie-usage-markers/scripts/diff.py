#!/usr/bin/env python3
"""Compare the captures run.sh took before and after an edit.

usage: diff.py DIR TAG      reads DIR/{before,after}-TAG-usage.csv and DIR/{before,after}-TAG-summary.txt

The CLI's CSV mixes the gateway log (source empty) with the agents' own logs (source=log, “not through magpie”).
An edit can only change gateway rows, so a change under source=log means traffic moved during the edit.
Rows are reported as deleted, changed (which columns), or new; account identifiers are redacted.
"""
import collections, csv, difflib, os, re, sys
from collections import Counter, defaultdict, deque

ACCT = re.compile(r'[\w.+-]+@[\w.-]+|@ ?[\w.-]+\.[\w.-]+')  # emails, and the “@ account” the CLI prints after a model
IDENT = ('time', 'route_id', 'session', 'agent', 'model', 'kind', 'status', 'duration_ms')
SHOW = ('time', 'agent', 'model', 'kind', 'status', 'tries', 'handed_on', 'rejected', 'route_id', 'endpoint', 'error_message')


def red(s):
    return ACCT.sub('<acct>', s)


def rows(path):
    with open(path, newline='') as f:
        r = csv.reader(f)
        col = {c: i for i, c in enumerate(next(r))}
        return [[red(v) for v in row] for row in r], col


def agg(rows_, col):
    a = defaultdict(lambda: [0, 0, 0, 0, 0.0, 0, 0])
    for r in rows_:
        k = (r[col['agent']], r[col['provider']], r[col['model']] or '-', 'import' if r[col['source']] else 'gateway')
        x = a[k]
        x[0] += 1
        for i, c in ((1, 'input_tokens'), (2, 'output_tokens'), (3, 'cache_read_tokens')):
            x[i] += int(r[col[c]] or 0)
        x[4] += float(r[col['cost_usd']] or 0)
        x[5] += r[col['error']] == 'true'
        x[6] += int(r[col['tries']] or 0) > 1
    return a


def main():
    d, tag = sys.argv[1], sys.argv[2]
    before, bc = rows(os.path.join(d, 'before-%s-usage.csv' % tag))
    after, ac = rows(os.path.join(d, 'after-%s-usage.csv' % tag))
    cb, ca = Counter(map(tuple, before)), Counter(map(tuple, after))
    only_b, only_a = list((cb - ca).elements()), list((ca - cb).elements())
    key = lambda r: tuple(r[bc[k]] for k in IDENT)
    pool = defaultdict(deque)
    for r in only_a:
        pool[key(r)].append(r)
    gone, changed = [], []
    for r in only_b:
        if pool[key(r)]:
            changed.append((r, pool[key(r)].popleft()))
        else:
            gone.append(r)
    new = [r for rs in pool.values() for r in rs]
    pick = lambda r, col: {k: r[col[k]][:70] for k in SHOW if col.get(k) is not None and r[col[k]]}
    print('rows: before %d, after %d -> deleted %d, changed %d, new %d'
          % (len(before), len(after), len(gone), len(changed), len(new)))
    for r in sorted(gone, reverse=True):
        print('  deleted  %s' % pick(r, bc))
    for r, s in sorted(changed, reverse=True):
        diff = [(k, r[bc[k]], s[ac[k]]) for k in bc if k in ac and r[bc[k]] != s[ac[k]]]
        print('  changed  %s' % pick(s, ac))
        print('           %s' % ', '.join('%s: %r -> %r' % x for x in diff))
    for r in sorted(new, reverse=True):
        print('  new      %s  (appended during the edit)' % pick(r, ac))

    ab, aa = agg(before, bc), agg(after, ac)
    same = sum(1 for k in ab if aa.get(k) == ab[k])
    print('per agent/provider/model/source [calls, in, out, cache read, cost, errors, retried] before -> after; %d groups unchanged' % same)
    for k in sorted(set(ab) | set(aa)):
        if ab.get(k) != aa.get(k):
            print('  %s\n      %s\n      %s' % (' / '.join(k), ab.get(k), aa.get(k)))

    sb = open(os.path.join(d, 'before-%s-summary.txt' % tag), errors='replace').read().split('\n')
    sa = open(os.path.join(d, 'after-%s-summary.txt' % tag), errors='replace').read().split('\n')
    print('summary diff (the counter lines only; per-model call counts move with every edit):')
    for l in difflib.unified_diff([red(x) for x in sb], [red(x) for x in sa], 'before', 'after', lineterm='', n=0):
        if l[:1] in '-+' and re.search(r'\d+ errors?|retr|tokens .* calls', l):
            print('  ' + l[:200])


if __name__ == '__main__':
    main()
