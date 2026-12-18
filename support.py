"""
Shared helper functions and the OJPError exception used across the ojp-nova service and test scripts.

Contents: OJP error-response builder, operator-ref / sloid<->didok conversions, OJP version detection,
timestamp injection into trip requests, and in-memory min_occurs validation of generated NOVA objects.
"""

import logging
import random
import re
from dataclasses import fields, is_dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from xsdata.models.datatype import XmlDateTime

from api.errors import InternalServerError
from ojp import Ojp, Ojpresponse, OtherError, ServiceDelivery, ServiceDeliveryStructure
from ojp2 import OperatorRef

logger = logging.getLogger(__name__)


# err_str = "" #global error string


# define an error response immediatly and make sure the program can send it back (ignores all warnings that were before).
def error_response(error_text: str) -> Ojp:
    """Builds an OJP1 error response (ServiceDelivery with OtherError) carrying the given message."""
    return Ojp(
        ojpresponse=Ojpresponse(
            service_delivery=ServiceDelivery(
                response_timestamp=XmlDateTime.from_datetime(datetime.now(UTC)),
                producer_ref="OJP2NOVA",
                error_condition=ServiceDeliveryStructure.ErrorCondition(other_error=OtherError(error_text)),
            )
        )
    )


def process_operating_ref_ojp2(operator_ref: OperatorRef) -> str:
    """Normalizes an OJP2 OperatorRef to the string form used by NOVA (delegates to process_operating_ref)."""
    operator_ref_str = operator_ref.value
    #    if operator_ref_str == "L7____":
    #        operator_ref_str="351"
    return process_operating_ref(operator_ref_str)


def process_operating_ref(operator_ref: str) -> str:
    """Normalizes an operator reference: strips an 'ojp:' prefix and zero-pads numeric (DIDOK) codes to 6 digits."""
    # operator_ref = operator_ref.value
    # Remove the 'ojp:' prefix if it exists
    operator_ref = operator_ref.removeprefix("ojp:")

    # Check if the remaining string is a digit
    if operator_ref.isdigit():
        # Fill with zeros from the left to make it 6 characters long
        return operator_ref.zfill(6)
    else:
        # Return the original string if it's not an int or not 6 characters long
        return operator_ref


def sloid2didok(sloid: str) -> int:
    """Converts a SLOID (incl. quay-level '_gen' suffixes and 'ch:1:sloid:' prefixes) into the commercial
    DIDOK stop number NOVA expects, using a mapping table for known quay-to-stopplace cases."""
    # We make sure that whatever we get is a didok in the end.
    # It might be a didok, when we return it as integer
    # It might be a sloid, then we transform it into a didok (as integer)
    # With the sloid it is important that we go from the Quay level to the StopPlace level
    # An important part is that we transform to the commercial stops.
    # For this the dict is used
    # The list here is derived from https://confluence.sbb.ch/pages/viewpage.action?pageId=2608861819
    my_dict: dict[str, str] = {
        "8507082": "8504108",
        "8503088": "8503000",
        "8519342": "8504014",
        "8014488": "8503467",
        "8014482": "8503466",
        "8014483": "8503465",
        "8014484": "8503464",
        "8014485": "8503463",
        "8014487": "8503462",
    }

    # if _gen is in the sloid, we remove _gen and everything to the right
    if '_gen' in sloid:
        sloid = sloid.split("_gen", 1)[0]
        # this gives us a clean sloid of the stop for further processing
    try:
        # sloids are not integer, but didok are. So we first try to convert to id. If this works, we assume, it is a didok code
        didok = int(sloid)
        didok = int(my_dict.get(str(didok), str(didok)))  # replaces if it is in the table or gets the value back
        return didok
    except (ValueError, TypeError):
        # remove left part of sloid
        sloid = sloid.replace('ch:1:sloid:', '')
        # remove the right part of sloid, if it exists
        tmp = sloid
        if ':' in sloid:
            tmp = sloid[: sloid.find(':')]

        # if bigger than 100000 -> no add. This is used for the 11-14 prefixes that are used for sloid that are used for local public transport
        # outside Switzerland
        if tmp and tmp.isnumeric():
            if int(tmp) > 100000:
                return int(tmp)
            tmp_int = 8500000 + int(tmp)
            tmp_str = my_dict.get(str(tmp_int), str(tmp_int))  # replaces if it is in the table or gets the value back
            return int(tmp_str)
        else:
            raise InternalServerError(message=f"Failed to convert sloid {sloid} to didok.")

def is_version_2_0(xml_string: str) -> bool:
    """Quick check whether an OJP XML string is version 2.0 (used to pick the right backend/mapping)."""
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


