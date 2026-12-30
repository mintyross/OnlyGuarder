"""
Where the bytes of phones from outside enter the server. The line service passes them on through a socket that only the
two programs can open, and the HTTPS inside them ends here. remote.py describes the ticket that comes first.

It has a loop of its own in a thread of its own, so a busy phone outside never waits in line with the cameras at home.
"""

import asyncio
import datetime
import logging
import os
import re
import secrets
import ssl
import tempfile
from typing import Callable, Optional

from uvicorn import Config
from uvicorn.protocols.http.h11_impl import H11Protocol
from uvicorn.server import ServerState

from app import keys

log = logging.getLogger("onlyguarder")

TICKET = re.compile(rb"[A-Za-z0-9_-]{43}\n")
TICKET_WAIT_S = 5
HANDSHAKE_WAIT_S = 20
# A page opens a handful of streams, and videos some more
MOST_STREAMS = 32
# A new stream costs a phone far away several round trips
KEEP_ALIVE_S = 60


def certificate(open_db: Callable) -> ssl.SSLContext:
    """
    A certificate with the server's own key. Nobody has to sign it, because the phone knows the key from the pairing
    and looks at nothing else.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, Encoding, PrivateFormat

    with open_db() as db:
        key = keys.server_key(db)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "OnlyGuarder")])
    # Wide limits, because a wrong clock must not matter
    made = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime(2020, 1, 1)).not_valid_after(datetime.datetime(2100, 1, 1))
        .sign(key, hashes.SHA256())
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    # Android 8 and 9 do not know TLS 1.3
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # Python reads keys only from files. This one is worthless without the password, which never leaves the memory
    password = secrets.token_bytes(32).hex().encode()
    text = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, BestAvailableEncryption(password)) + made.public_bytes(Encoding.PEM)
    handle, path = tempfile.mkstemp()
    try:
        with open(handle, "wb") as file:
            file.write(text)
        context.load_cert_chain(path, password=password)
    finally:
        os.unlink(path)
    return context


class Stream(H11Protocol):
    """One HTTPS connection of a phone. What arrives before everything is ready is kept."""

    def __init__(self, config: Config, state: ServerState, line, app: Callable, writer: asyncio.StreamWriter) -> None:
        super().__init__(config=config, server_state=state, app_state={})
        self.line = line
        # Python closes the connection below the encryption as soon as nobody holds this any more
        self.writer = writer
        self.app = app
        self.early = b""

    def begin(self, transport: asyncio.Transport) -> None:
        self.line.streams.add(transport)
        self.connection_made(transport)
        early, self.early = self.early, b""
        if early:
            self.data_received(early)

    def data_received(self, data: bytes) -> None:
        if self.transport is None:
            self.early += data
        else:
            super().data_received(data)

    def eof_received(self) -> None:
        pass

    def connection_lost(self, error: Optional[Exception]) -> None:
        if self.transport is not None:
            self.line.streams.discard(self.transport)
            super().connection_lost(error)


class Entrance:
    """line_with returns the line of a ticket, or None, and app_of the server as that line may see it."""

    def __init__(self, context: ssl.SSLContext, line_with: Callable, app_of: Callable) -> None:
        self.context = context
        self.line_with = line_with
        self.app_of = app_of
        self.state = ServerState()
        # Without the headers of proxies, which could give a request another address
        self.config = Config(
            app_of, interface="asgi3", http="h11", ws="none", lifespan="off", log_config=None, access_log=False, proxy_headers=False,
            server_header=False, timeout_keep_alive=KEEP_ALIVE_S,
        )

    async def accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        transport = writer.transport
        try:
            text = await asyncio.wait_for(reader.readexactly(44), TICKET_WAIT_S)
            line = self.line_with(text[:-1].decode()) if TICKET.fullmatch(text) else None
            if line is None or len(line.streams) >= MOST_STREAMS:
                raise ConnectionError("no line")
            # Counted from now on, also while the encryption begins
            line.streams.add(transport)
            try:
                # The service sends nothing before this answer, so nothing of the phone can be lost here
                writer.write(b"+")
                await writer.drain()
                stream = Stream(self.config, self.state, line, self.app_of(line), writer)
                encrypted = await asyncio.get_running_loop().start_tls(
                    transport, stream, self.context, server_side=True, ssl_handshake_timeout=HANDSHAKE_WAIT_S
                )
            finally:
                line.streams.discard(transport)
            if self.line_with(line.ticket) is not line:
                raise ConnectionError("the line has ended")
            stream.begin(encrypted)
        except (OSError, asyncio.IncompleteReadError, TimeoutError) as error:
            log.info("A stream from outside did not begin (%s)", type(error).__name__)
            transport.abort()
