#!/usr/bin/env python3
"""
Network flow between the OJP server and NOVA, shared by the API services and the test harness.

Contains: calls to the OJP 2000/20 backends (forwarding), the OAuth2Helper plus the cached NOVA
token/client used to call the NOVA Preisauskunft service, and the test runner (main) that replays
the input/ trip request files end to end. The API layer (api/) imports test_nova_request_reply* from here.
"""

import argparse
import json
import logging
import sys
import threading
import time
import traceback
from typing import Any
from urllib.parse import urljoin

import requests
import urllib3
from xsdata.formats.dataclass.client import Client
from xsdata.formats.dataclass.parsers import XmlParser
from xsdata.formats.dataclass.parsers.config import ParserConfig
from xsdata.formats.dataclass.serializers import XmlSerializer
from xsdata.formats.dataclass.serializers.config import SerializerConfig

import xml_logger
from api.errors import NoNovaResponseError
from configuration import (
    NOVA_BASE_URL,
    NOVA_CLIENT_ID,
    NOVA_CLIENT_SECRET,
    NOVA_PREISAUSKUNFT_PATH,
    NOVA_SCOPE,
    NOVA_TOKEN_URL,
    OJP_2_TOKEN,
    OJP_2_URL_API,
    OJP_TOKEN,
    OJP_URL_API,
    REQUEST_TIMEOUT,
    VERIFY_SSL,
    ssl_verify,
)
from map_nova_to_ojp import test_nova_to_ojp
from map_nova_to_ojp2 import test_nova_to_ojp2
from map_ojp2_to_nova import test_ojp2_fare_request_to_nova_request
from map_ojp2_to_ojp2 import (
    map_ojp2_trip_result_to_ojp2_fare_request,  # , map_ojp_trip_result_to_ojp_refine_request
    parse_ojp2,
)
from map_ojp_to_nova import test_ojp_fare_request_to_nova_request
from map_ojp_to_ojp import (
    map_ojp_trip_result_to_ojp_fare_request,  # , map_ojp_trip_result_to_ojp_refine_request
    parse_ojp,
)
from nova.preis_auskunft_service_port_type_soapv14_erstelle_preis_auskunft import (
    PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunft,
)
from nova.preis_auskunft_service_port_type_soapv14_erstelle_preis_auskunft_output import (
    PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftOutput,
)
from ojp import (
    FareAuthorityRef,
    FareParamStructure,
    FarePassengerStructure,
    Ojp,
    PassengerCategoryEnumeration,
)
from ojp2 import (
    EntitlementProductListStructure,
    EntitlementProductStructure,
    FareClassEnumeration,
)
from ojp2 import FareAuthorityRefStructure as FareAuthorityRefStructure2
from ojp2 import FareParamStructure as FareParamStructure2
from ojp2 import FarePassengerStructure as FarePassengerStructure2
from ojp2 import Ojp as Ojp2
from ojp2 import PassengerCategoryEnumeration as PassengerCategoryEnumeration2
from ojp2.fare_authority_ref import FareAuthorityRef as FareAuthorityRef2
from support import OJPError, inject_departure_datetime, is_version_2_0

logger = logging.getLogger(__name__)

ns_map = {'': 'http://www.siri.org.uk/siri', 'ojp': 'http://www.vdv.de/ojp'}


def call_ojp_2000(request_body: str) -> tuple[int, str]:
    """POSTs a raw OJP 1.0 request to the OJP 2000 backend (Bearer OJP_TOKEN) and returns (status, body).
    Used to forward non-fare requests and to fetch trip deliveries in the test flow."""
    try:
        access_token = OJP_TOKEN
        headers = {'Authorization': 'Bearer ' + (access_token or ""), 'Content-Type': 'application/xml; charset=utf-8'}
        # api_call_response = requests.post(OJP_URL_API, data=request_body.encode('utf-8'), headers=headers, verify=VERIFY_OJP_URL_API)
        api_call_response = requests.post(OJP_URL_API, data=request_body.encode('utf-8'), headers=headers, verify=ssl_verify(), timeout=REQUEST_TIMEOUT)
        api_call_response.encoding = api_call_response.apparent_encoding
        return api_call_response.status_code, api_call_response.text

    except Exception as e:  # noqa: BLE001
        message = f'Failed: {e!s:s}.'
        raise OSError(message, e)


