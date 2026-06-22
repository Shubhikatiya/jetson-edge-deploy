#!/bin/bash
# =============================================================================
# Jetson Orin NX Deployment Script
# Deploys: MCP Servers (Restaurant, SearXNG, PinchTab), SearXNG, PinchTab
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
COMPOSE_FILE="$SCRIPT_DIR/docker-compose.yml"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
error() { echo -e "${RED}[ERROR]${NC} $*"; }

# ---------------------------------------------------------------------------
# Verify Jetson / ARM64 environment
# ---------------------------------------------------------------------------
ARCH=$(uname -m)
if [[ "$ARCH" != "aarch64" ]]; then
    warn "Detected architecture: $ARCH (expected aarch64 for Jetson). Continuing anyway..."
fi

if command -v jetson_release &>/dev/null; then
    info "JetPack detected:"
    jetson_release | head -n 5 || true
else
    warn "jetson_release not found. Ensure this is a Jetson device."
fi

# ---------------------------------------------------------------------------
# Pre-flight checks
# ---------------------------------------------------------------------------
info "Checking prerequisites..."

if ! command -v docker &>/dev/null; then
    error "Docker is not installed. Please install Docker (with nvidia-runtime for GPU support)."
    exit 1
fi

if ! command -v docker-compose &>/dev/null; then
    error "docker-compose is not installed. Please install it."
    exit 1
fi

# ---------------------------------------------------------------------------
# Create required directories
# ---------------------------------------------------------------------------
mkdir -p "$SCRIPT_DIR/searxng"
mkdir -p "$SCRIPT_DIR/pinchtab"

# ---------------------------------------------------------------------------
# Generate random SearXNG secret if not set
# ---------------------------------------------------------------------------
SEARXNG_SECRET_KEY="${SEARXNG_SECRET_KEY:-}"
if [[ -z "$SEARXNG_SECRET_KEY" ]]; then
    SEARXNG_SECRET_KEY=$(openssl rand -hex 32 2>/dev/null || cat /proc/sys/kernel/random/uuid | tr -d '-')
    export SEARXNG_SECRET_KEY
    info "Generated SearXNG secret key."
fi

# ---------------------------------------------------------------------------
# Pull and start SearXNG + PinchTab containers
# ---------------------------------------------------------------------------
info "Starting SearXNG and PinchTab via docker-compose..."
cd "$SCRIPT_DIR"
docker-compose -f "$COMPOSE_FILE" pull
docker-compose -f "$COMPOSE_FILE" up -d

# Wait for services
info "Waiting for services to become healthy..."
for i in {1..30}; do
    HTTP_STATUS=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8080/healthz || echo "000")
    if [[ "$HTTP_STATUS" == "200" ]]; then
        info "SearXNG is ready at http://localhost:8080"
        break
    fi
    sleep 2
done

HTTP_STATUS=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:9867/api/healthz || echo "000")
if [[ "$HTTP_STATUS" == "200" ]]; then
    info "PinchTab is ready at http://localhost:9867"
else
    warn "PinchTab health check returned $HTTP_STATUS. It may still be starting."
fi

# ---------------------------------------------------------------------------
# Install / update Python MCP servers
# ---------------------------------------------------------------------------
info "Setting up Python MCP servers..."
cd "$PROJECT_ROOT"

# Create virtual environment if missing
if [[ ! -d "venv" ]]; then
    python3 -m venv venv
fi

source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# ---------------------------------------------------------------------------
# Create systemd user services for MCP servers (optional)
# ---------------------------------------------------------------------------
SETUP_SYSTEMD="${SETUP_SYSTEMD:-false}"
if [[ "$SETUP_SYSTEMD" == "true" ]]; then
    info "Installing systemd user services for MCP servers..."
    mkdir -p "$HOME/.config/systemd/user"

    for server in restaurant searxng pinchtab; do
        cat > "$HOME/.config/systemd/user/mcp-${server}.service" <<EOF
[Unit]
Description=MCP ${server} server
After=network.target

[Service]
Type=simple
WorkingDirectory=$PROJECT_ROOT
ExecStart=$PROJECT_ROOT/venv/bin/python -m mcp_servers.${server}_server
Restart=on-failure
Environment=PYTHONUNBUFFERED=1
Environment=SEARXNG_URL=http://localhost:8080
Environment=PINCHTAB_URL=http://localhost:9867

[Install]
WantedBy=default.target
EOF
    done

    systemctl --user daemon-reload
    systemctl --user enable mcp-restaurant mcp-searxng mcp-pinchtab || true
    systemctl --user start mcp-restaurant mcp-searxng mcp-pinchtab || true
    info "Systemd user services installed. Use 'systemctl --user status mcp-<name>' to check."
fi

# ---------------------------------------------------------------------------
# Print summary
# ---------------------------------------------------------------------------
echo ""
echo "=========================================="
echo "  Jetson Orin NX Deployment Complete"
echo "=========================================="
echo ""
echo "Services:"
echo "  SearXNG    -> http://localhost:8080"
echo "  PinchTab   -> http://localhost:9867"
echo ""
echo "MCP Servers (stdio):"
echo "  Restaurant -> python -m mcp_servers.restaurant_server"
echo "  SearXNG    -> python -m mcp_servers.searxng_server"
echo "  PinchTab   -> python -m mcp_servers.pinchtab_server"
echo ""
echo "Next steps:"
echo "  1. Configure your MCP client (Claude Desktop, OpenCode, etc.)"
echo "     with the mcp.json file in project root."
echo "  2. Start vLLM:  python -m vllm.entrypoints.openai.api_server ..."
echo "  3. Run agent:    python main.py"
echo ""
