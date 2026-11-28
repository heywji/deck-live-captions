#!/bin/bash
# fetch-models.sh [--with-qwen]
# Download the speech model (and optionally the translation model) from Hugging Face,
# check every file's sha256, and point models/current at the speech model.
#
#   HF_ENDPOINT=https://hf-mirror.com ./scripts/fetch-models.sh   # use a mirror
#   https_proxy=http://proxy:3128 ./scripts/fetch-models.sh       # use a proxy
#
# The models are not stored in this repository. They keep their own licenses:
#   speech: NVIDIA Nemotron Speech Streaming EN 0.6B (NVIDIA Open Model License),
#           ONNX int8 export for sherpa-onnx by the k2-fsa / sherpa-onnx project
#   translation (optional): Qwen3.5-9B, GGUF Q4_K_M by Unsloth (Apache-2.0)
set -euo pipefail
cd "$(dirname "$0")/.."
HF=${HF_ENDPOINT:-https://huggingface.co}

fetch() {  # fetch <repo> <file> <dest> <sha256>
  local repo=$1 file=$2 dest=$3 sha=$4
  if [ -f "$dest" ] && echo "$sha  $dest" | sha256sum -c --quiet - 2>/dev/null; then
    echo "ok (already here) $dest"; return
  fi
  mkdir -p "$(dirname "$dest")"
  echo "downloading $file ..."
  curl -fL --retry 5 --retry-delay 3 -C - -o "$dest.part" "$HF/$repo/resolve/main/$file"
  echo "$sha  $dest.part" | sha256sum -c --quiet - || { echo "sha256 mismatch: $dest" >&2; exit 1; }
  mv "$dest.part" "$dest"
  echo "ok $dest"
}

ASR_REPO=csukuangfj2/sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-int8-2026-04-25
ASR_DIR=models/nemotron-0.6b-560ms-int8
fetch $ASR_REPO encoder.int8.onnx $ASR_DIR/encoder.int8.onnx 7d932213491ad355c6e5576705dc3494731a52af87d7a1b954559340147909d8
fetch $ASR_REPO decoder.int8.onnx $ASR_DIR/decoder.int8.onnx 0be9702c2f427a2b6bb241d298e0d3836a558de1f5b9fd3018f1cce6e2b3fa98
fetch $ASR_REPO joiner.int8.onnx  $ASR_DIR/joiner.int8.onnx  a35eac38a22ebceb04d230ed7afe0d68f446ba6914a036b97f14fece95967e23
fetch $ASR_REPO tokens.txt        $ASR_DIR/tokens.txt        dc0b4584ab2e4ddbf888425c076c61b736e7356a015250db7d307e6f1a8188ff
ln -sfn nemotron-0.6b-560ms-int8 models/current
echo "speech model ready: models/current -> $ASR_DIR"

if [ "${1:-}" = "--with-qwen" ]; then
  fetch unsloth/Qwen3.5-9B-GGUF Qwen3.5-9B-Q4_K_M.gguf models/Qwen3.5-9B-Q4_K_M.gguf \
        03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8
  echo "translation model ready: models/Qwen3.5-9B-Q4_K_M.gguf (serve it with llama.cpp, see README)"
fi