def call_ojp_20(request_body: str) -> tuple[int, str]:
    """POSTs a raw OJP 2.0 request to the OJP 20 backend (Bearer OJP_2_TOKEN) and returns (status, body).
    Used to forward non-fare requests and to fetch trip deliveries in the test flow."""
    try:
        access_token = OJP_2_TOKEN
        headers = {'Authorization': 'Bearer ' + (access_token or ""), 'Content-Type': 'application/xml; charset=utf-8'}
        #        api_call_response = requests.post(OJP_2_URL_API, data=request_body.encode('utf-8'), headers=headers, verify=VERIFY_OJP_2_URL_API)
        api_call_response = requests.post(OJP_2_URL_API, data=request_body.encode('utf-8'), headers=headers, verify=ssl_verify(), timeout=REQUEST_TIMEOUT)
        api_call_response.encoding = api_call_response.apparent_encoding
        return api_call_response.status_code, api_call_response.text

    except Exception as e:  # noqa: BLE001
        message = f'Failed: {e!s:s}.'
        raise OSError(message, e)


class OAuth2Helper:
    """OAuth2 client-credentials helper for the NOVA token endpoint; caches the token and its expiry."""

    # Credits: https://developer.byu.edu/docs/consume-api/use-api/oauth-20/oauth-20-python-sample-code

    # refresh the token slightly before it actually expires
    EXPIRY_MARGIN_SECONDS = 30

    def __init__(self, url: str, client_id: str, client_secret: str, scope: str):
        """Stores the token endpoint and credentials; no token is fetched yet."""
        if not VERIFY_SSL:
            # only suppress the InsecureRequestWarning when TLS verification is explicitly disabled (development)
            urllib3.disable_warnings()
        self.url = url
        self.client_id = client_id
        self.client_secret = client_secret
        self.scope = scope
        self.current_token = None
        self.token_expires_at = 0.0
        self._lock = threading.Lock()

    def get_token(self, new_token: bool = False) -> Any:
        """Returns the cached access token; fetches a new one when forced, when none is cached yet,
        or when the cached one has expired (expires_in minus a safety margin)."""
        with self._lock:
            if new_token or not self.current_token or time.time() >= self.token_expires_at:
                data = {'grant_type': 'client_credentials', 'scope': self.scope}
                access_token_response = requests.post(
                    self.url, data=data, verify=ssl_verify(), timeout=REQUEST_TIMEOUT, allow_redirects=False, auth=(self.client_id, self.client_secret)
                )
                access_token_response.raise_for_status()
                token = json.loads(access_token_response.text)
                self.current_token = token
                if token is not None:
                    expires_in = token.get('expires_in')
                    if expires_in is not None:
                        self.token_expires_at = time.time() + float(expires_in) - self.EXPIRY_MARGIN_SECONDS
                    else:
                        # unknown lifetime: keep the token until NOVA rejects it (401)
                        self.token_expires_at = float('inf')
            if self.current_token is None:
                return None
            return self.current_token['access_token']


_nova_oauth_helper: OAuth2Helper | None = None


def get_nova_oauth_helper() -> OAuth2Helper:
    """
    Returns the shared OAuth2Helper for NOVA. The token is fetched once (at startup or on first
    use) and afterwards only again when it has expired or was rejected by NOVA with a 401.
    """
    global _nova_oauth_helper
    if _nova_oauth_helper is None:
        _nova_oauth_helper = OAuth2Helper(NOVA_TOKEN_URL or "", client_id=NOVA_CLIENT_ID or "", client_secret=NOVA_CLIENT_SECRET or "", scope=NOVA_SCOPE or "")
    return _nova_oauth_helper


def warm_nova_token() -> None:
    """
    Fetches a fresh NOVA access token. Intended to be called once at server startup; later
    refreshes happen only when the token expired or NOVA answered 401.
    """
    get_nova_oauth_helper().get_token(new_token=True)


