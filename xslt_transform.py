"""Helpers for the (deprecated) XSLT-based conversion between OJP 1.0 and OJP 2.0 XML.

Used to detect the OJP version of an XML request and to apply an XSLT stylesheet
from the xslt/ folder in order to transform the XML between the two OJP versions.
"""
from lxml import etree


def is_version_2_0(xml_string: str) -> bool:
    """Check whether an OJP XML string declares version 2.0.

    Inspects the first two lines (with or without an XML header) and returns
    True if version="2.0" is found, which selects the OJP 2.0 code path.
    """
    # simple test to see if the xml is OJP version 2.0 (or should be)
    # Split the string into lines
    lines = xml_string.splitlines()

    # Check if there are at least two lines
    if len(lines) < 2:
        return False
    # check the first line for the version (when the xml header was omitted)
    if 'version="2.0"' in lines[0]:
        return True
    # Check the second line for the version
    second_line = lines[1]
    return 'version="2.0"' in second_line


def transform_xml(xml_string: str, xslt_file: str) -> str | None:
    """Apply the XSLT stylesheet xslt_file to xml_string and return the result as a string.

    Returns None (and prints the error) if parsing or the transformation fails.
    """
    try:
        # Parse the XML string
        xml_doc = etree.fromstring(xml_string)

        # Read the XSLT from the file
        with open(xslt_file, 'r') as file:
            xslt_string = file.read()

        # Parse the XSLT string
        xslt_doc = etree.fromstring(xslt_string)

        # Create an XSLT transformer
        transform = etree.XSLT(xslt_doc)

        # Perform the transformation
        result = transform(xml_doc)

        # Return the transformed result as a string
        return str(result)
    except Exception as e:  # noqa: BLE001
        print(f"An error occurred: {e}")
        return None  # TODO
