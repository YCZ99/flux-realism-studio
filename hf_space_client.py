"""Hugging Face 公开 Space 免费回退路径。

作业指定模型 XLabs-AI/flux-RealismLora 在 Hugging Face Inference Providers
需要 credits；如果账号没有额度，会返回 HTTP 402。这个模块在 402 时改调用
Hugging Face 上公开的 DamarJati/FLUX.1-RealismLora Space：

    base_model = black-forest-labs/FLUX.1-dev
    lora_repo  = XLabs-AI/flux-RealismLora

即同一个 XLabs Realism LoRA，运行在 HF ZeroGPU 的免费额度上。返回结果和
调用记录会明确标注 provider=HF Space，不伪装成 Inference Providers 成功。
"""
from __future__ import annotations

import base64
import io
import os
import queue
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image

from hf_client import (
    HFError,
    _attempt_record,
    _build_opener,
    _now_iso,
    _save_image,
    append_log,
)

SPACE_BASE = "https://damarjati-flux-1-realismlora.hf.space"
SPACE_ID = "DamarJati/FLUX.1-RealismLora"
SPACE_BASE_MODEL = "black-forest-labs/FLUX.1-dev"
SPACE_LORA_REPO = "XLabs-AI/flux-RealismLora"
SPACE_ENDPOINT = SPACE_BASE + "/gradio_api/queue/join"
SPACE_FN_INDEX = 1  # config.dependencies 中 api_name=run_lora 的 id
DEFAULT_STEPS = 32
DEFAULT_CFG_SCALE = 3.2
DEFAULT_SEED = 42
DEFAULT_SIZE = 1024


def _join_and_wait(*, opener, token: str, prompt: str, timeout: int,
                   cfg_scale: float, steps: int, seed: int, width: int,
                   height: int, lora_scale: float) -> Dict[str, Any]:
    session_hash = str(uuid.uuid4())
    data = [prompt, cfg_scale, steps, False, seed, width, height, lora_scale]
    headers = {
        "User-Agent": "guiwu-flux-realism-demo/1.0",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    join_req = urllib.request.Request(
        SPACE_ENDPOINT,
        data=__import__("json").dumps({"data": data, "fn_index": SPACE_FN_INDEX, "session_hash": session_hash}).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    start = time.time()
    with opener.open(join_req, timeout=120) as response:
        join_body = response.read().decode("utf-8", "replace")
    event_id = __import__("json").loads(join_body).get("event_id")
    if not event_id:
        raise HFError("space_join_failed", f"HF Space 未返回 event_id：{join_body[:300]}")

    events: "queue.Queue[Dict[str, Any]]" = queue.Queue()
    stop = threading.Event()

    def sse_reader() -> None:
        url = SPACE_BASE + "/gradio_api/queue/data?session_hash=" + session_hash
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "guiwu-flux-realism-demo/1.0",
                    "Authorization": f"Bearer {token}",
                    "Accept": "text/event-stream",
                },
            )
            with opener.open(req, timeout=timeout + 120) as response:
                for raw in response:
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if line.startswith("data:"):
                        try:
                            events.put(__import__("json").loads(line.split(":", 1)[1].strip()))
                        except Exception:
                            pass
                    if stop.is_set():
                        break
        except Exception as exc:
            events.put({"msg": "sse_error", "message": f"{type(exc).__name__}: {exc}"})

    def heartbeat() -> None:
        url = SPACE_BASE + "/gradio_api/heartbeat/" + session_hash
        while not stop.is_set():
            try:
                with opener.open(
                    urllib.request.Request(
                        url,
                        headers={
                            "User-Agent": "guiwu-flux-realism-demo/1.0",
                            "Authorization": f"Bearer {token}",
                            "Accept": "text/event-stream",
                        },
                    ),
                    timeout=60,
                ) as response:
                    for _raw in response:
                        if stop.is_set():
                            return
            except Exception:
                if stop.is_set():
                    return
            time.sleep(1)

    # 按 gradio_client 的顺序：先 join 注册 session，再打开 SSE 数据流
    threading.Thread(target=sse_reader, daemon=True).start()
    threading.Thread(target=heartbeat, daemon=True).start()
    final: Optional[Dict[str, Any]] = None
    try:
        deadline = start + timeout
        while time.time() < deadline:
            try:
                message = events.get(timeout=10)
            except queue.Empty:
                continue
            msg_type = message.get("msg")
            if msg_type in ("estimation", "process_starts", "progress", "heartbeat"):
                continue
            if msg_type in ("process_generating", "process_completed"):
                if msg_type == "process_completed":
                    final = message
                    break
                continue
            if msg_type in ("unexpected_error", "error", "sse_error"):
                detail = message.get("message") or str(message)
                raise HFError("space_error", f"HF Space 返回错误：{detail[:500]}")
            # 其他消息忽略
        if final is None:
            raise HFError("space_timeout", f"HF Space 在 {timeout} 秒内没有返回最终结果。")
        return {"session_hash": session_hash, "event_id": event_id, "final": final, "data": data}
    finally:
        stop.set()