_nova_client: Client | None = None


def get_nova_client() -> Client:
    """Returns the cached xsdata SOAP client for the NOVA Preisauskunft service (built once).
    The client holds no token itself (the token goes into the headers of each request), so caching is safe."""
    # the client holds no token itself (the token goes into the headers of each request), so it can be cached
    global _nova_client
    if _nova_client is None:
        config = ParserConfig(
            base_url=None,
            process_xinclude=False,
            fail_on_unknown_properties=False,
            fail_on_unknown_attributes=False,
        )
        parser = XmlParser(config)
        location = urljoin(NOVA_BASE_URL, NOVA_PREISAUSKUNFT_PATH)
        client = Client.from_service(PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunft, location=location, encoding="utf-8")
        client.parser = parser
        _nova_client = client
    return _nova_client


def _send_nova_request_with_token(nova_request: Any, access_token: str) -> PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftOutput:
    """Sends a NOVA Preisauskunft request with the given bearer token; raises NoNovaResponseError on empty reply."""
    headers = {'Authorization': 'Bearer ' + access_token, "User-Agent": "OJP2NOVA/0.2"}
    nova_client = get_nova_client()
    nova_response: PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftOutput | None = nova_client.send(nova_request, headers=headers)
    if nova_response is None:
        raise NoNovaResponseError()
    xml_logger.log_object_as_xml('nova_response.xml', nova_response)
    return nova_response


def _call_nova(nova_request: Any) -> PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftOutput:
    """Sends a NOVA request with the cached token; on a 401 (token timed out) fetches a fresh token
    and retries exactly once. Other HTTP errors propagate."""
    oauth_helper = get_nova_oauth_helper()
    try:
        return _send_nova_request_with_token(nova_request, oauth_helper.get_token())
    except requests.HTTPError as error:
        # the xsdata transport raises HTTPError for every status except 200/500; a 401 means the token timed out
        if error.response is not None and error.response.status_code == 401:
            logger.info("NOVA rejected the access token (401) - fetching a new token and retrying once.")
            return _send_nova_request_with_token(nova_request, oauth_helper.get_token(new_token=True))
        raise


def test_nova_request_reply(ojp: Ojp) -> PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftOutput:
    """Maps an OJP 1.0 fare request to a NOVA request and sends it (used by the OJP1 API service)."""
    nova_request = test_ojp_fare_request_to_nova_request(ojp)
    return _call_nova(nova_request)


def test_nova_request_reply_for_ojp2(ojp: Ojp2) -> PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftOutput:
    """Maps an OJP 2.0 fare request to a NOVA request and sends it (used by the OJP2 API service)."""
    nova_request = test_ojp2_fare_request_to_nova_request(ojp)
    return _call_nova(nova_request)


def check_configuration() -> None:
    """Aborts the test run when the NOVA client secret is not configured."""
    if not NOVA_CLIENT_SECRET:
        logger.error("Nova client secret not set in the configuration")
        sys.exit(1)


def split_entitlements(value: Any) -> list[str]:
    """
    Convert entitlements field into a list of strings.
    - If value is None or empty string -> return empty list.
    - If value is already a list -> return a shallow copy.
    - If value is a string -> split on whitespace.
    - Otherwise -> convert to string and split.
    """
    if value is None:
        return []
    if isinstance(value, list):
        return value.copy()
    if isinstance(value, str):
        # split on any whitespace and ignore extra spaces
        parts = value.split()
        return parts
    # Fallback: convert to string
    return str(value).split()


