#!/bin/bash
# Deploy epaper-dashboard server to Raspberry Pi
set -e

PI_HOST="${1:-raspberrypi.local}"
PI_USER="${2:-jmg}"
REMOTE_DIR="/home/$PI_USER/epaper-dashboard"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "Deploying to $PI_USER@$PI_HOST:$REMOTE_DIR"

# Sync server files (use -4 to avoid IPv6 timeout)
rsync -avz -e "ssh -4" \
    --exclude='__pycache__' --exclude='*.pyc' --exclude='venv' \
    --exclude='config.yaml' \
    "$SCRIPT_DIR/" "$PI_USER@$PI_HOST:$REMOTE_DIR/"

# Setup venv and install deps, then restart service
ssh -4 "$PI_USER@$PI_HOST" bash -s << 'EOF'
cd ~/epaper-dashboard
if [ ! -d venv ]; then
    python3 -m venv venv
fi
venv/bin/pip install -q -r requirements.txt

# Install systemd service
sudo cp epaper-dashboard.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable epaper-dashboard
sudo systemctl restart epaper-dashboard
echo "Service restarted. Check: sudo systemctl status epaper-dashboard"
EOF
