# SPDX-License-Identifier: AGPL-3.0-or-later
# Sourced by the daily backup and recovery commands. Both Compose files ship
# in a clone. Only operator deployments have a .env.prod.
backup_compose() {
    local root=$1 env_file="$1/.env" compose_file="$1/docker-compose.dist.yml"
    if [[ -f "$root/.env.prod" ]]; then
        env_file="$root/.env.prod"
        compose_file="$root/docker-compose.prod.yml"
    fi
    if [[ ! -f "$env_file" || ! -f "$compose_file" ]]; then
        echo "Missing settings or Compose file: $env_file, $compose_file" >&2
        return 1
    fi
    compose=(docker compose --env-file "$env_file" -f "$compose_file")
    db_exec=("${compose[@]}" exec -T database)
}

backup_settings() {
    # Let Compose parse dotenv syntax. Never execute a library's settings as shell code.
    local settings key value
    settings=$("${compose[@]}" config --environment | awk '/^(BACKUP_AGE_RECIPIENTS_FILE|ALLOW_UNENCRYPTED_BACKUP|BACKUP_WEBHOOK_URL|BACKUP_RCLONE_REMOTE|BACKUP_RCLONE_PATH|BACKUP_S3_BUCKET)=/')
    while IFS='=' read -r key value; do
        [[ -n "$key" ]] || continue
        printf -v "$key" '%s' "$value"
    done <<< "$settings"
}

backup_database() {
    # Read the database identity from the selected service, including custom names.
    DB_USER=$("${db_exec[@]}" printenv POSTGRES_USER </dev/null)
    DB_NAME=$("${db_exec[@]}" printenv POSTGRES_DB </dev/null)
    [[ -n "$DB_USER" && -n "$DB_NAME" ]]
}
