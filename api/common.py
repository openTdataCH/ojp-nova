import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, ClassVar

from fastapi import FastAPI, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from xsdata.formats.dataclass.serializers import XmlSerializer
from xsdata.formats.dataclass.serializers.config import SerializerConfig

from api.errors import (
    ApiError,
    ErrorHandler,
    InvalidOjpRequestError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
)
from configuration import MAX_REQUEST_BYTES, missing_required_env_vars
from support import OJPError
from test_network_flow import warm_nova_token


class SerializerUtil:
    ns_map: ClassVar[dict[str, str]] = {"": "https://www.siri.org.uk/siri", "ojp": "https://www.vdv.de/ojp"}
    _serializer_config: ClassVar[SerializerConfig] = SerializerConfig(ignore_default_attributes=True, pretty_print=True)
    serializer: ClassVar[XmlSerializer] = XmlSerializer(config=_serializer_config)


ns_map = {"": "https://www.siri.org.uk/siri", "ojp": "https://www.vdv.de/ojp"}
_serializer_config = SerializerConfig(ignore_default_attributes=True, pretty_print=True)
serializer = XmlSerializer(config=_serializer_config)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def nova_token_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    FastAPI lifespan: checks the required configuration and fetches the NOVA OAuth2 token once at
    startup. Afterwards the token is cached and only refreshed when it has expired or NOVA
    rejected it with a 401. A token-fetch failure at startup is not fatal - the token is then
    fetched lazily on the first request.
    """
    missing = missing_required_env_vars()
    if missing:
        logger.error("Required environment variables not set: %s - NOVA fare requests will fail.", ", ".join(missing))
    try:
        warm_nova_token()
    except Exception:
        logger.exception("Fetching the NOVA token at startup failed - it will be retried on the first request.")
    yield


def check_request_size(body: bytes) -> None:
    """Raises PayloadTooLargeError when the request body exceeds MAX_REQUEST_BYTES (DoS protection)."""
    if len(body) > MAX_REQUEST_BYTES:
        raise PayloadTooLargeError(f"Request payload of {len(body)} bytes exceeds the limit of {MAX_REQUEST_BYTES} bytes.")


def check_content_type(fastapi_req: Request) -> None:
    """Raises UnsupportedMediaTypeError when a Content-Type header is present and is not XML.
    Requests without a Content-Type are accepted (some clients omit it)."""
    content_type = fastapi_req.headers.get("content-type")
    if content_type is not None and "xml" not in content_type.lower():
        raise UnsupportedMediaTypeError(f"Unsupported Media Type '{content_type}'. Expected application/xml.")


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adds basic security headers to every response (hardening against XSS/clickjacking/sniffing)."""

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        """Adds the security headers to the response."""
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response


def add_security_headers(app: FastAPI) -> None:
    """Registers the security-headers middleware on the given app."""
    app.add_middleware(SecurityHeadersMiddleware)


def is_fare_request(ojp_request: Any) -> bool:
    """
    Tells whether a parsed OJP request is a fare request (OJPFareRequest). Any other OJP
    request (e.g. a trip request) is forwarded to the OJP server instead of being validated
    and processed here.
    """
    return (
        ojp_request.ojprequest is not None
        and ojp_request.ojprequest.service_request is not None
        and bool(ojp_request.ojprequest.service_request.ojpfare_request)
    )


def validate_request(ojp_fare_request: Any) -> None:
    """
    Validates a parsed OJP fare request. Runs after the decision to forward other OJP
    requests, right before the fare request is processed (queried against NOVA).
    """
    if ojp_fare_request.ojprequest is None:
        raise InvalidOjpRequestError(message="missing Element OJPRequest.")

    if ojp_fare_request.ojprequest.service_request is None:
        raise InvalidOjpRequestError(message="missing Element ServiceRequest.")

    # ojpfare_request is a list in the generated classes: absent means empty, not None
    if not ojp_fare_request.ojprequest.service_request.ojpfare_request:
        raise InvalidOjpRequestError()


class OjpFareService(ABC):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.logger = logging.getLogger(__name__)

    @abstractmethod
    def parse_request(self, body: bytes) -> Any:
        """
        Parses the raw request body into a version specific OJP request object.
        """

    @abstractmethod
    def process_fare_request(self, ojp_fare_request: Any) -> Response:
        """
        Processes a validated OJP fare request (queries NOVA and builds the OJP response).
        """

    @abstractmethod
    def forward_request(self, body: bytes) -> Response:
        """
        Forwards a non-fare OJP request to the OJP server.
        """

    @abstractmethod
    def create_error_handler(self) -> ErrorHandler:
        """
        Creates the version specific error handler used for error responses.
        """

    def handle_request(self, body: bytes) -> Response:
        """
        Handles an ojp request: parses it, forwards non-fare requests to the OJP server and
        validates fare requests (after that decision) before processing them.
        """
        error_handler = self.create_error_handler()
        try:
            ojp_request = self.parse_request(body)
            if is_fare_request(ojp_request):
                validate_request(ojp_request)
                # log only the size, not the content (request may contain personal data)
                self.logger.debug("Fare request passed validation (%d bytes).", len(body))
                return self.process_fare_request(ojp_request)
            self.logger.debug("Not a fare request (%d bytes) - forwarding the call to the OJP server.", len(body))
            return self.forward_request(body)
        except OJPError as error:
            return error_handler.handle_error(InvalidOjpRequestError(message=str(error)))
        except ApiError as error:
            return error_handler.handle_error(error)
