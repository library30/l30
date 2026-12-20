# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from app.models.bookmobile import BookmobileStop
from app.models.multi_branch import Branch, BranchStatus, BranchType, LibrarySystem


@pytest.fixture
async def library_system(test_db):
    system = LibrarySystem(code="BMS", name="Bookmobile Test System", timezone="America/Toronto")
    test_db.add(system)
    await test_db.commit()
    await test_db.refresh(system)
    return system


async def _make_branch(test_db, system, code, name, branch_type):
    branch = Branch(
        library_system_id=system.id,
        code=code,
        name=name,
        branch_type=branch_type.value,
        status=BranchStatus.ACTIVE.value,
    )
    test_db.add(branch)
    await test_db.commit()
    await test_db.refresh(branch)
    return branch


@pytest.fixture
async def bookmobile_branch(test_db, library_system):
    return await _make_branch(test_db, library_system, "BM1", "Bookmobile", BranchType.BOOKMOBILE)


@pytest.fixture
async def second_bookmobile(test_db, library_system):
    return await _make_branch(test_db, library_system, "BM2", "Bookmobile 2", BranchType.BOOKMOBILE)


@pytest.fixture
async def regular_branch(test_db, library_system):
    return await _make_branch(test_db, library_system, "MAIN", "Main Library", BranchType.BRANCH)


@pytest.fixture
async def stop(test_db, bookmobile_branch):
    row = BookmobileStop(
        branch_id=bookmobile_branch.id,
        name="Riverside Senior Center",
        latitude=40.0,
        longitude=-111.0,
    )
    test_db.add(row)
    await test_db.commit()
    await test_db.refresh(row)
    return row


@pytest.fixture
async def bookmobile_role_user(test_db):
    from app.core.security import hash_password
    from app.models.user import User, UserRole

    user = User(
        email="bookmobile.driver@example.com",
        password_hash=hash_password("TestPassword123!"),
        first_name="Bo",
        last_name="Driver",
        role=UserRole.BOOKMOBILE,
        is_active=True,
        email_verified=True,
    )
    test_db.add(user)
    await test_db.commit()
    await test_db.refresh(user)
    return user


async def _authenticated_client(test_db, user):
    """Yield an async client whose get_current_user resolves to `user`."""
    from httpx import AsyncClient, ASGITransport
    from app.core.database import get_db
    from app.api.v1.auth.helpers import get_current_user
    from app.main import app

    async def override_get_db():
        yield test_db

    async def override_get_current_user():
        return user

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_get_current_user
    app.state.setup_complete = True

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
async def patron_client(test_db, test_patron):
    async for client in _authenticated_client(test_db, test_patron):
        yield client


@pytest.fixture
async def bookmobile_role_client(test_db, bookmobile_role_user):
    async for client in _authenticated_client(test_db, bookmobile_role_user):
        yield client
