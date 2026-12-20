#!/usr/bin/env python
# -*- coding: utf-8 -*-

import json
import logging
import os
import subprocess
import sys
import time
import urllib.parse

import requests

from . import config
from .console import Console

requests.packages.urllib3.disable_warnings()

# Cleep 0.1+ serves HTTPS by default; older versions listen on HTTP only.
DEFAULT_RPC_URLS = (
    "https://127.0.0.1:443",
    "http://127.0.0.1:80",
)
# Local commands (frontend restart, docs, CI) use this socket so they
# stay available when TCP requires the Cleep password.
LOCAL_SOCKET_PATH = "/run/cleep/rpc.sock"

# Default budgets for RPC / external HTTP. requests without timeout can hang forever.
DEFAULT_HTTP_TIMEOUT = 30.0
# Single /doc HTTP call — heavy apps on Pi can take several minutes.
DOC_HTTP_TIMEOUT = 480.0
# Cold start + inventory + doc ready (developer on Pi CI agent).
CLEEP_BOOT_TIMEOUT = 480.0
DEFAULT_HTTP_RETRIES = 3
TRANSIENT_HTTP_STATUS = (408, 429, 500, 502, 503, 504)


def resolve_rpc_url(urls=None, timeout=3.0, log_ready=True):
    """
    Return the first reachable Cleep RPC base URL.

    Tries HTTPS first (Cleep default), then HTTP. Self-signed certificates
    are accepted. A candidate is considered reachable as soon as a TCP/TLS
    session is established (any HTTP status).

    Args:
        urls (tuple): candidate base URLs
        timeout (float): per-candidate timeout in seconds
        log_ready (bool): log the selected base URL

    Returns:
        str: reachable base URL (no trailing slash)

    Raises:
        Exception: if none of the candidates respond
    """
    logger = logging.getLogger("CleepApi")
    candidates = urls or DEFAULT_RPC_URLS
    last_error = None
    for base in candidates:
        health_url = urllib.parse.urljoin(base.rstrip("/") + "/", "health")
        try:
            logger.debug("Probing Cleep RPC %s", health_url)
            requests.get(health_url, timeout=timeout, verify=False)
            if log_ready:
                logger.info("Using Cleep RPC %s", base)
            return base.rstrip("/")
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout, requests.exceptions.SSLError) as error:
            logger.debug("Cleep RPC not reachable at %s: %s", base, error)
            last_error = error

    raise Exception("Unable to reach Cleep RPC (tried %s): %s" % (", ".join(candidates), last_error))


def _health_apps_ready(base, timeout=2.0):
    """
    Return True when /health reports apps ready.

    Cleep answers /health with HTTP 503 and ``ready: false`` while modules
    configure. Older cores without a ``ready`` field count as ready once the
    endpoint answers.
    """
    health_url = urllib.parse.urljoin(base.rstrip("/") + "/", "health")
    resp = requests.get(health_url, timeout=timeout, verify=False)
    try:
        payload = resp.json()
    except ValueError:
        return True
    if not isinstance(payload, dict) or "ready" not in payload:
        return True
    return bool(payload.get("ready"))


def wait_for_cleep_rpc(timeout=CLEEP_BOOT_TIMEOUT, probe_timeout=2.0, interval=2.0):
    """
    Wait until a live Cleep RPC accepts commands.

    Does not start Cleep. The caller owns the process. ``/health`` can answer
    before apps are ready; command handlers stay gated until ``ready`` is true.

    Args:
        timeout (float): max seconds to wait
        probe_timeout (float): per-candidate probe timeout
        interval (float): pause between probes

    Returns:
        str: reachable RPC base URL

    Raises:
        Exception: if RPC is still unusable after ``timeout``
    """
    logger = logging.getLogger("CleepApi")
    deadline = time.time() + float(timeout)
    last_error = None
    logger.info("Waiting for Cleep RPC...")
    while time.time() < deadline:
        try:
            base = resolve_rpc_url(timeout=probe_timeout, log_ready=False)
            if _health_apps_ready(base, timeout=probe_timeout):
                logger.info("Using Cleep RPC %s", base)
                return base
            last_error = "Cleep RPC is up, apps are still starting"
        except Exception as error:
            last_error = error
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        time.sleep(min(float(interval), remaining))

    raise Exception("Cleep RPC not ready after %.0fs: %s" % (timeout, last_error))


