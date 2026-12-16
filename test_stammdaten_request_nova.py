#!/usr/bin/env python3
"""Experimental client that downloads the NOVA Vertriebsstammdaten (master data) file:
requests it via SOAP, downloads and unzips the gz file and extracts the parking
entries enriched with DIDOK/SLOID data into a CSV."""
import csv
import gzip
import json
import logging
import shutil
import sys
import traceback
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urljoin
from zipfile import ZipFile

import requests
import urllib3
from xsdata.formats.dataclass.client import Client
from xsdata.formats.dataclass.parsers import XmlParser
from xsdata.formats.dataclass.parsers.config import ParserConfig
from xsdata.formats.dataclass.serializers import XmlSerializer
from xsdata.formats.dataclass.serializers.config import SerializerConfig

import xml_logger
from configuration import (
    DIDOK_PERMALINK,
    NOVA_BASE_URL,
    NOVA_CLIENT_ID,
    NOVA_CLIENT_SECRET,
    NOVA_TOKEN_URL,
    NOVA_VERTRIEBSSTAMMDATEN_PATH,
    REQUEST_TIMEOUT,
    VERIFY_SSL,
    XML_LOG_DIR,
    ssl_verify,
)
from nova.vertriebsstammdaten_service_port_type_soapv14_get_stammdaten_file import (
    VertriebsstammdatenServicePortTypeSoapv14GetStammdatenFile,
)
from nova.vertriebsstammdaten_service_port_type_soapv14_get_stammdaten_file_input import (
    VertriebsstammdatenServicePortTypeSoapv14GetStammdatenFileInput,
)
from ojp import Ojp

logger = logging.getLogger(__name__)

ns_map = {'': 'http://www.siri.org.uk/siri', 'ojp': 'http://www.vdv.de/ojp'}

NOVA_STAMMDATEN_FILE = xml_logger.path("nova_stammdaten.gz")
NOVA_STAMMDATEN_FILE_UNZIPPED = xml_logger.path("nova_stammdaten.xml")
NOVA_PARKPLATZ_FILE = xml_logger.path("nova_parkplatz.csv")


def load_didok_stammdaten() -> dict[str, list[str]]:
    """Download the DIDOK service-point list and map each stop name to [sloid, didok, name, lon, lat]."""
    r0 = requests.get(DIDOK_PERMALINK)
    res: dict[str, list[str]] = {}
    print(r0.url)
    r1 = requests.get(r0.url)  # using redirect
    with open(xml_logger.path("servicepoints.zip"), "wb") as out:
        data = r1.content
        out.write(data)
    with ZipFile(xml_logger.path("servicepoints.zip")) as myzip:
        myzip.extract(myzip.filelist[0], XML_LOG_DIR)
        print(myzip.filelist[0].filename)
        # open the file and build
        with open(xml_logger.path(myzip.filelist[0].filename), encoding="utf-8") as csvfile:
            spamreader = csv.reader(csvfile, delimiter=';')
            for row in spamreader:
                lin = []
                sloid = row[2]
                lin.append(sloid)
                didok = ""
                try:
                    didok = str(100000 * int(row[1]) + int(row[0]))
                except (ValueError, TypeError, IndexError):
                    # do nothing
                    print("no valid didok")
                lin.append(didok)
                name = row[7]
                lin.append(name)
                lon = row[49]
                lin.append(lon)
                lat = row[50]
                lin.append(lat)
                res[name] = lin
    print(res["Bern"])
    return res


def parse_nova_stammdaten_request(body: str) -> VertriebsstammdatenServicePortTypeSoapv14GetStammdatenFileInput:
    """Parse a NOVA getStammdatenFile SOAP envelope into the xsdata input object."""
    config = ParserConfig(
        base_url=None,
        process_xinclude=False,
        fail_on_unknown_properties=False,
        fail_on_unknown_attributes=False,
    )
    parser = XmlParser(config)
    return parser.from_string(body[body.find('<') :], VertriebsstammdatenServicePortTypeSoapv14GetStammdatenFileInput)


