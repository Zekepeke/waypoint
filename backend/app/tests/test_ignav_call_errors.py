"""When an Ignav call gets no HTTP response, its log line names what went wrong underneath (ConnectError,
ReadTimeout, the OS error under them) and the host called, never the key. Transports are mocked."""

from __future__ import annotations

import logging

import httpx
import pytest

from app.services.flights.call_log import cause_chain
from app.services.flights.ignav import IgnavClient, IgnavError

KEY = "ig_live_secret_key_123"


def failing(exc: Exception) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc
    return httpx.MockTransport(handler)


async def call_ignav(transport: httpx.MockTransport) -> IgnavError:
    async with httpx.AsyncClient(transport=transport) as http:
        client = IgnavClient(api_key=KEY, http_client=http)
        with pytest.raises(IgnavError) as raised:
            await client.search_one_way("ORD", "GUA", "2027-02-10")
    return raised.value


@pytest.mark.anyio
@pytest.mark.parametrize("network_error", [httpx.ConnectError(""), httpx.ReadTimeout("")])
async def test_a_call_with_no_response_logs_the_network_error_and_host(
    caplog: pytest.LogCaptureFixture, network_error: Exception,
) -> None:
    with caplog.at_level(logging.WARNING, logger="app.services.flights.calls"):
        error = await call_ignav(failing(network_error))

    name = type(network_error).__name__
    # The error's own message is never blank any more.
    assert str(error) == f"Ignav network request failed: {name}"
    assert error.status_code is None and error.host == "ignav.com"
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("flight_call provider=ignav"))
    assert "status=-" in line and "error=IgnavError" in line
    assert "host=ignav.com" in line
    assert f"cause={name}" in line
    assert KEY not in caplog.text


@pytest.mark.anyio
async def test_the_os_error_under_a_connect_error_is_logged_too(caplog: pytest.LogCaptureFixture) -> None:
    try:
        raise OSError(-2, "Name or service not known")
    except OSError as dns:
        try:
            raise httpx.ConnectError("[Errno -2] Name or service not known") from dns
        except httpx.ConnectError as connect:
            wrapped = connect

    with caplog.at_level(logging.WARNING, logger="app.services.flights.calls"):
        await call_ignav(failing(wrapped))

    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("flight_call provider=ignav"))
    assert "cause=ConnectError: '[Errno -2] Name or service not known' <- OSError" in line


@pytest.mark.anyio
async def test_an_http_error_names_the_host_and_its_status(caplog: pytest.LogCaptureFixture) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(503, text="upstream unavailable"))
    with caplog.at_level(logging.WARNING, logger="app.services.flights.calls"):
        error = await call_ignav(transport)

    assert (error.status_code, error.host) == (503, "ignav.com")
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("flight_call provider=ignav"))
    assert "status=503" in line and "host=ignav.com" in line


def test_a_long_cause_message_is_cut_short_and_repeats_are_dropped() -> None:
    try:
        try:
            raise httpx.ReadTimeout("x" * 500)
        except httpx.ReadTimeout as inner:
            raise httpx.ReadTimeout("x" * 500) from inner
    except httpx.ReadTimeout as outer:
        try:
            raise IgnavError("Ignav network request failed: ReadTimeout") from outer
        except IgnavError as error:
            chain = cause_chain(error)

    assert len(chain) == 1
    assert chain[0].startswith("ReadTimeout: 'xxx") and chain[0].endswith("...'")
