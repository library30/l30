#!/bin/bash
# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later

################################################################################
# L30 Library System - Rollback Script
################################################################################
# Version: 1.0.0
# Purpose: Restore system from deployment or daily backup
# Usage: ./rollback.sh <backup_directory>
#        ./rollback.sh --latest
#        ./rollback.sh --list
################################################################################

set -e
set -o pipefail

# Color codes for output (matches deploy.sh)
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Deployment snapshots retain their original Compose selection. Daily restores
# select the matching environment and Compose file in backup_compose.
if [ -f "$SCRIPT_DIR/docker-compose.prod.yml" ]; then
    COMPOSE_FILE="$SCRIPT_DIR/docker-compose.prod.yml"
elif [ -f "$SCRIPT_DIR/docker-compose.dist.yml" ]; then
    COMPOSE_FILE="$SCRIPT_DIR/docker-compose.dist.yml"
else
    echo -e "${RED}[-]${NC} No docker-compose.prod.yml or docker-compose.dist.yml found in $SCRIPT_DIR" >&2
    exit 1
fi

BACKUP_BASE="$SCRIPT_DIR/backups"
source "$SCRIPT_DIR/scripts/lib/backup-compose.sh"
source "$SCRIPT_DIR/scripts/lib/daily-restore.sh"
TIMESTAMP=$(date +%Y%m%d-%H%M%S)
LOG_FILE="$SCRIPT_DIR/logs/rollback-${TIMESTAMP}.log"
START_TIME=$(date +%s)

# Database configuration
DB_CONTAINER="l30-database"
DB_USER="l30"
DB_NAME="l30_library"

# Containers to stop during rollback (leave database and redis running)
APP_SERVICES="l30-backend frontend nginx"

################################################################################
# Helper Functions
################################################################################

log() {
    echo -e "${BLUE}[$(date +'%Y-%m-%d %H:%M:%S')]${NC} $1" | tee -a "$LOG_FILE"
}

log_success() {
    echo -e "${GREEN}[+]${NC} $1" | tee -a "$LOG_FILE"
}

log_error() {
    echo -e "${RED}[-]${NC} $1" | tee -a "$LOG_FILE"
}

log_warning() {
    echo -e "${YELLOW}[!]${NC} $1" | tee -a "$LOG_FILE"
}

log_section() {
    echo "" | tee -a "$LOG_FILE"
    echo -e "${BLUE}========================================${NC}" | tee -a "$LOG_FILE"
    echo -e "${BLUE}$1${NC}" | tee -a "$LOG_FILE"
    echo -e "${BLUE}========================================${NC}" | tee -a "$LOG_FILE"
    echo "" | tee -a "$LOG_FILE"
}

elapsed_time() {
    local end_time=$(date +%s)
    local duration=$((end_time - START_TIME))
    local minutes=$(( (duration % 3600) / 60 ))
    local seconds=$(( duration % 60 ))
    printf "%02d:%02d" $minutes $seconds
}

cleanup_on_error() {
    log_error "Rollback encountered an error on line $1"
    log_error "Check log file: $LOG_FILE"
    log_warning "System may be in an inconsistent state"
    log_warning "Database and Redis containers should still be running"
    log_warning "Try restarting app containers: docker compose -f $COMPOSE_FILE up -d"
    exit 1
}

trap 'cleanup_on_error $LINENO' ERR

################################################################################
# Argument Parsing
################################################################################

show_usage() {
    echo "Usage: ./rollback.sh <backup_directory>"
    echo "       ./rollback.sh --verify [archive-name]"
    echo "       ./rollback.sh --restore <archive-name>"
    echo "       ./rollback.sh --latest"
    echo "       ./rollback.sh --list"
    echo ""
    echo "Arguments:"
    echo "  <backup_directory>  Path to a deployment backup directory"
    echo "  --latest            Use the most recent daily database backup"
    echo "  --list              List available backups and exit"
    echo "  --help              Show this help message"
    echo ""
    echo "Examples:"
    echo "  ./rollback.sh /opt/l30/backups/deployment-20260319-140000"
    echo "  ./rollback.sh --latest"
}

