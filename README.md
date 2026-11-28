# deck-live-captions

Offline live captions on a Steam Deck. It listens to an English talk with the built-in mic,
shows English captions on the screen in real time, and adds a Chinese translation under each line.
Everything runs on the Deck. No internet, no cloud API, no account.

[中文说明](README.zh-CN.md) · [Design notes and lessons](docs/DESIGN.md)

![Live captions on a Steam Deck screen](docs/screenshots/captions.png)

I built this to read along at English conference keynotes. It runs on battery for about 3 hours
and keeps a text transcript of everything on the desktop.

## How it works

```
built-in mic ──► pw-record (16 kHz) ──► sherpa-onnx streaming ASR ──► caption lines ──► web page (Firefox kiosk)
                                        NVIDIA Nemotron Speech        │                    ▲
                                        Streaming EN 0.6B, int8, CPU  ▼                    │ WebSocket
                                                                      llama.cpp + Qwen3.5-9B (GPU) ──► Chinese
                                                                      │
                                                                      ▼
                                                           ~/Desktop/<date>.txt (EN + ZH)
```

- **Speech to text**: [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) with the
  NVIDIA Nemotron Speech Streaming EN 0.6B model (int8 ONNX, 560 ms chunks). It writes punctuation
  and capital letters. It runs on the CPU at about 0.25–0.35 real-time factor (4 threads).
- **Lines**: the server cuts the running text into caption lines at sentence ends, short pauses,
  or after 110 characters, so translation can start before the speaker stops.
- **Translation (optional)**: each finished line goes to a local
  [llama.cpp](https://github.com/ggml-org/llama.cpp) server with Qwen3.5-9B (Q4_K_M, Vulkan on the
  Deck GPU), with the previous 3 lines as context. A line takes 1–3 seconds.
- **Screen**: a single-file web page in Firefox kiosk mode. Newest line is brightest, the line in
  progress sits at the bottom, Chinese arrives under its English line. Big touch buttons.
- **Transcript**: every line (and its Chinese) is appended to `~/Desktop/<YYYY-MM-DD>.txt`.

## Measured on a Steam Deck LCD (SteamOS 3.9)

| | |
|---|---|
| Speech recognition speed | RTF 0.23–0.35 (1 s of audio takes 0.23–0.35 s) |
| Translation delay | 1–3 s per line |
| Power, talking + translating | ~14.6 W |
| Power, quiet room | ~9.5 W |
| Battery (41.7 Wh) | about 3 hours of a talk |
| Memory | ASR ~1 GB RAM; Qwen3.5-9B ~5.7 GB GPU memory |

## Install (SteamOS desktop mode)

```bash
git clone https://github.com/heywji/deck-live-captions.git ~/deck-live-captions
cd ~/deck-live-captions
./scripts/install-steamos.sh                # captions + translation (if llama-server runs)
./scripts/install-steamos.sh --no-translate # captions only
```

Options: `--with-qwen` also downloads the translation model (5.7 GB). `--dock-screen` turns the
screen off while wired Ethernet is connected (docked) and on when you use WiFi (in your hand).

Models are downloaded from Hugging Face and checked with sha256 (`scripts/fetch-models.sh`).
Use `HF_ENDPOINT=https://hf-mirror.com` or `https_proxy=...` if Hugging Face is slow for you.

### Translation

Captions work without it. For Chinese, run llama.cpp's `llama-server` with Qwen3.5-9B on
`127.0.0.1:8080` (OpenAI-compatible API). See `systemd/llama-server.service.example`.
Any OpenAI-compatible chat endpoint works: `server.py --llm <url> --llm-model <name>`.
To translate into another language, change the system prompt in `server.py`.

## Use

- Tap **Live Captions** on the desktop. The caption page opens full screen.
- Tap the screen to show the buttons: EN / 中文 on or off, text smaller / larger, **退出** (exit).
- Tap the icon again while captions run: a full-screen chooser opens.
  Left half: back to captions. Right half: stop captions.

![Chooser](docs/screenshots/chooser.png)

- **The mic only listens while captions are running.** The service is not started at boot.
  Exit stops the service; the translation model keeps running (other programs may use it).
- While captions run, the Deck does not sleep and the screen stays on, also on battery.
- Other devices on the same network can open `http://<deck-ip>:8090/` to read the captions
  (the exit button only works on the Deck itself).

## Files

| File | What it does |
|---|---|
| `server.py` | mic → ASR → caption lines → translation → WebSocket + transcript file |
| `index.html` | caption page (single file, no external requests) |
| `menu.html` | full-screen open / stop chooser |
| `show.sh` | desktop icon logic; opens and closes the kiosk browser safely |
| `dock-screen.sh` | optional: screen off when docked, on when handheld |
| `scripts/` | install and model download |
| `systemd/`, `extras/` | example llama-server unit, optional WiFi power-save fix |

Test without a mic: `.venv/bin/python server.py --wav talk.wav --fast` (16 kHz mono wav) prints the speed.

## Licenses

- Code in this repository: MIT (see `LICENSE`).
- Speech model: NVIDIA Nemotron Speech Streaming EN 0.6B,
  [NVIDIA Open Model License](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/);
  ONNX export by the sherpa-onnx project. Not included here; downloaded from Hugging Face.
- Translation model: Qwen3.5-9B, Apache-2.0 (GGUF by Unsloth). Not included here.
- sherpa-onnx: Apache-2.0. llama.cpp: MIT.

The caption page design was drafted with the Kimi K3.1 model and finished by hand.
The rest was built with Claude Code.

## Thanks

Thanks to **乔兴宇 (Winson)** for the idea that started this project.
