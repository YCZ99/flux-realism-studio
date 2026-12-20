"""用 DamarJati/FLUX.1-RealismLora Space 生成最终的 V3 图像（32 步，1024×1024）。

Space 源码：
    base_model = black-forest-labs/FLUX.1-dev
    lora_repo  = XLabs-AI/flux-RealismLora
即作业指定的同一个 XLabs Realism LoRA。Space 为 ZeroGPU 免费额度。
"""
import json
import os
import queue
import ssl
import threading
import time
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://damarjati-flux-1-realismlora.hf.space"
TOKEN = os.environ["HF_TOKEN"]
PROMPT = (
    "a candid photograph of a Chinese university student sitting by a window in a campus library, "
    "reading a paperback book, soft late-afternoon daylight coming through the window, slight dust in the air, "
    "natural skin texture, simple beige sweater, wooden table, blurred bookshelves in the background, "
    "35mm lens, f/2.0, shallow depth of field, realistic colors, documentary photography style, "
    "no text, no watermark, no logo"
)
DATA = [PROMPT, 3.2, 32, False, 42, 1024, 1024, 1.0]
SESSION = str(uuid.uuid4())
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)
CTX = ssl.create_default_context(cafile=str(ROOT.parent / "vendor" / "certifi" / "cacert.pem"))
OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({"https": "http://127.0.0.1:7890", "http": "http://127.0.0.1:7890"}),
    urllib.request.HTTPSHandler(context=CTX),
)
AUTH = {"User-Agent": "Mozilla/5.0", "Authorization": "Bearer " + TOKEN}
events = queue.Queue()
stop = threading.Event()


def sse_reader():
    url = BASE + "/gradio_api/queue/data?session_hash=" + SESSION
    print("SSE_OPEN", url, flush=True)
    try:
        req = urllib.request.Request(url, headers={**AUTH, "Accept": "text/event-stream"})
        with OPENER.open(req, timeout=900) as resp:
            print("SSE_STATUS", resp.status, resp.headers.get("Content-Type"), flush=True)
            for raw in resp:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line.startswith("data:"):
                    try:
                        events.put(json.loads(line.split(":", 1)[1].strip()))
                    except Exception:
                        pass
                if stop.is_set():
                    break
    except Exception as e:
        print("SSE_ERR", type(e).__name__, str(e)[:300], flush=True)


def heartbeat():
    url = BASE + "/gradio_api/heartbeat/" + SESSION
    while not stop.is_set():
        try:
            with OPENER.open(urllib.request.Request(url, headers={**AUTH, "Accept": "text/event-stream"}), timeout=60) as r:
                for raw in r:
                    if stop.is_set():
                        return
        except Exception:
            if stop.is_set():
                return
        time.sleep(1)


start = time.time()
req = urllib.request.Request(
    BASE + "/gradio_api/queue/join",
    data=json.dumps({"data": DATA, "fn_index": 1, "session_hash": SESSION}).encode("utf-8"),
    headers={**AUTH, "Content-Type": "application/json"},
    method="POST",
)
with OPENER.open(req, timeout=120) as resp:
    join_body = resp.read().decode("utf-8", "replace")
print("JOIN", join_body[:300], flush=True)
event_id = json.loads(join_body).get("event_id")
# 按 gradio_client 的顺序：先 join 注册 session，再打开 SSE 数据流
threading.Thread(target=sse_reader, daemon=True).start()
time.sleep(0.5)
threading.Thread(target=heartbeat, daemon=True).start()
final = None
while time.time() - start < 900:
    try:
        msg = events.get(timeout=10)
    except queue.Empty:
        print("WAITING", round(time.time() - start), flush=True)
        continue
    mtype = msg.get("msg")
    if mtype in ("estimation", "process_starts", "progress", "heartbeat"):
        print("MSG", mtype, json.dumps(msg, ensure_ascii=False)[:300], flush=True)
        continue
    print("MSG", mtype, json.dumps(msg, ensure_ascii=False)[:1000], flush=True)
    if mtype == "process_completed":
        final = msg
        break
    if mtype == "error":
        break
stop.set()
print("ELAPSED", round(time.time() - start, 1), flush=True)
(OUT / "space_final_call.json").write_text(json.dumps({
    "space": "DamarJati/FLUX.1-RealismLora",
    "base_model": "black-forest-labs/FLUX.1-dev",
    "lora_repo": "XLabs-AI/flux-RealismLora",
    "session_hash": SESSION,
    "event_id": event_id,
    "inputs": DATA,
    "final": final,
}, ensure_ascii=False, indent=2), encoding="utf-8")
if not final:
    print("NO_FINAL", flush=True)
    raise SystemExit(2)
output = final.get("output") or {}
if not output.get("success"):
    print("SPACE_FAILED", json.dumps(output, ensure_ascii=False)[:1000], flush=True)
    raise SystemExit(3)
data = output.get("data") or []
print("OUTPUT_DATA", str(data)[:1200], flush=True)
image = data[0] if data else None
url = None
if isinstance(image, dict):
    url = image.get("url") or image.get("path")
elif isinstance(image, str):
    url = image
print("IMAGE_URL", str(url)[:500], flush=True)
if not url:
    raise SystemExit(4)
if not str(url).startswith("http"):
    url = BASE + "/gradio_api/file=" + str(url)
req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Authorization": "Bearer " + TOKEN})
with OPENER.open(req, timeout=180) as resp:
    data_bytes = resp.read()
    print("IMAGE_STATUS", resp.status, resp.headers.get("Content-Type"), len(data_bytes), flush=True)
path = OUT / "final.png"
path.write_bytes(data_bytes)
print("SAVED", str(path), flush=True)