class OAuth2Helper:
    """OAuth2 client-credentials helper for the NOVA token endpoint; the token is cached in memory."""

    # Credits: https://developer.byu.edu/docs/consume-api/use-api/oauth-20/oauth-20-python-sample-code

    def __init__(self, client_id: str, client_secret: str):
        """Store the NOVA client credentials and initialise the empty token cache."""
        if not VERIFY_SSL:
            # only suppress the InsecureRequestWarning when TLS verification is explicitly disabled (development)
            urllib3.disable_warnings()
        self.client_id = client_id
        self.client_secret = client_secret
        self.current_token: dict[str, Any] | None = None

    def get_token(self, new_token: bool = False) -> str:
        """Return the cached OAuth2 access token, fetching a new one from the NOVA token endpoint if needed."""
        if new_token or not self.current_token:
            data: dict[str, str] = {'grant_type': 'client_credentials', 'scope': 'api://e1710a9f-d3e8-4751-b662-42f242e79f20/.default'}
            access_token_response = requests.post(NOVA_TOKEN_URL, data=data, verify=ssl_verify(), timeout=REQUEST_TIMEOUT, allow_redirects=False, auth=(self.client_id, self.client_secret))
            self.current_token = json.loads(access_token_response.text)
        if self.current_token is None:
            raise ValueError("No token available")
        return str(self.current_token['access_token'])


def get_nova_client() -> Client:
    """Build an xsdata SOAP client for the NOVA Vertriebsstammdaten service, authenticated with a fresh OAuth2 token."""
    # TODO: It might be more elegant to cache this client in some way, but we would need to handle the expiry of the token
    oauth_helper = OAuth2Helper(client_id=NOVA_CLIENT_ID, client_secret=NOVA_CLIENT_SECRET)
    oauth_helper.get_token()

    config = ParserConfig(
        base_url=None,
        process_xinclude=False,
        fail_on_unknown_properties=False,
        fail_on_unknown_attributes=False,
    )
    parser = XmlParser(config)

    location = urljoin(NOVA_BASE_URL, NOVA_VERTRIEBSSTAMMDATEN_PATH)
    client = Client.from_service(VertriebsstammdatenServicePortTypeSoapv14GetStammdatenFile, location=location, encoding="utf-8")
    client.parser = parser

    return client


def test_get_nova_stammdaten_request() -> str:
    """Return a canned getStammdatenFile SOAP request as an XML string."""
    astr = """
<?xml version="1.0" encoding="UTF-8"?><soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">
  <soapenv:Header/>
  <soapenv:Body>
    <vs:getStammdatenFile xmlns:ns22="http://nova.voev.ch/services/internal/leistungnotification" xmlns:ns21="http://nova.voev.ch/services/v14/vertrieb" xmlns:nova-leistungnotiz="http://nova.voev.ch/services/v14/leistungnotiz" xmlns:ns19="http://nova.voev.ch/services/v14/vertrag" xmlns:ns18="http://nova.voev.ch/services/internal" xmlns:vs="http://nova.voev.ch/services/v14/vertrieb/vertriebsstammdaten" xmlns:nova-protokoll="http://nova.voev.ch/services/v14/vertrieb/protokoll" xmlns:nova-erneuerungsinfo="http://nova.voev.ch/services/v14/vertrieb/erneuerungsinfo" xmlns:ns14="http://nova.voev.ch/services/v14/kuko" xmlns:offlinemanagement="http://nova.voev.ch/services/v14/vertrieb/offlinemanagement" xmlns:nova-monitoring="http://nova.voev.ch/services/internal/monitoring" xmlns:nova-preisauskunft="http://nova.voev.ch/services/v14/preisauskunft" xmlns:vb="http://nova.voev.ch/services/v14/vertriebsbase" xmlns:base="http://nova.voev.ch/services/v14/base" xmlns:ns8="http://nova.voev.ch/services/v14/fachlichervertrag" xmlns:inkasso="http://nova.voev.ch/services/v14/inkasso" xmlns:nova-vertragskonto="http://nova.voev.ch/services/v14/vertragskonto" xmlns:novasp-swisspass="http://nova.voev.ch/services/v14/swisspass" xmlns:novakuko="http://nova.voev.ch/services/v14/kundeninteraktion" xmlns:novagp="http://nova.voev.ch/services/v14/geschaeftspartner" xmlns="http://nova.voev.ch/services/v14/vertrieb" xmlns:novavt-vertrag="http://nova.voev.ch/services/v14/vertragbase">
      <vs:stammdatenFileRequest vs:leistungsVermittler="11" vs:kanalCode="41">
        <vs:correlationKontext>
          <base:correlationId>4fc5e857-33e4-4f0e-be31-a535349003d5</base:correlationId>
          <base:geschaeftsProzessId>512e62f5-6609-4861-b611-9d6f72aedd22</base:geschaeftsProzessId>
        </vs:correlationKontext>
      </vs:stammdatenFileRequest>
    </vs:getStammdatenFile>
  </soapenv:Body>
</soapenv:Envelope>
    """
    return astr


