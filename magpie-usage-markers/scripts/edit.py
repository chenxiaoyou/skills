#!/usr/bin/env python3
"""Apply targets.json (made by plan.py) to the gateway usage log, or take an edit back.

usage:
  edit.py dry   TARGETS.json                 check everything, write nothing
  edit.py apply BACKUP TARGETS.json          the live log, and only while it is byte-identical to BACKUP
  edit.py apply --file PATH TARGETS.json     any other copy (a rehearsal); no backup check
  edit.py rollback BACKUP TARGETS.json       the live log after an edit: the planned lines go back, later ones stay
  edit.py rollback --file PATH BACKUP TARGETS.json     the same on a copy

Every planned line is matched by its hash first, so a plan made for a different file aborts before anything is written.
The log only ever grows at its end, and an edit only touched lines that existed when BACKUP was taken, so the way
back is: the backup, followed by everything appended since (the lines after the edited backup).
"""
import hashlib, json, os, re, sys, tempfile
sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I may keep this folder off sys.path
import scan  # is_error / is_retry, the rules of what magpie counts, are kept in one place

LIVE = scan.LIVE
USAGE = ('usage:',
         '  edit.py dry   TARGETS.json                 check everything, write nothing',
         '  edit.py apply BACKUP TARGETS.json          the live log, and only while it is byte-identical to BACKUP',
         '  edit.py apply --file PATH TARGETS.json     any other copy (a rehearsal); no backup check',
         '  edit.py rollback BACKUP TARGETS.json       the live log after an edit: the planned lines go back, later ones stay',
         '  edit.py rollback --file PATH BACKUP TARGETS.json     the same on a copy')


def die(msg):
    sys.exit('ABORT: ' + msg)


sha = lambda b: hashlib.sha256(b).hexdigest()


def value_end(b, s):
    """end offset of the JSON value (a string or a number) that starts at b[s]"""
    if b[s:s + 1] == b'"':
        i = s + 1
        while True:
            i = b.index(b'"', i)
            j, n = i - 1, 0
            while b[j:j + 1] == b'\\':
                n, j = n + 1, j - 1
            if n % 2 == 0:
                return i + 1
            i += 1
    m = re.match(rb'-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?', b[s:])
    if not m:
        die('unexpected value at offset %d' % s)
    return s + m.end()


def strip(line, key):
    """remove `"key":value` and the comma next to it from a one-line JSON record; returns (line, bytes removed)"""
    ms = list(re.finditer(rb'"' + key.encode() + rb'":', line))
    if len(ms) != 1:
        die('%s occurs %d times in one record' % (key, len(ms)))
    ks, s = ms[0].start(), ms[0].end()
    e = value_end(line, s)
    if line[e:e + 1] == b',':
        return line[:ks] + line[e + 1:], e + 1 - ks
    if line[ks - 1:ks] == b',':
        return line[:ks - 1] + line[e:], e - (ks - 1)
    die('%s is neither followed nor preceded by a comma' % key)


def left(lines):
    """what magpie's counters look at: (counted as 失败, counted as 重试后成功)"""
    n = [0, 0]
    for x in lines:
        d = json.loads(x)
        n[0] += scan.is_error(d)
        n[1] += scan.is_retry(d)
    return n


def split(data):
    if not data.endswith(b'\n') or b'\r' in data:
        die('unexpected line endings')
    return data.split(b'\n')[:-1]


