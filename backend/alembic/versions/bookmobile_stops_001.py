# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Add bookmobile_stops and bookmobile_visits tables.

Revision ID: bookmobile_stops_001
Revises: challenger_pii_001
Create Date: 2026-12-13

Bookmobile stops are named places a bookmobile branch serves; visits are dated
slots at a stop that staff can cancel. Public schedule pages read both.

Additive: two new tables, nothing existing is altered.

Idempotent: CREATE TABLE / CREATE INDEX IF NOT EXISTS because init_db.py
auto-creates tables from SQLAlchemy model metadata at container startup,
before alembic runs. Index names match the model's (ix_<table>_<column>) so
prod doesn't end up with duplicates next to the ones init_db creates.
"""

from alembic import op

revision = "bookmobile_stops_001"
down_revision = "challenger_pii_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE IF NOT EXISTS bookmobile_stops ("
        "id SERIAL PRIMARY KEY, "
        "branch_id INTEGER NOT NULL REFERENCES branches(id) ON DELETE CASCADE, "
        "name VARCHAR(200) NOT NULL, "
        "address_line1 VARCHAR(255), "
        "city VARCHAR(100), "
        "state VARCHAR(2), "
        "zip_code VARCHAR(10), "
        "latitude DOUBLE PRECISION, "
        "longitude DOUBLE PRECISION, "
        "location_notes VARCHAR(255), "
        "is_active BOOLEAN NOT NULL DEFAULT TRUE, "
        "display_order INTEGER DEFAULT 0, "
        "created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(), "
        "updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()"
        ")"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_bookmobile_stops_id ON bookmobile_stops (id)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_bookmobile_stops_branch_id ON bookmobile_stops (branch_id)"
    )
    op.execute(
        "CREATE TABLE IF NOT EXISTS bookmobile_visits ("
        "id SERIAL PRIMARY KEY, "
        "stop_id INTEGER NOT NULL REFERENCES bookmobile_stops(id) ON DELETE CASCADE, "
        "visit_date DATE NOT NULL, "
        "start_time TIME NOT NULL, "
        "end_time TIME NOT NULL, "
        "status VARCHAR(20) NOT NULL DEFAULT 'scheduled', "
        "cancellation_reason VARCHAR(255), "
        "cancelled_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL, "
        "cancelled_at TIMESTAMP WITH TIME ZONE, "
        "created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL, "
        "created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(), "
        "updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(), "
        "CONSTRAINT uq_bookmobile_visit_slot UNIQUE (stop_id, visit_date, start_time)"
        ")"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_bookmobile_visits_id ON bookmobile_visits (id)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_bookmobile_visits_visit_date "
        "ON bookmobile_visits (visit_date)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS bookmobile_visits")
    op.execute("DROP TABLE IF EXISTS bookmobile_stops")
