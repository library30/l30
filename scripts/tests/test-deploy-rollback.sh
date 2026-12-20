#!/bin/sh
# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
# The rollback snapshot must tag the image the live container is running, never :latest
# (by cutover time `compose build` has already moved :latest to the new build).
set -eu
# keep the real exit status: on bash 3.2 (macOS sh) a failed `.` exits with the TRAP's status
STUB=$(mktemp -d); trap 'rc=$?; rm -rf "$STUB"; exit $rc' EXIT
LIB="$(dirname "$0")/../lib/deploy-rollback.sh"
[ -f "$LIB" ] || { echo "FAIL: missing $LIB"; exit 1; }
cat > "$STUB/docker" <<'EOF'
#!/bin/sh
echo "$*" >> "$STUB_LOG"
case "$1" in
    inspect) if [ -n "${STUB_RUNNING:-}" ]; then echo "$STUB_RUNNING"; else exit 1; fi ;;
    tag) exit 0 ;;
    *) exit 0 ;;
esac
EOF
chmod +x "$STUB/docker"
PATH="$STUB:$PATH"; STUB_LOG="$STUB/calls"; export PATH STUB_LOG
. "$LIB"

# Case 1: live container running sha256:old -> rollback-prev points at sha256:old, :latest untouched
STUB_RUNNING=sha256:old111; export STUB_RUNNING; : > "$STUB_LOG"
snapshot_rollback_image l30-backend l30-l30-backend > /dev/null
if grep -qx "tag sha256:old111 l30-l30-backend:rollback-prev" "$STUB_LOG" && ! grep -q "latest" "$STUB_LOG"; then
    echo "PASS: snapshots the image the container is running"
else
    echo "FAIL: expected 'tag sha256:old111 l30-l30-backend:rollback-prev', got:"; cat "$STUB_LOG"; exit 1
fi

# Case 2: no running container -> no tag, still succeeds (first deploy)
unset STUB_RUNNING; : > "$STUB_LOG"
if snapshot_rollback_image l30-backend l30-l30-backend > /dev/null && ! grep -q "^tag" "$STUB_LOG"; then
    echo "PASS: no container -> no tag, rc 0"
else
    echo "FAIL: no-container case"; cat "$STUB_LOG"; exit 1
fi

echo "ALL ROLLBACK TESTS PASSED"
