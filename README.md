# Jetson Edge AI Deployment Stack

Automated deployment infrastructure for running **SearXNG**, **PinchTab**, and **MCP servers** on NVIDIA Jetson Orin NX edge devices. Designed for ARM64 (`aarch64`) with security hardening, systemd orchestration, and remote SSH automation.

---

## What This Deploys

| Service | Container | Port | Purpose |
|---------|-----------|------|---------|
| SearXNG | `searxng/searxng:latest` | `8080` | Privacy-respecting meta-search engine |
| PinchTab | `pinchtab/pinchtab:latest` | `9867` | Headless browser automation |
| MCP Filesystem | Custom Docker or systemd | `3000` | File operations via MCP SSE |

Plus Python MCP servers (stdio) for restaurant tools, search, and browser control.

---

## Architecture

```
Jetson Orin NX (aarch64, 16GB unified memory)
|
|-- Docker: searxng:latest  --> 127.0.0.1:8080
|-- Docker: pinchtab:latest --> 127.0.0.1:9867
|-- Docker/systemd: mcp-filesystem  --> 0.0.0.0:3000 (SSE)
|
|-- systemd user services:
|     mcp-restaurant, mcp-searxng, mcp-pinchtab, mcp-filesystem-sse
|
|-- Python venv with mcp, httpx, openai, rich
```

---

## Quick Deploy

### Option A: One-Shot Bash Deploy (On Jetson)

```bash
cd jetson-edge-deploy/deploy
chmod +x deploy.sh
./deploy.sh

# With systemd services:
SETUP_SYSTEMD=true ./deploy.sh
```

### Option B: Remote SSH Deploy (From Laptop)

```bash
# Deploy SearXNG
python deploy/deploy_searxng.py --host <JETSON_IP> --user <USER> --password <PASS>

# Deploy Filesystem SSE Server
python deploy/deploy_filesystem_sse.py --host <JETSON_IP> --user <USER> --password <PASS> --workspace ~/workspace

# Dockerize Filesystem Server
python deploy/dockerize_filesystem.py --host <JETSON_IP> --user <USER> --password <PASS>
```

### Environment Variables (for SSH scripts)

```bash
export JETSON_HOST=<YOUR_JETSON_IP>
export JETSON_USER=jetson
export JETSON_PASSWORD=your_password
```

---

## Docker Security Hardening

```yaml
# From docker-compose.yml
cap_drop:
  - ALL
cap_add:
  - CHOWN
  - SETGID
  - SETUID

ports:
  - "127.0.0.1:8080:8080"  # localhost-only binding

logging:
  driver: "json-file"
  options:
    max-size: "1m"
    max-file: "1"
```

| Hardening | Rationale |
|-----------|-----------|
| `cap_drop: ALL` | Remove all Linux capabilities by default |
| Selective `cap_add` | Add back only minimum required (e.g., `SYS_ADMIN` for PinchTab's Chromium sandbox) |
| `127.0.0.1` binding | Prevent external network exposure |
| Log rotation | Prevent disk exhaustion on embedded storage |
| `shm_size: 2g` | Chrome shared memory for headless browsing |

---

## Systemd User Services

Automatically installed by deploy scripts:

```ini
[Unit]
Description=MCP Filesystem SSE Server
After=network.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /home/user/.local/share/mcp-servers/filesystem_server_sse.py /workspace
Restart=on-failure
Environment=PYTHONUNBUFFERED=1
Environment=MCP_HOST=0.0.0.0
Environment=MCP_PORT=3000

[Install]
WantedBy=default.target
```

**Why user services?** Principle of least privilege. No root escalation needed for workspace file access.

---

## SSH Automation Scripts

| Script | Purpose |
|--------|---------|
| `deploy_searxng.py` | Upload config, pull container, health-check |
| `deploy_filesystem.py` | Upload stdio server, install systemd service |
| `deploy_filesystem_sse.py` | Upload SSE server, install dependencies, start daemon |
| `dockerize_filesystem.py` | Convert SSE server to Docker container |
| `check_jetson.py` | Health-check MCP services remotely |

All scripts use `paramiko` for SSH/SFTP and support `--host`, `--user`, `--password` flags.

---

## SearXNG Configuration

Lightweight engine set for Jetson's constrained resources:

- **Engines**: DuckDuckGo, Bing, Wikipedia, Google, YouTube
- **Safe search**: Enabled
- **Autocomplete**: DuckDuckGo
- **Output formats**: HTML + JSON
- **HTTP/2**: Enabled for outgoing requests

See `deploy/searxng/settings.yml` for full config.

---

## PinchTab Configuration

Headless Chromium with security restrictions:

```json
{
  "bridge": {
    "headless": true,
    "args": [
      "--no-sandbox",
      "--disable-setuid-sandbox",
      "--disable-dev-shm-usage",
      "--disable-gpu"
    ]
  },
  "security": {
    "idpi": {
      "enabled": true,
      "allowLocalhost": true
    }
  }
}
```

---

## Requirements

| Environment | Requirement |
|-------------|-------------|
| Target | NVIDIA Jetson Orin NX (aarch64) |
| OS | Ubuntu (JetPack 6.x / L4T R36.x) |
| Docker | docker.io + docker-compose |
| Python | 3.10+ (for MCP servers) |
| Network | LAN access for remote SSH deploy |

---

## Troubleshooting

```bash
# Check all services
ssh user@jetson "docker ps"

# View logs
ssh user@jetson "docker logs -f searxng"
ssh user@jetson "journalctl --user -u mcp-filesystem-sse -f"

# Restart services
ssh user@jetson "docker restart searxng pinchtab"
ssh user@jetson "systemctl --user restart mcp-filesystem-sse"
```

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Container Runtime | Docker + Docker Compose |
| Orchestration | systemd (user services) |
| Remote Automation | paramiko (SSH/SFTP) |
| Search Engine | SearXNG |
| Browser Automation | PinchTab (headless Chromium) |
| Edge Hardware | NVIDIA Jetson Orin NX |

---

## License

MIT
