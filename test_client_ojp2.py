#!/usr/bin/env python3
"""Load-test client for the OJP 2.0 OJPFare service (server_ojp2.py): sends a generated
OJPTripRequest in a loop, maps the trip result to an OJPFareRequest and posts it
too, then sends a faulty request on purpose to check error handling."""
from time import sleep

import requests
from xsdata.formats.dataclass.serializers import XmlSerializer
from xsdata.formats.dataclass.serializers.config import SerializerConfig

from configuration import (
    HTTP_HOST,
    HTTP_PORT,
    HTTP_SLUG,
    HTTPS,
    OJP_FARE_TOKEN,
    REQUEST_TIMEOUT,
    ssl_verify,
)
from map_ojp2_to_ojp2 import map_ojp2_trip_result_to_ojp2_fare_request, parse_ojp2
from test_create_ojp2_request import test_create_ojp2_trip_request_simple_3

ns_map = {'': 'http://www.siri.org.uk/siri', 'ojp': 'http://www.vdv.de/ojp'}

if __name__ == '__main__':

    for i in range(600):
        try:
            ojp_trip_request = test_create_ojp2_trip_request_simple_3()
            serializer_config = SerializerConfig(ignore_default_attributes=True, pretty_print=True)
            serializer = XmlSerializer(config=serializer_config)

            if HTTPS:
                if HTTP_PORT == '':
                    url = f"https://{HTTP_HOST}/{HTTP_SLUG}"
                else:
                    url = f"https://{HTTP_HOST}:{HTTP_PORT}/{HTTP_SLUG}"
            else:
                url = f"http://{HTTP_HOST}:{HTTP_PORT}/{HTTP_SLUG}"
            access_token = OJP_FARE_TOKEN
            headers = {'Authorization': 'Bearer ' + access_token, 'Content-Type': 'application/xml; charset=utf-8'}

            ojp_trip_request_xml = serializer.render(ojp_trip_request, ns_map=ns_map)
            r = requests.post(url, data=ojp_trip_request_xml.encode("utf-8"), headers=headers, verify=ssl_verify(), timeout=REQUEST_TIMEOUT)
            r.encoding = r.apparent_encoding
            print(r.text)
            sleep(1)
            ojp_trip_result = parse_ojp2(r.text)
            ojp_fare_request = map_ojp2_trip_result_to_ojp2_fare_request(ojp_trip_result)
            ojp_fare_request_xml = serializer.render(ojp_fare_request, ns_map=ns_map)
            r = requests.post(url, data=ojp_fare_request_xml.encode("utf-8"), headers=headers, verify=ssl_verify(), timeout=REQUEST_TIMEOUT)
            r.encoding = r.apparent_encoding
            print(r.text)
        except Exception as e:  # noqa: BLE001
            print(str(e))

    # faulty file sent to OJPFare must be handled gracefully
    print("Testing faulty OJPFare request")
    ojp_fare_request_xml = "<xml></xml>"
    r = requests.post(url, data=ojp_fare_request_xml.encode("utf-8"), headers=headers, verify=ssl_verify(), timeout=REQUEST_TIMEOUT)
    r.encoding = r.apparent_encoding
    print(r.text)
