#!/usr/bin/env python3
"""
Deploy SearXNG Meta-Search Engine on Jetson Orin NX via SSH.

Usage:
    python deploy/deploy_searxng.py --host <JETSON_IP> --user <USERNAME> --password <PASSWORD>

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

# Override via environment variables or CLI flags
DEFAULT_HOST = os.getenv("JETSON_HOST", "")
DEFAULT_USER = os.getenv("JETSON_USER", "jetson")
DEFAULT_PASSWORD = os.getenv("JETSON_PASSWORD", "")

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

LOCAL_DEPLOY_DIR = Path(__file__).parent.parent / "deploy"
REMOTE_DEPLOY_DIR = ".local/share/jetson-deploy"


def ssh_connect(host: str, user: str, password: str):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=host, username=user, password=password, timeout=15)
    return client


def run_cmd(client: paramiko.SSHClient, cmd: str) -> str:
    stdin, stdout, stderr = client.exec_command(cmd)
    out = stdout.read().decode().strip()
    err = stderr.read().decode().strip()
    if err and "sudo:" not in err and "WARNING" not in err.upper() and "Already" not in err:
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
    parser = argparse.ArgumentParser(description="Deploy SearXNG on Jetson")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Jetson IP or hostname")
    parser.add_argument("--user", default=DEFAULT_USER, help="SSH username")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="SSH password")
    parser.add_argument("--port", default="8080", help="SearXNG port")
    args = parser.parse_args()

    if not args.host:
        print("[ERROR] Host required. Set JETSON_HOST or pass --host.")
        sys.exit(1)
    if not args.password:
        print("[ERROR] Password required. Set JETSON_PASSWORD or pass --password.")
        sys.exit(1)

    print(f"[INFO] Connecting to {args.user}@{args.host} ...")
    client = ssh_connect(args.host, args.user, args.password)
    print("[INFO] SSH connected.\n")

    home = run_cmd(client, "echo $HOME")
    remote_dir = f"{home}/{REMOTE_DEPLOY_DIR}"

    run_cmd(client, f"mkdir -p {remote_dir}/searxng")

    # Upload docker-compose.yml and searxng settings
    compose_local = LOCAL_DEPLOY_DIR / "docker-compose.yml"
    settings_local = LOCAL_DEPLOY_DIR / "searxng" / "settings.yml"

    remote_compose = f"{remote_dir}/docker-compose.yml"
    remote_settings = f"{remote_dir}/searxng/settings.yml"

    print("[INFO] Uploading deployment files...")
    upload_file(client, compose_local, remote_compose)
    upload_file(client, settings_local, remote_settings)

    # Check Docker
    print("[INFO] Checking Docker...")
    docker_check = run_cmd(client, "docker --version 2>/dev/null || echo 'missing'")
    if "missing" in docker_check:
        print("[ERROR] Docker not found. Please install Docker on Jetson first.")
        print("  sudo apt update && sudo apt install docker.io docker-compose -y")
        sys.exit(1)
    print(f"  {docker_check}")

    # Check docker-compose
    compose_check = run_cmd(client, "docker-compose --version 2>/dev/null || echo 'missing'")
    if "missing" in compose_check:
        print("[WARN] docker-compose not found. Trying 'docker compose' (plugin)...")
        compose_check = run_cmd(client, "docker compose version 2>/dev/null || echo 'missing'")
        if "missing" in compose_check:
            print("[ERROR] docker-compose not available. Install it first.")
            sys.exit(1)
        compose_cmd = "docker compose"
    else:
        compose_cmd = "docker-compose"

    # Pull and start SearXNG
    print(f"[INFO] Starting SearXNG with {compose_cmd}...")
    run_cmd(client, f"cd {remote_dir} && {compose_cmd} pull searxng")
    run_cmd(client, f"cd {remote_dir} && SEARXNG_SECRET_KEY=$(openssl rand -hex 32) {compose_cmd} up -d searxng")

    # Wait for health check
    print("[INFO] Waiting for SearXNG to become healthy...")
    import time
    for i in range(30):
        time.sleep(2)
        health = run_cmd(client, f"curl -s -o /dev/null -w '%{{http_code}}' http://localhost:{args.port}/healthz 2>/dev/null || echo '000'")
        if health == "200":
            print(f"  SearXNG is ready on port {args.port}!")
            break
        print(f"  Attempt {i+1}/30: HTTP {health}")
    else:
        print("[WARN] SearXNG did not respond with 200. It may still be starting.")

    # Verify container
    ps_out = run_cmd(client, f"docker ps --filter name=searxng --format '{{{{.Names}}}} {{{{.Status}}}}'")
    if ps_out:
        print(f"  Container: {ps_out}")

    # Summary
    print("\n" + "=" * 55)
    print("  SearXNG Deployed on Jetson Orin NX")
    print("=" * 55)
    print(f"  Host:     {args.host}")
    print(f"  URL:      http://{args.host}:{args.port}")
    print(f"  Local:    http://localhost:{args.port}")
    print(f"  Config:   {remote_settings}")
    print("")
    print("  Docker commands:")
    print(f"    cd {remote_dir}")
    print(f"    docker-compose logs -f searxng")
    print(f"    docker-compose restart searxng")
    print("")
    print("  Update your mcp.json for SearXNG MCP server:")
    mcp_entry = {
        "searxng-search": {
            "command": "ssh",
            "args": [f"{args.user}@{args.host}", f"{run_cmd(client, 'which python3 || which python')}", "-m", "mcp_servers.searxng_server"],
            "env": {
                "SEARXNG_URL": f"http://localhost:{args.port}",
                "PYTHONUNBUFFERED": "1"
            }
        }
    }
    print(json.dumps(mcp_entry, indent=4))

    client.close()
    print("[INFO] Done.")


if __name__ == "__main__":
    main()
