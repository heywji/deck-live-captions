#!/bin/bash
# dock-screen.sh — screen follows where the Deck is:
#   wired Ethernet connected (sitting in the home-lab dock)  -> screen off
#   no wired link, WiFi only (in the hand)                    -> screen on
# Acts only when the state changes, so a touch still wakes the screen in the dock
# (KDE's normal idle timeout turns it off again), and on battery the usual rules apply:
# captions running = screen stays on, otherwise KDE's battery settings.
# Runs as the user unit dock-screen.service (needs the Plasma Wayland session).
prev=""
while true; do
  if nmcli -t -f TYPE,STATE device 2>/dev/null | grep -qx 'ethernet:connected'; then
    cur=docked
  else
    cur=handheld
  fi
  if [ "$cur" != "$prev" ]; then
    if [ "$cur" = docked ]; then
      kscreen-doctor --dpms off >/dev/null 2>&1
    else
      kscreen-doctor --dpms on >/dev/null 2>&1
    fi
    echo "$(date '+%F %T') $cur -> screen $([ "$cur" = docked ] && echo off || echo on)"
    prev=$cur
  fi
  sleep 3
done
