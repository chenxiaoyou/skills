#!/usr/bin/env python3
"""Take the snapshots run.sh compares before and after an edit.

usage: capture.py DIR NAME      writes DIR/NAME-summary.txt (the CLI text, every period) and DIR/NAME-usage.csv (every request)

Both are written mode 600 and never overwrite an earlier capture. Account identifiers are replaced by <acct>:
in the CSV every column that names an account or a key (host, provider_account, session_account, provider_key_*,
caller_key_*); in the text every e-mail and every “@ account” the CLI prints after a model. diff.py reads these
files; it never needs those columns.
"""
import csv, io, os, re, subprocess, sys

MAGPIE = '/Applications/magpie.app/Contents/MacOS/magpie'
ACCT = re.compile(r'[\w.+-]+@[\w.-]+|@ ?[\w.-]+\.[\w.-]+')  # the same pattern diff.py redacts with
COLS = ('host', 'provider_account', 'session_account', 'provider_key_id', 'provider_key_name', 'caller_key_id', 'caller_key_name')


def run(*args):
    return subprocess.run([MAGPIE] + list(args), stdin=subprocess.DEVNULL, capture_output=True, text=True)


def main():
    if len(sys.argv) != 3:
        sys.exit('usage: capture.py DIR NAME')
    d, name = sys.argv[1], sys.argv[2]
    text = []
    for p in ('', 'today', '7d', '30d', 'all'):
        r = run('usage', *([p] if p else []))
        text.append('=== magpie usage%s\n%s%s' % (' ' + p if p else '', r.stdout, r.stderr))
    r = run('usage', '--csv')
    rd = csv.reader(io.StringIO(r.stdout))
    head = next(rd)
    col = {c: i for i, c in enumerate(head)}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\n')
    w.writerow(head)
    n = 0
    for row in rd:
        for c in COLS:
            if c in col and row[col[c]]:
                row[col[c]] = '<acct>'
        w.writerow(row)
        n += 1
    for fn, data in ((name + '-summary.txt', ACCT.sub('<acct>', '\n'.join(text))), (name + '-usage.csv', buf.getvalue())):
        try:
            fd = os.open(os.path.join(d, fn), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            sys.exit('ABORT: %s already exists; run.sh refuses to overwrite an earlier capture' % os.path.join(d, fn))
        with os.fdopen(fd, 'w') as f:
            f.write(data)
    print('    captured %s: %d csv lines%s' % (name, n, ('; csv stderr: ' + r.stderr.strip()) if r.stderr.strip() else ''))


if __name__ == '__main__':
    main()
