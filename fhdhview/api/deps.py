# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import secrets
from collections.abc import AsyncGenerator

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlmodel.ext.asyncio.session import AsyncSession

from fhdhview.core.config import settings
from fhdhview.core.database import async_session
from fhdhview.core.passwords import verify_password

security = HTTPBasic()


async def get_session() -> AsyncGenerator[AsyncSession]:
    async with async_session() as session:
        yield session


def _password_ok(password: str) -> bool:
    if settings.api_password:
        return secrets.compare_digest(password.encode(), settings.api_password.encode())
    return verify_password(password, settings.api_password_hash)


def check_auth(credentials: HTTPBasicCredentials = Depends(security)):
    if not settings.api_password and not settings.api_password_hash:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No admin password set",
        )
    if not _password_ok(credentials.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Basic"},
        )
