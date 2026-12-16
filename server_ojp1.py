#!/usr/bin/env python3
"""
Standalone OJP 1.0 fare service: a FastAPI app that handles OJP1 requests only
(via FareServiceOjp1). Fetches the NOVA OAuth2 token once at startup (lifespan).
"""

import logging

from fastapi import FastAPI, Request, Response
from starlette.middleware.cors import CORSMiddleware

import app_logging
from api.common import nova_token_lifespan
from api.ojp1 import FareServiceOjp1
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
app = FastAPI(title="ojp-fare API for OJP1", lifespan=nova_token_lifespan)
fare_service1 = FareServiceOjp1()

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
    Handles OjpFare requests: for ojp1 only.
    """
    body = await fastapi_req.body()
    logger.debug("Received request: " + str(body))
    return fare_service1.handle_request(body)


if __name__ == "__main__":
    import uvicorn

    if HTTPS:
        uvicorn.run(app, host=HTTP_HOST, port=int(HTTP_PORT), ssl_keyfile=SSL_KEYFILE, ssl_certfile=SSL_CERTFILE)
    else:
        uvicorn.run(app, host=HTTP_HOST, port=int(HTTP_PORT))
