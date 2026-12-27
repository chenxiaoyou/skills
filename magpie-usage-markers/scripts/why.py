#!/usr/bin/env python3
"""One read-only pass over what a period's counted 失败 / 重试后成功 were: the records, what magpie's app.log said at the
time, and what the machine was doing (sleep / wake, Wi-Fi, proxy). Prints the evidence per time cluster, what its failed
tries consumed, and a hint or two; reading it (链路 / 服务端 / 本机代理 / 模型没按格式回答) is in references/records.md.

usage: why.py [today|7d|30d|all] [--file PATH] [--gap MIN]       default: all, 10 (clusters split at gaps that long or more)
Reads ~/.config/magpie/usage.jsonl, ~/Library/Logs/magpie/app.log, pmset and the Wi-Fi log. Writes nothing.
"""
import collections, json, os, re, subprocess, sys, time
sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I may keep this folder off sys.path
import scan

APPLOG = os.path.expanduser('~/Library/Logs/magpie/app.log')
LOGKEYS = re.compile(r' failed: |mid-reply|kept socket failed|refused the WebSocket|list again failed|magpie .* (started|quitting|ended)')
WIFI = re.compile(r'roam|deauth|disassoc|link (down|up)[^a-z]|channel change|reassoc|assoc (failed|complete)|beacon loss|heartbeat', re.I)
WIFINOISE = re.compile(r'REACHABILITY|auto-?join', re.I)
PROXY_CLIENTS = ('FlClash', 'ClashX', 'Clash', 'Surge', 'sing-box')
LOCALPROXY = re.compile(r'read tcp [\d.]+:\d+->127\.0\.0\.1:\d+: read: ')  # the socket to the proxy port failed on a read


def die(msg):
    sys.exit('ABORT: ' + msg)


def sh(cmd):
    return subprocess.run(cmd, shell=True, stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout


def clock(t):
    return time.strftime('%H:%M:%S', time.localtime(t))


def stamp(t):
    return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t))


def cause(d):
    """(bucket, one-line reading) of an error record; the table in references/records.md"""
    e = str(d.get('err') or '')
    if 'connection lost mid-reply' in e:
        return 'link', 'stream cut mid-reply'
    if 'write tcp 127.0.0.1' in e:
        return 'local proxy', 'writing to the local proxy port failed'
    if LOCALPROXY.search(e):
        return 'local proxy', 'the local proxy reset the connection' if 'connection reset' in e else 'reading from the local proxy port failed'
    if 'StatusServiceRestart' in e or 'refused the WebSocket' in e:
        return 'server', 'OpenAI restarting'
    if 'overloaded' in e or d.get('status') == 529:
        return 'server', 'OpenAI overloaded (529)'
    if 'prediction: no' in e:
        return 'model format', 'the model did not answer in the expected format'
    if 'EOF' in e:
        return 'link', 'connection dropped (EOF)%s' % ('' if d.get('ttft_ms') else ' before any content arrived')
    return 'unknown', scan.red(e[:100]) or 'no error text'


def usage(ds):
    """what the failed tries of a cluster consumed; none is the rule, so only the exceptions are worth a line"""
    used = [d for d in ds if scan.tokens(d) or d.get('cost_usd') or d.get('credits')]
    lost = [d for d in ds if d.get('usage_unknown')]
    if not used and not lost:
        return 'usage of the failed tries: none, 0 token and no cost on every one'
    parts = []
    if used:
        cost, credits = sum(d.get('cost_usd') or 0 for d in used), sum(d.get('credits') or 0 for d in used)
        parts.append('%d of %d carry usage (%s%s%s): it stays in the totals' % (
            len(used), len(ds), ' · '.join('%s %d' % (k, sum(d.get(k) or 0 for d in used)) for k in ('in', 'out', 'cache_read')),
            ' · $%.2f' % cost if cost else '', ' · %d credits' % credits if credits else ''))
    if lost:
        parts.append('%d of %d carry usage_unknown: output was generated but never recorded, so whether it was counted '
                     'against the account cannot be seen here' % (len(lost), len(ds)))
    return 'usage of the failed tries: ' + '; '.join(parts)


def applog():
    out = []
    try:
        text = open(APPLOG, errors='replace').read().split('\n')
    except OSError:
        return out
    for l in text:
        if re.match(r'\d{4}/\d\d/\d\d \d\d:\d\d:\d\d ', l) and LOGKEYS.search(l):
            out.append((time.mktime(time.strptime(l[:19], '%Y/%m/%d %H:%M:%S')), scan.red(l)))
    return out


