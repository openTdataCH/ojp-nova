#!/usr/bin/env python3
"""
Standalone OJP 2.0 fare service: a FastAPI app that handles OJP2 requests only
(via FareServiceOjp2). Fetches the NOVA OAuth2 token once at startup (lifespan).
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
from api.errors import ApiError, ErrorHandler, MessageErrorResponseContentProvider
from api.ojp2 import FareServiceOjp2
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
app = FastAPI(title="ojp-fare API for OJP2", lifespan=nova_token_lifespan)
add_security_headers(app)

fare_service = FareServiceOjp2()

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


# implements basic readiness probe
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
    Handles OjpFare requests: for ojp2 only.
    """
    body = await fastapi_req.body()
    logger.debug("Received request: %d bytes", len(body))
    try:
        check_request_size(body)
        check_content_type(fastapi_req)
    except ApiError as error:
        return ErrorHandler(MessageErrorResponseContentProvider()).handle_error(error)
    return fare_service.handle_request(body)


if __name__ == "__main__":
    import uvicorn

    if HTTPS and SSL_KEYFILE and SSL_CERTFILE:
        uvicorn.run(
            app,
            host=HTTP_HOST,
            port=int(HTTP_PORT),
            ssl_keyfile=SSL_KEYFILE,
            ssl_certfile=SSL_CERTFILE,
        )
    else:
        if HTTPS:
            logger.warning("HTTPS is enabled but SSL_KEYFILE/SSL_CERTFILE are not set - falling back to plain HTTP (development only!).")
        uvicorn.run(app, host=HTTP_HOST, port=int(HTTP_PORT))