list_backups() {
    echo ""
    echo -e "${BLUE}Available Deployment Backups:${NC}"
    echo "-------------------------------------------"
    local found_deployment=false
    if [ -d "$BACKUP_BASE" ]; then
        for dir in "$BACKUP_BASE"/deployment-*/; do
            if [ -d "$dir" ]; then
                found_deployment=true
                local manifest="$dir/MANIFEST.txt"
                local created="unknown"
                if [ -f "$manifest" ]; then
                    created=$(grep "^Created:" "$manifest" | sed 's/Created: //' || echo "unknown")
                fi
                local size=$(du -sh "$dir" 2>/dev/null | cut -f1)
                echo -e "  ${GREEN}${dir}${NC}  (${size}, created: ${created})"
            fi
        done
    fi
    if [ "$found_deployment" = false ]; then
        echo "  (none found)"
    fi

    echo ""
    echo -e "${BLUE}Available Daily Database Backups:${NC}"
    echo "-------------------------------------------"
    daily_archives list
    if [[ -z "$LATEST" ]]; then echo "  (none found)"; fi
    echo ""
}

# Parse arguments
if [ $# -eq 0 ]; then
    log_error "No backup specified"
    show_usage
    exit 1
fi

BACKUP_DIR=""
BACKUP_TYPE=""  # "deployment" or "daily"
DB_BACKUP_FILE=""

case "$1" in
    --help|-h)
        show_usage
        exit 0
        ;;
    --list)
        list_backups
        exit 0
        ;;
    --latest|--verify|--restore)
        trap - ERR
        if [[ $# -gt 2 || ($1 == --latest && $# != 1) || ($1 == --restore && $# != 2) || ($# == 2 && -z ${2:-}) ]]; then
            show_usage >&2
            exit 1
        fi
        if [[ -d "$SCRIPT_DIR/.l30-install" ]]; then
            if [[ -e "$SCRIPT_DIR/.env.prod" || -n "${COMPOSE_PROJECT_NAME:-}" ]]; then
                echo "Remove conflicting Compose settings before guided recovery." >&2
                exit 1
            fi
            exec 9>>"$SCRIPT_DIR/.l30-install/lock"
            python3 -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)' || {
                echo "Another installation or recovery is running." >&2
                exit 1
            }
        fi
        restore_daily "$1" "${2:-}"
        exit 0
        ;;
    *)
        if [[ -f "$SCRIPT_DIR/.l30-install/project" ]]; then
            echo "Use ./update.py rollback for guided app updates or --restore for a daily archive." >&2
            exit 1
        fi
        BACKUP_DIR="$1"
        BACKUP_TYPE="deployment"
        ;;
esac

################################################################################
# Validation
################################################################################

mkdir -p "$SCRIPT_DIR/logs"

log_section "VALIDATION"

log "Rollback started at $(date)"
log "Backup source: ${BACKUP_DIR}"
log "Backup type: ${BACKUP_TYPE}"

# Validate backup directory exists
if [ ! -d "$BACKUP_DIR" ]; then
    log_error "Backup directory does not exist: $BACKUP_DIR"
    exit 1
fi
log_success "Backup directory exists"

# Validate backup contents based on type
if [ "$BACKUP_TYPE" = "deployment" ]; then
    # Check for database backup (required)
    if [ -f "$BACKUP_DIR/database_backup.dump" ]; then
        DB_BACKUP_FILE="$BACKUP_DIR/database_backup.dump"
        log_success "Found database backup: database_backup.dump ($(du -h "$DB_BACKUP_FILE" | cut -f1))"
    else
        log_error "Required file missing: database_backup.dump"
        log "Available files in backup directory:"
        ls -la "$BACKUP_DIR" 2>/dev/null | tee -a "$LOG_FILE"
        exit 1
    fi

    # Check for optional files
    if [ -f "$BACKUP_DIR/backend_code.tar.gz" ]; then
        log_success "Found backend code archive ($(du -h "$BACKUP_DIR/backend_code.tar.gz" | cut -f1))"
    else
        log_warning "Backend code archive not found (will skip code restore)"
    fi

    if [ -f "$BACKUP_DIR/frontend_code.tar.gz" ]; then
        log_success "Found frontend code archive ($(du -h "$BACKUP_DIR/frontend_code.tar.gz" | cut -f1))"
    else
        log_warning "Frontend code archive not found (will skip code restore)"
    fi

    if [ -f "$BACKUP_DIR/.env.backup" ]; then
        log_success "Found environment backup"
    else
        log_warning "Environment backup not found"
    fi

    if [ -f "$BACKUP_DIR/redis_backup.rdb" ]; then
        log_success "Found Redis backup"
    else
        log_warning "Redis backup not found (will skip Redis restore)"
    fi

    if [ -f "$BACKUP_DIR/user_uploads.tar.gz" ]; then
        log_success "Found user uploads archive"
    else
        log_warning "User uploads archive not found (will skip uploads restore)"
    fi

    if [ -f "$BACKUP_DIR/MANIFEST.txt" ]; then
        log_success "Found backup manifest"
        log "Manifest contents:"
        cat "$BACKUP_DIR/MANIFEST.txt" | tee -a "$LOG_FILE"
    fi
