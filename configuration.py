"""
Central configuration of the ojp-nova service: NOVA and OJP endpoints/credentials from environment
variables (secrets may be overridden in the untracked local_configuration.py), logging, and test flags.
"""

# CONFIGURATION:
import logging
from os import getenv

_enabled_values = ['true', 'enabled']

LIVENESS_PATH = "/health/liveness"
READINESS_PATH = "/health/readiness"

# For keys and connection to NOVA contact opendata@sbb.ch if necessary.
# However, those access keys only are provided under special circumstances.
NOVA_TOKEN_URL = getenv("NOVA_TOKEN_URL")
NOVA_CLIENT_ID = getenv("NOVA_CLIENT_ID")
NOVA_CLIENT_SECRET = getenv("NOVA_CLIENT_SECRET")
NOVA_SCOPE = getenv("NOVA_SCOPE")
NOVA_BASE_URL = getenv("NOVA_BASE_URL", "https://nova-inte-int.api.sbb.ch")
NOVA_PREISAUSKUNFT_PATH = "/novaan/vertrieb/public/v14/PreisauskunftService"
NOVA_VERTRIEBS_PATH = "/novaan/vertrieb/public/v14/VertriebsService"
NOVA_VERTRIEBSSTAMMDATEN_PATH = "/novaan/vertrieb/public/v14/VertriebsstammdatenService"

# NOVA channel parameters
NOVA_KANAL_CODE = int(getenv("NOVA_KANAL_CODE", "41"))
NOVA_LEISTUNGS_VERMITTLER = int(getenv("NOVA_LEISTUNGS_VERMITTLER", "11"))
NOVA_VERKAUFS_STELLE = int(getenv("NOVA_VERKAUFS_STELLE", "16437"))
NOVA_VERTRIEBS_PUNKT = int(getenv("NOVA_VERTRIEBS_PUNKT", "16437"))
NOVA_VERKAUFS_GERAETE_ID = getenv("NOVA_VERKAUFS_GERAETE_ID", "236")

# OJP_Token can be obtained at: https://opentransportdata.swiss/dev-dashboard
OJP_URL_API = getenv("OJP_BASE_URL", "https://api.opentransportdata.swiss/ojp2020")
OJP_TOKEN = getenv("OJP_TOKEN")

OJP_2_URL_API = getenv("OJP2_BASE_URL", "https://api.opentransportdata.swiss/ojp20")
OJP_2_TOKEN = getenv("OJP2_TOKEN")

OJP_FARE_TOKEN = ""

LOG_FILE_HANDLER_ENABLED = getenv("LOG_FILE_HANDLER_ENABLED", "true").lower() in _enabled_values
LOG_DIR = getenv("LOG_DIR", "logs")
LOG_FILE = LOG_DIR + "/my_log.log"
LOG_LEVEL = getenv("LOG_LEVEL", logging.getLevelName(logging.INFO))

XML_LOG_ENABLED = getenv("XML_LOG_ENABLED", "true").lower() in _enabled_values
XML_LOG_DIR = getenv("XML_LOG_DIR", "generated")

# Validates the generated NOVA request in-memory against the min_occurs constraints of the NOVA
# schema (the xsdata generated classes carry the min_occurs metadata, so no XSD file or XML parse is
# needed). This is cheap (walks the dataclass tree once), but can be disabled if performance requires it.
VALIDATE_NOVA_REQUEST = getenv("VALIDATE_NOVA_REQUEST", "true").lower() in _enabled_values

DIDOK_PERMALINK = "https://opentransportdata.swiss/de/dataset/service-points-full/permalink"
HTTPS = False
SSL_KEYFILE = ''
SSL_CERTFILE = ''
HTTP_HOST = '127.0.0.1'
HTTP_PORT: str | int = 8000
HTTP_PORT_OJPFARE: str | int = 8081
HTTP_SLUG = "ojp2023"
HTTP_SLUG_OJPFARE = "ojpfare"
HTTP_SLUG_PUNKT = "PUNKT"
READTRIPREQUESTFILE = True
VATRATE = 8.1  # Percent
USE_HTA = True  # if in the tests half price should be used
READFILE: list[str] = []  # contains the test files to read

# if there exists a test_configuration it is loaded.
try:
    from test_configuration import *
except ImportError:
    pass
# if there exists a local_configuration it is used.
try:
    from local_configuration import *
except ImportError:
    pass