def wakes():
    out = []
    for l in sh('pmset -g log').split('\n'):
        m = re.match(r'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) [+-]\d{4} (Sleep|Wake|DarkWake)\s+(.*)', l)
        if m and not re.search(r'Assertions|Wake Requests', l):
            out.append((time.mktime(time.strptime(m.group(1), '%Y-%m-%d %H:%M:%S')), m.group(2), m.group(3)[:80]))
    return out


def wifi(a, b):
    out = sh("/usr/bin/log show --style compact --start '%s' --end '%s' --predicate 'process == \"airportd\"'" % (stamp(a), stamp(b)))
    ls = out.split('\n')
    return len(ls), [l[:170] for l in ls if re.match(r'\d{4}-\d\d-\d\d ', l) and WIFI.search(l) and not WIFINOISE.search(l)]


def proxy():
    p = sh('scutil --proxy')
    get = lambda k: (re.search(r'\n\s*%s : (\S+)' % k, p) or [None, ''])[1]
    parts = []
    if get('HTTPEnable') == '1' or get('HTTPSEnable') == '1':
        parts.append('HTTP/HTTPS proxy %s:%s' % (get('HTTPSProxy') or get('HTTPProxy'), get('HTTPSPort') or get('HTTPPort')))
    if get('SOCKSEnable') == '1':
        parts.append('SOCKS proxy %s:%s' % (get('SOCKSProxy'), get('SOCKSPort')))
    client = 'no proxy client process among %s' % '/'.join(PROXY_CLIENTS)
    for c in PROXY_CLIENTS:
        since = sh('ps -o lstart= -p "$(pgrep -x %s)" 2>/dev/null' % c).strip()
        if since:
            client = '%s running since %s' % (c, since)
            break
    return '; '.join(parts) or 'no system proxy', client