def test_nova_stammdaten_request_reply(ojp: Ojp) -> Any:
    """Send the given Stammdaten request object through the client and log the XML response."""
    oauth_helper = OAuth2Helper(client_id=NOVA_CLIENT_ID, client_secret=NOVA_CLIENT_SECRET)
    access_token = oauth_helper.get_token()
    headers: dict[str, str] = {'Authorization': 'Bearer ' + access_token, "User-Agent": "OJP2NOVA/0.2"}
    nova_request = ojp
    nova_client = get_nova_client()
    nova_response = nova_client.send(nova_request, headers=headers)
    if nova_response:
        xml_logger.log_object_as_xml('nova_stammdaten.xml', nova_response)
        return nova_response


def check_configuration() -> None:
    """Exit with an error message if the NOVA client secret is not configured."""
    if len(NOVA_CLIENT_SECRET) == 0:
        print("Secrets not set in the configuration")
        sys.exit(1)


def extractUrlStammdaten(nova_response: VertriebsstammdatenServicePortTypeSoapv14GetStammdatenFile) -> str:
    """Extract the Stammdaten file download URL from a NOVA getStammdatenFile response."""
    path = nova_response.body.get_stammdaten_file_response.stammdaten_file_response.stammdaten_file_path
    return str(path)


if __name__ == '__main__':
    # check configuration
    ojp_trip_request_xml = ''
    check_configuration()

    # build didok list
    dlist = load_didok_stammdaten()
    # start working
    oauth_helper = OAuth2Helper(client_id=NOVA_CLIENT_ID, client_secret=NOVA_CLIENT_SECRET)
    access_token = oauth_helper.get_token()
    headers = {'Authorization': 'Bearer ' + access_token, "User-Agent": "OJP2NOVA/0.2"}
    serializer_config = SerializerConfig(ignore_default_attributes=True, pretty_print=True)
    serializer = XmlSerializer(config=serializer_config)
    try:
        areqbody = '''
  <?xml version="1.0" encoding="UTF-8"?><soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">
  <soapenv:Header/>
  <soapenv:Body>
    <vs:getStammdatenFile xmlns:ns22="http://nova.voev.ch/services/internal/leistungnotification" xmlns:ns21="http://nova.voev.ch/services/v14/vertrieb" xmlns:nova-leistungnotiz="http://nova.voev.ch/services/v14/leistungnotiz" xmlns:ns19="http://nova.voev.ch/services/v14/vertrag" xmlns:ns18="http://nova.voev.ch/services/internal" xmlns:vs="http://nova.voev.ch/services/v14/vertrieb/vertriebsstammdaten" xmlns:nova-protokoll="http://nova.voev.ch/services/v14/vertrieb/protokoll" xmlns:nova-erneuerungsinfo="http://nova.voev.ch/services/v14/vertrieb/erneuerungsinfo" xmlns:ns14="http://nova.voev.ch/services/v14/kuko" xmlns:offlinemanagement="http://nova.voev.ch/services/v14/vertrieb/offlinemanagement" xmlns:nova-monitoring="http://nova.voev.ch/services/internal/monitoring" xmlns:nova-preisauskunft="http://nova.voev.ch/services/v14/preisauskunft" xmlns:vb="http://nova.voev.ch/services/v14/vertriebsbase" xmlns:base="http://nova.voev.ch/services/v14/base" xmlns:ns8="http://nova.voev.ch/services/v14/fachlichervertrag" xmlns:inkasso="http://nova.voev.ch/services/v14/inkasso" xmlns:nova-vertragskonto="http://nova.voev.ch/services/v14/vertragskonto" xmlns:novasp-swisspass="http://nova.voev.ch/services/v14/swisspass" xmlns:novakuko="http://nova.voev.ch/services/v14/kundeninteraktion" xmlns:novagp="http://nova.voev.ch/services/v14/geschaeftspartner" xmlns="http://nova.voev.ch/services/v14/vertrieb" xmlns:novavt-vertrag="http://nova.voev.ch/services/v14/vertragbase">
      <vs:stammdatenFileRequest vs:leistungsVermittler="11" vs:kanalCode="41">
        <vs:correlationKontext>
          <base:correlationId>4fc5e857-33e4-4f0e-be31-a535349003d5</base:correlationId>
          <base:geschaeftsProzessId>512e62f5-6609-4861-b611-9d6f72aedd22</base:geschaeftsProzessId>
        </vs:correlationKontext>
      </vs:stammdatenFileRequest>
    </vs:getStammdatenFile>
  </soapenv:Body>
</soapenv:Envelope>
        '''
        nova_request = parse_nova_stammdaten_request(areqbody)
        xml_logger.log_object_as_xml('nova_stammdaten_request.xml', nova_request)
        nova_client = get_nova_client()
        nova_response = nova_client.send(nova_request, headers=headers)
        if nova_response:
            xml_logger.log_object_as_xml('nova_stammdaten_response.xml', nova_response)
        # get file from response
        url = extractUrlStammdaten(nova_response)
        r = requests.get(url, allow_redirects=True)
        with open(NOVA_STAMMDATEN_FILE, "wb") as f:
            f.write(r.content)
        with gzip.open(NOVA_STAMMDATEN_FILE, "rb") as file_in, open(NOVA_STAMMDATEN_FILE_UNZIPPED, "wb") as file_out:
            shutil.copyfileobj(file_in, file_out)
            print("Stammdaten kopiert")
        tree = ET.parse(NOVA_STAMMDATEN_FILE_UNZIPPED)
        root = tree.getroot()
        a = root.findall('.//{http://nova.voev.ch/services/v14/vertrieb/vertriebsstammdaten}moeglicherParkplatz')
        b = root.findall('.//{http://nova.voev.ch/services/v14/vertrieb/vertriebsstammdaten}moeglicheParkplaetze')
        respl = {}
        for pl in a:
            bezeichnung = pl.get('{http://nova.voev.ch/services/v14/vertriebsbase}bezeichnung')
            parkplatzCode = pl.get('{http://nova.voev.ch/services/v14/vertriebsbase}parkplatzCode')
            if bezeichnung is not None and dlist.get(bezeichnung):
                respl[bezeichnung or ""] = [bezeichnung or "", parkplatzCode or ""] + dlist[bezeichnung]
            else:
                respl[bezeichnung or ""] = [bezeichnung or "", parkplatzCode or ""] + ["", "", "", "", ""]
        for pl in b:
            bezeichnung = pl.get('{http://nova.voev.ch/services/v14/vertriebsbase}bezeichnung')
            parkplatzCode = pl.get('{http://nova.voev.ch/services/v14/vertriebsbase}parkplatzCode')
            if bezeichnung is not None and dlist.get(bezeichnung):
                respl[bezeichnung or ""] = [bezeichnung or "", parkplatzCode or ""] + dlist[bezeichnung]
            else:
                respl[bezeichnung or ""] = [bezeichnung or "", parkplatzCode or ""] + ["", "", "", "", ""]
        # write list as csv
        fields = ['Bezeichnung', 'Code', 'sloid', 'Didok', 'offName', 'lon', 'lat']
        thelist = respl.items()
        rows = []
        for l in thelist:
            rows.append(l[1])
        with open(NOVA_PARKPLATZ_FILE, 'w', newline='', encoding='utf-8') as f:  # type: ignore[assignment]
            write = csv.writer(f, delimiter=",", quotechar='"', quoting=csv.QUOTE_ALL)  # type: ignore[arg-type]
            write.writerow(fields)
            write.writerows(rows)
    except Exception as e:
        # not yet really sophisticated handling of all other errors during the work (should be regular OJPDeliveries with OtherError set
        xml_logger.log_serialized('error_file.xml', str(e))
        logger.exception()  # type: ignore[call-arg]
        print(str(e))
        print(traceback.format_exc())
