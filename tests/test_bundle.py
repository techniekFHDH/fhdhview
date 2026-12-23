# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import io
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from fhdhview.core.config import settings
from fhdhview.services.bundle import BundleError, read_bundle
from fhdhview.services.posters import resolver
from fhdhview.services.posters.keys import film_key
from fhdhview.services.screenwriter.importer import clean_title
from fhdhview.services.screenwriter.parser import parse_screenwriter_xml

AUTH = ("username", settings.api_password or "")
XML = Path("tests/data/minimal.xml").read_bytes()
KEY = film_key(clean_title(parse_screenwriter_xml(XML).sessions.root[0].title))


def jpeg(color: str = "red") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (70, 100), color).save(buf, "JPEG")
    return buf.getvalue()


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def upload(client: TestClient, name: str, data: bytes):
    return client.post("/admin/upload", auth=AUTH, files={"file": (name, data)})


@pytest.fixture(autouse=True)
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "poster_dir", str(tmp_path / "posters"))
    return tmp_path / "posters"


def test_new_endpoints_require_auth(client: TestClient):
    assert client.get("/admin/status").status_code == 401
    assert client.get("/admin/bundle").status_code == 401


def test_no_bundle_without_schedule(client: TestClient):
    assert client.get("/admin/bundle", auth=AUTH).status_code == 404


def test_round_trip(client: TestClient, folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # the PC: the film has no image, then gets one by hand
    assert upload(client, "week.xml", XML).status_code == 200
    before = client.get("/admin/status", auth=AUTH).json()
    assert before["filename"] == "week.xml" and len(before["missing"]) == before["films"]
    (folder / "overrides").mkdir(parents=True)
    (folder / "overrides" / f"{KEY}.jpg").write_bytes(jpeg())
    monkeypatch.setattr(resolver.website, "fetch_index", lambda base: None)
    assert client.post("/admin/posters/refresh", auth=AUTH).status_code == 200
    after = client.get("/admin/status", auth=AUTH).json()
    assert len(after["missing"]) == before["films"] - 1

    title = client.get("/admin/schedule", auth=AUTH).json()[0]["title"]
    for _ in range(2):
        assert client.post("/admin/crop", auth=AUTH, json={"title": title}).status_code == 200
    crop = client.get("/admin/schedule", auth=AUTH).json()[0]["crop"]
    assert crop is not None

    made = client.get("/admin/bundle", auth=AUTH)
    assert made.status_code == 200
    bundle = read_bundle(made.content)
    assert bundle.xml == XML and set(bundle.images["poster"]) == {KEY}
    assert bundle.crops == {KEY: crop}

    # the server: another, empty image folder
    monkeypatch.setattr(settings, "poster_dir", str(tmp_path / "server"))
    response = upload(client, "filmhuis.zip", made.content)
    assert response.status_code == 200 and response.json()["images"] == 1
    assert (tmp_path / "server" / f"{KEY}.jpg").read_bytes() == bundle.images["poster"][KEY]

    # a forced refresh keeps the image and its crop from the bundle
    client.post("/admin/posters/refresh?force=true", auth=AUTH)
    assert client.get("/admin/schedule", auth=AUTH).json()[0]["crop"] == crop
    assert (tmp_path / "server" / f"{KEY}.jpg").read_bytes() == bundle.images["poster"][KEY]


@pytest.mark.parametrize("data", [
    b"not a zip",
    make_zip({"posters/a.jpg": jpeg()}),                              # no schedule
    make_zip({"schedule.xml": XML, "posters/../../x.jpg": jpeg()}),   # outside the folder
    make_zip({"schedule.xml": XML, "posters/a.jpg": b"no image"}),
    make_zip({"schedule.xml": XML, "crops.json": b'{"a": 101}'}),
    make_zip({"schedule.xml": XML, "posters/a.jpg": jpeg()})[:-40],   # cut off
])
def test_bad_bundle_is_refused(data):
    with pytest.raises(BundleError):
        read_bundle(data)


def test_bad_bundle_changes_nothing(client: TestClient, folder: Path):
    upload(client, "week.xml", XML)
    status = client.get("/admin/status", auth=AUTH).json()
    bad = make_zip({"schedule.xml": b"broken", f"posters/{KEY}.jpg": jpeg()})
    assert upload(client, "bad.zip", bad).status_code == 422
    assert client.get("/admin/status", auth=AUTH).json() == status
    assert not (folder / f"{KEY}.jpg").exists()


def test_removed_screening_stays_off(client: TestClient):
    upload(client, "week.xml", XML)

    def schedule():
        return client.get("/admin/schedule", auth=AUTH).json()

    def remove(screening, removed=True):
        return client.post("/admin/remove", auth=AUTH, json={"screening": screening, "removed": removed}).status_code

    def in_bundle():
        xml = read_bundle(client.get("/admin/bundle", auth=AUTH).content).xml
        return {s.session_id for s in parse_screenwriter_xml(xml).sessions.root}

    ids = [s["session"] for s in schedule()]
    assert client.post("/admin/remove", json={"screening": ids[0], "removed": True}).status_code == 401
    assert remove(ids[0]) == 200 and remove(ids[0]) == 200
    assert [s["session"] for s in schedule() if s["removed"]] == [ids[0]]
    assert in_bundle() == set(ids[1:])

    upload(client, "again.xml", XML)            # the next export still has it
    assert in_bundle() == set(ids[1:])

    assert remove(ids[0], removed=False) == 200
    assert in_bundle() == set(ids)
    assert remove(1) == 404
    for i in ids:
        remove(i)
    assert client.get("/admin/bundle", auth=AUTH).status_code == 409


def test_removed_screening_is_not_on_the_display(client: TestClient):
    now = datetime.now(ZoneInfo(settings.timezone))
    old = parse_screenwriter_xml(XML).sessions.root[0].start.strftime("%Y%m%d%H%M")
    upload(client, "week.xml", XML.replace(f"<start>{old}<".encode(), f"<start>{now:%Y%m%d%H%M}<".encode()))
    shown = client.get("/api/screenings").json()
    assert shown
    for s in client.get("/admin/schedule", auth=AUTH).json():
        client.post("/admin/remove", auth=AUTH, json={"screening": s["session"], "removed": True})
    assert client.get("/api/screenings").json() == []
