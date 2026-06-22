#!/usr/bin/env python3
"""
Convert filesystem server to Docker for consistent networking with other services.

Usage:
    python deploy/dockerize_filesystem.py --host <JETSON_IP> --user <USERNAME> --password <PASSWORD>

Environment:
    JETSON_HOST     - Default host (required if not passed via --host)
    JETSON_USER     - Default user (default: jetson)
    JETSON_PASSWORD - Default password
"""
import io
import os
import sys
from pathlib import Path

import paramiko

DEFAULT_HOST = os.getenv("JETSON_HOST", "")
DEFAULT_USER = os.getenv("JETSON_USER", "jetson")
DEFAULT_PASSWORD = os.getenv("JETSON_PASSWORD", "")

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


def ssh_connect(host: str, user: str, password: str):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=host, username=user, password=password, timeout=15)
    return client


def run_cmd(client, cmd):
    stdin, stdout, stderr = client.exec_command(cmd)
    return stdout.read().decode().strip(), stderr.read().decode().strip()


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Dockerize MCP filesystem server on Jetson")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Jetson IP or hostname")
    parser.add_argument("--user", default=DEFAULT_USER, help="SSH username")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="SSH password")
    args = parser.parse_args()

    if not args.host:
        print("[ERROR] Host required. Set JETSON_HOST or pass --host.")
        sys.exit(1)
    if not args.password:
        print("[ERROR] Password required. Set JETSON_PASSWORD or pass --password.")
        sys.exit(1)

    client = ssh_connect(args.host, args.user, args.password)
    print("[INFO] Converting filesystem server to Docker container...\n")

    home, _ = run_cmd(client, "echo $HOME")
    remote_dir = f"{home}/.local/share/jetson-deploy"
    mcp_dir = f"{home}/.local/share/mcp-servers"

    # 1. Stop systemd service
    print("[1/5] Stopping systemd filesystem server...")
    run_cmd(client, "systemctl --user stop mcp-filesystem-sse.service")
    run_cmd(client, "systemctl --user disable mcp-filesystem-sse.service 2>/dev/null || true")
    run_cmd(client, "fuser -k 3000/tcp 2>/dev/null || true")
    run_cmd(client, "sleep 2")

    # 2. Create a simple Dockerfile for the filesystem server
    print("[2/5] Creating Docker configuration...")
    dockerfile = f'''FROM python:3.10-slim
WORKDIR /app
RUN pip install mcp anyio uvicorn[standard] starlette httpx
COPY filesystem_server_sse.py /app/
EXPOSE 3000
CMD ["python", "/app/filesystem_server_sse.py", "/workspace"]
'''
    dockerfile_path = f"{remote_dir}/Dockerfile.filesystem"
    sftp = client.open_sftp()
    try:
        with sftp.file(dockerfile_path, "w") as f:
            f.write(dockerfile)
    finally:
        sftp.close()

    # 3. Update docker-compose.yml to include filesystem server
    print("[3/5] Updating docker-compose.yml...")
    compose = f'''version: "3.8"

services:
  searxng:
    image: searxng/searxng:latest
    container_name: searxng
    restart: unless-stopped
    ports:
      - "0.0.0.0:8080:8080"
    volumes:
      - searxng-config:/etc/searxng
    environment:
      - SEARXNG_BASE_URL=http://{args.host}:8080
    cap_drop:
      - ALL
    cap_add:
      - CHOWN
      - SETGID
      - SETUID
    logging:
      driver: "json-file"
      options:
        max-size: "1m"
        max-file: "1"

  pinchtab:
    image: pinchtab/pinchtab:latest
    container_name: pinchtab
    restart: unless-stopped
    ports:
      - "0.0.0.0:9867:9867"
    volumes:
      - pinchtab-data:/data
    environment:
      - PINCHTAB_BIND=0.0.0.0
    shm_size: 2g
    cap_add:
      - SYS_ADMIN
    logging:
      driver: "json-file"
      options:
        max-size: "1m"
        max-file: "1"

  filesystem:
    build:
      context: {mcp_dir}
      dockerfile: {dockerfile_path}
    container_name: mcp-filesystem
    restart: unless-stopped
    ports:
      - "0.0.0.0:3000:3000"
    volumes:
      - {home}/workspace:/workspace
    environment:
      - MCP_HOST=0.0.0.0
      - MCP_PORT=3000
    logging:
      driver: "json-file"
      options:
        max-size: "1m"
        max-file: "1"

volumes:
  searxng-config:
    external: true
  pinchtab-data:
'''
    compose_path = f"{remote_dir}/docker-compose.yml"
    sftp = client.open_sftp()
    try:
        with sftp.file(compose_path, "w") as f:
            f.write(compose)
    finally:
        sftp.close()

    # 4. Build and start
    print("[4/5] Building and starting filesystem container...")
    run_cmd(client, f"cd {remote_dir} && docker compose up -d --build filesystem")

    # 5. Wait and verify
    print("[5/5] Verifying filesystem server...")
    import time
    for i in range(15):
        time.sleep(2)
        test, _ = run_cmd(client, "curl -s http://localhost:3000 | head -n 2")
        if "MCP Filesystem" in test:
            print(f"  Filesystem server ready on http://{args.host}:3000")
            break
        print(f"    Attempt {i+1}/15: waiting...")
    else:
        logs, _ = run_cmd(client, "docker logs --tail 20 mcp-filesystem 2>&1")
        print(f"  [WARN] Logs: {logs}")

    # Check all services
    print("\n=== All Services Status ===")
    ps, _ = run_cmd(client, "docker ps --format '{{.Names}} | {{.Status}} | {{.Ports}}'")
    print(ps)

    print("\n[INFO] Done.")
    client.close()


if __name__ == "__main__":
    main()
