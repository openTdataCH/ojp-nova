#!/usr/bin/env python3
"""Map an OJP 1.0 OJPFare request to a NOVA Preisauskunft (ErstellePreisAuskunft) SOAP request.

Request direction of the OJP<->NOVA fare service: turns the trips, travellers
and fare params of an OJP 1.0 fare request into the NOVA request sent to the
NOVA Preisauskunft (see server.py).
"""
import logging
import random
import uuid

import xml_logger
from configuration import (
    NOVA_KANAL_CODE,
    NOVA_LEISTUNGS_VERMITTLER,
    NOVA_VERKAUFS_GERAETE_ID,
    NOVA_VERKAUFS_STELLE,
    NOVA_VERTRIEBS_PUNKT,
    VALIDATE_NOVA_REQUEST,
)
from nova import (
    ClientIdentifier,
    CorrelationKontext,
    EmptyType,
    ErstellePreisAuskunft,
    FahrplanVerbindungsSegment,
    PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftInput,
    ReisendenInfoPreisAuskunft,
    ReisendenTypCode,
    TaxonomieFilter,
    TaxonomieKlassePfad,
    VerbindungPreisAuskunft,
    VerbindungPreisAuskunftRequest,
    VerkehrsMittelGattung,
    ZwischenHaltContextTripContext,
)
from ojp import (
    FarePassengerStructure,
    Ojp,
    TimedLegStructure,
)
from support import (
    OJPError,
    process_operating_ref,
    sloid2didok,
    validate_required_elements,
)

logger = logging.getLogger(__name__)


def map_timed_leg_to_segment(timed_leg: TimedLegStructure) -> FahrplanVerbindungsSegment:
    """Map one OJP 1.0 TimedLeg to a NOVA FahrplanVerbindungsSegment.

    Converts board/alight stops to DIDOK, departure/arrival times, mode, line/train
    number, tariff code (TC attribute) and intermediate stops.
    """
    einstieg = sloid2didok(timed_leg.leg_board.stop_point_ref)
    ausstieg = sloid2didok(timed_leg.leg_alight.stop_point_ref)
    abfahrts_zeit = timed_leg.leg_board.service_departure.timetabled_time
    ankunfts_zeit = timed_leg.leg_alight.service_arrival.timetabled_time
    line_ref = timed_leg.service.line_ref
    operator_ref = timed_leg.service.operator_ref  # needs to be processed afterwards to get the verwaltungs_code
    if timed_leg.service.mode.short_name is None:
        raise OJPError("No short name for mode. Probably an ODV bus in OJPFare request to NOVA. Currently this is not suppoerted")
    gattungs_code = timed_leg.service.mode.short_name.text.value  # is correct, but a bit of a hack

    # unfortunately it is not in line_ref, but in Extension/ojp:PublishedJourneyNumber
    _, verkehrs_mittel_nummer, _ = line_ref.split(':')
    # We try to extract the line for NOVA
    verkehrs_mittel_nummer = ''.join(filter(lambda x: x.isdigit(), verkehrs_mittel_nummer))
    # For trains and in OJP 1.0 it is needed to extract the train number from the extension PublihedJourneyNumber
    # e.g. necessary for discounts of BLS in future travel
    try:
        # Set verkehrs_mittel_nummer to timed_leg.extension.publishedjourneynumber?
        verkehrs_mittel_nummer = next(x.children[0].text for x in timed_leg.extension.children if x.qname == '{http://www.vdv.de/ojp}PublishedJourneyNumber')
    except (StopIteration, AttributeError, IndexError):
        pass

    if operator_ref:
        verwaltungs_code = process_operating_ref(operator_ref)

    leg_intermediates = timed_leg.leg_intermediates
    # zwischenhalten = [sloid2didok(timed_leg.leg_board.stop_point_ref.value)] + [sloid2didok(leg_intermediate.stop_point_ref.value)
    #                  for leg_intermediate in leg_intermediates] + [sloid2didok(timed_leg.leg_alight.stop_point_ref.value)]
    zwischenhalten = [sloid2didok(leg_intermediate.stop_point_ref) for leg_intermediate in leg_intermediates]
    # handling of Tariff code TC
    attr2 = timed_leg.service.attribute
    tariff_code = ""
    for attr in attr2:
        attr_text = attr.text.text
        if attr_text.value.startswith("TC-"):
            # tariff code found in OJP data
            tariff_code = attr_text.value[3:]
    if tariff_code == "":
        return FahrplanVerbindungsSegment(
            einstieg=int(einstieg),
            ausstieg=int(ausstieg),
            verwaltungs_code=verwaltungs_code,
            abfahrts_zeit=abfahrts_zeit,
            ankunfts_zeit=ankunfts_zeit,
            verkehrs_mittel=VerkehrsMittelGattung(gattungs_code=gattungs_code, verkehrs_mittel_nummer=int(verkehrs_mittel_nummer)),
            zwischen_halt_context=[
                FahrplanVerbindungsSegment.ZwischenHaltContext(uic_code=int(zwischenhalt), trip_context=ZwischenHaltContextTripContext.PLANNED)
                for zwischenhalt in zwischenhalten
            ],
        )
    return FahrplanVerbindungsSegment(
        einstieg=int(einstieg),
        ausstieg=int(ausstieg),
        verwaltungs_code=verwaltungs_code,
        info_plus_tarif_code=tariff_code,
        abfahrts_zeit=abfahrts_zeit,
        ankunfts_zeit=ankunfts_zeit,
        verkehrs_mittel=VerkehrsMittelGattung(gattungs_code=gattungs_code, verkehrs_mittel_nummer=int(verkehrs_mittel_nummer)),
        zwischen_halt_context=[
            FahrplanVerbindungsSegment.ZwischenHaltContext(uic_code=int(zwischenhalt), trip_context=ZwischenHaltContextTripContext.PLANNED)
            for zwischenhalt in zwischenhalten
        ],
    )