def main():
    args, opts, rest = sys.argv[1:], {'--file': scan.LIVE, '--gap': '10'}, []
    while args:
        a = args.pop(0)
        if a in opts:
            opts[a] = args.pop(0)
        else:
            rest.append(a)
    period = rest[0] if rest else 'all'
    if len(rest) > 1 or period not in scan.PERIODS or not opts['--gap'].replace('.', '', 1).isdigit():
        die('usage: why.py [today|7d|30d|all] [--file PATH] [--gap MIN]')
    gap = float(opts['--gap']) * 60
    path = os.path.abspath(opts['--file'])
    recs = [(i, json.loads(l)) for i, l in enumerate(scan.load(path), 1)]
    settings = os.path.join(os.path.dirname(path), 'settings.json')
    floor = scan.hidden_since(settings) if os.path.exists(settings) else None
    vis = [(i, d) for i, d in recs if floor is None or scan.epoch(d['t']) >= floor]

    marked = [(i, d) for i, d in vis if (scan.is_error(d) or scan.is_retry(d)) and scan.in_period(d['t'], period)]
    if not marked:
        print('nothing counted as 失败 or 重试后成功 in %s (%s)' % (period, path))
        return
    routes = {d.get('route_id') for _, d in marked if d.get('route_id')}
    rows = sorted(marked + [(i, d) for i, d in vis if d.get('handed_on') and d.get('route_id') in routes], key=lambda x: x[1]['t'])
    clusters = []
    for i, d in rows:
        t = scan.epoch(d['t'])
        if clusters and t - clusters[-1]['end'] <= gap:
            clusters[-1]['end'], clusters[-1]['rows'] = t, clusters[-1]['rows'] + [(i, d)]
        else:
            clusters.append({'start': t, 'end': t, 'rows': [(i, d)]})

    log, wk = applog(), wakes()
    net, client = proxy()
    print('%s: %d counted (失败 %d · 重试后成功 %d) in %d cluster(s) of %s; system proxy: %s; %s'
          % (path, len(marked), sum(1 for _, d in marked if scan.is_error(d)), sum(1 for _, d in marked if scan.is_retry(d)),
             len(clusters), period, net, client))
    for n, c in enumerate(clusters, 1):
        errs = [d for _, d in c['rows'] if d.get('err')]
        buckets = collections.Counter(cause(d)[0] for d in errs)
        who = collections.Counter('%s / %s%s' % (d.get('agent'), d.get('model'), ' / ' + d['kind'] if d.get('kind') else '') for _, d in c['rows'])
        print('\n== cluster %d  %s – %s   失败 %d · 重试后成功 %d · first tries handed on %d   requests: %s'
              % (n, stamp(c['start']), clock(c['end']), sum(1 for _, d in c['rows'] if scan.is_error(d)),
                 sum(1 for _, d in c['rows'] if scan.is_retry(d)), sum(1 for _, d in c['rows'] if d.get('handed_on')),
                 ', '.join('%s ×%d' % (k, v) for k, v in who.most_common())))
        print('   causes of every failed try: %s' % ', '.join('%s ×%d' % (k, v) for k, v in buckets.most_common()))
        print('   %s' % usage(errs))
        if buckets.get('unknown'):
            print('   !! %d failed try(s) match no known pattern: judge them by hand against the table in references/records.md'
                  % buckets['unknown'])
        for i, d in c['rows']:
            if d.get('handed_on'):
                continue
            role = '失败' if scan.is_error(d) else '重试后成功'
            reading = '%s: %s' % cause(d) if d.get('err') else 'final try answered'
            print('  %s  line %-5d %-14s %-16s %4s  tries %-2s %-9s in/out/cr %d/%d/%d  %s'
                  % (d['t'][11:19], i, d.get('agent'), d.get('model'), d.get('status'), d.get('tries') or '-', role,
                     d.get('in') or 0, d.get('out') or 0, d.get('cache_read') or 0, reading))
        firsts = collections.Counter(cause(d)[1] for _, d in c['rows'] if d.get('handed_on'))
        if firsts:
            print('  first tries magpie handed on (not counted): %s' % '; '.join('%d × %s' % (v, k) for k, v in firsts.most_common()))
        near = [d for _, d in vis if d.get('err') and not d.get('handed_on') and not scan.is_error(d) and c['start'] - 120 <= scan.epoch(d['t']) <= c['end'] + 120]
        if near:
            print('  error records magpie does not count within ±2 min: %s' % ', '.join('%s ×%d' % (k, v) for k, v in collections.Counter(scan.uncounted_class(d) for d in near).items()))
        hits = [l for t, l in log if c['start'] - 120 <= t <= c['end'] + 120]
        print('  app.log %s–%s: %d line(s); kept-socket resends (not counted) %d, mid-reply %d, refused the WebSocket %d'
              % (clock(c['start'] - 120), clock(c['end'] + 120), len(hits), sum('kept socket failed' in l for l in hits),
                 sum('mid-reply' in l for l in hits), sum('refused the WebSocket' in l for l in hits)))
        for l in hits[:14]:
            print('    ' + l[:200])
        if len(hits) > 14:
            print('    … %d more' % (len(hits) - 14))
        w = [(t, k, why) for t, k, why in wk if c['start'] - 1800 <= t <= c['end'] + 60]
        print('  sleep / wake in the 30 min before until the end: ' + ('none' if not w else ''))
        for t, k, why in w:
            print('    %s %s  %s' % (stamp(t), k, why))
        total, whits = wifi(c['start'] - 120, c['end'] + 120)
        print('  Wi-Fi log %s–%s: %d line(s), %d roam / deauth / link / channel event(s)' % (clock(c['start'] - 120), clock(c['end'] + 120), total, len(whits)))
        for l in whits[:6]:
            print('    ' + l)
        full = [t for t, k, _ in w if k == 'Wake' and c['start'] - 600 <= t <= c['start']]
        if buckets.get('server') and not buckets.get('link'):
            print('  hint: the errors come from OpenAI\'s side (a restart, an overload): nothing to look for on this machine')
        if buckets.get('local proxy'):
            print('  hint: the connection to the local proxy port itself failed (the one scutil --proxy shows): '
                  'the proxy client is the suspect, not the node or the line beyond it')
        if full:
            print('  hint: a full wake %d s before the cluster; Wi-Fi is still reconnecting in the first minutes after wake' % (c['start'] - max(full)))
        if any(k == 'DarkWake' and c['start'] <= t <= c['end'] for t, k, _ in w):
            print('  hint: a DarkWake (maintenance wake, network up for seconds only) inside the cluster')
        if whits:
            print('  hint: Wi-Fi changed inside the window (roam / deauth / link down / channel change)')
        if buckets.get('link') and not full and not whits and not w:
            print('  hint: no sleep / wake and no Wi-Fi event near it: nothing on this machine points at the drop. '
                 'What happens after 127.0.0.1 (the proxy node, the far side) leaves no local trace')


if __name__ == '__main__':
    main()
