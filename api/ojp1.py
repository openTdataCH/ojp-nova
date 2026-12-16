import datetime

from fastapi import Response
from xsdata.models.datatype import XmlDateTime

from api.common import OjpFareService, ns_map, serializer
from api.errors import (
    ErrorHandler,
    ErrorResponseContentProvider,
    InvalidNovaResponseError,
    OjpRequestParseError,
)
from map_nova_to_ojp import map_nova_reply_to_ojp_fare_delivery
from map_ojp_to_ojp import parse_ojp
from ojp import (
    Ojp,
    OjpfareDelivery,
    Ojpresponse,
    OtherError,
    ServiceDelivery,
    ServiceDeliveryStructure,
)
from test_network_flow import call_ojp_2000, test_nova_request_reply


class FareServiceOjp1(OjpFareService):
    def parse_request(self, body: bytes) -> Ojp:
        try:
            return parse_ojp(body.decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            raise OjpRequestParseError(cause=e)

    def create_error_handler(self) -> ErrorHandler:
        return ErrorHandler(ErrorResponseContentProviderOjp1())

    def process_fare_request(self, ojp_fare_request: Ojp) -> Response:
        """
        Processes a validated ojp1 fare request: queries NOVA and maps the reply to OJP.
        """
        self.logger.debug(
            "Fare request - about to query NOVA: " + str(ojp_fare_request)
        )
        nova_response = test_nova_request_reply(ojp_fare_request)
        ojp_fare_delivery = map_nova_reply_to_ojp_fare_delivery(nova_response)
        if ojp_fare_delivery is None:
            raise InvalidNovaResponseError()
        self.logger.debug(
            "Workable NOVA response put into OJP: " + str(ojp_fare_delivery)
        )
        return _create_response(ojp_fare_delivery)

    def forward_request(self, body: bytes) -> Response:
        """
        Forwards a non-fare ojp1 request to the OJP server.
        """
        s, r = call_ojp_2000(body.decode("utf-8"))
        return Response(
            r, media_type="application/xml; charset=utf-8", status_code=s
        )


def _create_response(ojp_fare_delivery: OjpfareDelivery) -> Response:
    xml = serializer.render(
        Ojp(
            ojpresponse=Ojpresponse(
                service_delivery=ServiceDelivery(
                    response_timestamp=ojp_fare_delivery.response_timestamp,
                    producer_ref="OJP2NOVA",
                    ojpfare_delivery=[ojp_fare_delivery],
                )
            )
        ),
        ns_map=ns_map,
    )
    return Response(xml, media_type="application/xml; charset=utf-8")


class ErrorResponseContentProviderOjp1(ErrorResponseContentProvider):
    def provide_error_response_content(self, message: str) -> str:
        """
        Provides the ojp1 error response content for the given error message.
        """
        ojp = Ojp(
            ojpresponse=Ojpresponse(
                service_delivery=ServiceDelivery(
                    response_timestamp=XmlDateTime.from_datetime(
                        datetime.datetime.now(datetime.UTC)
                    ),
                    producer_ref="OJP2NOVA",
                    error_condition=ServiceDeliveryStructure.ErrorCondition(
                        other_error=OtherError(message)
                    ),
                )
            )
        )
        return serializer.render(ojp, ns_map=ns_map)