def map_fare_request_to_nova_request(ojp: Ojp, age: int = 30) -> PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftInput | None:
    """Convert an OJP 1.0 OJPFare request into a NOVA PreisAuskunft request.

    Builds the angebots filters (product taxonomy), the reisende (travellers with
    their discount cards) and one verbindung per pricable trip, then wraps them in
    the ErstellePreisAuskunft SOAP input.
    """
    if not (
        ojp.ojprequest
        and ojp.ojprequest.service_request
        and ojp.ojprequest.service_request.ojpfare_request
        and len(ojp.ojprequest.service_request.ojpfare_request) > 0
        and ojp.ojprequest.service_request.ojpfare_request[0].trip_fare_request
        and ojp.ojprequest.service_request.ojpfare_request[0].trip_fare_request.trip
        and len(ojp.ojprequest.service_request.ojpfare_request[0].trip_fare_request.trip.trip_leg) > 0
    ):
        return None
    # handling of abos (monthly) otherwise the product_taxonomie is set to the standard
    produkt_taxonomie = "SBB Preisauskunft"
    try:
        val = ojp.ojprequest.service_request.ojpfare_request[0].params.fare_authority_filter[0]  # TODO does this work?
        if "NOVA-Subscription" == val:
            produkt_taxonomie = "SBB Abonnemente"
        if "NOVA-NoDiscount" == val:
            produkt_taxonomie = "Basistaxonomie"
    except (AttributeError, IndexError, TypeError):
        pass
    # handling of NOVA-NoDiscounts then the Taxonomiefilter must be set
    # TODO in a future version we might use extensions to pass it through and then even productNummerFilter is possible.
    angebots_filters: list[TaxonomieFilter] = []
    if produkt_taxonomie != "Basistaxonomie":
        angebots_filters = []
        angebots_filters.append(TaxonomieFilter(produkt_taxonomie=produkt_taxonomie, taxonomie_klasse_pfad=[TaxonomieKlassePfad(EmptyType())]))
    else:
        taxonomie_klasse_pfad = []
        taxonomie_klasse_pfad.append(TaxonomieKlassePfad(klassen_name="Einzelbillette"))
        taxonomie_klasse_pfad.append(TaxonomieKlassePfad(klassen_name="DV"))
        taxonomie_klasse_pfad.append(TaxonomieKlassePfad(klassen_name="Einzelfahrten"))
        angebots_filters.append(TaxonomieFilter(produkt_taxonomie=produkt_taxonomie, taxonomie_klasse_pfad=taxonomie_klasse_pfad))
        taxonomie_klasse_pfad = []
        taxonomie_klasse_pfad.append(TaxonomieKlassePfad(klassen_name="Einzelbillette"))
        taxonomie_klasse_pfad.append(TaxonomieKlassePfad(klassen_name="Verbund"))
        taxonomie_klasse_pfad.append(TaxonomieKlassePfad(klassen_name="Einzelfahrten"))
        angebots_filters.append(TaxonomieFilter(produkt_taxonomie=produkt_taxonomie, taxonomie_klasse_pfad=taxonomie_klasse_pfad))
    # handling of traveller
    travellers = []
    try:
        if ojp.ojprequest.service_request.ojpfare_request[0].params.traveller is None:
            # if we have no traveller, we invent one (with HTA) TODO perhaps we should instead throw an error
            travellers.append(FarePassengerStructure(age=25, entitlement_product=["HTA"]))  # fix for bad data in traveller
        else:
            # we go through all travellers
            for traveler in ojp.ojprequest.service_request.ojpfare_request[0].params.traveller:
                # TODO we set age, but this might be wrongs
                if not (traveler.age is int):
                    traveler.age = 25
                travellers.append(traveler)
    except (AttributeError, IndexError, TypeError):
        pass

    verbindungen = []
    for fare_request in ojp.ojprequest.service_request.ojpfare_request:
        legs = fare_request.trip_fare_request.trip.trip_leg
        externeVerbindungsReferenzId = fare_request.trip_fare_request.trip.trip_id
        segments = []
        reisende: list[ReisendenInfoPreisAuskunft] = []
        leg_start = None
        leg_end = None
        leg_nr = 0
        no_pricable_leg = False
        for leg in legs:
            leg_nr = leg_nr + 1
            # Only handled TimedLegs, everything else we should ignore (for now)
            if leg.continuous_leg is not None:
                # We can't price continuous legs. This in many cases may be correct, but not for sharing.
                continue
            if leg.timed_leg is None:
                continue
            # if the timed leg is an on demand bus -> also ignore
            if leg.timed_leg.service is None or leg.timed_leg.service.mode is None:
                continue
            if leg.timed_leg.service and leg.timed_leg.service.mode.bus_submode == "demandAndResponseBus":
                # we can't deal with demandResponsive in NOVA currently.
                continue
            # To get the first TimedLeg and last TimedLeg to reply with the leg range in the FareResult
            leg_id = leg.leg_id
            if not leg_start:
                leg_start = leg_id
            leg_end = leg_id
            segments += [map_timed_leg_to_segment(leg.timed_leg)]
        if leg_start is None:
            # no pricable legs found.
            no_pricable_leg = True
            # raise OJPError("no pricable legs found.") #TODO we should not raise an error when there are other priced TripResults. Currently one non-pricable raises the error

        if no_pricable_leg is False:
            verbindungen += [
                VerbindungPreisAuskunft(
                    externe_verbindungs_referenz_id=externeVerbindungsReferenzId + "_" + leg_start + "_" + leg_end, segment_hin_fahrt=segments
                )
            ]

        # we process now the travellers into the nova strcuture
        reisende = []
        for traveler in travellers:
            r_alter = 25
            if traveler.age == None:
                r_alter = 25
            else:
                r_alter = traveler.age
            r_typ = ReisendenTypCode.PERSON
            if traveler.passenger_category is None:
                r_typ = ReisendenTypCode.PERSON
            elif traveler.passenger_category.value == "Dog":
                r_typ = ReisendenTypCode.HUND
            elif traveler.passenger_category.value == "Bicycle":
                r_typ = ReisendenTypCode.VELO
            elif (
                traveler.passenger_category.value == "Adult"
                or traveler.passenger_category.value == "Child"
                or traveler.passenger_category.value == "Senior"
                or traveler.passenger_category.value == "Youth"
                or traveler.passenger_category.value == "Disabled"
                or traveler.passenger_category.value == "Motorcycle"
                or traveler.passenger_category.value == "Car"
                or traveler.passenger_category.value == "Truck"
                or traveler.passenger_category.value == "Group"
            ):
                r_typ = ReisendenTypCode.PERSON
                # TODO Raise error
            else:
                r_typ = ReisendenTypCode.PERSON
                # TODO Raise error
            digits = "0123456789"
            r_referenz = ''.join(random.choice(digits) for _ in range(6))

            entitlements = []
            for entitlement_product in traveler.entitlement_product:
                if "HTA" in entitlement_product.entitlement_product_ref:
                    entitlements.append("HTA")
                elif "JUNIORKARTE" in entitlement_product.entitlement_product_ref:
                    entitlements.append("JUNIORKARTE")
                elif "EURAIL_CH_1KL" in entitlement_product.entitlement_product_ref:
                    entitlements.append("EURAIL_CH_1KL")
                elif "EURAIL_CH_2KL" in entitlement_product.entitlement_product_ref:
                    entitlements.append("EURAIL_CH_2KL")
                elif "INTERRAIL_CH_1KL" in entitlement_product.entitlement_product_ref:
                    entitlements.append("INTERRAIL_CH_1KL")
                elif "INTERRAIL_CH_2KL" in entitlement_product.entitlement_product_ref:
                    entitlements.append("INTERRAIL_CH_2KL")
                elif "GA_2KL" in entitlement_product.entitlement_product_ref:
                    entitlements.append("GA_2KL")
                elif "GA_1KL" in entitlement_product.entitlement_product_ref:
                    entitlements.append("GA_1KL")
                elif "ST_PASS_2KL" in entitlement_product.entitlement_product_ref:
                    entitlements.append("ST_PASS_2KL")
                elif "ST_PASS_1KL" in entitlement_product.entitlement_product_ref:
                    entitlements.append("ST_PASS_1KL")
                elif "KEINE_ERMAESSIGUNGSKARTE" in entitlement_product.entitlement_product_ref:
                    # Keine Ermässigungskarte
                    pass
                else:
                    # TODO error ungültige Karte
                    pass

            reisender = ReisendenInfoPreisAuskunft(
                alter=r_alter, externe_reisenden_referenz_id=r_referenz, reisenden_typ=r_typ, ermaessigungs_karte_code=entitlements
            )
            reisende.append(reisender)
    if not verbindungen:
        raise OJPError("No pricable verbindung in the OJPFare request. NOVA requires at least one verbindung element.")
    if not reisende:
        raise OJPError("No reisender in the OJPFare request. NOVA requires at least one reisender element.")
    nova_request = PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftInput(
        body=PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftInput.Body(
            erstelle_preis_auskunft=ErstellePreisAuskunft(
                preis_auskunft_request=VerbindungPreisAuskunftRequest(
                    kunden_segmente_gruppieren=False,
                    client_identifier=ClientIdentifier(
                        leistungs_vermittler=NOVA_LEISTUNGS_VERMITTLER,
                        kanal_code=NOVA_KANAL_CODE,
                        verkaufs_stelle=NOVA_VERKAUFS_STELLE,
                        vertriebs_punkt=NOVA_VERTRIEBS_PUNKT,
                        verkaufs_geraete_id=NOVA_VERKAUFS_GERAETE_ID,
                    ),
                    correlation_kontext=CorrelationKontext(correlation_id=str(uuid.uuid1()), geschaefts_prozess_id="1781786f-57ba-4e9a-bc29-287e2aa97f9a"),
                    angebots_filter=angebots_filters,
                    reisender=reisende,
                    verbindung=verbindungen,
                )
            )
        )
    )
    if VALIDATE_NOVA_REQUEST:
        validate_required_elements(nova_request, "NOVA ErstellePreisAuskunft request")
    return nova_request