def build_ojp2_fare_params(travellers: list[dict[str, Any]], subscriptions: str | bool | None, relationship: Any) -> FareParamStructure2:
    """Builds the OJP2 FareParamStructure (travellers, entitlements, fare authority filter) for the test flow."""

    # travellers can't be empty. we already checked
    ojptravellers = []
    for t_idx, traveller in enumerate(travellers):
        if not isinstance(traveller, dict):
            continue
        raw_ent = traveller.get("entitlements")
        ent_list = split_entitlements(raw_ent)
        entitlements = []
        for ent in ent_list:
            entitlements.append(
                EntitlementProductStructure(fare_authority_ref=FareAuthorityRef2(value="NOVA"), entitlement_product_ref=ent, entitlement_product_name=ent)
            )
        entitlement_list = EntitlementProductListStructure(entitlement_product=entitlements)
        passenger_category = traveller.get("passenger_category")
        traveller.get("birthday")  # we cannot process this for the time being
        age = traveller.get("age")

        ojptraveller = FarePassengerStructure2(age=age, passenger_category=passenger_category, entitlement_products=entitlement_list)
        ojptravellers.append(ojptraveller)
    filters = []
    if subscriptions == "nodiscount":
        filters.append(FareAuthorityRefStructure2(value="NOVA-NoDiscount"))
    elif subscriptions == True:
        # we use subscriptions instead of regular tickets
        filters.append(FareAuthorityRefStructure2(value="NOVA-Subscription"))
    else:
        filters.append(FareAuthorityRefStructure2(value="NOVA"))
    if relationship:
        # TODO we will have to process relationships, need to put this in extensions
        pass
    return FareParamStructure2(
        fare_authority_filter=filters,
        traveller=ojptravellers,
        passenger_category=[PassengerCategoryEnumeration2.ADULT],
        fare_class=FareClassEnumeration.SECOND_CLASS,
    )


def build_ojp_fare_params(travellers: list[dict[str, Any]], subscriptions: str | bool | None, relationship: Any) -> FareParamStructure:
    """Builds the OJP1 FareParamStructure (travellers, entitlements, fare authority filter) for the test flow."""

    # travellers can't be empty. we already checked
    ojptravellers = []
    for t_idx, traveller in enumerate(travellers):
        if not isinstance(traveller, dict):
            continue
        traveller.get("typ")
        traveller.get("tkid")  # we cannot process this for the time being
        raw_ent = traveller.get("entitlements")
        ent_list = split_entitlements(raw_ent)
        entitlements = []
        for ent in ent_list:
            entitlements.append(
                EntitlementProductStructure(fare_authority_ref=FareAuthorityRef2(value="NOVA"), entitlement_product_ref=ent, entitlement_product_name=ent)
            )
        passenger_category = traveller.get("passenger_category")
        traveller.get("birthday")  # we cannot process this for the time being
        age = traveller.get("age")

        # ojp1's FarePassengerStructure.entitlement_product is typed List[str]; the test data passes
        # ojp2 EntitlementProductStructure objects (serialized the same way) - left as-is intentionally
        ojptraveller = FarePassengerStructure(age=age, passenger_category=passenger_category, entitlement_product=entitlements)  # type: ignore[arg-type]
        ojptravellers.append(ojptraveller)
    filters = []
    if subscriptions:
        # we use subscriptions instead of regular tickets
        filters.append(FareAuthorityRef(value="NOVA-Subscription"))
    else:
        filters.append(FareAuthorityRef(value="NOVA"))
    if relationship:
        # TODO we will have to process relationships, need to put this in extensions
        pass

    return FareParamStructure(
        fare_authority_filter=filters,  # type: ignore[arg-type]
        traveller=ojptravellers,
        passenger_category=[PassengerCategoryEnumeration.ADULT],
        travel_class=FareClassEnumeration.SECOND_CLASS,  # type: ignore[arg-type]
    )


