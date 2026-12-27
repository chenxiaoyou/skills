#!/usr/bin/env python3
"""Is anything still talking to magpie? Exit status 0 only when the gateway log has been quiet
for 120 s and no agent session file changed in the last 90 s; otherwise 3.

magpie is restarted during an edit, and a request in flight at that moment fails,
so this runs before the quit (twice: at the start and right before osascript).
"""
import json, os, sys, time

GATEWAY_IDLE, SESSION_IDLE = 120, 90
SESSION_DIRS = ('~/.codex/sessions', '~/.minimax/v2/sessions', '~/.minimax/v2/observability/logs/sessions')

now = time.time()
raw = open(os.path.expanduser('~/.config/magpie/usage.jsonl'), 'rb').read().rstrip(b'\n')
last = json.loads(raw.rsplit(b'\n', 1)[-1])['t']
g = int(now - time.mktime(time.strptime(last[:19], '%Y-%m-%dT%H:%M:%S')))
s = 1e9
for d in SESSION_DIRS:
    d = os.path.expanduser(d)
    for root, dirs, files in os.walk(d):
        for fn in files:
            try:
                s = min(s, now - os.stat(os.path.join(root, fn)).st_mtime)
            except OSError:
                pass
s = int(min(s, 999999))
print('%s gateway idle %ds, agent session files idle %ds' % (time.strftime('%H:%M:%S'), g, s))
sys.exit(0 if g >= GATEWAY_IDLE and s >= SESSION_IDLE else 3)
