# -*- coding: utf-8 -*-
"""LocalSend MCP Server.

Expose LocalSend LAN discovery and file sending as MCP tools.

Tools
-----
- localsend_discover(): discover LocalSend devices on the LAN via the
  UDP 53317 multicast/broadcast announcement protocol (v2 announcements).
- localsend_send(file_path, target_ip, port=53317): send one file to a
  target device. Prefers the bundled `localsend-cli` binary
  (`localsend-cli send --to <ip> <path>`); falls back to a minimal
  implementation of the LocalSend v2 HTTP API (POST /api/registrations
  then POST /api/localsend/v2/prepare-upload) when no CLI is found.

Run (stdio transport):
    python mcp/server.py
"""

from __future__ import annotations

import ipaddress
import json
import os
import shutil
import socket
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("localsend")

DISCOVERY_PORT = 53317
DEFAULT_PORT = 53317
DISCOVERY_TIMEOUT = 1.5
DISCOVERY_WINDOW = 3.0
HTTP_TIMEOUT = 10.0
CLI_NAMES = ("localsend-cli", "localsend-cli.exe", "localsend")

# Fingerprint advertised during HTTP fallback sends.
_FINGERPRINT = "localsend-mcp"
_DEVICE_MODEL = "localsend-mcp"
_DEVICE_TYPE = "HEADLESS"