def test_ojp_fare_request_to_nova_request(ojp: Ojp) -> PreisAuskunftServicePortTypeSoapv14ErstellePreisAuskunftInput:
    """Build the NOVA request from an OJP 1.0 fare request and serialize it to XML for logging/debugging."""
    from xsdata.formats.dataclass.serializers import XmlSerializer
    from xsdata.formats.dataclass.serializers.config import SerializerConfig

    serializer_config = SerializerConfig(ignore_default_attributes=True, pretty_print=True)
    serializer = XmlSerializer(config=serializer_config)

    nova_request = map_fare_request_to_nova_request(ojp)
    if nova_request is None:
        raise OJPError("Was not able to generate NOVA request from OJPFare Request:\n")
    nova_request_xml = serializer.render(nova_request)
    xml_logger.log_serialized('nova_request.xml', nova_request_xml)
    return nova_request


if __name__ == '__main__':
    from xsdata.formats.dataclass.parsers import XmlParser
    from xsdata.formats.dataclass.parsers.config import ParserConfig

    parser_config = ParserConfig(
        base_url=None,
        process_xinclude=False,
        fail_on_unknown_properties=False,
        fail_on_unknown_attributes=False,
    )
    parser = XmlParser(parser_config)
    ojp = parser.parse(xml_logger.path('ojp_fare_request.xml'), Ojp)

    if ojp:
        print(test_ojp_fare_request_to_nova_request(ojp))
