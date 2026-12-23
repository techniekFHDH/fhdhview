# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

from xml.etree import ElementTree as ET

from lxml import etree
from lxml.etree import XMLSyntaxError
from pydantic import ValidationError

from fhdhview.services.screenwriter.schema import AAMPos


class XmlParseError(Exception):
    """Raised when an XML is malformed or violates the ScreenWriter schema."""


def parse_screenwriter_xml(content: bytes | str) -> AAMPos:
    """Parser raw ScreenWriter XML into validated Pydantic models."""
    try:
        return AAMPos.from_xml(content)
    except (ValidationError, ET.ParseError, XMLSyntaxError) as e:
        raise XmlParseError(f"Failed to parse ScreenWriter XML: {e}") from e


def without_sessions(contents: bytes, session_ids: set[int]) -> bytes:
    """The same XML without these screenings."""
    root = etree.fromstring(contents, etree.XMLParser(resolve_entities=False, no_network=True))
    found = [s for s in root.iter("session") if int(s.findtext("id", "0")) in session_ids]
    if not found:
        return contents
    for element in found:
        parent = element.getparent()
        if parent is not None:
            parent.remove(element)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")
