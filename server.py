#!/usr/bin/env python3
"""
Main entry point of the ojp-nova fare service: a FastAPI app that accepts OJP requests on one endpoint,
detects the OJP version (1.0/2.0), and dispatches to the matching FareServiceOjp1/Ojp2.
Fetches the NOVA OAuth2 token once at startup (lifespan). Run directly or via uvicorn.
"""

import logging

from fastapi import FastAPI, Request, Response
from starlette.middleware.cors import CORSMiddleware

import app_logging
from api.common import (
    add_security_headers,
    check_content_type,
    check_request_size,
    nova_token_lifespan,
)
from api.errors import (
    ApiError,
    ErrorHandler,
    InvalidOjpRequestError,
    MessageErrorResponseContentProvider,
)
from api.ojp1 import FareServiceOjp1
from api.ojp2 import FareServiceOjp2
from api.versions import OjpVersionParser
from configuration import (
    HTTP_HOST,
    HTTP_PORT,
    HTTP_SLUG,
    HTTPS,
    LIVENESS_PATH,
    READINESS_PATH,
    SSL_CERTFILE,
    SSL_KEYFILE,
)

app_logging.setup_logging()
logger = logging.getLogger(__name__)
app = FastAPI(title="ojp-fare API for OJP1 and OJP2", lifespan=nova_token_lifespan)
add_security_headers(app)

fare_service1 = FareServiceOjp1()
fare_service2 = FareServiceOjp2()

version_parser = OjpVersionParser()

origins = ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get(LIVENESS_PATH, tags=["Health"])
async def liveness(fastapi_req: Request) -> Response:
    """
    Implements liveness probe.
    """
    logger.debug("Received liveness probe request: " + str(fastapi_req))
    return Response("Liveness: OK", media_type="text/plain; charset=utf-8")


@app.get(READINESS_PATH, tags=["Health"])
async def readiness(fastapi_req: Request) -> Response:
    """
    Implements readiness probe.
    """
    logger.debug("Received readiness probe request: " + str(fastapi_req))
    return Response("Readiness: OK", media_type="text/plain; charset=utf-8")


@app.post("/" + HTTP_SLUG, tags=["Open Journey Planner"])
async def post_request(fastapi_req: Request) -> Response:
    """
    Handles OjpFare requests: for ojp1 or ojp2.
    """
    body = await fastapi_req.body()
    logger.debug("Received request: %d bytes", len(body))

    try:
        check_request_size(body)
        check_content_type(fastapi_req)
        version = version_parser.parse_version(body.decode("utf-8"))
    except UnicodeDecodeError:
        return ErrorHandler(MessageErrorResponseContentProvider()).handle_error(InvalidOjpRequestError("Request is not valid UTF-8."))
    except ApiError as error:
        # the version is unknown, so no version specific OJP error response can be built
        return ErrorHandler(MessageErrorResponseContentProvider()).handle_error(error)
    logger.debug("Received version: " + str(version))
    if version == "1.0":
        return fare_service1.handle_request(body)
    else:
        return fare_service2.handle_request(body)


if __name__ == "__main__":
    import uvicorn

    if HTTPS and SSL_KEYFILE and SSL_CERTFILE:
        uvicorn.run(app, host=HTTP_HOST, port=int(HTTP_PORT), ssl_keyfile=SSL_KEYFILE, ssl_certfile=SSL_CERTFILE)
    else:
        if HTTPS:
            logger.warning("HTTPS is enabled but SSL_KEYFILE/SSL_CERTFILE are not set - falling back to plain HTTP (development only!).")
        uvicorn.run(app, host=HTTP_HOST, port=int(HTTP_PORT), log_config="uvicorn_log.yaml")
