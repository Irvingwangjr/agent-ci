#!/usr/bin/env bash
# Portable installer for agent-ci (macOS LaunchAgent + Linux systemd user timer).
# Usage:
#   ./scripts/install.sh [--interval 60] [--no-daemon]
set -euo pipefail

INTERVAL=60
WORKERS=3
INSTALL_DAEMON=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --interval) INTERVAL="$2"; shift 2 ;;
    --workers) WORKERS="$2"; shift 2 ;;
    --no-daemon) INSTALL_DAEMON=0; shift ;;
    -h|--help)
      echo "Usage: $0 [--interval 60] [--workers 3] [--no-daemon]"
      exit 0
      ;;
    *) echo "Unknown arg: $1" >&2; exit 1 ;;
  esac
done

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BIN_DIR="$HOME/.local/bin"
CONFIG_DIR="$HOME/.config/agent-ci"
STATE_DIR="$HOME/.local/state/agent-ci"
LOG_DIR="$STATE_DIR/logs"

chmod +x "$REPO_DIR/scripts/agent-ci" "$REPO_DIR/scripts/install.sh" "$REPO_DIR/scripts/uninstall.sh"
mkdir -p "$BIN_DIR" "$CONFIG_DIR" "$LOG_DIR"

echo "==> Linking $BIN_DIR/agent-ci -> $REPO_DIR/scripts/agent-ci"
ln -sf "$REPO_DIR/scripts/agent-ci" "$BIN_DIR/agent-ci"

echo "==> Installing native AGY Custom Agents (ci-dev, ci-reviewer)"
"$BIN_DIR/agent-ci" install-agents

if [[ ! -f "$CONFIG_DIR/repos.json" ]]; then
  echo "[]" > "$CONFIG_DIR/repos.json"
  echo "==> Initialized empty $CONFIG_DIR/repos.json"
fi

if [[ "$INSTALL_DAEMON" -eq 1 ]]; then
  OS_NAME="$(uname -s)"
  FULL_PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

  if [[ "$OS_NAME" == "Darwin" ]]; then
    PLIST="$HOME/Library/LaunchAgents/com.irvingwangjr.agent-ci.plist"
    mkdir -p "$HOME/Library/LaunchAgents"
    cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.irvingwangjr.agent-ci</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/python3</string>
    <string>$REPO_DIR/scripts/agent-ci</string>
    <string>run-once</string>
    <string>--workers</string>
    <string>$WORKERS</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>HOME</key>
    <string>$HOME</string>
    <key>PATH</key>
    <string>$FULL_PATH</string>
  </dict>
  <key>StartInterval</key>
  <integer>$INTERVAL</integer>
  <key>RunAtLoad</key>
  <true/>
  <key>StandardOutPath</key>
  <string>$LOG_DIR/daemon.out.log</string>
  <key>StandardErrorPath</key>
  <string>$LOG_DIR/daemon.err.log</string>
</dict>
</plist>
PLIST
    launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "==> Installed & started macOS LaunchAgent (every ${INTERVAL}s): $PLIST"
  elif [[ "$OS_NAME" == "Linux" ]]; then
    UNIT_DIR="$HOME/.config/systemd/user"
    mkdir -p "$UNIT_DIR"
    cat > "$UNIT_DIR/agent-ci.service" <<UNIT
[Unit]
Description=agent-ci GitHub Issue/PR AGY worker tick

[Service]
Type=oneshot
Environment=PATH=$FULL_PATH
ExecStart=/usr/bin/env python3 $REPO_DIR/scripts/agent-ci run-once
UNIT
    cat > "$UNIT_DIR/agent-ci.timer" <<TIMER
[Unit]
Description=Run agent-ci worker every ${INTERVAL}s

[Timer]
OnBootSec=30s
OnUnitActiveSec=${INTERVAL}s
Unit=agent-ci.service

[Install]
WantedBy=timers.target
TIMER
    systemctl --user daemon-reload
    systemctl --user enable --now agent-ci.timer
    echo "==> Installed & started Linux systemd user timer (every ${INTERVAL}s)"
  else
    echo "==> Unsupported OS '$OS_NAME' for daemon auto-setup; run 'agent-ci poll' manually."
  fi
fi

echo "==> Running agent-ci doctor"
"$BIN_DIR/agent-ci" doctor || true
echo "✅ agent-ci installation complete."
