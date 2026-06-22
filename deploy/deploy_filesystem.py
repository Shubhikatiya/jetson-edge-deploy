#!/usr/bin/env python3
"""
Deploy MCP Filesystem Server to Jetson Orin NX via SSH (stdio transport).

Usage:
    python deploy/deploy_filesystem.py \
        --host <JETSON_IP> \
        --user <USERNAME> \
        --password <PASSWORD> \
        --workspace ~/workspace

Environment:
    JETSON_HOST     - Default host (required if not passed via --host)
    JETSON_USER     - Default user (default: jetson)
    JETSON_PASSWORD - Default password
"""

import argparse
import io
import json
import os
import sys
from pathlib import Path

import paramiko

DEFAULT_HOST = os.getenv("JETSON_HOST", "")
DEFAULT_USER = os.getenv("JETSON_USER", "jetson")
DEFAULT_PASSWORD = os.getenv("JETSON_PASSWORD", "")

REMOTE_WORKSPACE_DEFAULT = "~/workspace"
LOCAL_MCP_SERVERS_DIR = Path(__file__).parent.parent / "mcp_servers"
REMOTE_MCP_DIR = ".local/share/mcp-servers"
SYSTEMD_DIR = ".config/systemd/user"

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


def ssh_connect(host: str, user: str, password: str) -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=host, username=user, password=password, timeout=15)
    return client


def run_cmd(client: paramiko.SSHClient, cmd: str, sudo: bool = False) -> str:
    if sudo:
        cmd = f"echo '{client.get_transport().get_username()}' | sudo -S {cmd}"
    stdin, stdout, stderr = client.exec_command(cmd)
    out = stdout.read().decode().strip()
    err = stderr.read().decode().strip()
    if err and "sudo:" not in err:
        sys.stderr.write(f"  [stderr] {err}\n")
    return out


def upload_file(client: paramiko.SSHClient, local_path: Path, remote_path: str):
    sftp = client.open_sftp()
    try:
        sftp.put(str(local_path), remote_path)
        print(f"  Uploaded: {local_path.name} -> {remote_path}")
    finally:
        sftp.close()


def main():
    parser = argparse.ArgumentParser(description="Deploy MCP filesystem server to Jetson")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Jetson IP or hostname")
    parser.add_argument("--user", default=DEFAULT_USER, help="SSH username")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="SSH password")
    parser.add_argument("--workspace", default=REMOTE_WORKSPACE_DEFAULT, help="Remote workspace path to expose")
    parser.add_argument("--install-systemd", action="store_true", default=True, help="Install systemd user service")
    args = parser.parse_args()

    if not args.host:
        print("[ERROR] Host required. Set JETSON_HOST or pass --host.")
        sys.exit(1)
    if not args.password:
        print("[ERROR] Password required. Set JETSON_PASSWORD or pass --password.")
        sys.exit(1)

    print(f"[INFO] Connecting to {args.user}@{args.host} ...")
    client = ssh_connect(args.host, args.user, args.password)
    print("[INFO] SSH connected.")

    home = run_cmd(client, "echo $HOME")
    remote_mcp_dir = f"{home}/{REMOTE_MCP_DIR}"
    systemd_dir = f"{home}/{SYSTEMD_DIR}"
    workspace = args.workspace.replace("~", home)

    run_cmd(client, f"mkdir -p {remote_mcp_dir}")
    run_cmd(client, f"mkdir -p {systemd_dir}")
    run_cmd(client, f"mkdir -p {workspace}")

    # Upload filesystem_server.py
    local_server = LOCAL_MCP_SERVERS_DIR / "filesystem_server.py"
    remote_server = f"{remote_mcp_dir}/filesystem_server.py"
    print(f"[INFO] Uploading filesystem_server.py to {remote_server} ...")
    upload_file(client, local_server, remote_server)

    # Determine Python path on Jetson
    python_path = run_cmd(client, "which python3 || which python")
    if not python_path:
        print("[ERROR] python3 not found on Jetson. Install it first.")
        sys.exit(1)

    # Install mcp package if missing
    print("[INFO] Checking 'mcp' Python package...")
    mcp_check = run_cmd(client, f"{python_path} -c 'import mcp; print(\"ok\")' 2>/dev/null || echo 'missing'")
    if mcp_check != "ok":
        print("[INFO] Installing mcp package via pip...")
        run_cmd(client, f"{python_path} -m pip install mcp httpx --user 2>/dev/null || pip3 install mcp httpx --user")

    # Install systemd user service
    if args.install_systemd:
        service_name = "mcp-filesystem.service"
        service_path = f"{systemd_dir}/{service_name}"
        service_content = f"""[Unit]
Description=MCP Filesystem Server
After=network.target

[Service]
Type=simple
WorkingDirectory={workspace}
ExecStart={python_path} {remote_server} {workspace}
Restart=on-failure
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
"""
        print(f"[INFO] Installing systemd user service: {service_path} ...")
        sftp = client.open_sftp()
        try:
            with sftp.file(service_path, "w") as f:
                f.write(service_content)
            print(f"  Written: {service_path}")
        finally:
            sftp.close()

        run_cmd(client, "systemctl --user daemon-reload")
        run_cmd(client, f"systemctl --user enable {service_name}")
        run_cmd(client, f"systemctl --user restart {service_name}")
        print(f"[INFO] Service {service_name} enabled and started.")

        status = run_cmd(client, f"systemctl --user is-active {service_name}")
        print(f"[INFO] Service status: {status}")

    print("[INFO] Verifying remote server file...")
    ls_out = run_cmd(client, f"ls -la {remote_server}")
    print(f"  Remote file: {ls_out}")

    print("\n" + "="*55)
    print("  MCP Filesystem Server Deployed on Jetson")
    print("="*55)
    print(f"  Host:      {args.host}")
    print(f"  Workspace: {workspace}")
    print(f"  Server:    {remote_server}")
    print("")
    print("  Manual run:")
    print(f"    {python_path} {remote_server} {workspace}")
    print("")
    print("  Systemd service:")
    print(f"    systemctl --user status mcp-filesystem.service")
    print("")
    print("  Add this to your mcp.json (stdio transport):")
    mcp_entry = {
        "filesystem-jetson": {
            "command": "ssh",
            "args": [f"{args.user}@{args.host}", f"{python_path}", remote_server, workspace]
        }
    }
    print(json.dumps(mcp_entry, indent=4))
    print("")

    client.close()
    print("[INFO] Done.")


if __name__ == "__main__":
    main()