def transform(lines, by_line):
    """the edited log: planned lines deleted or trimmed (their keys cut out as text), every other line byte for byte"""
    if any(n < 1 or n > len(lines) for n in by_line):
        die('the plan names a line outside the log (%d lines)' % len(lines))
    kept, removed, ndel = [], 0, 0
    for i, l in enumerate(lines, 1):
        t = by_line.get(i)
        if t is None:
            kept.append(l)
            continue
        if t.get('sha16') and sha(l)[:16] != t['sha16']:
            die('line %d is not the line the plan was made for (log changed since plan.py ran)' % i)
        d = json.loads(l)
        if t['action'] == 'del':
            if not d.get('err'):
                die('line %d: only failed records may be deleted' % i)
            if scan.tokens(d) or d.get('cost_usd') or d.get('credits'):
                die('line %d: has tokens or cost; deleting it would change the totals (use action err)' % i)
            removed += len(l) + 1
            ndel += 1
            continue
        if t['action'] == 'tries':
            keys = ['tries']
        elif t['action'] == 'err':
            keys = ['err'] + (['tries'] if (d.get('tries') or 0) > 1 else [])
        else:
            die('line %d: unknown action %r' % (i, t['action']))
        if not all(d.get(k) for k in keys):
            die('line %d: expected %s on this record' % (i, keys))
        new_l = l
        for k in keys:
            new_l, n = strip(new_l, k)
            removed += n
        if json.loads(new_l) != {k: v for k, v in d.items() if k not in keys}:
            die('line %d: the trimmed record differs beyond %s' % (i, keys))
        kept.append(new_l)
    return kept, removed, ndel


def write(path, out):
    st = os.stat(path)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.usage.jsonl.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(out)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, st.st_mode & 0o777)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if open(path, 'rb').read() != out:
        die('post-write verification failed')


def unedit(lines, bak_lines, by_line, backup):
    """current log = the edited backup + the lines appended since, so the way back is the backup + that tail"""
    edited = transform(bak_lines, by_line)[0]
    if lines[:len(edited)] != edited:
        die('the current log does not start with the edited backup: it changed in some other way since that edit. '
            'Restore by hand from %s, keeping the lines appended since' % backup)
    return bak_lines + lines[len(edited):]


def main():
    args = sys.argv[1:]
    usage = lambda: die('usage:\n' + '\n'.join(USAGE))
    if not args or args[0] not in ('dry', 'apply', 'rollback'):
        usage()
    mode = args.pop(0)
    path, rest = LIVE, []
    while args:
        a = args.pop(0)
        if a == '--file':
            path = os.path.abspath(args.pop(0))
        else:
            rest.append(a)
    backup = None
    if mode == 'rollback' or (mode == 'apply' and path == LIVE):
        if len(rest) != 2:
            usage()
        backup, targets = rest
    elif len(rest) != 1:
        usage()
    else:
        targets = rest[0]

    plan = json.load(open(targets))
    by_line = {t['line']: t for t in plan}
    if len(by_line) != len(plan) or not all(isinstance(n, int) for n in by_line):
        die('bad plan: lines must be unique integers')
    data = open(path, 'rb').read()
    if backup and mode == 'apply' and open(backup, 'rb').read() != data:
        die('%s differs from the backup taken after quit' % path)
    lines = split(data)

    if mode == 'rollback':
        bak_lines = split(open(backup, 'rb').read())
        ndel = sum(1 for t in plan if t['action'] == 'del')
        out = b'\n'.join(unedit(lines, bak_lines, by_line, backup)) + b'\n'
        print('rollback: %d deleted line(s) back, %d trimmed line(s) restored, %d line(s) appended since the edit kept'
              % (ndel, len(plan) - ndel, len(lines) - (len(bak_lines) - ndel)))
        print('%d bytes / %d records / sha %s -> %d bytes / %d records / sha %s'
              % (len(data), len(lines), sha(data)[:16], len(out), len(split(out)), sha(out)[:16]))
        print('counted after the rollback: %d errors · %d retries' % tuple(left(split(out))))
        write(path, out)
        return

    kept, removed, ndel = transform(lines, by_line)
    out = b'\n'.join(kept) + b'\n'
    if len(out) != len(data) - removed or len(kept) != len(lines) - ndel:
        die('internal reassembly check failed')
    print('%s: delete %d lines, trim %d; %d bytes / %d records / sha %s -> %d bytes / %d records / sha %s'
          % (mode, ndel, len(plan) - ndel, len(data), len(lines), sha(data)[:16], len(out), len(kept), sha(out)[:16]))
    print('counted on the planned lines before the edit: %d errors · %d retries' % tuple(left([lines[t['line'] - 1] for t in plan])))
    print('remaining counted after the edit: %d errors · %d retries' % tuple(left(kept)))
    if mode != 'apply':
        return
    if not plan:
        print('empty plan: the log is left as it is')
        return
    write(path, out)


if __name__ == '__main__':
    main()