fi

# Verify database container is running
if ! docker ps --format '{{.Names}}' | grep -q "^${DB_CONTAINER}$"; then
    log_error "Database container $DB_CONTAINER is not running"
    log "Running containers:"
    docker ps --format '{{.Names}}' | tee -a "$LOG_FILE"
    exit 1
fi
log_success "Database container is running"

# Verify docker compose file exists
if [ ! -f "$COMPOSE_FILE" ]; then
    # Fall back to docker-compose.yml
    COMPOSE_FILE="$SCRIPT_DIR/docker-compose.yml"
    if [ ! -f "$COMPOSE_FILE" ]; then
        log_error "No docker compose file found"
        exit 1
    fi
    log_warning "Using fallback compose file: $COMPOSE_FILE"
fi
log_success "Docker compose file found: $COMPOSE_FILE"

log_success "Validation passed"

################################################################################
# Confirmation
################################################################################

log_section "CONFIRMATION"

echo ""
echo -e "${YELLOW}=================================================================================${NC}"
echo -e "${YELLOW}  WARNING: This will perform a DESTRUCTIVE rollback operation${NC}"
echo -e "${YELLOW}=================================================================================${NC}"
echo ""
echo "  The following actions will be performed:"
echo ""
echo "  1. Stop application containers (backend, frontend, nginx)"
echo "  2. Restore database from: $DB_BACKUP_FILE"

if [ "$BACKUP_TYPE" = "deployment" ]; then
    STEP=3
    if [ -f "$BACKUP_DIR/backend_code.tar.gz" ]; then
        echo "  ${STEP}. Restore backend code from backup"
        STEP=$((STEP + 1))
    fi
    if [ -f "$BACKUP_DIR/frontend_code.tar.gz" ]; then
        echo "  ${STEP}. Restore frontend code from backup"
        STEP=$((STEP + 1))
    fi
    if [ -f "$BACKUP_DIR/.env.backup" ]; then
        echo "  ${STEP}. Restore environment file from backup"
        STEP=$((STEP + 1))
    fi
    if [ -f "$BACKUP_DIR/user_uploads.tar.gz" ]; then
        echo "  ${STEP}. Restore user uploads from backup"
        STEP=$((STEP + 1))
    fi
fi

echo "  *. Restart all containers"
echo "  *. Run health checks"
echo ""
echo -e "${RED}  This CANNOT be undone. The current database will be overwritten.${NC}"
echo ""

read -p "  Type 'ROLLBACK' to proceed: " confirmation
if [ "$confirmation" != "ROLLBACK" ]; then
    log_error "Rollback cancelled by user"
    exit 1
fi

echo ""
log "User confirmed rollback"

################################################################################
# Pre-Rollback Snapshot
################################################################################

log_section "PRE-ROLLBACK SNAPSHOT"

# Take a quick snapshot of the current database before we overwrite it
SNAPSHOT_DIR="$BACKUP_BASE/pre-rollback-${TIMESTAMP}"
mkdir -p "$SNAPSHOT_DIR"

log "Creating pre-rollback database snapshot..."
if docker exec "$DB_CONTAINER" pg_dump -U "$DB_USER" "$DB_NAME" -F c -f "/backups/pre-rollback-${TIMESTAMP}.dump" 2>> "$LOG_FILE"; then
    # Move from the container-mounted backups dir to our snapshot dir
    if [ -f "$BACKUP_BASE/pre-rollback-${TIMESTAMP}.dump" ]; then
        mv "$BACKUP_BASE/pre-rollback-${TIMESTAMP}.dump" "$SNAPSHOT_DIR/database_snapshot.dump"
        log_success "Pre-rollback snapshot saved: $SNAPSHOT_DIR/database_snapshot.dump ($(du -h "$SNAPSHOT_DIR/database_snapshot.dump" | cut -f1))"
    else
        log_warning "Pre-rollback snapshot file not found at expected path"
    fi
