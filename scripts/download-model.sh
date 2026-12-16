#!/usr/bin/env bash
# Tải mô hình embedding 384 chiều vào ./models (chỉ một lần)
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=models/paraphrase-multilingual-MiniLM-L12-v2
if [ -f "$DIR/config.json" ] && [ -f "$DIR/model.safetensors" ]; then echo "Mô hình đã có"; exit 0; fi
mkdir -p models
docker run --rm -v "$PWD/models:/models" python:3.12-slim sh -c "\
  pip install -q --root-user-action=ignore 'huggingface_hub>=0.34' && \
  hf download sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 \
    --local-dir /models/paraphrase-multilingual-MiniLM-L12-v2 \
    --exclude 'onnx/*' --exclude 'openvino/*' --exclude '*.h5' \
    --exclude 'tf_model*' --exclude 'flax_model*' --exclude 'pytorch_model.bin'"
ls -la "$DIR"
test -f "$DIR/config.json" && test -f "$DIR/model.safetensors" && echo "Mô hình OK"
