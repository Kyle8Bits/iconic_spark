#!/usr/bin/env bash
# Install a LaunchAgent that runs sessions_up.sh at login and every 5 minutes (macOS).
#
#   install_launchagent.sh            print the plist that would be installed
#   install_launchagent.sh --apply    write it to ~/Library/LaunchAgents and load it
#   AIWF_NOTIFY_TO=telegram install_launchagent.sh --apply   notify on Telegram only
#   install_launchagent.sh --remove   unload and delete it
#
# macOS privacy (TCC): a process started by launchd cannot read ~/Documents, ~/Desktop or ~/Downloads.
# After a reboot this job may be the one that starts the tmux server, and every pane would inherit
# that block, so the job runs through /usr/bin/osascript: its children are then attributed to
# osascript, which needs "Files and Folders -> Documents" (or Full Disk Access) allowed once by a
# person in System Settings -> Privacy & Security. --apply checks it and says so if it is missing.
# Keep this kit itself outside those folders (for example ~/.config/ai-workflow/kit).
set -euo pipefail
LABEL=dev.ai-workflow.sessions-up
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
HERE=$(cd "$(dirname "$0")" && pwd)
LOG="$HOME/.config/ai-workflow/logs"

render() {
cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/osascript</string><string>-e</string>
    <string>do shell script "/bin/bash '$HERE/sessions_up.sh' &gt;&gt; '$LOG/sessions-up.log' 2&gt;&amp;1"</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>300</integer>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
        <key>AIWF_NOTIFY_TO</key><string>${AIWF_NOTIFY_TO:-telegram,slack}</string></dict>
  <key>StandardOutPath</key><string>$LOG/sessions-up.log</string>
  <key>StandardErrorPath</key><string>$LOG/sessions-up.log</string>
</dict>
</plist>
EOF
}

case "${1:-}" in
  --apply)
    case "$HERE" in "$HOME/Documents/"*|"$HOME/Desktop/"*|"$HOME/Downloads/"*)
      echo "move the kit out of $HERE first (launchd cannot read it there), e.g. ~/.config/ai-workflow/kit" >&2; exit 65 ;;
    esac
    mkdir -p "$LOG" "$(dirname "$PLIST")"
    render > "$PLIST"
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "loaded $LABEL (log: $LOG/sessions-up.log)"
    # privacy check: can a job started the same way list ~/Documents?
    probe="$LOG/.tcc-probe"; rm -f "$probe"
    launchctl submit -l "$LABEL.probe" -- /usr/bin/osascript -e \
      "do shell script \"ls '$HOME/Documents' >/dev/null 2>&1 && echo ok > '$probe' || echo denied > '$probe'\""
    sleep 4; launchctl remove "$LABEL.probe" 2>/dev/null || true
    case "$(cat "$probe" 2>/dev/null)" in
      ok) echo "privacy: Documents readable from launchd (via osascript)" ;;
      *)  echo "privacy: Documents NOT readable from launchd. A person must allow it once: System Settings ->"
          echo "  Privacy & Security -> Files and Folders -> osascript -> Documents (or add /usr/bin/osascript"
          echo "  to Full Disk Access). Sessions created after a reboot cannot open repos in ~/Documents until then." ;;
    esac
    rm -f "$probe"
    ;;
  --remove)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"; echo "removed $LABEL"
    ;;
  "") render; echo; echo "# not installed; run with --apply to install" ;;
  -h|--help) sed -n '2,14p' "$0" ;;
  *) sed -n '2,14p' "$0"; exit 64 ;;
esac
