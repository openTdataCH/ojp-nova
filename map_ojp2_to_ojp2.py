#!/usr/bin/env python3
"""Convert an OJP 2.0 trip response into OJP 2.0 OJPFare requests (OJP2->OJP2 hop).

Takes the OJPTripDelivery of an OJP 2.0 trip response and builds one OJPFareRequest
per trip result, after replacing quay-level stops by their commercial parent stops.
"""

from datetime import UTC, datetime

from xsdata.formats.dataclass.parsers import XmlParser
from xsdata.formats.dataclass.parsers.config import ParserConfig
from xsdata.models.datatype import XmlDateTime

import ojp2.ojp
from configuration import USE_HTA
from ojp2 import (
    EntitlementProductListStructure,
    EntitlementProductStructure,
    FareAuthorityRef,
    FareClassEnumeration,
    FareParamStructure,
    FarePassengerStructure,
    Ojp,
    OjpfareRequest,
    Ojprequest,
    OjptripDeliveryStructure,
    PassengerCategoryEnumeration,
    RequestTimestamp,
    ServiceRequest,
    TripFareRequestStructure,
    TripStructure,
)

config = ParserConfig(
    base_url=None,
    process_xinclude=False,
    fail_on_unknown_properties=False,
    fail_on_unknown_attributes=False,
)


def parse_ojp2(body: str) -> Ojp:
    """Parse an OJP 2.0 XML string into the generated ojp2 Ojp dataclass using the module-level parser config."""
    parser = XmlParser(config)
    return parser.from_string(body, ojp2.ojp.Ojp)


def map_to_individual_ojpfarerequest(trip: TripStructure, now: XmlDateTime, ojp_fare_params: FareParamStructure) -> OjpfareRequest:
    """Wrap a single OJP 2.0 TripStructure into an OjpfareRequest.

    Uses the given fare params, or builds default ones (adult traveller, optionally
    with HTA depending on USE_HTA) when no params are given.
    """
    if ojp_fare_params is None:
        travellers = []
        if USE_HTA:
            entitlementproduct = EntitlementProductStructure(
                fare_authority_ref=FareAuthorityRef("NOVA"), entitlement_product_name="HTA", entitlement_product_ref="HTA"
            )  # TODO correct fare_authority_ref

            entitlementproducts = EntitlementProductListStructure(entitlement_product=[entitlementproduct])
            travellers.append(FarePassengerStructure(age=25, entitlement_products=entitlementproducts))
        else:
            travellers.append(FarePassengerStructure(passenger_category=PassengerCategoryEnumeration.ADULT, entitlement_products=[]))

        ojp_fare_params = FareParamStructure(
            fare_authority_filter=[FareAuthorityRef("ch:1:NOVA")],
            passenger_category=[PassengerCategoryEnumeration.ADULT],
            fare_class=FareClassEnumeration.SECOND_CLASS,
            traveller=travellers,
        )
    else:
        # the FareParamStructure is directly added
        # TODO: Perhaps we should check it in more details
        pass
    return OjpfareRequest(request_timestamp=RequestTimestamp(now), params=ojp_fare_params, trip_fare_request=TripFareRequestStructure(trip=trip))


# def map_to_individual_ojptriprefinerequest(trip_result: TripResultStructure, now: XmlDateTime) -> OjptripRefineRequest:
#     return OjptripRefineRequest(
#         request_timestamp=now,
#         refine_params=TripRefineParamStructure(include_intermediate_stops=True),
#         trip_result=trip_result
#     )

# TODO: This will not work until v1.1
# def map_ojp_trip_result_to_ojp_refine_request(ojp: Ojp) -> Ojp:
#     if len(ojp.ojpresponse.service_delivery.ojptrip_delivery) != 1:
#         return None
#
#    now = datetime.datetime.utcnow()
#    now = XmlDateTime.from_datetime(now)
#
#    refinerequest = []
#    for ojptrip_delivery in ojp.ojpresponse.service_delivery.ojptrip_delivery:
#        for trip_result in ojptrip_delivery.trip_result:
#            refinerequest += [map_to_individual_ojptriprefinerequest(trip_result, now)]
#
#    return Ojp(ojprequest=
#               Ojprequest(service_request=
#                   ServiceRequest(requestor_ref="OJP2NOVA",
#                                  request_timestamp=now,
#                                  ojprefinement_request=refinerequest)))


def preprocess_stops_to_commercial_stops(delivery: OjptripDeliveryStructure) -> OjptripDeliveryStructure:
    """Replace quay-level stop point refs in the trip delivery by their commercial parent stops.

    Also skips legs that NOVA cannot price (demand-responsive, coaches, car transport).
    """
    # prepocessing every StopPointRef is replaced with the highest most parent for the processing in fares
    # parse context and create a dictionnary of the highest parent
    # as this does not work if no context exists we will have to do the dictionnary also in sloid2didok
    parent = {}
    # TODO we do it once only, but in future we might to change it
    if not delivery.trip_response_context:
        return delivery
    for place in delivery.trip_response_context.places.place:
        if place.stop_point is not None and place.stop_point.parent_ref is not None:
            parent[place.stop_point.stop_point_ref.value] = place.stop_point.parent_ref.value

    # foreach trip
    for trip_result in delivery.trip_result:
        for leg in trip_result.trip.leg:
            if leg.timed_leg is None:
                continue
            # if the timed leg is an on demand bus -> also ignore
            if leg.timed_leg.service.mode is None:
                continue
            if (
                leg.timed_leg.service.mode.bus_submode == "demandResponsive"
                or leg.timed_leg.service.mode.bus_submode == "expressBus"
                or leg.timed_leg.service.mode == "coach"
                or leg.timed_leg.service.mode.rail_submode == "carTransportRail"
                or leg.timed_leg.service.mode.coach_submode == "internationalCoach"
            ):
                # we can't deal with demandResponsive, carTransportRail and international coaches in NOVA currently.
                continue
            ## only timed. we now replace the stop_point_ref with the parent
            leg.timed_leg.leg_board.stop_point_ref.value = parent.get(leg.timed_leg.leg_board.stop_point_ref.value, "")
            leg.timed_leg.leg_alight.stop_point_ref.value = parent.get(leg.timed_leg.leg_alight.stop_point_ref.value, "")
            leg_intermediates = leg.timed_leg.leg_intermediate
            for leg_intermediate in leg_intermediates:
                leg_intermediate.stop_point_ref.value = parent.get(leg_intermediate.stop_point_ref.value, "")

    return delivery


def map_ojp2_trip_result_to_ojp2_fare_request(ojp: Ojp, ojp_fare_params: FareParamStructure) -> Ojp | None:
    """Build an OJP 2.0 fare request with one OjpfareRequest per trip result of the (single) trip delivery."""
    if len(ojp.ojpresponse.service_delivery.ojptrip_delivery) != 1:
        return None

    now1 = datetime.now(UTC)
    now = XmlDateTime.from_datetime(now1)

    farerequest = []
    for ojptrip_delivery in ojp.ojpresponse.service_delivery.ojptrip_delivery:
        #    # preprocess trip result to translate the quays to the commercial stop
        ojptrip_delivery = preprocess_stops_to_commercial_stops(ojptrip_delivery)
        for trip_result in ojptrip_delivery.trip_result:
            farerequest += [map_to_individual_ojpfarerequest(trip_result.trip, now, ojp_fare_params)]

    return Ojp(ojprequest=Ojprequest(service_request=ServiceRequest(requestor_ref="OJP2NOVA", request_timestamp=now, ojpfare_request=farerequest)))
