#!/usr/bin/env python3
"""Builders for simple OJP 1.0 OJPTripRequest test objects: the simple_* helpers
wrap fixed example journeys around test_create_ojp_trip_request_long, which
assembles the actual Ojp request object."""

from datetime import UTC, datetime, timedelta

from xsdata.models.datatype import XmlDateTime

from ojp import (
    InternationalTextStructure,
    NaturalLanguageStringStructure,
    Ojp,
    Ojprequest,
    OjptripRequest,
    PlaceContextStructure,
    PlaceRefStructure,
    ServiceRequest,
    TripParamStructure,
)


# simple test
def test_create_ojp_trip_request_simple_1() -> Ojp:
    """Return a simple OJP 1.0 trip request: Bern (8507000) to Zurich (8503000), departing in 2 days."""
    origin = '8507000'
    destination = '8503000'
    starttime = datetime.now(UTC) + timedelta(days=2)  # 10 days in the future
    return test_create_ojp_trip_request_long(origin, destination, starttime)


# very long trip. Currently offers no result
def test_create_ojp_trip_request_simple_2() -> Ojp:
    """Return a very long OJP 1.0 trip request example (currently without result), departing in 10 days."""
    origin = '857868'
    destination = '8574945'
    starttime = datetime.now(UTC) + timedelta(days=10)  # 10 days in the future
    return test_create_ojp_trip_request_long(origin, destination, starttime)


# train splitting example
def test_create_ojp_trip_request_simple_3() -> Ojp:
    """Return the OJP 1.0 train-splitting example trip request: Bern (8507000) to Neuchâtel (8504221)."""
    origin = '8507000'  # Bern
    destination = '8504221'  # Neuchâtel
    starttime = datetime.now(UTC) + timedelta(days=10)  # 10 days in the future
    return test_create_ojp_trip_request_long(origin, destination, starttime)


# builds the requests
def test_create_ojp_trip_request_long(origin: str, destination: str, starttime: datetime) -> Ojp:
    """Build the OJP 1.0 Ojp OJPTripRequest object for the given origin, destination and start time.

    This is the request that test_client.py serializes to XML and posts to the OJPFare service."""
    starttimea = starttime.isoformat() + "Z"
    starttimeb = XmlDateTime.from_string(starttimea)

    return Ojp(
        ojprequest=Ojprequest(
            service_request=ServiceRequest(
                requestor_ref="OJP2NOVA",
                request_timestamp=starttimeb,
                ojptrip_request=[
                    OjptripRequest(
                        request_timestamp=starttimeb,
                        origin=[
                            PlaceContextStructure(
                                place_ref=PlaceRefStructure(
                                    stop_point_ref=str(origin), location_name=InternationalTextStructure(text=NaturalLanguageStringStructure("origin"))
                                ),
                                dep_arr_time=starttimeb,
                            )
                        ],
                        destination=[
                            PlaceContextStructure(
                                place_ref=PlaceRefStructure(
                                    stop_point_ref=str(destination),
                                    location_name=InternationalTextStructure(text=NaturalLanguageStringStructure("destination")),
                                )
                            )
                        ],
                        params=TripParamStructure(
                            number_of_results=5,
                            include_track_sections=False,
                            include_leg_projection=False,
                            include_turn_description=False,
                            include_intermediate_stops=True,
                        ),
                    )
                ],
            )
        )
    )
