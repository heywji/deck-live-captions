#!/usr/bin/env python3
"""Offline live captions (English) with optional Chinese translation.

Audio  : PipeWire mic (pw-record) or a WAV file (for testing)
ASR    : sherpa-onnx streaming transducer (NeMo / Nemotron, int8, CPU)
Trans  : local llama.cpp server (OpenAI API), e.g. Qwen3.5-9B on the same box
Output : web page + WebSocket on --port (default 8090)
"""
import argparse
import asyncio
import json
import re
import signal
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx
from aiohttp import ClientSession, ClientTimeout, WSMsgType, web

SR = 16000
HERE = Path(__file__).resolve().parent
SENT_END = re.compile(r"[.!?](?=\s+\S)")  # sentence end followed by more words
PAUSE_S = 0.8     # no new words for this long -> end the caption line
MAX_CHARS = 110   # force a line break in run-on speech


def find(model_dir: Path, pattern: str) -> str:
    hits = sorted(model_dir.glob(pattern))
    if not hits:
        sys.exit(f"no {pattern} in {model_dir}")
    # prefer int8 file when both exist
    hits.sort(key=lambda p: ("int8" not in p.name, p.name))
    return str(hits[0])


def make_recognizer(model_dir: Path, threads: int):
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        encoder=find(model_dir, "encoder*.onnx"),
        decoder=find(model_dir, "decoder*.onnx"),
        joiner=find(model_dir, "joiner*.onnx"),
        tokens=find(model_dir, "tokens.txt"),
        num_threads=threads,
        sample_rate=SR,
        decoding_method="greedy_search",
        # Resetting the stream drops the first word of the next segment (the encoder
        # has already looked ahead into it), so only reset after real long silence;
        # caption lines are cut by asr_loop instead.
        enable_endpoint_detection=True,
        rule1_min_trailing_silence=3.0,
        rule2_min_trailing_silence=3.0,
        rule3_min_utterance_length=600.0,
        provider="cpu",  # model type / feature dim come from the ONNX metadata
    )


class Transcript:
    """Append every caption line (EN + ZH) to <dir>/<YYYY-MM-DD>.txt, e.g. ~/Desktop/2026-11-28.txt.

    The file is created on the first line of a session, so opening the page without speech
    leaves no empty file. Several sessions on one day go into the same file.
    """

    def __init__(self, folder: Path | None):
        self.folder = folder
        self.started = False
        self.last_id = -1

    def _path(self, t: float) -> Path:
        return self.folder / f"{time.strftime('%Y-%m-%d', time.localtime(t))}.txt"

    def write(self, line: dict):
        if not self.folder or line["id"] <= self.last_id:
            return
        self.last_id = line["id"]
        t = line.get("t", time.time())
        out = []
        if not self.started:
            self.started = True
            out.append(f"\n===== 开始 {time.strftime('%H:%M:%S', time.localtime(t))} =====\n")
        out.append(f"[{time.strftime('%H:%M:%S', time.localtime(t))}] {line['text']}\n")
        if line.get("zh"):
            out.append(f"           {line['zh']}\n")
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self._path(t), "a", encoding="utf-8") as f:
                f.write("".join(out))
        except OSError as e:
            print(f"[transcript] {e!r}", flush=True)

    def close(self):
        if self.folder and self.started:
            try:
                with open(self._path(time.time()), "a", encoding="utf-8") as f:
                    f.write(f"===== 结束 {time.strftime('%H:%M:%S')} =====\n")
            except OSError as e:
                print(f"[transcript] {e!r}", flush=True)


