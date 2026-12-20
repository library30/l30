# SPDX-License-Identifier: AGPL-3.0-or-later
# Arrays compose and db_exec are initialized by backup_compose in backup-compose.sh.
# shellcheck disable=SC2154
# Daily database archives only. Deployment snapshots follow rollback.sh's
# separate code and environment restore path.
daily_archives() {
    local file
    LATEST=""
    for file in "$BACKUP_BASE"/daily/l30_backup_*.sql.gz{,.age} \
                "$BACKUP_BASE"/database/lsc_database_*.sql.gz; do
        [[ -f "$file" && ! -L "$file" ]] || continue
        if [[ -z "$LATEST" || "$file" -nt "$LATEST" ]]; then
            LATEST=$file
        fi
        if [[ $1 == list ]]; then printf '  %s\n' "$file"; fi
    done
}

daily_sql() {
    if [[ "$LATEST" == *.age ]]; then
        age --decrypt -i "$BACKUP_AGE_IDENTITY_FILE" "$LATEST" | gzip -dc
    else
        gzip -dc "$LATEST"
    fi
}

# Use a subshell so cleanup traps cannot escape into deployment rollback.
restore_daily() (
    set -euo pipefail
    trap - ERR
    local mode=${1:---latest} requested=${2:-}
    if [[ -n "$requested" ]]; then
        case "$requested" in
            */*) echo "Use just the archive filename from --list." >&2; exit 1 ;;
            l30_backup_*.sql.gz|l30_backup_*.sql.gz.age) LATEST="$BACKUP_BASE/daily/$requested" ;;
            lsc_database_*.sql.gz) LATEST="$BACKUP_BASE/database/$requested" ;;
            *) echo "Unknown archive name." >&2; exit 1 ;;
        esac
        [[ -f "$LATEST" && ! -L "$LATEST" ]] || { echo "Archive unavailable." >&2; exit 1; }
    else
        daily_archives latest
    fi
    if [[ -z "$LATEST" ]]; then
        echo "No daily database backups found in $BACKUP_BASE" >&2
        exit 1
    fi
    echo "Selected daily backup: $LATEST"
    if [[ "$LATEST" == *.age ]]; then
        if [[ ! -r "${BACKUP_AGE_IDENTITY_FILE:-}" ]] || ! command -v age >/dev/null; then
            echo 'Encrypted backup requires age and a readable BACKUP_AGE_IDENTITY_FILE.' >&2
            exit 1
        fi
    fi
    backup_compose "$SCRIPT_DIR"
    backup_database
    if [[ "$DB_NAME" == postgres || "$DB_NAME" == template[01] ]]; then
        echo 'Refusing to replace a PostgreSQL maintenance database.' >&2
        exit 1
    fi
    if [[ "$mode" != --verify ]]; then
        echo "Replace database $DB_NAME using a trusted L30 archive? The previous database will be retained."
        read -r -p "Type ROLLBACK to proceed: " answer
        [[ "$answer" == ROLLBACK ]] || { echo "Cancelled"; exit 1; }
    fi

    local suffix="${TIMESTAMP}_$$" staged=false restart=false
    local stage="l30_restore_$suffix" previous="l30_previous_$suffix"
    local psql=("${db_exec[@]}" psql -X -q -v ON_ERROR_STOP=1 -U "$DB_USER")
    finish_daily() {
        local status=$?
        if $staged; then
            "${db_exec[@]}" dropdb -U "$DB_USER" "$stage" || echo "Check temporary database $stage" >&2
        fi
        if $restart; then
            "${compose[@]}" start "${services[@]}" || status=1
        fi
        exit "$status"
    }
    trap finish_daily EXIT
    "${db_exec[@]}" createdb -U "$DB_USER" -T template0 "$stage"
    staged=true
    daily_sql | "${psql[@]}" -d "$stage" >/dev/null
    "${psql[@]}" -d "$stage" -c 'SELECT 1 FROM public.users, public.checkouts, public.catalog_items LIMIT 0' >/dev/null

    if [[ "$mode" == --verify ]]; then
        "${db_exec[@]}" dropdb -U "$DB_USER" "$stage"
        staged=false
        echo "Archive restored and core tables checked. The active database was left in place."
        exit 0
    fi

    # Stop only running app services. If another connection is still using
    # the database, PostgreSQL rejects the rename and rolls back both names.
    local running service services=()
    running=$("${compose[@]}" ps --services --status running)
    for service in $APP_SERVICES; do
        if grep -Fxq "$service" <<< "$running"; then services+=("$service"); fi
    done
    if (( ${#services[@]} )); then
        restart=true
        "${compose[@]}" stop "${services[@]}"
    fi
    "${psql[@]}" -d postgres -v current_db="$DB_NAME" -v previous="$previous" -v stage="$stage" <<'SQL'
BEGIN;
ALTER DATABASE :"current_db" RENAME TO :"previous";
ALTER DATABASE :"stage" RENAME TO :"current_db";
COMMIT;
SQL
    staged=false
    echo "Restored $DB_NAME. Previous database retained as $previous."
)
