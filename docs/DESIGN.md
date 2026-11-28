# Design notes and lessons

What I wanted: read English keynotes with Chinese help, on a device I can hold, with no internet.
A Steam Deck has a mic, a 1280x800 touch screen, a 4-core Zen 2 CPU, an RDNA 2 GPU and a
40 Wh battery. That is enough for a streaming speech model on the CPU and a 9B LLM on the GPU
at the same time.

## Choices

**Streaming transducer, not Whisper.** Whisper is very good but it works on 30 s windows, so live
captions need tricks (VAD, re-decoding) and lag. A streaming transducer gives words as you speak.
NVIDIA Nemotron Speech Streaming EN 0.6B (int8, via sherpa-onnx) was the best English streaming model
I could run on the Deck CPU: it adds punctuation and capitals, and runs at RTF ~0.25–0.35 with
4 threads. A 100 MB NeMo FastConformer streaming model is a lighter fallback.

**Cut lines in the server, not in the model.** The model gives one long running text. The server
commits a caption line when it sees a sentence end, a 0.8 s pause, or 110 characters. Translation
then starts mid-speech instead of waiting for the speaker to stop.

**Translate with a local LLM.** Qwen3.5-9B Q4_K_M on llama.cpp (Vulkan) is the biggest model that
fits the Deck GPU memory without changing kernel or BIOS settings. Each line is sent with the
3 lines before it as context, temperature 0.2, presence penalty 0, thinking off. 1–3 s per line.
If the LLM is down, captions keep going without Chinese.

**A web page in Firefox kiosk mode for the screen.** Easy to style, works with touch, and the
same page works on a phone over WiFi. The page is a single file with no external requests, so
it works offline. The desktop icon is a small shell script (`show.sh`).

**The mic is on only while captions are on.** The service is not enabled at boot. Exit stops it.

## Lessons (things that went wrong)

1. **Resetting the recognizer drops a word.** With sherpa-onnx endpoint detection, every
   `reset()` lost the first word of the next segment ("First", "Next"…). The Nemotron
   encoder has already looked ahead into that audio. Fix: only reset after 3 s of real silence,
   and cut caption lines in our own code.
2. **`pw-record` writes a header to stdout.** Without `--raw` it writes an AU (`.snd`) header,
   the float samples are shifted, and sherpa-onnx fails with `mel energy is nan`.
3. **Battery sleep.** On battery KDE turns the screen off after 60 s and suspends after 5 min.
   Fix: the service runs under `systemd-inhibit --what=sleep:idle`, and the page asks for a
   Screen Wake Lock. Tested: with captions on, the screen stayed on; with captions off it went dark.
4. **A "white page" was a dark screen.** Screenshots of the kiosk were all white. The page was
   fine; the display was in DPMS off. Check `/sys/class/drm/card0-eDP-1/dpms` first.
   `show.sh` now wakes the screen (`kscreen-doctor --dpms on`) before it opens the page.
5. **Tapping the icon many times crashed Firefox.** Each tap started a script that killed the
   running Firefox (SIGKILL) and started a new one. Firefox counted crashes and showed restore and
   troubleshoot-mode prompts. Worse, inside the flatpak sandbox Firefox's PID is always 2, so the
   stale profile lock looked alive: "Firefox is already running". Fix: one script at a time
   (`flock`), ignore taps for 4 s after opening, ask Firefox to quit (SIGTERM) and wait, remove the
   lock only when no Firefox is left, and turn off crash prompts in the kiosk profile.
6. **Browser cache.** After updating `index.html` the kiosk still showed the old page.
   The server now sends `Cache-Control: no-cache`.
7. **WiFi power save.** With power save on (rtw88_8822ce driver) the Deck stayed "connected" to
   WiFi but other machines could not reach it for ~15 minutes. Ping went 10–300 ms.
   Turning power save off (`extras/99-wifi-powersave-off.conf`) made it stable (~13 ms) for about
   0.5–1 W more power. Only needed if you reach the Deck over WiFi.
8. **Two NICs on one subnet.** While the dock's wired NIC and WiFi were both up in the same
   subnet, the Deck sometimes became unreachable on both addresses. In real use (handheld) only
   WiFi is up. I did not dig further.

## Power numbers (battery, WiFi only, screen on)

- talking + translating: ~14.6 W
- quiet room, captions on: ~9.5 W
- 41.7 Wh battery → about 3 hours of a talk (7 minutes used 3 % in the test)

## Ideas not done

- Speaker in a big hall: echo, applause and distance are not tested yet.
- Other target languages: change the system prompt in `server.py`.
- Scroll back through older lines on the screen (the transcript file has everything).