def call_hf_space(prompt: str, *, output_dir: Optional[str] = None, proxy: Optional[str] = None,
                  token: Optional[str] = None, timeout: int = 600,
                  request_id: Optional[str] = None, requested_model: str = SPACE_LORA_REPO,
                  previous_error: Optional[HFError] = None, if_previous_error: bool = True) -> Dict[str, Any]:
    """通过 HF Space 运行 XLabs-AI/flux-RealismLora，返回与 call_hf 兼容的结果。"""
    token = token or os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if not token:
        raise HFError("missing_token", "缺少 HF_TOKEN，无法调用 Hugging Face Space 回退。")
    proxy = proxy or os.environ.get("HF_PROXY") or os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
    opener = _build_opener(proxy)
    request_id = request_id or ("req_" + uuid.uuid4().hex[:12])
    start = time.perf_counter()
    try:
        payload = _join_and_wait(
            opener=opener, token=token, prompt=prompt, timeout=timeout,
            cfg_scale=DEFAULT_CFG_SCALE, steps=DEFAULT_STEPS, seed=DEFAULT_SEED,
            width=DEFAULT_SIZE, height=DEFAULT_SIZE, lora_scale=1.0,
        )
        final = payload["final"]
        if not final.get("success"):
            raise HFError("space_failed", f"HF Space 生成失败：{str(final.get('output'))[:500]}")
        output_data = (final.get("output") or {}).get("data") or []
        if not output_data or not isinstance(output_data[0], dict):
            raise HFError("space_no_image", f"HF Space 没有返回图片：{str(final)[:500]}")
        image_info = output_data[0]
        image_url = image_info.get("url") or image_info.get("path")
        if not image_url:
            raise HFError("space_no_image", "HF Space 返回的图片没有 URL。")
        if not str(image_url).startswith("http"):
            image_url = SPACE_BASE + "/gradio_api/file=" + str(image_url)
        image_req = urllib.request.Request(image_url, headers={
            "User-Agent": "guiwu-flux-realism-demo/1.0",
            "Authorization": f"Bearer {token}",
        })
        with opener.open(image_req, timeout=180) as response:
            raw_image = response.read()
        # Space 输出 webp；转成 PNG，前端和截图脚本都使用 PNG。
        with Image.open(io.BytesIO(raw_image)) as im:
            png_buffer = io.BytesIO()
            im.convert("RGB").save(png_buffer, format="PNG")
        png_bytes = png_buffer.getvalue()
        output_path = Path(output_dir) if output_dir else None
        filename = _save_image(png_bytes, "image/png", output_path, request_id)
        image_data_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        attempts: List[Dict[str, Any]] = []
        prev_elapsed = 0
        if previous_error is not None:
            attempts.extend(previous_error.attempts)
            prev_elapsed = previous_error.elapsed_ms or 0
        attempts.append(_attempt_record(
            SPACE_LORA_REPO, SPACE_ENDPOINT, 200, elapsed_ms, error="",
            bytes_count=len(png_bytes), provider="hf-space",
        ))
        result: Dict[str, Any] = {
            "ok": True,
            "requestId": request_id,
            "timestamp": _now_iso(),
            "prompt": prompt,
            "modelRequested": requested_model,
            "modelUsed": SPACE_LORA_REPO,
            "fallback": True,
            "fallbackNote": "Inference Providers 402 → 同一 XLabs LoRA 的 HF Space（DamarJati/FLUX.1-RealismLora）",
            "provider": "HF Space · DamarJati/FLUX.1-RealismLora",
            "endpoint": SPACE_ENDPOINT,
            "status": 200,
            "elapsedMs": prev_elapsed + elapsed_ms,
            "imageDataUrl": image_data_url,
            "imageUrl": f"/outputs/{filename}" if filename else None,
            "imageBytes": len(png_bytes),
            "attempts": attempts,
            "proxyUsed": bool(proxy),
            "seed": DEFAULT_SEED,
            "width": DEFAULT_SIZE,
            "height": DEFAULT_SIZE,
            "steps": DEFAULT_STEPS,
            "cfgScale": DEFAULT_CFG_SCALE,
            "loraScale": 1.0,
            "baseModel": SPACE_BASE_MODEL,
            "loraRepo": SPACE_LORA_REPO,
            "space": {
                "id": SPACE_ID,
                "baseModel": SPACE_BASE_MODEL,
                "loraRepo": SPACE_LORA_REPO,
                "sessionHash": payload["session_hash"],
                "eventId": payload["event_id"],
                "seed": DEFAULT_SEED,
                "width": DEFAULT_SIZE,
                "height": DEFAULT_SIZE,
                "steps": DEFAULT_STEPS,
                "cfgScale": DEFAULT_CFG_SCALE,
                "loraScale": 1.0,
            },
        }
        append_log(output_path, {k: v for k, v in result.items() if k != "imageDataUrl"})
        return result
    except HFError:
        raise
    except Exception as exc:
        attempts = []
        if previous_error is not None:
            attempts.extend(previous_error.attempts)
        raise HFError(
            "space_fallback_failed",
            f"HF Space 回退失败：{type(exc).__name__}: {exc}",
            status=502,
            attempts=attempts,
            elapsed_ms=int((time.perf_counter() - start) * 1000),
            request_id=request_id,
        ) from exc