class Hub:
    """Fan-out to browsers + translation queue."""

    def __init__(self, llm_url: str | None, llm_model: str, transcript: Transcript):
        self.clients: set[web.WebSocketResponse] = set()
        self.history: list[dict] = []  # final lines, for late joiners
        self.next_id = 0
        self.llm_url = llm_url
        self.llm_model = llm_model
        self.tq: asyncio.Queue = asyncio.Queue()
        self.stats = {"audio_s": 0.0, "compute_s": 0.0}
        self.transcript = transcript

    def flush_transcript(self):
        """On shutdown: write lines still waiting for translation (English only), then the end mark."""
        for line in self.history:
            self.transcript.write(line)
        self.transcript.close()

    async def send(self, msg: dict):
        data = json.dumps(msg, ensure_ascii=False)
        for ws in list(self.clients):
            try:
                await ws.send_str(data)
            except Exception:
                self.clients.discard(ws)

    async def final(self, text: str):
        # the model may add punctuation to an already-committed line; drop it here
        text = text.strip().lstrip(".,!?;: ")
        if not text:
            return
        line = {"type": "final", "id": self.next_id, "text": text, "t": time.time()}
        self.next_id += 1
        self.history = (self.history + [line])[-200:]
        print(f"[EN] {text}", flush=True)
        await self.send(line)
        if self.llm_url:
            await self.tq.put(line)  # translator writes it to the transcript, in order
        else:
            self.transcript.write(line)

    async def translator(self):
        timeout = ClientTimeout(total=30)
        async with ClientSession(timeout=timeout) as http:
            while True:
                line = await self.tq.get()
                ctx = [h["text"] for h in self.history if h["id"] < line["id"]][-3:]
                prompt = ""
                if ctx:
                    prompt += "Context (do not translate):\n" + "\n".join(ctx) + "\n\n"
                prompt += "Translate:\n" + line["text"]
                body = {
                    "model": self.llm_model,
                    "messages": [
                        {"role": "system", "content":
                         "You translate live English speech captions into natural Simplified Chinese. "
                         "Output only the Chinese translation of the 'Translate' part. Keep product names, "
                         "code and acronyms (Kubernetes, Linux, API, AI) in English."},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.2,
                    "top_p": 0.9,
                    "presence_penalty": 0,
                    "max_tokens": 200,
                    "chat_template_kwargs": {"enable_thinking": False},
                }
                t0 = time.time()
                try:
                    async with http.post(self.llm_url, json=body) as r:
                        j = await r.json()
                    zh = j["choices"][0]["message"]["content"].strip()
                except Exception as e:  # keep captions alive even if LLM is down
                    print(f"[translate] {e!r}", flush=True)
                    self.transcript.write(line)  # English only
                    continue
                line["zh"] = zh
                print(f"[ZH {time.time()-t0:.1f}s] {zh}", flush=True)
                self.transcript.write(line)
                await self.send({"type": "trans", "id": line["id"], "zh": zh})


async def asr_loop(hub: Hub, rec, chunks):
    """chunks: async iterator of float32 numpy arrays at 16 kHz."""
    stream = rec.create_stream()
    committed = 0  # chars of current segment already sent as final
    last_partial = None
    last_len, last_change = 0, 0.0  # for pause detection (audio clock)
    async for samples in chunks:
        t0 = time.perf_counter()
        stream.accept_waveform(SR, samples)
        while rec.is_ready(stream):
            rec.decode_stream(stream)
        hub.stats["compute_s"] += time.perf_counter() - t0
        hub.stats["audio_s"] += len(samples) / SR
        now = hub.stats["audio_s"]

        text = rec.get_result(stream)
        if len(text) != last_len:
            last_len, last_change = len(text), now
        tail = text[committed:]

        # 1) whole sentences: commit early so translation can start mid-speech
        m = None
        for m in SENT_END.finditer(tail):
            pass
        if m:
            await hub.final(tail[: m.end()])
            committed += m.end()
            tail = text[committed:]
        # 2) speaker paused: commit what we have
        elif tail.strip() and now - last_change >= PAUSE_S:
            await hub.final(tail)
            committed = len(text)
            tail = ""
        # 3) run-on speech without punctuation: cut at the last comma/space
        elif len(tail) > MAX_CHARS:
            cut = max(tail.rfind(", ", 0, MAX_CHARS) + 1, tail.rfind(" ", 0, MAX_CHARS))
            if cut > 0:
                await hub.final(tail[:cut])
                committed += cut
                tail = text[committed:]

        if rec.is_endpoint(stream):  # only after long silence, see make_recognizer
            await hub.final(tail)
            rec.reset(stream)
            committed, last_len = 0, 0
            tail = ""
        if tail.strip() != last_partial:
            last_partial = tail.strip()
            await hub.send({"type": "partial", "text": last_partial})


async def mic_chunks(target: str | None):
    # --raw: without it pw-record writes an AU (.snd) header to stdout
    cmd = ["pw-record", "--raw", "--rate", str(SR), "--channels", "1", "--format", "f32", "--latency", "100ms"]
    if target:
        cmd += ["--target", target]
    cmd.append("-")
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=subprocess.PIPE)
    n = SR // 10 * 4  # 100 ms of float32
    try:
        while True:
            buf = await proc.stdout.readexactly(n)
            yield np.frombuffer(buf, dtype=np.float32).copy()
    finally:
        proc.kill()


