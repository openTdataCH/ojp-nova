import logging
import unittest
from xml.etree import ElementTree

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring

from .errors import InvalidOjpRequestError


class OjpVersionParser:
    root_element_name = "OJP"

    def parse_version(self, xml_content: str) -> str:
        """
        Parses the OJP root element and returns the value of its 'version' attribute.

        Uses defusedxml, so DTDs and entity definitions are rejected (XXE / entity-expansion
        protection). The request body size is limited by the server before this runs.

        Raises:
            InvalidOjpRequestError upon invalid XML, unexpected root element or missing version attribute.
        """
        try:
            root = fromstring(xml_content)
        except (ElementTree.ParseError, DefusedXmlException) as e:
            raise InvalidOjpRequestError(f"Invalid XML: {e}") from e

        tag = root.tag
        local = tag.split("}", 1)[1] if tag.startswith("{") else tag

        if local != self.root_element_name:
            raise InvalidOjpRequestError(f"Root element is '{local}', expected '{self.root_element_name}'")

        ver: str | None = root.get("version")
        if ver is None or ver.strip() == "":
            raise InvalidOjpRequestError(f"'{self.root_element_name}' element has no version attribute.")

        return ver.strip()


class OjpVersionParserTest(unittest.TestCase):
    logger = logging.getLogger(__name__)

    def test_ojp1_WHEN_parse_EXPECT_1(self) -> None:
        version_parser = OjpVersionParser()
        payload = '<OJP version="1.0"></OJP>'
        version = version_parser.parse_version(payload)
        self.assertEqual(version, "1.0")

    def test_ojp2_WHEN_parse_EXPECT_2(self) -> None:
        version_parser = OjpVersionParser()
        payload = '<OJP version="2.0"></OJP>'
        version = version_parser.parse_version(payload)
        self.assertEqual(version, "2.0")

    def test_missing_version_WHEN_parse_EXPECT_failure(self) -> None:
        version_parser = OjpVersionParser()
        payload = "<OJP></OJP>"
        with self.assertRaises(InvalidOjpRequestError):
            version_parser.parse_version(payload)

    def test_missing_ojp_element_WHEN_parse_EXPECT_failure(self) -> None:
        version_parser = OjpVersionParser()
        payload = "<TEST></TEST>"
        with self.assertRaises(InvalidOjpRequestError):
            version_parser.parse_version(payload)

    def test_no_xml_WHEN_parse_EXPECT_failure(self) -> None:
        version_parser = OjpVersionParser()
        payload = "Test"
        with self.assertRaises(InvalidOjpRequestError):
            version_parser.parse_version(payload)

    def test_xxe_WHEN_parse_EXPECT_failure(self) -> None:
        """Documents with entity definitions must be rejected (XXE protection)."""
        version_parser = OjpVersionParser()
        payload = '<!DOCTYPE OJP [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><OJP version="1.0">&xxe;</OJP>'
        with self.assertRaises(InvalidOjpRequestError):
            version_parser.parse_version(payload)


if __name__ == "__main__":
    unittest.main()