def build_timestamp(days_in_future: int | None = None, start_time: str | None = None) -> str:
    """Builds an ISO-8601 UTC timestamp 'days_in_future' days ahead at the given HH:MM:SS time
    (or at a random time between 08:00 and 12:00 if no start_time is given). Used by the test flow."""
    if days_in_future is None and start_time is None:
        raise ValueError("Either days_in_future or start_time must be provided.")
    if days_in_future is not None and (not isinstance(days_in_future, int) or days_in_future < 0):
        raise ValueError("days_in_future must be a non-negative integer.")

    if start_time is not None and start_time is not '':
        TIME_RE = re.compile(r'^(\d{2}):(\d{2}):(\d{2})$')
        m = TIME_RE.match(start_time)
        if not m:
            raise ValueError('start_time must be in "HH:MM:SS" format.')
        h, mnt, s = map(int, m.groups())
        if not (0 <= h <= 23 and 0 <= mnt <= 59 and 0 <= s <= 59):
            raise ValueError("start_time components out of range.")
        hours, minutes, seconds = h, mnt, s
    else:
        start_sec = 8 * 3600
        end_sec = 12 * 3600
        rand_sec = random.randint(start_sec, end_sec - 1)
        hours = rand_sec // 3600
        minutes = (rand_sec % 3600) // 60
        seconds = rand_sec % 60

    days = 0 if days_in_future is None else days_in_future

    now_utc = datetime.now(UTC)
    target_date = (now_utc + timedelta(days=days)).replace(hour=hours, minute=minutes, second=seconds, microsecond=random.randrange(0, 1000) * 1000, tzinfo=UTC)
    # isoformat with Z
    iso = target_date.isoformat(timespec='milliseconds')
    if iso.endswith('+00:00'):
        iso = iso[:-6] + 'Z'
    return iso


def insert_before_line_with_substring(text: str, pattern: str, insert: str) -> str:
    """Inserts a line before the first line containing 'pattern'; returns the text unchanged if absent."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if pattern in line:
            lines.insert(i, insert)
            return ''.join(lines)
    return text


def inject_departure_datetime(ojp_trip_request_xml: str, daysinthefuture: int, start_time: str) -> str:
    """Injects a DepArrTime (in the right namespace per OJP version) before </Origin> in a trip request XML."""
    # TODO: shaky
    # build the date
    ts = build_timestamp(daysinthefuture, start_time)
    if is_version_2_0(ojp_trip_request_xml):
        # wrap the result
        ts = "<DepArrTime>" + ts + "</DepArrTime>"
        return insert_before_line_with_substring(ojp_trip_request_xml, "</Origin>", ts)
    # wrap the result
    ts = "<ojp:DepArrTime>" + ts + "</ojp:DepArrTime>"
    return insert_before_line_with_substring(ojp_trip_request_xml, "</ojp:Origin>", ts)


# raising an error and sending it back. Does not add values from err_str
class OJPError(Exception):
    """Business-level error of the OJP<->NOVA mapping (e.g. missing required NOVA elements); the API layer
    catches it and turns it into an InvalidOjpRequestError (HTTP 400) response."""

    # Constructor or Initializer
    def __init__(self, value: str) -> None:
        """Stores the error message and logs it."""
        self.value = value
        logger.error(value)

    # __str__ is to print() the value
    def __str__(self) -> str:
        """Returns the error message for printing."""
        return repr(self.value)


def find_min_occurs_violations(obj: Any, path: str = "", seen: set[int] | None = None) -> list[str]:
    """
    Walks a dataclass tree and returns the paths of all fields whose schema metadata declares
    min_occurs >= 1 but whose value is missing (None) or an empty list. This is an in-memory
    equivalent of an XSD minOccurs validation: the xsdata generated classes carry the min_occurs
    metadata, so no XSD file and no XML (re-)parse is needed. Cost is O(number of fields).
    """
    violations: list[str] = []
    if seen is None:
        seen = set()
    if not is_dataclass(obj) or isinstance(obj, type) or id(obj) in seen:
        return violations
    seen.add(id(obj))
    for field in fields(obj):
        # xsdata generated classes express required elements either as min_occurs >= 1 or as required: True
        min_occurs = field.metadata.get("min_occurs", 1 if field.metadata.get("required") else 0)
        value = getattr(obj, field.name)
        field_path = f"{path}{type(obj).__name__}.{field.name}"
        if isinstance(value, list):
            if int(min_occurs) >= 1 and len(value) == 0:
                violations.append(field_path)
            for item in value:
                violations.extend(find_min_occurs_violations(item, field_path + "[].", seen))
        else:
            if int(min_occurs) >= 1 and value is None:
                violations.append(field_path)
            violations.extend(find_min_occurs_violations(value, field_path + ".", seen))
    return violations


def validate_required_elements(obj: Any, description: str = "XML object") -> None:
    """
    Raises an OJPError when the given xsdata generated object violates a min_occurs >= 1 constraint
    of the schema it was generated from (e.g. verbindung/reisender in a NOVA Preisauskunft request).
    """
    violations = find_min_occurs_violations(obj)
    if violations:
        raise OJPError(f"{description} is missing required elements (min_occurs >= 1): {', '.join(violations)}")