def local_socket_available(path=None):
    """
    Return True when the local Cleep RPC socket exists.
    """
    return os.path.exists(path or LOCAL_SOCKET_PATH)


def ensure_cleep_rpc(timeout=CLEEP_BOOT_TIMEOUT):
    """
    Ensure Cleep RPC is reachable; start ``cleep --noro`` if nothing is running.

    Prefers a live instance over ``cleep --cidoc`` (full cold boot + kill for one
    HTTP GET). Safe to call repeatedly — returns as soon as ``/health`` answers.

    Args:
        timeout (float): max seconds to wait for RPC after start

    Returns:
        str: reachable RPC base URL

    Raises:
        Exception: if RPC is still unreachable after ``timeout``
    """
    from .tools import is_cleep_running

    logger = logging.getLogger("CleepApi")
    try:
        return resolve_rpc_url(timeout=2.0)
    except Exception:
        pass

    if not is_cleep_running():
        logger.info("Starting Cleep (--noro) for RPC…")
        subprocess.Popen(
            ["cleep", "--noro"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    else:
        logger.info("Cleep process present — waiting for RPC…")

    deadline = time.time() + float(timeout)
    last_error = None
    while time.time() < deadline:
        try:
            return resolve_rpc_url(timeout=2.0)
        except Exception as error:
            last_error = error
            time.sleep(2.0)

    raise Exception("Cleep RPC not ready after %.0fs (doc/breaking-changes need a live instance): %s" % (timeout, last_error))


def http_request(
    method,
    url,
    *,
    timeout=DEFAULT_HTTP_TIMEOUT,
    retries=DEFAULT_HTTP_RETRIES,
    backoff=0.5,
    verify=True,
    **kwargs,
):
    """
    HTTP request with an explicit timeout and retries on transient failures.

    Retries on connection/timeout errors and on 408/429/5xx responses.
    Useful for GitHub and other external endpoints that flake under CI load.
    """
    logger = logging.getLogger("CleepApi")
    attempts = max(1, int(retries))
    last_error = None
    resp = None

    for attempt in range(attempts):
        try:
            resp = requests.request(method, url, timeout=timeout, verify=verify, **kwargs)
            if resp.status_code in TRANSIENT_HTTP_STATUS and attempt < attempts - 1:
                logger.debug(
                    "Transient HTTP %s on %s %s (attempt %s/%s), retrying",
                    resp.status_code,
                    method,
                    url,
                    attempt + 1,
                    attempts,
                )
                time.sleep(backoff * (2**attempt))
                continue
            return resp
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as error:
            last_error = error
            if attempt < attempts - 1:
                logger.debug(
                    "HTTP %s %s failed (%s), retrying (%s/%s)",
                    method,
                    url,
                    error,
                    attempt + 1,
                    attempts,
                )
                time.sleep(backoff * (2**attempt))
                continue
            raise

    if resp is not None:
        return resp
    raise last_error or Exception("HTTP request failed")


def _http_path(url):
    """
    Return the path and query of an RPC URL.
    """
    parts = urllib.parse.urlsplit(url)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    return path


def _read_http_response(sock):
    """
    Read one HTTP/1.1 response from a socket.

    Returns:
        tuple: status code (int), body (bytes)
    """
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
    if b"\r\n\r\n" not in data:
        raise Exception("Incomplete HTTP response from local socket")

    header_blob, rest = data.split(b"\r\n\r\n", 1)
    lines = header_blob.split(b"\r\n")
    status_code = int(lines[0].split()[1])
    headers = {}
    for line in lines[1:]:
        if b":" not in line:
            continue
        name, value = line.split(b":", 1)
        headers[name.decode("ascii").lower()] = value.strip().decode("ascii")

    if headers.get("transfer-encoding", "").lower() == "chunked":
        body = _read_chunked(sock, rest)
    elif "content-length" in headers:
        length = int(headers["content-length"])
        while len(rest) < length:
            chunk = sock.recv(4096)
            if not chunk:
                break
            rest += chunk
        body = rest[:length]
    else:
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            rest += chunk
        body = rest
    return status_code, body


def _read_chunked(sock, pending):
    """
    Decode a chunked HTTP body.
    """
    data = pending
    body = b""
    while True:
        while b"\r\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                return body
            data += chunk
        size_line, data = data.split(b"\r\n", 1)
        size = int(size_line.split(b";", 1)[0], 16)
        if size == 0:
            return body
        while len(data) < size + 2:
            chunk = sock.recv(4096)
            if not chunk:
                return body
            data += chunk
        body += data[:size]
        data = data[size + 2 :]


def request_over_local_socket(method, url, json_body=None, timeout=30.0, path=None):
    """
    Send one HTTP request through the local Cleep Unix socket.

    Args:
        method (str): HTTP method
        url (str): request URL, used for the path when path is omitted
        json_body (dict): JSON body for POST
        timeout (float): socket timeout in seconds
        path (str): socket path

    Returns:
        requests.Response
    """
    import socket

    from requests import Response

    socket_path = path or LOCAL_SOCKET_PATH
    http_path = _http_path(url)
    body = b""
    headers = [
        "%s %s HTTP/1.1" % (method, http_path),
        "Host: localhost",
        "Accept: application/json",
        "Connection: close",
    ]
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        headers.append("Content-Type: application/json")
        headers.append("Content-Length: %s" % len(body))
    raw = ("\r\n".join(headers) + "\r\n\r\n").encode("ascii") + body

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(socket_path)
        sock.sendall(raw)
        status_code, payload = _read_http_response(sock)
    finally:
        sock.close()

    response = Response()
    response.status_code = status_code
    response._content = payload
    response.url = "http://localhost" + http_path
    response.encoding = "utf-8"
    return response


class CleepApi:
    """
    Cleep api helper
    """

    def __init__(self, rpc_url):
        self.logger = logging.getLogger(self.__class__.__name__)

        if not rpc_url:
            try:
                rpc_url = resolve_rpc_url()
            except Exception:
                rpc_url = DEFAULT_RPC_URLS[0]
        self.logger.debug("RPC url: %s", rpc_url)

        self.command_url = urllib.parse.urljoin(rpc_url, "/command")
        self.get_doc_url = urllib.parse.urljoin(rpc_url, "/doc/")
        self.check_doc_url = urllib.parse.urljoin(rpc_url, "/doc/check/")

    def restart_backend(self):
        """
        Send command to restart backend
        """
        self.logger.info("Restarting backend")

        cmd = "/bin/systemctl restart cleep"
        c = Console()
        # Maximum wait. systemctl returns as soon as the service has restarted.
        resp = c.command(cmd, timeout=60)
        self.logger.debug("Systemctl resp: %s" % resp)
        if resp["killed"] or resp["returncode"] != 0:
            self.logger.error("Error restarting cleep backend")
            return False

        return True

    def restart_frontend(self):
        """
        Send command to restart frontend
        """
        self.logger.info("Restarting frontend")
        data = {"to": "developer", "command": "restart_frontend"}
        result = self.__post(self.command_url, data)
        if not result or result[0] != 200:
            self.logger.error("Error restarting cleep frontend")
            return False
        return True

    def ensure_frontend_nocache(self):
        """
        Disable RPC static cache and mint a fresh asset bust token.

        Safe to call repeatedly; used after syncall / frontend watch batches so
        the browser cannot keep stale core or module JS.
        """
        data = {
            "to": "inventory",
            "command": "bump_rpc_asset_cache",
            "params": {},
        }
        result = self.__post(self.command_url, data)
        if not result or result[0] != 200:
            # Older cores only expose set_rpc_cache_control
            data = {
                "to": "inventory",
                "command": "set_rpc_cache_control",
                "params": {"cache_enabled": False},
            }
            result = self.__post(self.command_url, data)
            if not result or result[0] != 200:
                self.logger.debug("Unable to disable frontend static cache")
                return False
        return True

    def notify_sync_started(self):
        """
        Tell the developer UI a watch sync is starting.
        """
        data = {"to": "developer", "command": "notify_sync_started"}
        result = self.__post(self.command_url, data)
        if not result or result[0] != 200:
            self.logger.debug("Unable to notify sync started")
            return False
        return True

    def notify_sync_done(self):
        """
        Tell the developer UI a watch sync finished without restart.
        """
        data = {"to": "developer", "command": "notify_sync_done"}
        result = self.__post(self.command_url, data)
        if not result or result[0] != 200:
            self.logger.debug("Unable to notify sync done")
            return False
        return True

    def notify_sync_failed(self):
        """
        Tell the developer UI a watch sync failed.
        """
        data = {"to": "developer", "command": "notify_sync_failed"}
        result = self.__post(self.command_url, data)
        if not result or result[0] != 200:
            self.logger.debug("Unable to notify sync failed")
            return False
        return True

    def get_documentation(self, module_name):
        """
        Call endpoint to get documentation for specified application

        Args:
            module_name (str): module name

        Returns:
            dict: cleep command response
        """
        url = urllib.parse.urljoin(self.get_doc_url, module_name)

        status_code, resp = self.__get(url, timeout=DOC_HTTP_TIMEOUT)

        if status_code != 200:
            raise Exception("Unable to call cleep %s endpoint" % url)
        if resp.get("error"):
            raise Exception(resp.get("message", "No error message"))
        return resp.get("data")

    def check_documentation(self, module_name):
        """
        Call endpoint to check documentation for specified application

        Args:
            module_name (str): module name

        Returns:
            dict: cleep command response
        """
        url = urllib.parse.urljoin(self.check_doc_url, module_name)

        status_code, resp = self.__get(url, timeout=DOC_HTTP_TIMEOUT)

        if status_code != 200:
            raise Exception("Unable to call cleep %s endpoint" % url)
        return resp

    def __post(self, url, data, timeout=DEFAULT_HTTP_TIMEOUT):
        """
        Post data to specified url

        Args:
            url (string): request url
            data (dict): request data
            timeout (float): request timeout in seconds

        Returns:
            tuple: post response::

                (status code (int), data (any))

            None: if error occured
        """
        try:
            self.logger.debug("POST url: %s", url)
            if local_socket_available():
                resp = self.__local_socket_with_retry("POST", url, json_body=data, timeout=timeout)
            else:
                resp = http_request("POST", url, json=data, verify=False, timeout=timeout)
            resp_data = resp.json()
            self.logger.debug("Response[%s]: %s", resp.status_code, resp_data)
            return (resp.status_code, resp_data)
        except Exception as e:
            if self.logger.getEffectiveLevel() == logging.DEBUG:
                self.logger.exception('Error occured while requesting POST "%s"' % url)
            else:
                self.logger.error('Error occured while requesting POST "%s": %s' % (url, str(e)))

    def __get(self, url, timeout=DEFAULT_HTTP_TIMEOUT):
        """
        Get data to specified url

        Args:
            url (string): request url
            timeout (float): request timeout in seconds

        Returns:
            tuple: get response::

                (status code (int), data (any))

            None: if error occured
        """
        try:
            self.logger.debug("GET url: %s", url)
            if local_socket_available():
                resp = self.__local_socket_with_retry("GET", url, timeout=timeout)
            else:
                resp = http_request("GET", url, verify=False, timeout=timeout)
            resp_data = resp.json()
            self.logger.debug("Response[%s]: %s", resp.status_code, resp_data)
            return (resp.status_code, resp_data)
        except Exception as e:
            if self.logger.getEffectiveLevel() == logging.DEBUG:
                self.logger.exception('Error occured while requesting GET "%s"' % url)
            else:
                self.logger.error('Error occured while requesting GET "%s": %s' % (url, str(e)))

        return (404, {})

    def __local_socket_with_retry(
        self, method, url, *, json_body=None, timeout=DEFAULT_HTTP_TIMEOUT, retries=DEFAULT_HTTP_RETRIES, backoff=0.5
    ):
        """
        Local socket RPC with retries (Cleep may briefly drop the socket on restart).
        """
        attempts = max(1, int(retries))
        last_error = None
        for attempt in range(attempts):
            try:
                return request_over_local_socket(method, url, json_body=json_body, timeout=timeout)
            except (OSError, TimeoutError, Exception) as error:
                # Broad catch: unix socket can raise ConnectionRefusedError / BrokenPipe
                # while Cleep is restarting after a sync.
                last_error = error
                if attempt >= attempts - 1:
                    break
                self.logger.debug(
                    "Local socket %s %s failed (%s), retrying (%s/%s)",
                    method,
                    url,
                    error,
                    attempt + 1,
                    attempts,
                )
                time.sleep(backoff * (2**attempt))
        raise last_error or Exception("Local socket request failed")
