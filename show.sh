#!/bin/bash
# show.sh [toggle|start|stop|hide] — on-screen captions on the Steam Deck
#   toggle (desktop icon): not running -> start; running -> full-screen chooser (menu.html)
#   start : start cc-live (mic + ASR), wait until ready, open Firefox full screen (kiosk)
#   stop  : close the kiosk browser and stop cc-live, so the mic is off.
#           llama-server (Qwen) is NOT touched: AI Workflow uses it too.
#   hide  : close the browser only (chooser "取消"); captions keep running
#
# 2026-11-28 fix: tapping the icon several times started several copies that SIGKILLed each
# other's Firefox. Firefox then counted crashes (recent_crashes=3 -> safe-mode / restore prompts)
# and found a stale profile lock (inside the flatpak sandbox its pid is always 2, so the old lock
# looks alive -> "Firefox is already running" again and again). Now: one copy at a time, repeated
# taps are ignored, Firefox is asked to quit (SIGTERM) and we wait for it, stale locks are removed
# only when no Firefox is left, and crash prompts are switched off in the kiosk profile.
URL=http://localhost:8090/
APP=org.mozilla.firefox
# own Firefox profile (inside the flatpak sandbox ~/.mozilla is ~/.var/app/<APP>/.mozilla on the host)
PROFILE_HOST=$HOME/.var/app/$APP/.mozilla/cc-kiosk
PROFILE_SANDBOX=$HOME/.mozilla/cc-kiosk
RUN=${XDG_RUNTIME_DIR:-/tmp}
LOCK=$RUN/cc-live-show.lock
LAST=$RUN/cc-live-show.last
FF_ANY='^/app/lib/firefox/firefox( |$)'      # main + content processes, seen from the host
FF_MAIN='^/app/lib/firefox/firefox --name'   # main process only

running() { systemctl --user -q is-active cc-live; }

make_profile() {
  mkdir -p "$PROFILE_HOST"
  cat > "$PROFILE_HOST/user.js" <<'EOF'
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.preonboarding.enabled", false);
user_pref("trailhead.firstrun.didSeeAboutWelcome", true);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("startup.homepage_welcome_url", "");
user_pref("startup.homepage_welcome_url.additional", "");
user_pref("browser.startup.page", 0);
user_pref("browser.shell.checkDefaultBrowser", false);
// never show "restore session" / "tab crashed" / "troubleshoot mode" in the kiosk
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("browser.sessionstore.max_resumed_crashes", 0);
user_pref("toolkit.startup.max_resumed_crashes", -1);
user_pref("toolkit.startup.recent_crashes", 0);
user_pref("browser.tabs.crashReporting.sendReport", false);
user_pref("browser.crashReports.unsubmittedCheck.enabled", false);
user_pref("browser.crashReports.unsubmittedCheck.autoSubmit2", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);
user_pref("datareporting.healthreport.uploadEnabled", false);
user_pref("toolkit.telemetry.reportingpolicy.firstRun", false);
user_pref("termsofuse.bypassNotification", true);
user_pref("app.update.enabled", false);
user_pref("dom.screenwakelock.enabled", true);
// GPU WebRender in the flatpak painted pages white once; software is fine for text
user_pref("gfx.webrender.software", true);
EOF
}

# ask Firefox to quit and wait until every Firefox process is gone; force only as a last resort
close_browser() {
  pkill -TERM -f "$FF_MAIN" 2>/dev/null
  for _ in $(seq 1 30); do pgrep -f "$FF_ANY" >/dev/null || break; sleep 0.2; done
  if pgrep -f "$FF_ANY" >/dev/null; then
    flatpak kill $APP 2>/dev/null
    for _ in $(seq 1 15); do pgrep -f "$FF_ANY" >/dev/null || break; sleep 0.2; done
  fi
  # nothing is running now, so a leftover profile lock is stale
  pgrep -f "$FF_ANY" >/dev/null || rm -f "$PROFILE_HOST/lock" "$PROFILE_HOST/.parentlock"
}

# open <path> full screen (kiosk = no toolbar; leave with the page's own buttons)
kiosk() {
  make_profile
  kscreen-doctor --dpms on >/dev/null 2>&1   # wake the screen if it already went dark
  close_browser
  # detached, and without our lock fd, so the lock is free again once Firefox is up
  setsid flatpak run $APP --no-remote --profile "$PROFILE_SANDBOX" --kiosk "$URL$1" \
    9>&- </dev/null >/dev/null 2>&1 &
  for _ in $(seq 1 50); do pgrep -f "$FF_MAIN" >/dev/null && break; sleep 0.2; done
  sleep 1.5
  date +%s > "$LAST"
}

start() {
  systemctl --user start cc-live
  for _ in $(seq 1 60); do curl -sf "${URL}health" >/dev/null && break; sleep 0.5; done
  kiosk ""
}

stop() {
  close_browser
  systemctl --user stop cc-live   # last: also ends this script when called from the service
}

exec 9>"$LOCK"
case "${1:-toggle}" in
  start|toggle)
    flock -n 9 || exit 0                       # another tap is already being handled
    last=$(cat "$LAST" 2>/dev/null || echo 0)
    [ $(( $(date +%s) - last )) -lt 4 ] && exit 0   # tapped again right after opening: ignore
    if [ "$1" = start ] || ! running; then start; else kiosk "menu"; fi ;;
  stop) flock -w 15 9; stop ;;
  hide) flock -w 15 9; close_browser ;;
esac
