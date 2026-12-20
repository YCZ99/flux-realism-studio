"""Flux Realism Studio —— 本地 Flask 前端 + Hugging Face Inference Providers 后端。

启动：
    set HF_TOKEN=hf_xxx
    python app.py
然后打开 http://127.0.0.1:5001

说明：2026-12 时，作业示例模型 XLabs-AI/flux-RealismLora 在 hf-inference
已不再支持，但在 Hugging Face Inference Providers 的 fal-ai 路由仍然可用；
因此后端通过 fal-ai 路由调用该模型（需要 Inference Providers credits 或 PRO）。
如果账号没有 credits（HTTP 402），后端会回退到 Hugging Face 上公开的
DamarJati/FLUX.1-RealismLora Space——它同样加载 XLabs-AI/flux-RealismLora，
运行在 HF ZeroGPU 免费额度上；结果会明确标注 provider=HF Space。

可选环境变量：
    HF_MODEL         指定模型，默认 XLabs-AI/flux-RealismLora
    HF_PROXY         本地 HTTP 代理，例如 http://127.0.0.1:7890
    HF_CA_BUNDLE     自定义 CA 证书路径
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

from flask import Flask, jsonify, render_template, request, send_from_directory

from hf_client import (
    ALLOWED_MODELS,
    DEFAULT_MODEL,
    FALLBACK_MODELS,
    HFError,
    call_hf,
)
from hf_space_client import call_hf_space

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

app = Flask(__name__, template_folder="templates", static_folder="static")


def _config() -> Dict[str, Any]:
    token = bool(os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN"))
    proxy = bool(os.environ.get("HF_PROXY") or os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY"))
    return {
        "defaultModel": os.environ.get("HF_MODEL") or DEFAULT_MODEL,
        "fallbackModels": FALLBACK_MODELS,
        "allowedModels": ALLOWED_MODELS,
        "tokenConfigured": token,
        "proxyConfigured": proxy,
    }


def _read_logs(limit: int = 20) -> List[Dict[str, Any]]:
    log_path = OUTPUT_DIR / "calls.jsonl"
    if not log_path.exists():
        return []
    records: List[Dict[str, Any]] = []
    try:
        with log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return records[-limit:][::-1]


@app.route("/")
def index() -> str:
    return render_template("index.html", config=_config())


@app.route("/api/health")
def health():
    return jsonify({"ok": True, **_config()})


@app.route("/api/logs")
def logs():
    limit = request.args.get("limit", default=10, type=int)
    limit = max(1, min(limit, 50))
    return jsonify({"ok": True, "logs": _read_logs(limit)})


@app.route("/api/generate", methods=["POST"])
def generate():
    data = request.get_json(silent=True) or {}
    prompt = str(data.get("prompt") or "").strip()
    model = str(data.get("model") or _config()["defaultModel"]).strip()
    if not prompt:
        return jsonify({"ok": False, "code": "empty_prompt", "message": "提示词不能为空"}), 400
    if len(prompt) > 2000:
        return jsonify({"ok": False, "code": "prompt_too_long", "message": "提示词过长（最多 2000 字符）"}), 400
    if model not in ALLOWED_MODELS and model != _config()["defaultModel"]:
        return jsonify({"ok": False, "code": "invalid_model", "message": "不支持的模型"}), 400
    try:
        result = call_hf(prompt, model=model, output_dir=str(OUTPUT_DIR))
        return jsonify(result)
    except HFError as error:
        # HF Inference Providers 没有 credits 时，使用 Hugging Face 上公开的
        # DamarJati/FLUX.1-RealismLora Space（同一 XLabs LoRA）作为免费回退。
        if error.code == "insufficient_credits" and model == DEFAULT_MODEL:
            try:
                result = call_hf_space(
                    prompt,
                    output_dir=str(OUTPUT_DIR),
                    request_id=error.request_id,
                    requested_model=model,
                    previous_error=error,
                )
                return jsonify(result)
            except HFError as fallback_error:
                return jsonify(fallback_error.to_dict()), 502
        payload = error.to_dict()
        status = 400 if error.code in ("missing_token", "invalid_token", "empty_prompt", "prompt_too_long") else 502
        return jsonify(payload), status
    except Exception as error:  # 避免把未处理的栈直接暴露给前端
        return jsonify({
            "ok": False,
            "code": "server_error",
            "message": f"后端异常：{type(error).__name__}: {error}",
        }), 500


@app.route("/outputs/<path:filename>")
def outputs(filename: str):
    return send_from_directory(OUTPUT_DIR, filename)


if __name__ == "__main__":
    cfg = _config()
    print("Flux Realism Studio")
    print("HF_TOKEN:", "configured" if cfg["tokenConfigured"] else "MISSING")
    print("HF_PROXY:", "configured" if cfg["proxyConfigured"] else "not set")
    print("Model:", cfg["defaultModel"])
    print("Open http://127.0.0.1:5001")
    app.run(host="127.0.0.1", port=5001, debug=False)
