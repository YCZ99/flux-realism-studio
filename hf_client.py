"""Hugging Face Inference Providers 调用封装（仅使用 Python 标准库）。

为什么直接走 HTTP：
- 本课程的运行环境没有预装 huggingface_hub；
- 2026-12 时，作业示例模型 XLabs-AI/flux-RealismLora 在 hf-inference
  已不再支持；它仍然通过 Hugging Face Inference Providers 的 fal-ai 路由提供；
- fal-ai 的 text-to-image 路由与 hf-inference 不同：
  向 `https://router.huggingface.co/fal-ai/{providerModelId}` 发送
  `{"prompt": prompt, "loras": [...]}`，返回 JSON 中的图片 URL；
- 直接调用便于把 provider、模型、HTTP 状态、耗时和尝试记录完整展示在前端。

安全约定：
- token 只从环境变量 HF_TOKEN 读取，不写入任何响应、日志或前端页面；
- 日志只记录模型、端点、状态、耗时、字节数和错误片段。
"""

from __future__ import annotations

import base64
import json
import os
import ssl
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_MODEL = "XLabs-AI/flux-RealismLora"
FALLBACK_MODELS = ["black-forest-labs/FLUX.1-dev"]
ALLOWED_MODELS = [DEFAULT_MODEL] + FALLBACK_MODELS
LIVE_PROVIDERS = {
    "XLabs-AI/flux-RealismLora": {
        "provider": "fal-ai",
        "provider_id": "fal-ai/flux-lora",
        "adapter_weights_path": "lora.safetensors",
    },
    "black-forest-labs/FLUX.1-dev": {
        "provider": "fal-ai",
        "provider_id": "fal-ai/flux/dev",
    },
}
ENDPOINTS = [
    "https://router.huggingface.co/hf-inference/models/{model}",
    "https://api-inference.huggingface.co/models/{model}",
]
DEFAULT_TIMEOUT = 180


class HFError(Exception):
    """调用失败时抛出，带可展示给前端的结构化信息。"""

    def __init__(self, code: str, message: str, *, status: Optional[int] = None,
                 attempts: Optional[List[Dict[str, Any]]] = None,
                 elapsed_ms: int = 0, request_id: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.attempts = attempts or []
        self.elapsed_ms = elapsed_ms
        self.request_id = request_id

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "message": self.message,
            "status": self.status,
            "attempts": self.attempts,
            "elapsedMs": self.elapsed_ms,
            "requestId": self.request_id,
        }


def _ssl_context() -> ssl.SSLContext:
    """优先使用 certifi / 显式 CA 文件，解决 Windows 上 Python 找不到根证书的问题。"""
    ca_bundle = os.environ.get("HF_CA_BUNDLE") or os.environ.get("SSL_CERT_FILE")
    if not ca_bundle:
        try:
            import certifi  # type: ignore

            ca_bundle = certifi.where()
        except Exception:
            ca_bundle = None
    if ca_bundle and os.path.exists(ca_bundle):
        return ssl.create_default_context(cafile=ca_bundle)
    return ssl.create_default_context()


def _build_opener(proxy: Optional[str]) -> urllib.request.OpenerDirector:
    context = _ssl_context()
    handlers: List[Any] = [urllib.request.HTTPSHandler(context=context)]
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener(*handlers)


def _truncate(text: str, limit: int = 600) -> str:
    text = str(text or "").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _image_type(data: bytes, content_type: str) -> str:
    """部分网关会返回 application/octet-stream，这里用文件头兜底识别图片。"""
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype.startswith("image/"):
        return ctype
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _save_image(data: bytes, content_type: str, output_dir: Optional[Path],
                request_id: str) -> Optional[str]:
    if output_dir is None:
        return None
    output_dir.mkdir(parents=True, exist_ok=True)
    extension = {
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        "image/webp": "webp",
    }.get(content_type.split(";")[0].strip().lower(), "png")
    filename = f"flux_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{request_id[-8:]}.{extension}"
    path = output_dir / filename
    path.write_bytes(data)
    return filename


def append_log(output_dir: Optional[Path], record: Dict[str, Any]) -> None:
    if output_dir is None:
        return
    output_dir.mkdir(parents=True, exist_ok=True)
    log_path = output_dir / "calls.jsonl"
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _attempt_record(model: str, endpoint: str, status: Optional[int], elapsed_ms: int,
                    error: str = "", bytes_count: int = 0, provider: str = "") -> Dict[str, Any]:
    record = {
        "model": model,
        "endpoint": endpoint,
        "status": status,
        "elapsedMs": elapsed_ms,
        "error": _truncate(error, 300),
        "bytes": bytes_count,
    }
    if provider:
        record["provider"] = provider
    return record


