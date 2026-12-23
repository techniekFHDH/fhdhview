# FHDH View

## Description

Filmhuis Den Haag schedule viewer using FastAPI and SQLModel.

Ingests a ScreenWriter XML file with theater screening schedule.

Backend has an API with a main ticketing booth overview and theater hall specific endpoints.

The endpoint serves the 8 upcoming screenings for the day. The frontend automatically refreshes to update its view with the current information.

## Endpoints

* GET `/admin` - upload form protected with Basic Auth
* POST `/admin/upload` - upload endpoint (ScreenWriter XML or a bundle) protected with Basic Auth
* GET `/admin/status` - the current schedule and the films without an image, protected with Basic Auth
* GET `/admin/preview` - all days of the schedule as they look on the display, protected with Basic Auth
* GET `/admin/schedule` - the whole schedule as JSON, protected with Basic Auth
* POST `/admin/crop`, `/admin/picture` - another crop or picture for a film (`{"title": ...}`), protected with Basic Auth
* POST `/admin/remove` - take one screening off the display and out of the bundle, or put it back (`{"screening": <session id>, "removed": true}`), protected with Basic Auth
* POST, DELETE `/admin/next` - keep a schedule until its first day, or drop it, protected with Basic Auth
* GET `/admin/uploads`, GET, DELETE `/admin/uploads/<id>` - the uploaded files, protected with Basic Auth
* GET `/admin/bundle` - the current schedule and its images as one file, protected with Basic Auth
* GET `/health` - Health check endpoint
* GET `/info` - serves desk info endpoint in the final layout, v11 (earlier designs: `/info?layout=poster`, `?layout=wide` and `?layout=wide-sharp`)
* GET `/api/screenings` - serves JSON with the upcoming 8 films for today
* GET `/api/screenings/prices` - serves JSON with pricing data
* POST `/admin/posters/refresh` - look up missing posters now (`?force=true` re-fetches all), protected with Basic Auth
* GET `/posters/<file>` - cached poster images

## Admin password

`/admin` works without any setup: `api_password_hash` in `fhdhview/core/config.py` holds a scrypt hash of the password, never the password itself. To change it, run `python -m scripts.hash_password` and put the result there, or set `API_PASSWORD` in the environment or `.env`, which takes precedence. The username can be anything.

## Weekly update

1. Upload the ScreenWriter XML to `/admin` on a local copy and check `/info`. The page lists the films without an image.
2. Put images for those films in `posters/overrides/` or `posters/overrides/stills/` (see below) and click "Check images again".
3. Click "Save a copy (.zip)" and upload that file to `/admin` on the live server: "Put on the screen now", or "Save for next week" to let it replace the current schedule by itself at the start of its first day.

The bundle holds the XML and all images, so the live server shows what was tested. It is checked completely before anything changes. Uploading just the XML to the live server works too; it then looks for the images itself.

The desktop app `beta_tester/fhdh_beta.py` (Windows) does steps 1 to 3 in one window: drop the XML, check the list, save the file. It starts its own local server. Run it with `.venv\Scripts\pythonw.exe beta_tester\fhdh_beta.py`.

## Posters

Every screening on the display shows its film poster. Posters are looked up automatically after each XML upload, and every hour for films that don't have one yet:

1. a manual override in `posters/overrides/<film-key>.jpg` (`png` and `webp` work too)
2. the Filmhuis Den Haag website, matched on the ScreenWriter session id, then on title
3. TMDB, only when `TMDB_API_KEY` is set (check TMDB's licence terms first)

For the wide layouts, including the default, a landscape film still is fetched too, from the film's page on the website (manual overrides in `posters/overrides/stills/`). Films without a still show a crop of their poster.

For a film without any image, "Fetch picture" in `/admin/preview` searches the website again and then the English Wikipedia, for a film with exactly this title (Dutch titles through Wikidata). "Own picture" takes a file from your computer. That only happens on a click: most posters there are copyrighted by the distributor, so check that you may show them.

In the wide layouts only a band of each picture is visible. On the PC that prepares the schedule it is placed on the faces in the picture (`poetry install --with app` adds OpenCV for this); "Other crop" and "Other picture" in `/admin/preview` change it by hand. The bundle carries these choices, so the live server doesn't need OpenCV.

The film key is the title in lower case with accents and punctuation removed: `L'Étranger - EN subs` becomes `letranger`. Posters are scaled down and cached in `posters/`, so the display keeps working without internet. Films without any image show a card with the Filmhuis logo. See [ADR-003](docs/adr/ADR-003-Film-Posters.md).

Settings (environment variables or `.env`): `POSTERS_ENABLED`, `POSTER_DIR`, `POSTER_HEIGHT`, `STILLS_ENABLED`, `STILL_HEIGHT`, `POSTER_REFRESH_MINUTES`, `POSTER_RETRY_HOURS`, `POSTER_WEBSITE_URL`, `POSTER_ASSET_BASE_URL`, `TMDB_API_KEY`.

## Run

For development run the application locally:

```sh
poetry run uvicorn fhdhview.main:app --reload
```

## Tests

Test suite:

```sh
poetry run pytest
```

Style checks:

```sh
poetry run ruff check
```

Type checking:

```sh
poetry run mypy .
```

## Docker

Run the container with docker-compose:

```sh
docker compose -f docker/docker-compose.yml up -d --build
```

The app uses port 8000. For another port, put `HTTP_PORT=8080` in `docker/.env` first; the update button keeps it. To give the app its own IP address instead, see `docker/own-ip.yml` and start it with `docker compose up -d --build` from the `docker` folder.

### Update button

`/admin` has a button that installs the newest version of the checked-out branch from GitHub. The `updater` container does this; it needs a folder made with `git clone`.

The app only leaves a request in its data volume; the updater, which has no ports, does the rest, so the app needs no access to Docker. If the new version doesn't become healthy, the script puts the previous one back. Anyone who can push to the branch decides what runs on the server.

## License

The code for this repository is available under the `GNU Affero General Public License v3.0 or later`.

Figtree fonts in `fhdhview/static/fonts/` are under the `SIL Open Font License, Version 1.1`.

The logo in `fhdhview/static/Logo.svg` is copyright of `Filmhuis Den Haag` and must be replaced.
