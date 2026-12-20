# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Use the shared API client and the routers registered by app.main.

Registering the entire router tree again duplicates FastAPI lifespan handlers
and breaks application startup in later tests.
"""