async def wav_chunks(path: str, realtime: bool):
    with wave.open(path) as w:
        assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2, \
            "need 16 kHz mono s16 wav (ffmpeg -i in -ar 16000 -ac 1 out.wav)"
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    step = SR // 10
    pad = np.zeros(SR // 2, dtype=np.float32)
    data = np.concatenate([pad, data, np.zeros(SR * 4, dtype=np.float32)])  # lead-in + flush
    for i in range(0, len(data), step):
        yield data[i:i + step]
        await asyncio.sleep(0.1 if realtime else 0)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=str(HERE / "models/current"))
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--mic", help="PipeWire source name/id (default: system default mic)")
    ap.add_argument("--wav", help="read this wav instead of the mic (testing)")
    ap.add_argument("--fast", action="store_true", help="with --wav: do not sleep, measure speed, then exit")
    ap.add_argument("--llm", default="http://127.0.0.1:8080/v1/chat/completions",
                    help="OpenAI-compatible chat URL for translation; 'off' to disable")
    ap.add_argument("--llm-model", default="qwen3.5-9b")
    ap.add_argument("--transcript-dir", default=str(Path.home() / "Desktop"),
                    help="write <dir>/<YYYY-MM-DD>.txt with every EN/ZH line; 'off' to disable")
    a = ap.parse_args()

    model_dir = Path(a.model).resolve()
    t0 = time.time()
    rec = make_recognizer(model_dir, a.threads)
    print(f"model {model_dir.name} loaded in {time.time()-t0:.1f}s", flush=True)

    keep = a.transcript_dir != "off" and not (a.wav and a.fast)
    hub = Hub(None if a.llm == "off" else a.llm, a.llm_model,
              Transcript(Path(a.transcript_dir).expanduser() if keep else None))

    if a.wav and a.fast:
        await asr_loop(hub, rec, wav_chunks(a.wav, realtime=False))
        s = hub.stats
        print(f"audio {s['audio_s']:.1f}s, compute {s['compute_s']:.1f}s, RTF {s['compute_s']/s['audio_s']:.3f}")
        return

    app = web.Application()

    async def index(_):
        # no-cache: the kiosk Firefox otherwise keeps showing an old page after an update
        return web.FileResponse(HERE / "index.html", headers={"Cache-Control": "no-cache"})

    async def ws_handler(request):
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        hub.clients.add(ws)
        await ws.send_str(json.dumps({"type": "history", "lines": hub.history[-30:],
                                      "translate": hub.llm_url is not None}, ensure_ascii=False))
        async for msg in ws:
            if msg.type == WSMsgType.ERROR:
                break
        hub.clients.discard(ws)
        return ws

    async def health(_):
        s = hub.stats
        rtf = s["compute_s"] / s["audio_s"] if s["audio_s"] else None
        return web.json_response({"model": model_dir.name, "audio_s": round(s["audio_s"], 1),
                                  "rtf": rtf and round(rtf, 3), "clients": len(hub.clients)})

    async def menu(_):
        # full-screen chooser shown by the desktop icon while captions are running
        return web.FileResponse(HERE / "menu.html", headers={"Cache-Control": "no-cache"})

    def local_only(request):
        # Only from this machine (no keyboard on the Deck, so these pages are the only way out).
        if request.remote not in ("127.0.0.1", "::1"):
            raise web.HTTPForbidden()

    async def quit_display(request):
        # "退出" / "关闭字幕": close the kiosk browser and stop captions (mic off)
        local_only(request)
        subprocess.Popen(["bash", str(HERE / "show.sh"), "stop"], start_new_session=True)
        return web.json_response({"ok": True})

    async def hide_display(request):
        # "取消" in the chooser: close the browser only, captions keep running
        local_only(request)
        subprocess.Popen(["bash", str(HERE / "show.sh"), "hide"], start_new_session=True)
        return web.json_response({"ok": True})

    app.add_routes([web.get("/", index), web.get("/menu", menu), web.get("/ws", ws_handler),
                    web.get("/health", health),
                    web.post("/api/quit", quit_display), web.post("/api/hide", hide_display)])
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", a.port).start()
    print(f"captions on http://0.0.0.0:{a.port}/", flush=True)

    tasks = [asyncio.create_task(asr_loop(hub, rec, wav_chunks(a.wav, True) if a.wav else mic_chunks(a.mic)))]
    if hub.llm_url:
        tasks.append(asyncio.create_task(hub.translator()))

    # systemctl stop / "退出" sends SIGTERM: finish the transcript before exiting
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    stopper = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait([stopper, *tasks], return_when=asyncio.FIRST_COMPLETED)
        if a.wav and not stop.is_set():  # wav test: give the last translations time to arrive
            await asyncio.sleep(8)
    finally:
        for t in tasks:
            t.cancel()
        hub.flush_transcript()
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
