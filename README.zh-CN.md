# deck-live-captions

在 Steam Deck 上离线跑实时字幕：用自带麦克风听英文演讲，屏幕上实时显示英文字幕，每句下面配中文翻译。
全部在 Deck 本机运行，不联网、不调云端接口、不用注册账号。

[English](README.md) · [设计思路和踩过的坑](docs/DESIGN.md)

![Steam Deck 上的实时字幕](docs/screenshots/captions.png)

用途：听英文技术大会的主题演讲时对照着看。用电池大约能撑 3 小时，所有内容会自动保存成桌面上的文本文件。

## 原理

- **语音识别**：[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) + NVIDIA Nemotron Speech Streaming EN 0.6B
  （int8 ONNX，560ms 一块），带标点和大小写，CPU 4 线程，实时率约 0.25–0.35。
- **分行**：服务端按句末标点、短停顿或满 110 个字符切成字幕行，演讲者不用停下来，翻译就能开始。
- **翻译（可选）**：每行交给本机的 [llama.cpp](https://github.com/ggml-org/llama.cpp) + Qwen3.5-9B
  （Q4_K_M，走 Deck 的 GPU），带上前 3 句当上下文，每行 1–3 秒。
- **显示**：Firefox 全屏（kiosk）打开一个单文件网页。最新一句最亮，正在说的那句在底部，中文跟在英文下面，按钮够大方便触屏。
- **记录**：每句英文和中文都追加到 `~/Desktop/<日期>.txt`。

## 实测（Steam Deck LCD，SteamOS 3.9）

| | |
|---|---|
| 识别速度 | 实时率 0.23–0.35 |
| 翻译延迟 | 每行 1–3 秒 |
| 功耗（有人说话、在翻译） | 约 14.6W |
| 功耗（安静时） | 约 9.5W |
| 续航（41.7Wh 电池） | 一场演讲约 3 小时 |

## 安装（SteamOS 桌面模式）

```bash
git clone https://github.com/heywji/deck-live-captions.git ~/deck-live-captions
cd ~/deck-live-captions
./scripts/install-steamos.sh                # 字幕 + 翻译（需要 llama-server 在跑）
./scripts/install-steamos.sh --no-translate # 只要字幕
```

- `--with-qwen`：顺便下载翻译模型（5.7GB）。
- `--dock-screen`：插着有线网（在底座上）时熄屏，只有 WiFi（拿在手上）时亮屏。
- 国内下载慢可以用镜像：`HF_ENDPOINT=https://hf-mirror.com ./scripts/install-steamos.sh`。

翻译需要另外跑 llama.cpp 的 `llama-server`，监听 `127.0.0.1:8080`，见 `systemd/llama-server.service.example`。
不跑的话字幕照常工作，只是没有中文。

## 使用

- 双击桌面上的 **实时字幕（Live Captions）**，直接全屏显示字幕。
- 点一下屏幕出现按钮：英文/中文开关、字号大小、**退出**。
- 字幕运行时再双击图标：全屏选择页，左半边回到字幕，右半边关闭字幕，底部「取消」回桌面。
- **只有字幕开着时麦克风才收音**，不开机自启。退出会停掉识别服务，翻译模型不受影响。
- 字幕开着时，用电池也不会睡眠、不会熄屏。
- 同一局域网的手机或电脑打开 `http://<Deck 的 IP>:8090/` 也能看（退出按钮只在 Deck 本机有效）。

## 许可证

- 本仓库代码：MIT。
- 语音模型：NVIDIA Nemotron Speech Streaming EN 0.6B，NVIDIA Open Model License；不在仓库里，安装时从 Hugging Face 下载。
- 翻译模型：Qwen3.5-9B，Apache-2.0；不在仓库里。

## 致谢

感谢 **乔兴宇（Winson）**，这个项目的想法来自他。
