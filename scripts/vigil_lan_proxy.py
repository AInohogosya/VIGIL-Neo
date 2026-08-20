#!/usr/bin/env python3
"""TLS-terminating, bounded LAN relay for a localhost-bound VIGIL dashboard.

The relay deliberately refuses plaintext operation.  It is for a trusted LAN only;
use an authenticated reverse proxy or VPN for broader access.
"""
from __future__ import annotations

import argparse
import contextlib
import ipaddress
import logging
import socket
import ssl
import threading

BUFFER_SIZE = 64 * 1024
DEFAULT_MAX_CLIENTS = 32
DEFAULT_IDLE_TIMEOUT_SECONDS = 60.0
LOG = logging.getLogger("vigil_lan_proxy")


def relay(source: socket.socket, destination: socket.socket) -> None:
    try:
        while data := source.recv(BUFFER_SIZE):
            destination.sendall(data)
    except (OSError, ssl.SSLError):
        pass
    finally:
        with contextlib.suppress(OSError):
            destination.shutdown(socket.SHUT_WR)


def handle_client(
    client: socket.socket,
    client_address: tuple[str, int],
    upstream_host: str,
    upstream_port: int,
    allowed_network: ipaddress.IPv4Network,
    slots: threading.BoundedSemaphore,
    idle_timeout: float,
) -> None:
    try:
        peer_ip = ipaddress.ip_address(client_address[0])
        if peer_ip not in allowed_network:
            LOG.warning("rejected connection from %s", peer_ip)
            return
        client.settimeout(idle_timeout)
        upstream = socket.create_connection((upstream_host, upstream_port), timeout=10)
        upstream.settimeout(idle_timeout)
        LOG.info("forwarding bounded TLS connection from %s", peer_ip)
        inbound = threading.Thread(target=relay, args=(client, upstream), daemon=True)
        outbound = threading.Thread(target=relay, args=(upstream, client), daemon=True)
        inbound.start()
        outbound.start()
        inbound.join()
        outbound.join()
        upstream.close()
    except (OSError, ssl.SSLError) as exc:
        LOG.warning("connection error for %s: %s", client_address[0], type(exc).__name__)
    finally:
        try:
            client.close()
        finally:
            slots.release()


def serve(
    listen_host: str,
    listen_port: int,
    upstream_host: str,
    upstream_port: int,
    allowed_network: str,
    *,
    tls_cert: str,
    tls_key: str,
    max_clients: int = DEFAULT_MAX_CLIENTS,
    idle_timeout: float = DEFAULT_IDLE_TIMEOUT_SECONDS,
) -> None:
    network = ipaddress.ip_network(allowed_network, strict=False)
    if network.version != 4:
        raise ValueError("only IPv4 LAN networks are supported")
    if max_clients < 1:
        raise ValueError("max_clients must be at least 1")
    if idle_timeout <= 0:
        raise ValueError("idle_timeout must be positive")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(tls_cert, tls_key)
    slots = threading.BoundedSemaphore(max_clients)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((listen_host, listen_port))
        listener.listen(max_clients)
        LOG.info("listening with TLS at https://%s:%d; allowed network: %s; max clients: %d", listen_host, listen_port, network, max_clients)
        while True:
            raw_client, address = listener.accept()
            if not slots.acquire(blocking=False):
                LOG.warning("connection limit reached; rejecting %s", address[0])
                raw_client.close()
                continue
            try:
                client = context.wrap_socket(raw_client, server_side=True)
            except (OSError, ssl.SSLError) as exc:
                LOG.warning("TLS handshake failed for %s: %s", address[0], type(exc).__name__)
                raw_client.close()
                slots.release()
                continue
            threading.Thread(
                target=handle_client,
                args=(client, address, upstream_host, upstream_port, network, slots, idle_timeout),
                daemon=True,
            ).start()


def main() -> None:
    parser = argparse.ArgumentParser(description="TLS-only, bounded LAN proxy for VIGIL")
    parser.add_argument("--listen-host", required=True)
    parser.add_argument("--listen-port", type=int, default=8787)
    parser.add_argument("--upstream-host", default="127.0.0.1")
    parser.add_argument("--upstream-port", type=int, default=8787)
    parser.add_argument("--allowed-network", required=True)
    parser.add_argument("--tls-cert", required=True, help="PEM certificate chain; plaintext relay is refused")
    parser.add_argument("--tls-key", required=True, help="PEM private key")
    parser.add_argument("--max-clients", type=int, default=DEFAULT_MAX_CLIENTS)
    parser.add_argument("--idle-timeout", type=float, default=DEFAULT_IDLE_TIMEOUT_SECONDS)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    serve(
        args.listen_host,
        args.listen_port,
        args.upstream_host,
        args.upstream_port,
        args.allowed_network,
        tls_cert=args.tls_cert,
        tls_key=args.tls_key,
        max_clients=args.max_clients,
        idle_timeout=args.idle_timeout,
    )


if __name__ == "__main__":
    main()