def _provider_url(info: Dict[str, Any]) -> str:
    return f"https://router.huggingface.co/{info['provider']}/{info['provider_id']}"


def _provider_payload(prompt: str, model: str, info: Dict[str, Any]) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"prompt": prompt}
    adapter = info.get("adapter_weights_path")
    if adapter:
        payload["loras"] = [{
            "path": f"https://huggingface.co/{model}/resolve/main/{adapter}",
            "scale": 1,
        }]
    return payload


def _extract_image_source(payload: Any) -> Dict[str, str]:
    """从 fal-ai 风格的 JSON 中取出图片 URL 或 base64。"""
    if not isinstance(payload, dict):
        return {}
    images = payload.get("images")
    if isinstance(images, list) and images:
        first = images[0]
        if isinstance(first, dict):
            if first.get("url"):
                return {"url": str(first["url"])}
            if first.get("b64_json"):
                return {"b64": str(first["b64_json"])}
        elif isinstance(first, str):
            if first.startswith("http"):
                return {"url": first}
            return {"b64": first}
    for key in ("url", "image_url"):
        if payload.get(key):
            return {"url": str(payload[key])}
    if payload.get("b64_json"):
        return {"b64": str(payload["b64_json"])}
    return {}


def _download_image(url: str, opener: urllib.request.OpenerDirector, timeout: int) -> tuple[bytes, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "guiwu-flux-realism-demo/1.0", "Accept": "image/*"})
    with opener.open(request, timeout=timeout) as response:
        data = response.read()
        content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    image_type = _image_type(data, content_type)
    return data, (image_type or content_type)


def _call_provider(*, model: str, info: Dict[str, Any], prompt: str, token: str,
                   opener: urllib.request.OpenerDirector, timeout: int,
                   output_path: Optional[Path], request_id: str,
                   attempts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """通过 Hugging Face Inference Providers 的 fal-ai 路由生成图片。

    非致命失败返回 None（父函数会记录并尝试下一个模型）；
    401/403（鉴权）和 402（额度）抛带尝试记录的 HFError。
    """
    url = _provider_url(info)
    payload = _provider_payload(prompt, model, info)
    provider = info["provider"]
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json, image/png",
            "User-Agent": "guiwu-flux-realism-demo/1.0",
        },
    )
    started = time.perf_counter()
    try:
        with opener.open(request, timeout=timeout) as response:
            data = response.read()
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    except urllib.error.HTTPError as error:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        try:
            body = error.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        attempts.append(_attempt_record(model, url, error.code, elapsed_ms,
                                        error=_truncate(body), provider=provider))
        if error.code in (401, 403):
            raise HFError(
                "auth_error",
                f"Hugging Face Inference Providers 鉴权失败（HTTP {error.code}）。请检查 HF_TOKEN 是否有效、是否具备 Inference Providers 权限。",
                status=error.code, attempts=attempts, elapsed_ms=elapsed_ms, request_id=request_id,
            ) from error
        if error.code == 402:
            raise HFError(
                "insufficient_credits",
                "Hugging Face Inference Providers 没有可用额度（HTTP 402）。请在 Hugging Face Billing / Inference Providers 购买 pre-paid credits 或订阅 PRO；Token 本身有效。",
                status=402, attempts=attempts, elapsed_ms=elapsed_ms, request_id=request_id,
            ) from error
        return None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        attempts.append(_attempt_record(model, url, None, elapsed_ms,
                                        error=f"网络错误：{error}", provider=provider))
        return None

    image_data: Optional[bytes] = None
    image_type = _image_type(data, content_type)
    if image_type:
        image_data = data
    else:
        try:
            parsed = json.loads(data.decode("utf-8", "replace"))
        except Exception:
            parsed = None
        source = _extract_image_source(parsed)
        if source.get("b64"):
            try:
                image_data = base64.b64decode(source["b64"])
                image_type = _image_type(image_data, "")
            except Exception:
                image_data = None
        elif source.get("url"):
            try:
                image_data, image_type = _download_image(source["url"], opener, timeout)
            except Exception as error:
                attempts.append(_attempt_record(model, url, 200, elapsed_ms,
                                                error=f"图片下载失败：{error}", provider=provider))
                return None
        if not image_data:
            text = data.decode("utf-8", "replace")
            attempts.append(_attempt_record(model, url, 200, elapsed_ms,
                                            error=f"响应中没有图片：{_truncate(text)}", provider=provider))
            return None
    if not image_type:
        attempts.append(_attempt_record(model, url, 200, elapsed_ms,
                                        error="无法识别返回的图片类型", provider=provider))
        return None
    total_ms = int((time.perf_counter() - started) * 1000)
    attempts.append(_attempt_record(model, url, 200, total_ms, bytes_count=len(image_data), provider=provider))
    filename = _save_image(image_data, image_type, output_path, request_id)
    image_url = f"/outputs/{filename}" if filename else None
    return {
        "ok": True,
        "requestId": request_id,
        "timestamp": _now_iso(),
        "prompt": prompt,
        "modelRequested": model,
        "modelUsed": model,
        "provider": provider,
        "providerModelId": info.get("provider_id"),
        "fallback": False,
        "endpoint": url,
        "status": 200,
        "elapsedMs": total_ms,
        "imageBytes": len(image_data),
        "contentType": image_type,
        "imageUrl": image_url,
        "imageDataUrl": f"data:{image_type};base64,{base64.b64encode(image_data).decode('ascii')}",
        "attempts": attempts,
        "proxyUsed": True,
    }


