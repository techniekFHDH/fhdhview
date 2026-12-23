# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

from collections.abc import Sequence
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from fhdhview.api.deps import get_session
from fhdhview.core.config import PriceTable, settings
from fhdhview.models.screening import RemovedScreening, Screening
from fhdhview.schemas.screening import ScreeningRead
from fhdhview.services.posters.keys import film_key
from fhdhview.services.posters.resolver import crop_positions, image_urls

router = APIRouter(prefix="/screenings", tags=["Screenings"])


async def read_with_images(session: AsyncSession, screenings: Sequence[Screening]) -> list[ScreeningRead]:
    urls = await image_urls(session, [s.title for s in screenings])
    crops = await crop_positions(session, list({film_key(s.title) for s in screenings}))
    return [
        ScreeningRead.model_validate(s).model_copy(update={**urls[s.title], "crop": crops.get(film_key(s.title))})
        for s in screenings
    ]


@router.get(
    "",
    response_model=list[ScreeningRead],
    summary="Get upcoming screenings for the infodesk"
)
async def get_infodesk_screenings(
    session: AsyncSession = Depends(get_session)
) -> list[ScreeningRead]:
    now = datetime.now(tz=ZoneInfo(settings.timezone))
    today = now.date()

    query = (
        select(Screening)
        .where(Screening.start > now - timedelta(minutes=10))
        .where(Screening.start < today + timedelta(days=1))
        .where(col(Screening.session).not_in(select(RemovedScreening.session)))
        .order_by(col(Screening.start))
        .limit(8)
    )
    screenings = (await session.exec(query)).all()
    return await read_with_images(session, screenings)


@router.get(
    "/prices",
    response_model=PriceTable,
    summary="Get pricing information"
)
async def get_screening_prices() -> PriceTable:
    return settings.prices
