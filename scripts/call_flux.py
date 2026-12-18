"""命令行调用 Hugging Face Flux 模型，便于在没有浏览器时验证 API。

用法：
    set HF_TOKEN=hf_xxx
    set HF_PROXY=http://127.0.0.1:7890
    python scripts/call_flux.py --prompt "..." --model XLabs-AI/flux-RealismLora

生成结果会保存到 outputs/，并在 outputs/calls.jsonl 追加一条真实调用记录。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hf_client import DEFAULT_MODEL, HFError, call_hf  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="调用 Hugging Face Flux 模型生成图片")
    parser.add_argument("--prompt", required=True, help="提示词")
    parser.add_argument("--model", default=os.environ.get("HF_MODEL") or DEFAULT_MODEL, help="模型 ID")
    parser.add_argument("--proxy", default=os.environ.get("HF_PROXY") or "", help="HTTP 代理，例如 http://127.0.0.1:7890")
    parser.add_argument("--timeout", type=int, default=180, help="超时秒数")
    args = parser.parse_args()
    try:
        result = call_hf(
            args.prompt,
            model=args.model,
            proxy=args.proxy or None,
            timeout=args.timeout,
            output_dir=str(ROOT / "outputs"),
        )
        summary = {key: value for key, value in result.items() if key != "imageDataUrl"}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        print("IMAGE_SAVED:", ROOT / "outputs" / Path(result.get("imageUrl", "")).name)
        return 0
    except HFError as error:
        print(json.dumps(error.to_dict(), ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