def call_hf(prompt: str, *, model: Optional[str] = None, token: Optional[str] = None,
            proxy: Optional[str] = None, timeout: int = DEFAULT_TIMEOUT,
            output_dir: Optional[str] = None, request_id: Optional[str] = None) -> Dict[str, Any]:
    """调用 Flux 模型生成图片。

    返回成功结果字典；失败时抛出 HFError。会按“指定模型 -> 备用模型 ×
    新路由/旧端点”的顺序尝试，并把每一次尝试写入 attempts。
    """
    prompt = str(prompt or "").strip()
    if not prompt:
        raise HFError("empty_prompt", "提示词不能为空")
    if len(prompt) > 2000:
        raise HFError("prompt_too_long", "提示词过长（最多 2000 字符）")

    token = token or os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if not token:
        raise HFError(
            "missing_token",
            "未配置 HF_TOKEN。请先在 Hugging Face 创建 Read Token，并在启动前设置环境变量 HF_TOKEN。",
            request_id=request_id,
        )
    token = token.strip()
    if not token.startswith("hf_"):
        raise HFError("invalid_token", "HF_TOKEN 看起来不是有效的 Hugging Face token（应以 hf_ 开头）。")

    requested_model = (model or os.environ.get("HF_MODEL") or DEFAULT_MODEL).strip()
    models: List[str] = [requested_model]
    for fallback in FALLBACK_MODELS:
        if fallback not in models:
            models.append(fallback)

    request_id = request_id or ("req_" + uuid.uuid4().hex[:12])
    output_path = Path(output_dir) if output_dir else None
    proxy = proxy or os.environ.get("HF_PROXY") or os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
    opener = _build_opener(proxy)
    attempts: List[Dict[str, Any]] = []
    start_all = time.perf_counter()
    last_error = ""

    for current_model in models:
        provider_info = LIVE_PROVIDERS.get(current_model)
        if provider_info:
            provider_result = _call_provider(
                model=current_model,
                info=provider_info,
                prompt=prompt,
                token=token,
                opener=opener,
                timeout=timeout,
                output_path=output_path,
                request_id=request_id,
                attempts=attempts,
            )
            if provider_result is not None:
                provider_result["modelRequested"] = requested_model
                provider_result["fallback"] = current_model != requested_model
                provider_result["proxyUsed"] = bool(proxy)
                append_log(output_path, {k: v for k, v in provider_result.items() if k != "imageDataUrl"})
                return provider_result
            continue
        for template in ENDPOINTS:
            url = template.format(model=current_model)
            payload = json.dumps({"inputs": prompt}).encode("utf-8")
            request = urllib.request.Request(
                url,
                data=payload,
                method="POST",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "Accept": "image/png",
                    "User-Agent": "guiwu-flux-realism-demo/1.0",
                },
            )
            started = time.perf_counter()
            try:
                with opener.open(request, timeout=timeout) as response:
                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    data = response.read()
                    image_type = _image_type(data, content_type)
                    if image_type:
                        attempts.append(_attempt_record(current_model, url, response.status, elapsed_ms,
                                                        bytes_count=len(data)))
                        filename = _save_image(data, image_type, output_path, request_id)
                        image_url = f"/outputs/{filename}" if filename else None
                        result = {
                            "ok": True,
                            "requestId": request_id,
                            "timestamp": _now_iso(),
                            "prompt": prompt,
                            "modelRequested": requested_model,
                            "modelUsed": current_model,
                            "fallback": current_model != requested_model,
                            "endpoint": url,
                            "status": response.status,
                            "elapsedMs": elapsed_ms,
                            "imageBytes": len(data),
                            "contentType": image_type,
                            "imageUrl": image_url,
                            "imageDataUrl": f"data:{image_type};base64,{base64.b64encode(data).decode('ascii')}",
                            "attempts": attempts,
                            "proxyUsed": bool(proxy),
                        }
                        append_log(output_path, {k: v for k, v in result.items() if k != "imageDataUrl"})
                        return result
                    # 200 但不是图片：多半是 JSON 错误或队列信息
                    text = data.decode("utf-8", "replace")
                    last_error = f"响应不是图片（Content-Type={content_type or 'unknown'}）：{_truncate(text)}"
                    attempts.append(_attempt_record(current_model, url, response.status, elapsed_ms,
                                                    error=last_error))
            except urllib.error.HTTPError as error:
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                body = ""
                try:
                    body = error.read().decode("utf-8", "replace")
                except Exception:
                    body = ""
                last_error = f"HTTP {error.code}: {_truncate(body)}"
                attempts.append(_attempt_record(current_model, url, error.code, elapsed_ms, error=last_error))
                # token 无效时不需要再试其他端点/模型
                if error.code in (401, 403):
                    raise HFError(
                        "auth_error",
                        f"Hugging Face 鉴权失败（HTTP {error.code}）。请检查 HF_TOKEN 是否有效、是否具备 Inference 权限。",
                        status=error.code,
                        attempts=attempts,
                        elapsed_ms=int((time.perf_counter() - start_all) * 1000),
                        request_id=request_id,
                    )
                # 503 模型加载中：等一下再试同一个端点一次
                if error.code == 503 and "loading" in body.lower():
                    wait_seconds = 5
                    try:
                        parsed = json.loads(body)
                        wait_seconds = min(int(float(parsed.get("estimated_time", 5))), 15)
                    except Exception:
                        pass
                    time.sleep(max(1, wait_seconds))
                    c_started = time.perf_counter()
                    try:
                        with opener.open(request, timeout=timeout) as retry_response:
                            c_elapsed = int((time.perf_counter() - c_started) * 1000)
                            c_type = (retry_response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                            c_data = retry_response.read()
                            c_image_type = _image_type(c_data, c_type)
                            if c_image_type:
                                attempts.append(_attempt_record(current_model, url, retry_response.status,
                                                                c_elapsed, bytes_count=len(c_data)))
                                filename = _save_image(c_data, c_image_type, output_path, request_id)
                                image_url = f"/outputs/{filename}" if filename else None
                                result = {
                                    "ok": True,
                                    "requestId": request_id,
                                    "timestamp": _now_iso(),
                                    "prompt": prompt,
                                    "modelRequested": requested_model,
                                    "modelUsed": current_model,
                                    "fallback": current_model != requested_model,
                                    "endpoint": url,
                                    "status": retry_response.status,
                                    "elapsedMs": c_elapsed,
                                    "imageBytes": len(c_data),
                                    "contentType": c_image_type,
                                    "imageUrl": image_url,
                                    "imageDataUrl": f"data:{c_image_type};base64,{base64.b64encode(c_data).decode('ascii')}",
                                    "attempts": attempts,
                                    "proxyUsed": bool(proxy),
                                }
                                append_log(output_path, {k: v for k, v in result.items() if k != "imageDataUrl"})
                                return result
                            attempts.append(_attempt_record(current_model, url, retry_response.status,
                                                            c_elapsed, error="重试响应不是图片"))
                    except urllib.error.HTTPError as retry_error:
                        c_elapsed = int((time.perf_counter() - c_started) * 1000)
                        try:
                            retry_body = retry_error.read().decode("utf-8", "replace")
                        except Exception:
                            retry_body = ""
                        attempts.append(_attempt_record(current_model, url, retry_error.code, c_elapsed,
                                                        error=_truncate(retry_body)))
                    except Exception as retry_error:
                        attempts.append(_attempt_record(current_model, url, None,
                                                        int((time.perf_counter() - c_started) * 1000),
                                                        error=str(retry_error)))
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                last_error = f"网络错误：{error}"
                attempts.append(_attempt_record(current_model, url, None, elapsed_ms, error=last_error))

    total_elapsed = int((time.perf_counter() - start_all) * 1000)
    message = "所有 Hugging Face 端点和模型都没有返回图片。"
    if attempts:
        message += f" 最后一次错误：{attempts[-1]['error'] or last_error}"
    raise HFError(
        "all_attempts_failed",
        message,
        status=attempts[-1]["status"] if attempts else None,
        attempts=attempts,
        elapsed_ms=total_elapsed,
        request_id=request_id,
    )
