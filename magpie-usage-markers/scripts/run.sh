#!/bin/bash
# Edit what magpie counts, safely: check first, apply only on the user's go-ahead.
#   bash run.sh check    OUT_DIR TAG TARGETS.json [ZCODE.json]   idle check, dry run, rehearsal in an isolated copy; writes nothing live
#   bash run.sh apply    OUT_DIR TAG TARGETS.json [ZCODE.json]   quit magpie -> backup -> apply -> after capture -> relaunch -> verify
#   bash run.sh go       OUT_DIR TARGETS.json [ZCODE.json]       check + apply under the next free TAG, after waiting (30 min max) for idle
#   bash run.sh rollback OUT_DIR [TAG]                            undo edit TAG: the planned lines go back, everything appended since stays
#   bash run.sh list     ROOT                                     every edit under ROOT's date folders: TAG, folder, backup, plan, ZCode rows
# TARGETS.json comes from plan.py (the gateway log; [] when it has nothing to edit), ZCODE.json from imports.py plan (ZCode's database).
# OUT_DIR is the task folder in the workspace (YYYY-MM-DD/<agent>-magpie-usage-edit/). TAG names the captures before-TAG-*, after-TAG-*,
# the backups usage.jsonl.before-edit-TAG and zcode-rows-before-edit-TAG.json, and the plans as they were applied: targets-TAG.json,
# zcode-targets-TAG.json. ROOT (for list) is the folder that holds the date folders.
set -u
S=$(cd "$(dirname "$0")" && pwd)
M=/Applications/magpie.app/Contents/MacOS/magpie
F=$HOME/.config/magpie/usage.jsonl; SETTINGS=$HOME/.config/magpie/settings.json; ZDB=$HOME/.zcode/cli/db/db.sqlite
usage() { echo "usage: run.sh check|apply OUT_DIR TAG TARGETS.json [ZCODE.json] | go OUT_DIR TARGETS.json [ZCODE.json] | rollback OUT_DIR [TAG] | list ROOT"; exit 2; }
MODE=${1:-}; W=${2:-}; ZCODE=
case "$MODE" in
  check|apply) [ $# -eq 4 ] || [ $# -eq 5 ] || usage; TAG=$3; TARGETS=$4; ZCODE=${5:-} ;;
  go)          [ $# -eq 3 ] || [ $# -eq 4 ] || usage; TARGETS=$3; ZCODE=${4:-} ;;
  rollback)    [ $# -eq 2 ] || [ $# -eq 3 ] || usage; TAG=${3:-} ;;
  list)        [ $# -eq 2 ] || usage; W=$(cd "$2" 2>/dev/null && pwd) || usage ;;
  *) usage ;;
esac
[ -d "$W" ] || { echo "ABORT: OUT_DIR $W does not exist"; exit 2; }

free() {  # nothing here may overwrite an earlier backup or capture
  local x; for x in "$BAK" "$ZBAK" "$W/before-$TAG-summary.txt" "$W/after-$TAG-summary.txt"; do
    [ -e "$x" ] && { echo "ABORT: $x already exists, use another TAG"; exit 2; }
  done; }