def non_negative_int(value: str) -> int:
    """argparse type function: ensures the provided value is a non-negative integer."""
    try:
        ivalue = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid int value: {value!r}")
    if ivalue < 0:
        raise argparse.ArgumentTypeError(f"value must be non-negative: {value}")
    return ivalue


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parses the test-runner CLI args (--all / --id N / --abort)."""
    parser = argparse.ArgumentParser(description="Run network flow tests.")
    # allow either --all or --id, or neither. If both provided prefer --id.
    parser.add_argument("--all", action="store_true", help="Run all tests")
    parser.add_argument("--id", type=non_negative_int, metavar="N", help="Run the test with the given id (non-negative integer)")
    parser.add_argument('--abort', action='store_true', default=False, help='Abort after failure')
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Test runner: replays the active entries of test_configuration.json end to end
    (OJP trip request -> trip delivery -> fare request -> NOVA -> fare delivery) and reports failures."""
    args = parse_args(argv)

    number_of_failed_tests = 0

    # Priority: --id if provided, else --all, else default_action()
    if args.id is not None:
        processing = "id" + str(args.id) + "id"
    elif args.all:
        processing = "all"
    else:
        processing = "active"

    # check configuration
    ojp_trip_request_xml = ''
    check_configuration()
    serializer_config = SerializerConfig(ignore_default_attributes=True, pretty_print=True)
    serializer = XmlSerializer(config=serializer_config)
    """
    Load JSON from json_path into test_run_dict, then loop through all top-level elements
    and process those with "active": true.

    Example action: print file name and number of travellers. Replace the print block
    with whatever processing you need.
    """
    # Read file
    with open("test_configuration.json", "r", encoding="utf-8") as f:
        test_run_dict = json.load(f)

    # test_run_dict is typically a list (as in your example). If it's a dict containing
    # the list under some key, adapt accordingly.
    if not isinstance(test_run_dict, list):
        raise TypeError("Expected JSON top-level to be a list of test runs")

    # Loop through the elements
    for idx, element in enumerate(test_run_dict):
        # Skip non-dict entries
        if not isinstance(element, dict):
            continue

        active = element.get("active", False)
        if "all" in processing or "id" + str(element.get("id")) + "id" in processing or (active and "active" in processing):
            id = element.get("id")
            file_name = element.get("file")
            travellers = element.get("travellers", [])
            # subscriptions also incorporates nodiscounts
            subscriptions = element.get("subscriptions")
            if element.get("nodiscounts") is True:
                subscriptions = "nodiscount"
            relationship = element.get("relationship")
            start_time = element.get("start_time")
            daysinthefuture = element.get("future")
            expectedstatus = element.get("result")
            asserttext = element.get("assert")

            print("\n**************************************************************************************\n")
            print(f"Active element #{idx}: file={file_name}")
            print(f"  id: {id}")
            print(f"  relationship: {relationship}")
            print(f"  subscriptions: {subscriptions}")
            print(f"  travellers: {travellers}")
            if start_time:
                print(f"  start_time: {start_time}")
            if daysinthefuture:
                print(f"  number of days in the future: {daysinthefuture}")
            print(f"  expected status: {expectedstatus}")
            if asserttext:
                print(f"  assertion that the following string is in the response (usually a price): {asserttext}")

            if file_name is None:
                raise ValueError("file_name is None")
            with open(file_name, "r", encoding="utf-8") as inputfile:
                ojp_trip_request_xml = inputfile.read()
            # inject date if necessary
            if daysinthefuture is not None or start_time is not None:
                ojp_trip_request_xml = inject_departure_datetime(ojp_trip_request_xml, daysinthefuture or 0, start_time or "")
            xml_logger.log_serialized('ojp_trip_request.xml', ojp_trip_request_xml)
            try:

                if is_version_2_0(ojp_trip_request_xml):
                    print("  OJP version: 2.0")
                    # We process an OJP 2 request
                    status, r = call_ojp_20(ojp_trip_request_xml)
                    if status != 200:
                        message = f"call returned a wrong status {status}"
                        raise OSError(message)
                    ojp_trip_result = parse_ojp2(r)

                    ojp_trip_result_xml = serializer.render(ojp_trip_result, ns_map=ns_map)
                    xml_logger.log_serialized('ojp_trip_reply.xml', ojp_trip_result_xml)
                    ojp_fare_params = build_ojp2_fare_params(travellers, subscriptions, relationship)
                    ojp_fare_request = map_ojp2_trip_result_to_ojp2_fare_request(ojp_trip_result, ojp_fare_params)
                    if ojp_fare_request is None:
                        raise OJPError("ERR102: No fare request could be generated from trip delivery.")
                    else:
                        ojp_fare_request_xml = serializer.render(ojp_fare_request, ns_map=ns_map)
                    xml_logger.log_serialized('ojp_fare_request.xml', ojp_fare_request_xml)
                    nova_response = test_nova_request_reply_for_ojp2(ojp_fare_request)
                    if nova_response:
                        ojp_fare_result = test_nova_to_ojp2(nova_response)
                        if not (ojp_fare_result):
                            ojp_fare_result_xml = "Not a valid nova fare response received."  # TODO Improve with better handling
                            xml_logger.log_serialized('ojp_fare_result.xml', ojp_fare_result_xml)
                        else:
                            ojp_fare_result_xml = serializer.render(ojp_fare_result, ns_map=ns_map)
                            for fr1 in ojp_fare_result.fare_result:
                                for fr in fr1.trip_fare_result:
                                    print("Legs: " + str(fr.from_leg_id_ref) + "-" + str(fr.to_leg_id_ref))
                                    print(fr.fare_product)
                                    print("\n")
                            xml_logger.log_serialized('ojp_fare_result.xml', ojp_fare_result_xml)
                        if asserttext and not (asserttext in ojp_fare_result_xml):
                            print(f"Assertion from test case failed! {asserttext} not found.")
                else:
                    # We work on a OJP 1.0 request
                    print("  OJP version: 1.0")
                    status, r = call_ojp_2000(ojp_trip_request_xml)
                    if status != 200:
                        message = f"call returned a wrong status {status}:\n{r}"
                        raise OSError(message)
                    ojp_trip_result1 = parse_ojp(r)
                    ojp_trip_result_xml1 = serializer.render(ojp_trip_result1, ns_map=ns_map)
                    xml_logger.log_serialized('ojp_trip_reply.xml', ojp_trip_result_xml1)
                    ojp_fare_params1 = build_ojp_fare_params(travellers, subscriptions, relationship)
                    ojp_fare_request1 = map_ojp_trip_result_to_ojp_fare_request(ojp_trip_result1, ojp_fare_params1)
                    ojp_fare_request_xml1 = serializer.render(ojp_fare_request1, ns_map=ns_map)
                    xml_logger.log_serialized('ojp_fare_request.xml', ojp_fare_request_xml1)

                    if ojp_fare_request1:
                        nova_response1 = test_nova_request_reply(ojp_fare_request1)
                    else:
                        nova_response1 = None
                    if nova_response1:
                        ojp_fare_result1 = test_nova_to_ojp(nova_response1)
                        if ojp_fare_result1 is None:
                            raise OJPError("ERR100: No OJP Fare result obtained.")
                        ojp_fare_result_xml1 = serializer.render(ojp_fare_result1, ns_map=ns_map)
                        for fr_o1 in ojp_fare_result1.fare_result:
                            for fr1_o1 in fr_o1.trip_fare_result:
                                print("Legs: " + str(fr1_o1.from_trip_leg_id_ref) + "-" + str(fr1_o1.to_trip_leg_id_ref))
                                print(fr1_o1.fare_product)
                                print("\n")
                        xml_logger.log_serialized('ojp_fare_result.xml', ojp_fare_result_xml1)
                        if asserttext and not (asserttext in ojp_fare_result_xml1):
                            print(f"Assertion from test casefailed! {asserttext} not found.")

            except Exception as e:
                # not yet really sophisticated handling of all other errors during the work (should be regular OJPDeliveries with OtherError set
                logger.exception("Error during test execution")
                xml_logger.log_serialized('error_file.xml', str(e))
                if expectedstatus != "fail":
                    traceback.print_exc()
                    if args.abort:
                        print("******************** ABORTING - TEST FAILED ********************")
                        return 1
                    else:
                        number_of_failed_tests += 1
                else:
                    print("-> *** Testcase failure expected. ***")
    print("*********************************************************")
    print(f"Number of failed tests: {number_of_failed_tests}")
    if number_of_failed_tests == 0:
        print("******************** TESTS SUCCEEDED *****************")
        return 0
    else:
        print("******************** TEST FAILED ********************")
        return 1


if __name__ == '__main__':
    exit_code = main()
    sys.exit(exit_code)