else
    log_warning "Could not create pre-rollback snapshot (proceeding anyway)"
fi

# Save current .env
if [ -f "$SCRIPT_DIR/.env" ]; then
    cp "$SCRIPT_DIR/.env" "$SNAPSHOT_DIR/.env.pre-rollback"
    log_success "Current .env saved to snapshot"
fi

log_success "Pre-rollback snapshot complete: $SNAPSHOT_DIR"

################################################################################
# Stop Application Containers
################################################################################

log_section "STOPPING APPLICATION CONTAINERS"

log "Stopping backend, frontend, and nginx containers..."
log "Database and Redis will remain running"

cd "$SCRIPT_DIR"

# Detect compose command
COMPOSE_CMD="docker compose"
if ! docker compose version > /dev/null 2>&1; then
    COMPOSE_CMD="docker-compose"
fi

for service in $APP_SERVICES; do
    log "Stopping $service..."
    $COMPOSE_CMD -f "$COMPOSE_FILE" stop "$service" 2>&1 | tee -a "$LOG_FILE" || log_warning "Could not stop $service (may not be running)"
    log_success "Stopped $service"
done

log_success "Application containers stopped"

################################################################################
# Restore Database
################################################################################

log_section "DATABASE RESTORE"

log "Restoring database: $DB_NAME"
log "Backup file: $DB_BACKUP_FILE"

# Disable ERR trap temporarily for pg_restore (it returns non-zero on warnings)
trap - ERR

if [ "$BACKUP_TYPE" = "deployment" ]; then
    # Deployment backup: pg_dump custom format (.dump)
    log "Backup format: pg_dump custom format"

    # Copy the dump file into the container-accessible backups volume
    DUMP_FILENAME="rollback-restore-${TIMESTAMP}.dump"
    cp "$DB_BACKUP_FILE" "$BACKUP_BASE/$DUMP_FILENAME" 2>> "$LOG_FILE"

    # Terminate existing connections to the database
    log "Terminating existing database connections..."
    docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d postgres -c \
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '${DB_NAME}' AND pid <> pg_backend_pid();" \
        >> "$LOG_FILE" 2>&1 || true

    # Drop and recreate the database
    log "Dropping and recreating database..."
    docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d postgres -c "DROP DATABASE IF EXISTS ${DB_NAME};" 2>&1 | tee -a "$LOG_FILE"
    docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d postgres -c "CREATE DATABASE ${DB_NAME} OWNER ${DB_USER};" 2>&1 | tee -a "$LOG_FILE"

    # Restore from custom format dump
    log "Restoring from custom format dump (this may take several minutes)..."
    docker exec "$DB_CONTAINER" pg_restore -U "$DB_USER" -d "$DB_NAME" --no-owner --no-acl "/backups/$DUMP_FILENAME" 2>&1 | tee -a "$LOG_FILE"
    RESTORE_EXIT=$?

    if [ $RESTORE_EXIT -ne 0 ]; then
        log_warning "pg_restore exited with code $RESTORE_EXIT (non-fatal warnings are normal)"
    fi

    # Clean up copied file
    rm -f "$BACKUP_BASE/$DUMP_FILENAME"
fi

# Re-enable ERR trap
trap 'cleanup_on_error $LINENO' ERR

# Verify restore
log "Verifying database restore..."
TABLE_COUNT=$(docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -t -c \
    "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'public';" 2>> "$LOG_FILE" | tr -d ' ')

if [ -n "$TABLE_COUNT" ] && [ "$TABLE_COUNT" -gt 0 ]; then
    log_success "Database restored successfully ($TABLE_COUNT tables)"
else
    log_error "Database restore may have failed: found $TABLE_COUNT tables"
    log_error "Check log file: $LOG_FILE"
fi

# Show table summary
log "Database table summary:"
docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -c \
    "SELECT schemaname, COUNT(*) as table_count FROM pg_tables WHERE schemaname = 'public' GROUP BY schemaname;" \
    2>> "$LOG_FILE" | tee -a "$LOG_FILE"

log_success "Database restore complete"

################################################################################
# Restore Code Archives (deployment backups only)
################################################################################

