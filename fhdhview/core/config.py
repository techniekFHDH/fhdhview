# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import date

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class PriceRow(BaseModel):
    label: str
    price: str
    price_new: str | None = None

class PriceTable(BaseModel):
    prijzen: list[PriceRow] = Field(min_length=1)
    kortingsprijzen: list[PriceRow] = []
    price_start: date | None = None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")
    debug: bool = False
    # admin login: API_PASSWORD when set, else the password behind this hash
    # (python -m scripts.hash_password makes a new one)
    api_password: str | None = None
    api_password_hash: str = (
        "scrypt:65536:8:1:xZ7kxe4MQbL7fFCZDp444A==:"
        "Dq2c6K12Snif1pnW/+Xqbqi7qHKUbjokGbWJ2bO2gjE="
    )
    sql_file_name: str = "database.db"
    update_dir: str = "update"      # shared with docker/update.sh
    timezone: str = "Europe/Amsterdam"

    # Posters: see docs/adr/ADR-003-Film-Posters.md
    posters_enabled: bool = True
    poster_dir: str = "posters"
    poster_height: int = 600
    stills_enabled: bool = True
    still_height: int = 480
    poster_refresh_minutes: int = 60
    poster_retry_hours: int = 6
    poster_website_url: str = "https://filmhuisdenhaag.nl"
    poster_asset_base_url: str = "https://s3.eu-west-1.amazonaws.com/assets.filmhuisdenhaag.nl/"
    tmdb_api_key: str | None = None
    prices: PriceTable = Field(default_factory=lambda: PriceTable(
        prijzen=[
            PriceRow(label="Standaard", price="€ 12,50", price_new="€ 13,00"),
            PriceRow(label="Dagtarief (ma–vr tot 16u)", price="€ 11,00", price_new="€ 11,50"),
            PriceRow(label="Cineville", price="Gratis", price_new="Gratis"),
            PriceRow(label="Lange film (>180 min)", price="€ 15,00", price_new="€ 15,50"),
            PriceRow(label="70MM film", price="€ 15,00", price_new="€ 15,50"),
        ],
        kortingsprijzen=[
            PriceRow(label="Jongeren (t/m 26 jaar)", price="€ 10,00"),
            PriceRow(label="Student Nights", price="€ 5,00"),
            PriceRow(label="CJP", price="€ 10,00"),
            PriceRow(label="Vrienden", price="€ 10,00"),
            PriceRow(label="Kinderfilm (t/m 11 jaar)", price="€ 8,00"),
            PriceRow(label="Ooievaarspas", price="€ 6,50"),
            PriceRow(label="De Volharding", price="€ 9,00"),
        ],
        price_start=date(2026, 12, 1)
    ))

settings = Settings()
