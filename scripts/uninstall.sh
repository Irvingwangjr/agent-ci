#!/usr/bin/env bash
set -euo pipefail

OS_NAME="$(uname -s)"
if [[ "$OS_NAME" == "Darwin" ]]; then
  PLIST="$HOME/Library/LaunchAgents/com.irvingwangjr.agent-ci.plist"
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "Removed macOS LaunchAgent: $PLIST"
elif [[ "$OS_NAME" == "Linux" ]]; then
  systemctl --user disable --now agent-ci.timer 2>/dev/null || true
  rm -f "$HOME/.config/systemd/user/agent-ci.timer" "$HOME/.config/systemd/user/agent-ci.service"
  systemctl --user daemon-reload 2>/dev/null || true
  echo "Removed Linux systemd user timer."
fi

rm -f "$HOME/.local/bin/agent-ci"
echo "✅ agent-ci daemon uninstalled (configs in ~/.config/agent-ci preserved)."