if [ "$BACKUP_TYPE" = "deployment" ]; then
    log_section "CODE RESTORE"

    # Restore backend code
    if [ -f "$BACKUP_DIR/backend_code.tar.gz" ]; then
        log "Restoring backend code..."
        if tar -tzf "$BACKUP_DIR/backend_code.tar.gz" > /dev/null 2>&1; then
            tar -xzf "$BACKUP_DIR/backend_code.tar.gz" -C "$SCRIPT_DIR" 2>&1 | tee -a "$LOG_FILE"
            log_success "Backend code restored"
        else
            log_error "Backend code archive is corrupt, skipping"
        fi
    fi

    # Restore frontend code
    if [ -f "$BACKUP_DIR/frontend_code.tar.gz" ]; then
        log "Restoring frontend code..."
        if tar -tzf "$BACKUP_DIR/frontend_code.tar.gz" > /dev/null 2>&1; then
            tar -xzf "$BACKUP_DIR/frontend_code.tar.gz" -C "$SCRIPT_DIR" 2>&1 | tee -a "$LOG_FILE"
            log_success "Frontend code restored"
        else
            log_error "Frontend code archive is corrupt, skipping"
        fi
    fi

    # Restore environment file
    if [ -f "$BACKUP_DIR/.env.backup" ]; then
        log "Restoring environment file..."
        cp "$BACKUP_DIR/.env.backup" "$SCRIPT_DIR/.env"
        log_success "Environment file restored"
    fi

    # Restore user uploads
    if [ -f "$BACKUP_DIR/user_uploads.tar.gz" ]; then
        log "Restoring user uploads..."
        if tar -tzf "$BACKUP_DIR/user_uploads.tar.gz" > /dev/null 2>&1; then
            tar -xzf "$BACKUP_DIR/user_uploads.tar.gz" -C "$SCRIPT_DIR" 2>&1 | tee -a "$LOG_FILE"
            log_success "User uploads restored"
        else
            log_error "User uploads archive is corrupt, skipping"
        fi
    fi

    log_success "Code restore complete"
fi

################################################################################
# Restart All Containers
################################################################################

log_section "RESTARTING CONTAINERS"

log "Starting all containers..."
cd "$SCRIPT_DIR"

$COMPOSE_CMD -f "$COMPOSE_FILE" up -d 2>&1 | tee -a "$LOG_FILE"

log "Waiting for services to start (30 seconds)..."
sleep 30

# Show container status
log "Container status:"
$COMPOSE_CMD -f "$COMPOSE_FILE" ps 2>&1 | tee -a "$LOG_FILE"

# Verify all containers are running
ALL_UP=true
for service in database redis $APP_SERVICES; do
    CONTAINER="l30-${service}"
    if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
        log_success "$service is running"
    else
        log_error "$service is NOT running"
        ALL_UP=false
    fi
done

if [ "$ALL_UP" = false ]; then
    log_error "Not all containers are running"
    log "Showing recent logs for troubleshooting..."
    $COMPOSE_CMD -f "$COMPOSE_FILE" logs --tail=20 2>&1 | tee -a "$LOG_FILE"
fi

log_success "Container restart complete"

################################################################################
# Health Checks
################################################################################

log_section "HEALTH CHECKS"

# Backend health check
log "Checking backend health..."
MAX_RETRIES=12
RETRY_COUNT=0
BACKEND_HEALTHY=false

while [ $RETRY_COUNT -lt $MAX_RETRIES ]; do
    HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8804/api/v1/health 2>/dev/null || echo "000")
    if [ "$HTTP_CODE" = "200" ]; then
        BACKEND_HEALTHY=true
        log_success "Backend health check passed (HTTP $HTTP_CODE)"
        HEALTH_RESPONSE=$(curl -s http://localhost:8804/api/v1/health 2>/dev/null)
        if command -v jq > /dev/null 2>&1 && echo "$HEALTH_RESPONSE" | jq . > /dev/null 2>&1; then
            echo "$HEALTH_RESPONSE" | jq '.' | tee -a "$LOG_FILE"
        else
            echo "$HEALTH_RESPONSE" | tee -a "$LOG_FILE"
        fi
        break
    else
        RETRY_COUNT=$((RETRY_COUNT + 1))
        if [ $RETRY_COUNT -lt $MAX_RETRIES ]; then
            log "Backend not ready (HTTP $HTTP_CODE), retrying ($RETRY_COUNT/$MAX_RETRIES)..."
            sleep 5
        fi
    fi
done

if [ "$BACKEND_HEALTHY" = false ]; then
    log_error "Backend health check failed after $MAX_RETRIES attempts"
    log_warning "Check backend logs: $COMPOSE_CMD -f $COMPOSE_FILE logs l30-backend"
fi

# Frontend health check
log "Checking frontend accessibility..."
FRONTEND_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:808181 2>/dev/null || echo "000")
if [ "$FRONTEND_CODE" = "200" ] || [ "$FRONTEND_CODE" = "304" ]; then
    log_success "Frontend accessible (HTTP $FRONTEND_CODE)"
