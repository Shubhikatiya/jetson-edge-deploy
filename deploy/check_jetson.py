#!/usr/bin/env python3
"""Quick SSH command runner for Jetson MCP filesystem service checks."""
import argparse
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
    out = stdout.read().decode()
    err = stderr.read().decode()
    return out, err


def main():
    parser = argparse.ArgumentParser(description="Check Jetson MCP services")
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

    print(f"[INFO] Connecting to {args.user}@{args.host} ...")
    client = ssh_connect(args.host, args.user, args.password)
    print("[INFO] Connected.\n")

    commands = [
        ("Service Status", "systemctl --user status mcp-filesystem.service --no-pager"),
        ("Recent Logs (last 20 lines)", "journalctl --user -u mcp-filesystem.service -n 20 --no-pager"),
        ("Process Check", "ps aux | grep -i filesystem_server | grep -v grep"),
    ]

    for title, cmd in commands:
        print(f"=== {title} ===")
        out, err = run_cmd(client, cmd)
        if out.strip():
            print(out)
        if err.strip() and "Warning:" not in err and "No journal" not in err:
            print(f"[stderr] {err}", file=sys.stderr)
        print()

    client.close()
    print("[INFO] Done.")


if __name__ == "__main__":
    main()