next_tag() {  # one more than any TAG that has a backup in the workspace's date folders, so numbers never repeat
  local n=0 f t
  for f in "$(dirname "$(dirname "$W")")"/20??-??-??/*/usage.jsonl.before-edit-*; do
    t=${f##*-}; [[ $t =~ ^[0-9]+$ ]] && (( t > n )) && n=$t
  done; echo $((n + 1)); }
last_tag() {
  local n=0 f t
  for f in "$W"/usage.jsonl.before-edit-*; do t=${f##*-}; [[ $t =~ ^[0-9]+$ ]] && (( t > n )) && n=$t; done
  echo $((n > 0 ? n : 1)); }
list() {  # every edit under W's date folders (W is the workspace root here): what there is to roll each one back with, oldest first
  local f b tag dir plan rows n=0 out=''
  for f in "$W"/20??-??-??/*/usage.jsonl.before-edit*; do
    [ -e "$f" ] || continue
    b=${f##*/}; tag=${b#usage.jsonl.before-edit}; tag=${tag#-}; dir=$(dirname "$f")
    plan=none
    if [ -f "$dir/targets-$tag.json" ]; then plan=targets-$tag.json
    elif [ -f "$dir/targets.json" ]; then plan='targets.json (shared name: may be a later edit)'; fi
    rows=none; [ -f "$dir/zcode-rows-before-edit-$tag.json" ] && rows=zcode-rows-before-edit-$tag.json
    out+=$(printf '%-6s %-46s %-28s %-46s %s\n' "${tag:--}" "${dir#"$W"/}/" "$b" "$plan" "$rows")$'\n'
    n=$((n + 1))
  done
  printf '%-6s %-46s %-28s %-46s %s\n' TAG folder backup plan 'ZCode rows backup'
  printf '%s' "$out" | sort -n
  echo "$n edit(s) under $W. Undo one with: bash $S/run.sh rollback <folder> [TAG] (the newest first)"
}
idle() { python3 -I "$S/idle.py"; }
wait_idle() {  # let the agents finish what they are doing: polled every 15 s, 30 min at most
  local out end=$((SECONDS + 1800))
  until out=$(idle); do
    [ $SECONDS -ge $end ] && { echo "ABORT: an agent is still active after 30 min; nothing changed (start go again later)"; exit 3; }
    sleep 15
  done
  echo "    $out"; }
pair() {  # "errors retries" out of one “in … out …” line of the CLI
  local e r
  e=$(grep -oE '[0-9,]+ errors?' <<<"$1" | grep -oE '^[0-9,]+' | tr -d ','); r=$(grep -oE '[0-9,]+ answered on a retr[y]' <<<"$1" | grep -oE '^[0-9,]+' | tr -d ',')
  echo "${e:-0} ${r:-0}"; }
ers() {  # the two sections of the CLI: through magpie, then not through magpie; one "errors retries" pair per line
  local out; out=$(HOME=$1 "$M" usage "$2" 2>&1)
  pair "$(sed -n 2p <<<"$out")"; pair "$(awk '/^not through magpie/{getline; getline; print}' <<<"$out")"; }
counts() { local p; for p in today 7d 30d all; do printf '    %-5s through magpie %s errors · %s retries; not through magpie %s errors · %s retries\n' "$p" $(ers "$1" "$p"); done; }
quit_magpie() {  # graceful first (AppleScript), TERM after 20 s; true once the process and port 3425 are gone
  local n=0
  perl -e 'alarm 20; exec @ARGV' osascript -e 'tell application id "com.yetone.magpie" to quit'; echo "    osascript rc=$?"
  while pgrep -x magpie >/dev/null && [ $n -lt 40 ]; do sleep 0.5; n=$((n + 1)); done
  if pgrep -x magpie >/dev/null; then
    pkill -TERM -x magpie; n=0; while pgrep -x magpie >/dev/null && [ $n -lt 20 ]; do sleep 0.5; n=$((n + 1)); done
  fi
  ! pgrep -x magpie >/dev/null && ! lsof -nP -iTCP:3425 -sTCP:LISTEN >/dev/null 2>&1; }
relaunch() {  # true once the process and the port are back
  local n=0
  open -a magpie
  while [ $n -lt 80 ] && { ! pgrep -x magpie >/dev/null || ! lsof -nP -iTCP:3425 -sTCP:LISTEN >/dev/null 2>&1; }; do sleep 0.5; n=$((n + 1)); done
  [ $n -ge 80 ] && return 1
  pgrep -x magpie | while read -r p; do ps -o pid=,lstart=,command= -p "$p"; done
  lsof -nP -iTCP:3425 -sTCP:LISTEN | awk 'NR>1{print "    LISTEN", $1, $2}'; }
rehearse() {  # both plans on a throw-away copy, counted by the real CLI, before anything live happens
  local ISO rc out mine b a want
  ISO=$(mktemp -d /tmp/magpie-iso.XXXXXX) && chmod 700 "$ISO" || return 1
  mkdir -p "$ISO/home/.config/magpie" "$ISO/home/.zcode/cli/db" && cp "$F" "$ISO/home/.config/magpie/usage.jsonl" && cp "$SETTINGS" "$ISO/home/.config/magpie/" || { rm -rf "$ISO"; return 1; }
  sqlite3 "$ZDB" ".backup '$ISO/home/.zcode/cli/db/db.sqlite'" || { rm -rf "$ISO"; return 1; }   # WAL mode: .backup is the consistent read
  echo "    before:"; counts "$ISO/home"; b=($(ers "$ISO/home" all))
  out="$ISO/apply.txt"
  python3 -I "$S/edit.py" apply --file "$ISO/home/.config/magpie/usage.jsonl" "$TARGETS" > "$out" 2>&1; rc=$?
  if [ -n "$ZCODE" ]; then
    python3 -I "$S/imports.py" apply "$ZCODE" --db "$ISO/home/.zcode/cli/db/db.sqlite" --backup "$ISO/zcode-rows.json" >> "$out" 2>&1 || rc=1
    # the copy's cache, built by the counts just made, holds the pre-edit parse exactly like the live one will
    python3 -I "$S/imports.py" cache --plan "$ZCODE" --home "$ISO/home" --drop >> "$out" 2>&1 || rc=1
  fi
  sed 's/^/    /' "$out"
  echo "    after:"; counts "$ISO/home"; a=($(ers "$ISO/home" all))
  # my idea of what is left must agree with the CLI, or the classification drifted and the plans cannot be trusted
  mine=$(grep -oE 'remaining counted after the edit: [0-9]+ errors · [0-9]+ retries' "$out" | grep -oE '[0-9]+' | paste -sd' ' -)
  [ -n "$mine" ] && [ "$mine" != "${a[0]} ${a[1]}" ] && rc=1 && echo "ABORT: the CLI counts ${a[0]}·${a[1]} through magpie after the edit, the plan expected $mine"
  # and the CLI must have counted those markers before the edit: when it renames them, both readings are 0 and agree over nothing
  took=$(grep -oE 'counted on the planned lines before the edit: [0-9]+ errors · [0-9]+ retries' "$out" | grep -oE '[0-9]+' | paste -sd' ' -)
  [ -n "$took" ] && { [ "${b[0]}" -lt "${took%% *}" ] || [ "${b[1]}" -lt "${took##* }" ]; } && rc=1 \
    && echo "ABORT: the CLI counts ${b[0]}·${b[1]} through magpie before the edit, the plan takes out ${took// /·}: magpie changed what it counts or how it prints (see the !! line of scan.py)"
  if [ -n "$ZCODE" ]; then
    want=$(python3 -I -c 'import json, sys; print(len(json.load(open(sys.argv[1]))["targets"]))' "$ZCODE")
    [ "${a[2]}" != "$((b[2] - want))" ] && rc=1 && echo "ABORT: the CLI counts ${a[2]} import errors after the edit, the plan expected $((b[2] - want)) (stale cache?)"
  fi
  rm -rf "$ISO"
  return $rc; }

[ "$MODE" = list ] && { list; exit 0; }
[ "$MODE" = go ] && TAG=$(next_tag) && echo "TAG $TAG (the next free one)"
[ -n "$TAG" ] || TAG=$(last_tag)
PT=$W/targets-$TAG.json; ZPT=$W/zcode-targets-$TAG.json   # the plans of edit TAG, each kept under its own name once applied
if [ "$MODE" = rollback ]; then
  TARGETS=$PT
  [ -f "$TARGETS" ] || TARGETS=$W/targets.json   # an edit from before the plans were kept per TAG
fi
if [ ! -f "$TARGETS" ]; then
  [ "$MODE" = rollback ] && echo "ABORT: no plan of edit $TAG in $W (neither targets-$TAG.json nor targets.json); it is needed to put the lines back" \
    || echo "ABORT: $TARGETS does not exist"
  exit 2
fi
[ -z "$ZCODE" ] || [ -f "$ZCODE" ] || { echo "ABORT: $ZCODE does not exist"; exit 2; }
BAK=$W/usage.jsonl.before-edit-$TAG; ZBAK=$W/zcode-rows-before-edit-$TAG.json
if [ "$MODE" = rollback ]; then
  [ -f "$BAK" ] || BAK=$W/usage.jsonl.before-edit   # the first edit had no number
  [ -f "$BAK" ] || { echo "ABORT: no backup of edit $TAG in $W"; exit 2; }
  BE=before-rollback-$TAG; AF=after-rollback-$TAG; DT=rollback-$TAG
else
  free; BE=before-$TAG; AF=after-$TAG; DT=$TAG
fi

echo "[0] $(date +%T) idle check"
if [ "$MODE" = go ]; then wait_idle; else idle || { echo "ABORT: an agent is still active; nothing changed (retry later, or use go)"; exit 3; }; fi
if [ "$MODE" = rollback ]; then
  echo "[1] dry run: the rollback on a copy of the log"
  X=$(mktemp -d /tmp/magpie-iso.XXXXXX) && chmod 700 "$X" || exit 4
  cp "$F" "$X/usage.jsonl" && python3 -I "$S/edit.py" rollback --file "$X/usage.jsonl" "$BAK" "$TARGETS" | sed 's/^/    /'; rc=${PIPESTATUS[0]}
  rm -rf "$X"; [ $rc -eq 0 ] || { echo "ABORT: the rollback cannot be done cleanly; nothing changed"; exit 4; }
else
  echo "[1] dry run"
  python3 -I "$S/edit.py" dry --file "$F" "$TARGETS" || { echo "ABORT: dry run failed; nothing changed"; exit 4; }
  echo "[2] rehearsal in an isolated copy"
  rehearse || { echo "ABORT: rehearsal failed; nothing changed"; ls -d /tmp/magpie-iso.* 2>/dev/null; exit 4; }
  [ "$MODE" = check ] && { echo "check passed. Apply only after the user has seen the plan and agreed to the restart."; exit 0; }
fi

echo "[3] baseline ($(date +%T))"
python3 -I "$S/capture.py" "$W" "$BE"; SHA0=$(shasum -a 256 "$F" | cut -d' ' -f1); echo "    sha $SHA0"
echo "[4] quit"
idle || { echo "ABORT: traffic resumed before the quit; nothing changed"; exit 3; }
quit_magpie || { echo "ABORT: magpie would not quit; nothing changed"; exit 5; }
sleep 1
if [ "$MODE" = rollback ]; then
  echo "[5] rollback ($(date +%T))"
  python3 -I "$S/edit.py" rollback "$BAK" "$TARGETS"; rc=$?
  [ $rc -ne 0 ] && { echo "nothing changed; starting magpie again"; open -a magpie; exit 7; }
  [ -f "$ZBAK" ] && { python3 -I "$S/imports.py" restore "$ZBAK" && python3 -I "$S/imports.py" cache --rows "$ZBAK" --drop \
      || echo "WARNING: usage.jsonl is rolled back but the ZCode rows are not (see above); backups are in $W"; } \
    || echo "    no ZCode rows backup for TAG $TAG: nothing to put back in ZCode's database"
else
  cp -p "$F" "$BAK" && chmod 600 "$BAK" || { echo "ABORT: backup failed; nothing changed"; open -a magpie; exit 6; }
  if [ "$(shasum -a 256 "$BAK" | cut -d' ' -f1)" != "$SHA0" ]; then
    echo "    the log changed during shutdown; baseline captured again"; rm -f "$W/$BE-summary.txt" "$W/$BE-usage.csv"; python3 -I "$S/capture.py" "$W" "$BE"
  fi
  # the plans of this edit under their own names, so that a later edit in the same folder cannot overwrite them
  [ "$TARGETS" = "$PT" ] || cp -p "$TARGETS" "$PT" || echo "    WARNING: $PT not saved; rollback $TAG will need $W/targets.json"
  [ -z "$ZCODE" ] || [ "$ZCODE" = "$ZPT" ] || cp -p "$ZCODE" "$ZPT" || echo "    WARNING: $ZPT not saved"
  echo "[5] apply ($(date +%T))"
  python3 -I "$S/edit.py" apply "$BAK" "$TARGETS"; rc=$?
  if [ $rc -eq 0 ] && [ -n "$ZCODE" ]; then
    python3 -I "$S/imports.py" apply "$ZCODE" --backup "$ZBAK" && python3 -I "$S/imports.py" cache --plan "$ZCODE" --drop || rc=7
  fi
  [ $rc -ne 0 ] && {
    cmp -s "$F" "$BAK" && echo "    the live log is identical to the backup (untouched)" \
      || echo "!! the live log WAS edited (backup: $BAK); put it back with: bash $S/run.sh rollback $W $TAG"
    echo "    (which steps ran: the apply: / imports: / cache lines above)"
    open -a magpie; exit 7; }
fi
echo "[6] after capture"
python3 -I "$S/capture.py" "$W" "$AF"
python3 -I "$S/diff.py" "$W" "$DT"
echo "[7] relaunch ($(date +%T))"
relaunch || { echo "ABORT: magpie did not come back within 40 s (the edit itself is complete; backup in $BAK); start it with: open -a magpie"; exit 8; }
echo "[8] final checks ($(date +%T))"
sleep 3
shasum -a 256 "$F" | cut -c1-16; stat -f '%z bytes %Sp %Sm' -t '%H:%M:%S' "$F"; echo "    records: $(wc -l < "$F" | tr -d ' ')"
echo "    live CLI after:"; counts "$HOME"
[ "$MODE" = rollback ] || echo "    plan of this edit kept as: $PT"
[ -f "$ZBAK" ] && echo "    ZCode rows backup: $ZBAK"
exit 0