else
    log_warning "Frontend returned HTTP $FRONTEND_CODE (may still be starting)"
fi

# Nginx health check
log "Checking nginx..."
NGINX_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8081 2>/dev/null || echo "000")
if [ "$NGINX_CODE" != "000" ]; then
    log_success "Nginx responding (HTTP $NGINX_CODE)"
else
    log_warning "Nginx not responding on port 80"
fi

# Database connectivity check
log "Checking database connectivity..."
DB_CHECK=$(docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -c "SELECT 1;" 2>&1)
if echo "$DB_CHECK" | grep -q "1"; then
    log_success "Database accepting connections"
else
    log_error "Database connectivity check failed"
fi

log_success "Health checks complete"

################################################################################
# Rollback Report
################################################################################

log_section "ROLLBACK REPORT"

echo "" | tee -a "$LOG_FILE"
echo "================================================================================" | tee -a "$LOG_FILE"
echo " L30 Library System - Rollback Report" | tee -a "$LOG_FILE"
echo "================================================================================" | tee -a "$LOG_FILE"
echo "" | tee -a "$LOG_FILE"
echo " Rollback Time:       $(date)" | tee -a "$LOG_FILE"
echo " Duration:            $(elapsed_time)" | tee -a "$LOG_FILE"
echo " Backup Source:       $BACKUP_DIR" | tee -a "$LOG_FILE"
echo " Backup Type:         $BACKUP_TYPE" | tee -a "$LOG_FILE"
echo " DB Backup File:      $DB_BACKUP_FILE" | tee -a "$LOG_FILE"
echo " Pre-rollback Snap:   $SNAPSHOT_DIR" | tee -a "$LOG_FILE"
echo " Log File:            $LOG_FILE" | tee -a "$LOG_FILE"
echo "" | tee -a "$LOG_FILE"
echo " Restored Components:" | tee -a "$LOG_FILE"
echo "   [+] Database ($TABLE_COUNT tables)" | tee -a "$LOG_FILE"

if [ "$BACKUP_TYPE" = "deployment" ]; then
    [ -f "$BACKUP_DIR/backend_code.tar.gz" ] && echo "   [+] Backend code" | tee -a "$LOG_FILE"
    [ -f "$BACKUP_DIR/frontend_code.tar.gz" ] && echo "   [+] Frontend code" | tee -a "$LOG_FILE"
    [ -f "$BACKUP_DIR/.env.backup" ] && echo "   [+] Environment file" | tee -a "$LOG_FILE"
    [ -f "$BACKUP_DIR/user_uploads.tar.gz" ] && echo "   [+] User uploads" | tee -a "$LOG_FILE"
fi

echo "" | tee -a "$LOG_FILE"
echo " Health Status:" | tee -a "$LOG_FILE"
if [ "$BACKEND_HEALTHY" = true ]; then
    echo "   [+] Backend:  HEALTHY" | tee -a "$LOG_FILE"
else
    echo "   [-] Backend:  UNHEALTHY" | tee -a "$LOG_FILE"
fi
echo "   [*] Frontend: HTTP $FRONTEND_CODE" | tee -a "$LOG_FILE"
echo "   [*] Nginx:    HTTP $NGINX_CODE" | tee -a "$LOG_FILE"
echo "" | tee -a "$LOG_FILE"
echo " To undo this rollback, use the pre-rollback snapshot:" | tee -a "$LOG_FILE"
echo "   ./rollback.sh $SNAPSHOT_DIR" | tee -a "$LOG_FILE"
echo "" | tee -a "$LOG_FILE"
echo "================================================================================" | tee -a "$LOG_FILE"
echo "" | tee -a "$LOG_FILE"

# Remove the ERR trap since we completed successfully
trap - ERR

if [ "$BACKEND_HEALTHY" = true ]; then
    log_success "ROLLBACK COMPLETED SUCCESSFULLY in $(elapsed_time)"
else
    log_warning "ROLLBACK COMPLETED WITH WARNINGS in $(elapsed_time)"
    log_warning "Backend health check did not pass -- investigate before considering this rollback complete"
fi

exit 0