def _find_cli() -> str | None:
    """Locate a localsend-cli executable on PATH or next to this repo."""
    for name in CLI_NAMES:
        found = shutil.which(name)
        if found:
            return found
    # Common in-repo build locations.
    here = Path(__file__).resolve().parent.parent
    for candidate in (
        here / "cli" / "target" / "release" / "localsend-cli.exe",
        here / "cli" / "target" / "debug" / "localsend-cli.exe",
        here / "target" / "release" / "localsend-cli.exe",
        here / "target" / "debug" / "localsend-cli.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _validate_file_path(file_path: str) -> Path:
    """Validate that file_path points to an existing regular file."""
    if not file_path or not file_path.strip():
        raise ValueError("file_path must be a non-empty string")
    path = Path(file_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    if not path.exists():
        raise FileNotFoundError(f"file not found: {path}")
    if not path.is_file():
        raise ValueError(f"path is not a regular file: {path}")
    return path


def _validate_ip(target_ip: str) -> str:
    """Validate that target_ip is a valid IPv4/IPv6 address."""
    if not target_ip or not target_ip.strip():
        raise ValueError("target_ip must be a non-empty string")
    try:
        return str(ipaddress.ip_address(target_ip.strip()))
    except ValueError as exc:
        raise ValueError(f"invalid target_ip: {target_ip!r}") from exc


def _validate_port(port: int) -> int:
    if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
        raise ValueError(f"port must be an integer in [1, 65535], got: {port!r}")
    return port


# ---------------------------------------------------------------------------
# Discovery (UDP 53317 announcement protocol, LocalSend v2)
# ---------------------------------------------------------------------------

def _parse_announcement(data: bytes, addr: tuple) -> dict[str, Any] | None:
    """Parse a LocalSend v2 JSON announcement. v1 (msgpack) is skipped."""
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None  # likely a legacy msgpack v1 announcement
    if not isinstance(payload, dict) or "alias" not in payload:
        return None
    try:
        version = int(payload.get("version", 2))
    except (TypeError, ValueError):
        version = 2
    device = payload.get("deviceInfo") or {}
    info = device if isinstance(device, dict) else {}
    return {
        "ip": addr[0],
        "port": payload.get("port", DEFAULT_PORT),
        "alias": payload.get("alias", ""),
        "version": version,
        "protocol": payload.get("protocol") or (info.get("protocol") or "http"),
        "device_model": info.get("deviceModel") or "",
        "device_type": info.get("deviceType") or "",
        "fingerprint": payload.get("fingerprint") or info.get("fingerprint") or "",
        "download": bool(payload.get("download", False)),
        "raw": payload,
    }


def _discover_udp(timeout: float = DISCOVERY_WINDOW) -> list[dict[str, Any]]:
    """Listen for LocalSend announcements on UDP 53317.

    Sends a discovery request to the broadcast/multicast group first so
    devices answer immediately instead of waiting for their next
    periodic announce.
    """
    devices: dict[str, dict[str, Any]] = {}
    deadline = time.monotonic() + timeout

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("", DISCOVERY_PORT))
    except OSError:
        try:
            sock.bind(("0.0.0.0", DISCOVERY_PORT))
        except OSError:
            return []

    # Join the LocalSend multicast group (best effort; some stacks also
    # broadcast announcements to 255.255.255.255 which we receive anyway).
    try:
        group = socket.inet_aton("224.0.0.167")
        mreq = group + socket.inet_aton("0.0.0.0")
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
    except OSError:
        pass

    # Actively ask: send an empty v2 announcement to broadcast and to the
    # multicast group on every local interface (devices reply via unicast
    # or announce; either is captured above).
    discovery_request = json.dumps({
        "alias": socket.gethostname(),
        "version": 2,
        "deviceModel": _DEVICE_MODEL,
        "deviceType": _DEVICE_TYPE,
        "fingerprint": _FINGERPRINT,
        "port": DEFAULT_PORT,
        "protocol": "http",
        "download": False,
    }).encode("utf-8")

    send_targets: list[tuple[str, int]] = [("255.255.255.255", DISCOVERY_PORT),
                                           ("224.0.0.167", DISCOVERY_PORT)]
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    except OSError:
        pass
    for iface_ip in _local_ips():
        send_targets.append((iface_ip, DISCOVERY_PORT))
    for target in send_targets:
        try:
            sock.sendto(discovery_request, target)
        except OSError:
            continue

    sock.settimeout(0.4)
    while time.monotonic() < deadline:
        try:
            data, addr = sock.recvfrom(65535)
        except socket.timeout:
            continue
        except OSError:
            break
        device = _parse_announcement(data, addr)
        if device and device["ip"] not in devices:
            devices[device["ip"]] = device
    sock.close()
    return list(devices.values())


def _local_ips() -> list[str]:
    """Best-effort list of local IPv4 addresses (for subnet-targeted asks)."""
    ips: list[str] = []
    try:
        host = socket.gethostname()
        for info in socket.getaddrinfo(host, None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    return ips


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def _send_via_cli(cli: str, path: Path, target_ip: str) -> dict[str, Any]:
    """Send using the localsend-cli binary: `localsend-cli send --to <ip> <path>`."""
    proc = subprocess.run(
        [cli, "send", "--to", target_ip, str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    ok = proc.returncode == 0
    output = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    return {
        "success": ok,
        "method": "localsend-cli",
        "exit_code": proc.returncode,
        "output": output.strip()[-4000:],
    }


def _send_via_http(path: Path, target_ip: str, port: int) -> dict[str, Any]:
    """Minimal LocalSend v2 HTTP API send (no CLI required).

    1. POST /api/registrations to register a temporary (unpaired) device.
    2. POST /api/localsend/v2/prepare-upload with a file metadata draft.
    3. POST /api/localsend/v2/upload?sessionId&fileId with the raw bytes.

    Note: the receiving device may still prompt the user to accept the
    transfer (unless it auto-accepts / is paired with matching fingerprint).
    """
    import http.client
    from urllib.parse import quote

    sender = {
        "alias": socket.gethostname(),
        "version": "2.0",
        "deviceModel": _DEVICE_MODEL,
        "deviceType": _DEVICE_TYPE,
        "fingerprint": _FINGERPRINT,
        "protocol": "http",
    }
    file_id = str(uuid.uuid4())
    size = path.stat().st_size
    file_name = path.name

    conn = http.client.HTTPConnection(target_ip, port, timeout=HTTP_TIMEOUT)

    def _post(url_path: str, body: bytes | None, headers: dict[str, str]) -> tuple[int, bytes]:
        conn.request("POST", url_path, body=body, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read()

    # Step 1: registration (ignore failure; some receivers allow anonymous).
    reg_status: int | None = None
    try:
        reg_status, _ = _post(
            "/api/registrations",
            json.dumps({"fingerprint": _FINGERPRINT, "deviceInfo": sender}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
    except OSError:
        pass

    # Step 2: prepare-upload.
    session_id = str(uuid.uuid4())
    prepare_body = json.dumps({
        "info": {"alias": sender["alias"], "version": sender["version"]},
        "sender": sender,
        "files": {
            file_id: {
                "id": file_id,
                "fileName": file_name,
                "size": size,
                "fileType": "application/octet-stream",
                "preview": False,
            }
        },
    }).encode("utf-8")
    try:
        status, data = _post(
            "/api/localsend/v2/prepare-upload",
            prepare_body,
            {"Content-Type": "application/json"},
        )
    except OSError as exc:
        conn.close()
        return {
            "success": False,
            "method": "http-v2",
            "error": f"connection to {target_ip}:{port} failed: {exc}",
        }
    if status != 200:
        conn.close()
        return {
            "success": False,
            "method": "http-v2",
            "error": f"prepare-upload rejected: HTTP {status}",
            "detail": data.decode("utf-8", "replace")[:2000],
        }
    try:
        session = json.loads(data.decode("utf-8"))
    except json.JSONDecodeError:
        session = {}
    session_id = session.get("sessionId", session_id)
    files_map = session.get("files") or {}
    remote_file_id = (files_map.get(file_id) or {}).get("id", file_id)

    # Step 3: upload raw bytes.
    url = (
        f"/api/localsend/v2/upload?sessionId={quote(session_id, safe='')}"
        f"&fileId={quote(remote_file_id, safe='')}"
    )
    try:
        status, data = _post(url, path.read_bytes(), {"Content-Type": "application/octet-stream"})
    except OSError as exc:
        conn.close()
        return {
            "success": False,
            "method": "http-v2",
            "error": f"upload to {target_ip}:{port} failed: {exc}",
        }
    finally:
        try:
            conn.close()
        except Exception:
            pass

    ok = status == 200
    return {
        "success": ok,
        "method": "http-v2",
        "session_id": session_id,
        "file_id": remote_file_id,
        "registration_status": reg_status,
        "error": None if ok else f"upload rejected: HTTP {status}",
        "detail": "" if ok else data.decode("utf-8", "replace")[:2000],
    }


# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------

@mcp.tool()
def localsend_discover() -> str:
    """Discover LocalSend devices on the local network.

    Sends a discovery request over UDP port 53317 (broadcast + multicast
    224.0.0.167) and listens for LocalSend v2 JSON announcements for a few
    seconds. Returns a JSON string: {"count": N, "devices": [...]} where
    each device has ip, port, alias, version, protocol, device_model,
    device_type, fingerprint, download.

    Keep in mind: devices only answer while the LocalSend app is running.
    """
    try:
        devices = _discover_udp()
    except OSError as exc:
        return json.dumps(
            {"success": False, "error": f"UDP discovery failed: {exc}", "count": 0, "devices": []},
            ensure_ascii=False,
        )
    return json.dumps(
        {"success": True, "count": len(devices), "devices": devices},
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
def localsend_send(file_path: str, target_ip: str, port: int = DEFAULT_PORT) -> str:
    """Send a single local file to a LocalSend device.

    Args:
        file_path: Absolute or relative path of an existing file to send.
        target_ip: IPv4/IPv6 address of the target device (see
            localsend_discover for candidates).
        port: HTTP port of the target LocalSend server (default 53317).

    Prefers the `localsend-cli` binary when available (`localsend-cli send
    --to <ip> <path>`); otherwise falls back to a minimal implementation of
    the LocalSend v2 HTTP API. Returns a JSON string with success, method
    and details. Note: the receiving device may still need to accept the
    transfer interactively unless it auto-accepts.
    """
    path = _validate_file_path(file_path)
    ip = _validate_ip(target_ip)
    port = _validate_port(port)

    cli = _find_cli()
    if cli:
        result = _send_via_cli(cli, path, ip)
        result["file"] = str(path)
        result["target"] = f"{ip}:{port}"
        return json.dumps(result, ensure_ascii=False, indent=2)

    result = _send_via_http(path, ip, port)
    result["file"] = str(path)
    result["target"] = f"{ip}:{port}"
    return json.dumps(result, ensure_ascii=False, indent=2)


def main() -> None:
    """Entry point: run the MCP server over stdio."""
    mcp.run()


if __name__ == "__main__":
    main()
