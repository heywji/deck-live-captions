#!/bin/bash
# install-steamos.sh [--no-translate] [--with-qwen] [--dock-screen]
# Set up deck-live-captions for the current user on SteamOS (desktop mode). No root needed.
#
#   --no-translate  captions only (do not call a local LLM for Chinese)
#   --with-qwen     also download Qwen3.5-9B Q4_K_M (5.7 GB) for translation; you still need
#                   to run llama.cpp's llama-server with it (see README / systemd/llama-server.service.example)
#   --dock-screen   screen off while wired Ethernet is connected (docked), on when WiFi only
set -euo pipefail
APP_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$APP_DIR"
TRANSLATE=1; QWEN=""; DOCK=0
for a in "$@"; do
  case $a in
    --no-translate) TRANSLATE=0 ;;
    --with-qwen)    QWEN=--with-qwen ;;
    --dock-screen)  DOCK=1 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done

need() { command -v "$1" >/dev/null || { echo "missing: $1" >&2; exit 1; }; }
need python3; need pw-record; need flatpak; need kscreen-doctor; need curl; need sha256sum
[ $DOCK = 1 ] && need nmcli

echo "== Python environment"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python -c "import sherpa_onnx; print('sherpa-onnx', sherpa_onnx.__version__)"

echo "== Models"
./scripts/fetch-models.sh $QWEN

echo "== Firefox (flatpak, user install) for the full-screen caption page"
if ! flatpak info org.mozilla.firefox >/dev/null 2>&1; then
  flatpak --user remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
  flatpak --user install -y --noninteractive flathub org.mozilla.firefox
fi

echo "== systemd user service: cc-live"
UNIT_DIR=$HOME/.config/systemd/user; mkdir -p "$UNIT_DIR"
LLM_ARG=""; [ $TRANSLATE = 0 ] && LLM_ARG=" --llm off"
cat > "$UNIT_DIR/cc-live.service" <<EOF
[Unit]
Description=Offline live captions (sherpa-onnx Nemotron) + local LLM translation
After=pipewire.service

[Service]
WorkingDirectory=$APP_DIR
# On battery KDE suspends after a few minutes idle: block sleep/idle while captions run.
ExecStart=/usr/bin/systemd-inhibit --what=sleep:idle --who=cc-live --why="Live captions running" --mode=block $APP_DIR/.venv/bin/python -u $APP_DIR/server.py --port 8090$LLM_ARG
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
# not enabled on purpose: the mic should only listen while you have captions open

echo "== Desktop icon"
for d in "$HOME/Desktop" "$HOME/.local/share/applications"; do
  mkdir -p "$d"
  cat > "$d/live-captions.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Live Captions
Name[zh_CN]=实时字幕
Comment=Offline English captions with Chinese translation
Exec=$APP_DIR/show.sh toggle
Icon=preferences-desktop-accessibility
Terminal=false
Categories=AudioVideo;Utility;
EOF
  chmod +x "$d/live-captions.desktop"
done

if [ $DOCK = 1 ]; then
  echo "== dock-screen: screen off when docked (wired), on when handheld (WiFi)"
  cat > "$UNIT_DIR/dock-screen.service" <<EOF
[Unit]
Description=Screen off when docked (wired Ethernet), on when handheld (WiFi only)
PartOf=graphical-session.target
After=graphical-session.target

[Service]
ExecStart=$APP_DIR/dock-screen.sh
Restart=always
RestartSec=5

[Install]
WantedBy=graphical-session.target
EOF
fi

systemctl --user daemon-reload
[ $DOCK = 1 ] && systemctl --user enable --now dock-screen

cat <<EOF

Done.
  Start:  tap "Live Captions" on the desktop (or: $APP_DIR/show.sh start)
  Stop:   tap "退出" on the caption page, or tap the icon again and choose 关闭字幕
  Logs:   journalctl --user -u cc-live -f
  Notes:  transcripts go to ~/Desktop/<YYYY-MM-DD>.txt
EOF
if [ $TRANSLATE = 1 ]; then
  if curl -sf http://127.0.0.1:8080/health >/dev/null; then
    echo "  Translation: llama-server found on :8080"
  else
    echo "  Translation: no llama-server on 127.0.0.1:8080 yet. Captions work without it;"
    echo "               see README 'Translation' to add Qwen3.5-9B with llama.cpp."
  fi
fi
