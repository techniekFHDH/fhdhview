# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from pathlib import Path

import pytest

from fhdhview.services.screenwriter.importer import clean_title, display_title
from fhdhview.services.screenwriter.schema import AAMPos


def test_xml():
    xml = Path('tests/data/minimal.xml').read_bytes()
    data = AAMPos.from_xml(xml)

    sessions = data.sessions.root

    assert isinstance(sessions[1].start, datetime)
    assert isinstance(sessions[1].end, datetime)
    assert len(sessions[1].attributes) == 5
    assert len(sessions[2].attributes) == 2


def test_broken_xml():
    xml = Path('tests/data/broken.xml').read_bytes()
    with pytest.raises(ValueError):
        AAMPos.from_xml(xml)


def test_clean_title():
        # Basic cases
        assert clean_title("Good Movie - EN subs") == "Good Movie"
        assert clean_title("Good Movie- EN subs") == "Good Movie"
        assert clean_title("Good Movie - en subs") == "Good Movie"
        assert clean_title("Good Movie - NL sub") == "Good Movie"

        # Presentation / talk variations
        assert clean_title("Good Movie - met inleiding") == "Good Movie"
        assert clean_title("Good Movie - met inleiding en nagesprek") == "Good Movie"
        assert clean_title("Good Movie – met nagesprek") == "Good Movie"
        assert clean_title("Good Movie - met voorfilms en nagesprek") == "Good Movie"
        assert clean_title("Good Movie - EN subs met inleiding") == "Good Movie"

        # Stacked suffixes
        assert clean_title("Good Movie - met inleiding - EN subs") == "Good Movie"

        # Titles that should NOT be modified
        assert clean_title("Good Movie") == "Good Movie"
        assert clean_title("De la Comédie-Française") == "De la Comédie-Française"
        assert clean_title("Dikkie Dik (re-release)") == "Dikkie Dik (re-release)"
        assert clean_title("Aguirre - Epic Summer - EN subs") == "Aguirre - Epic Summer"


@pytest.mark.parametrize("title,shown", [
    ("EDUCATIE: Midnight In Paris", "Midnight In Paris"),
    ("STUDIO F presents: The Muppet Christmas Carol", "The Muppet Christmas Carol"),
    ("Cinekid Presenteert Dikkie Dik 3: Dikkie Dik krijgt bezoek", "Dikkie Dik 3: Dikkie Dik krijgt bezoek"),
    ("Dune: Part Three", "Dune: Part Three"),
    ("2001: A Space Odyssey", "2001: A Space Odyssey"),
    ("Shaun het Schaap: Het Beest van de Boerderij", "Shaun het Schaap: Het Beest van de Boerderij"),
    ("EDUCATIE:", "EDUCATIE:"),
])
def test_display_title(title, shown):
    assert display_title(title) == shown
