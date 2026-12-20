# Flux Realism Studio

> 2026 秋软件工程课程第一次个人作业（补做）  
> 作者：越长智　学号：102402143  
> 课程：[H202601 软件工程与软件工程实践](https://edu.cnblogs.com/campus/fzu/2026-01SoftwareEngineeringandSoftwareEngineeringPractice)  
> 作业：[第一次个人作业](https://edu.cnblogs.com/campus/fzu/2026-01SoftwareEngineeringandSoftwareEngineeringPractice/homework/16716)

一个带前端的 Flux 真实感图像生成小应用：在浏览器里写提示词，由 Flask 服务端调用 Hugging Face Inference Providers（fal-ai 路由），把模型返回的真实图片显示在页面上，并把 provider、模型、端点、HTTP 状态、耗时和尝试记录完整展示出来。账号没有 Inference Providers credits 时，会自动回退到 Hugging Face 上公开的 DamarJati/FLUX.1-RealismLora Space（ZeroGPU 免费额度，同一 XLabs-AI/flux-RealismLora LoRA）。

## 界面与生成结果

> 说明：以下截图来自真实运行。最终图由 HF Space `DamarJati/FLUX.1-RealismLora`（同一 XLabs LoRA，base_model=FLUX.1-dev）生成；Inference Providers 的 fal-ai 路由真实返回了 HTTP 402，两条尝试记录都保留在日志中。实际调用记录见 `outputs/calls.jsonl` 和 `outputs/final_call.txt`。

![Flux Realism Studio 成功界面](docs/screenshots/01_studio.png)

![最终生成图像](outputs/final.png)

![API 调用记录](docs/screenshots/02_api_log.png)

`01_studio.png` 是从 `outputs/calls.jsonl` 的真实成功记录重新打开的界面；`02_api_log.png` 显示 `fal-ai` 402 和 `hf-space` 200 两条尝试记录。

## 1. 功能

- 浏览器前端：提示词输入、V1/V2/V3 三个提示词版本、模型选择、生成/复制/清空、结果大图、下载、本次会话缩略图；
- 服务端：Flask 接收 `/api/generate`，从环境变量读取 `HF_TOKEN`，优先通过 Hugging Face Inference Providers 的 fal-ai 路由调用 Flux；遇到 402 时自动回退到 Hugging Face 上公开的 DamarJati/FLUX.1-RealismLora Space（同一 XLabs LoRA）；
- 真实调用记录：每次调用记录模型、端点、HTTP 状态、耗时、返回字节数、尝试记录；失败时记录错误与尝试；最终调用保留了 `fal-ai` 402 和 `hf-space` 200 两条记录；
- 安全：Token 只存在于服务端环境变量，不写进页面、日志、响应或仓库；
- 可替换模型：优先使用作业指定的 `XLabs-AI/flux-RealismLora`；402 时走同一 LoRA 的 HF Space 回退，页面明确显示“提供方 = HF Space”和回退说明；
- 提示词设计：把“主体 → 环境 → 光线 → 镜头 → 真实感约束”的迭代过程直接放进 UI，三个版本都实际提交生成。

## 2. 环境

| 项目 | 说明 |
| --- | --- |
| 操作系统 | Windows 11 |
| Python | 3.12（本机通过 `.venv`） |
| Web 框架 | Flask 3.x |
| 模型服务 | Hugging Face Inference Providers（`fal-ai` 路由）+ HF Space 免费回退 |
| 作业指定模型 | `XLabs-AI/flux-RealismLora` |
| 备用模型 | `black-forest-labs/FLUX.1-dev`（Inference Providers 路径）；HF Space 使用同一 XLabs LoRA |
| 浏览器 | Google Chrome 159（Chromium）/ Microsoft Edge 159 |

> 2026-12 时，`XLabs-AI/flux-RealismLora` 在 `hf-inference` 已不再支持，但在 Hugging Face Inference Providers 的 `fal-ai` 路由仍然可用。后端因此改用 `fal-ai` 路由；需要账号具备 **Inference Providers credits** 或 **PRO** 订阅（没有额度时 HF 返回 402）。我的账号没有 credits，且没有境外支付条件，因此最终成图回退到 Hugging Face 上公开的 **DamarJati/FLUX.1-RealismLora Space**：它源码加载 `black-forest-labs/FLUX.1-dev` + `XLabs-AI/flux-RealismLora`，即同一个 LoRA，运行在 ZeroGPU 免费额度上。页面和日志会如实显示实际使用的 provider、模型和尝试过程。

## 3. 安装与运行

```powershell
cd flux_reality_demo
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

# 必填：Hugging Face Read Token
$env:HF_TOKEN = "hf_xxxxxxxxxxxxxxxxxxxxxxxx"

# 可选：如果本机需要代理才能访问 huggingface.co
$env:HF_PROXY = "http://127.0.0.1:7890"

python app.py
# 浏览器打开 http://127.0.0.1:5001
```

也可以在命令行直接调用，便于在没有浏览器时验证：

```powershell
$env:HF_TOKEN = "hf_xxx"
python scripts/call_flux.py --prompt "a candid photograph of a Chinese university student reading by a library window, 35mm lens, natural light, no text, no watermark" --model XLabs-AI/flux-RealismLora
```

生成结果保存到 `outputs/`，调用记录追加到 `outputs/calls.jsonl`。

## 4. 目录结构

```text
flux_reality_demo/
├── app.py                  # Flask 页面与 /api/generate、/api/logs
├── hf_client.py            # Hugging Face Inference Providers 调用、SSL/代理、日志
├── hf_space_client.py      # 402 时的 HF Space 免费回退（XLabs LoRA，Gradio queue API）
├── requirements.txt
├── .env.example
├── templates/
│   └── index.html          # Flux Realism Studio 页面
├── static/
│   ├── style.css           # 深色工作室主题
│   ├── app.js              # 提示词版本、生成、日志、历史、下载
│   └── favicon.svg
├── scripts/
│   ├── call_flux.py        # 命令行调用脚本（Inference Providers）
│   ├── generate_space_final.py  # 命令行调用 HF Space 回退（最终成图）
│   └── capture_final.py    # 启动 Flask 后真实调用并截图
├── outputs/                # 真实生成图片与 calls.jsonl
└── README.md
```

## 5. 后端调用逻辑

`hf_client.py` 通过 Hugging Face Inference Providers 的 `fal-ai` 路由调用模型，等价于 `huggingface_hub.InferenceClient(provider="fal-ai").text_to_image(...)`：

```text
POST https://router.huggingface.co/fal-ai/fal-ai/flux-lora
Authorization: Bearer $HF_TOKEN
Content-Type: application/json

{"prompt": "<prompt>", "loras": [{"path": "https://huggingface.co/XLabs-AI/flux-RealismLora/resolve/main/lora.safetensors", "scale": 1}]}
```

- provider 映射来自 Hugging Face Hub 的 `inferenceProviderMapping`：作业指定的 XLabs LoRA 对应 fal-ai 的 `fal-ai/flux-lora`；备用 `black-forest-labs/FLUX.1-dev` 对应 `fal-ai/flux/dev`；
- 401/403 提示 token/权限问题；402 明确提示“Inference Providers 没有可用额度，需要购买 pre-paid credits 或订阅 PRO”；
- 其他错误会记录并尝试备用模型；
- 返回 JSON 中的图片 URL 会被下载为二进制，既返回 `data:image/...;base64,...` 给前端立即显示，也保存到 `outputs/` 供下载和博客引用；
- 每个 provider、端点、HTTP 状态、耗时、错误片段都会写入 `attempts`，并显示在页面“调用记录”中；
- Token 不进入任何日志、JSON 响应或前端页面。

### 402 → HF Space 免费回退

`app.py` 在 `hf_client.call_hf` 返回 `insufficient_credits` 时调用 `hf_space_client.call_hf_space`：

- Space：`DamarJati/FLUX.1-RealismLora`，运行在 HF ZeroGPU 免费额度上；
- Space 源码：`base_model = black-forest-labs/FLUX.1-dev`、`lora_repo = XLabs-AI/flux-RealismLora`，即作业指定的同一个 LoRA；
- 调用协议：Gradio queue API（先 `/gradio_api/queue/join` 注册 session，再读取 `/gradio_api/queue/data` SSE）；没有使用 `/gradio_api/call` 那条在 ZeroGPU Space 上返回 `Session not found` 的 REST 路径；
- 结果返回 `provider: HF Space · DamarJati/FLUX.1-RealismLora`，`attempts` 同时保留 fal-ai 402 和 hf-space 200；
- 这不是官方 Inference Providers；README、页面和调用日志都明确区分。最终成图正是走这条回退路径。

### 为什么不用 `huggingface_hub`？

本机环境没有预装 `huggingface_hub`，而作业的重点是“真实调用模型 API + 前端交互”。`hf_client.py` 直接实现了与 Inference Providers 等价的 HTTP 请求，减少依赖，也便于把 provider、HTTP 状态、耗时和尝试过程展示出来。如果你更喜欢官方 SDK，把 `hf_client.call_hf` 替换成 `InferenceClient(provider="fal-ai", model=...).text_to_image(prompt)` 即可，接口行为一致。

## 6. 提示词设计

| 版本 | 提示词重点 | 修改目的 |
| --- | --- | --- |
| V1 | `a Chinese college student reading a book in a library` | 先确认模型对“学生在图书馆读书”的默认理解 |
| V2 | 加入 `campus library`、`by a window`、`late-afternoon daylight`、`wooden table`、`blurred bookshelves` | 给画面明确的空间、时间和光源，减少随机性 |
| V3 | 继续加入 `candid photograph`、`35mm lens`、`f/2.0`、`shallow depth of field`、`natural skin texture`、`documentary photography style`、`no text, no watermark, no logo` | 把“真实”落到可执行的摄影语言和排除项 |

每次生成都会把当前提示词、模型、实际端点、HTTP 状态、耗时和尝试记录写进 `outputs/calls.jsonl`。前端“调用记录”显示的就是这次真实响应的摘要和原始 JSON（已移除图片 base64）。

## 7. 安全与隐私

- `HF_TOKEN` 只从环境变量读取，不写入仓库、日志、页面或前端配置；
- `.env` 已加入 `.gitignore`；
- `.env.example` 只有占位符；
- 前端只拿到“Token 是否已配置”的布尔值，不拿到 token 本身；
- 图片生成结果和 API 调用日志放在本地 `outputs/`，是否提交到 GitHub 由作者决定；本仓库保留最终结果和调用记录以证明真实调用。

## 8. 已知限制

- Hugging Face 的模型可用性、推理提供方和配额会变化；如果指定 LoRA 不可用，会使用备用 Flux 模型并在页面/日志中注明；
- 我的账号没有 Inference Providers credits，也没有境外支付条件；最终成图是 HF Space 免费回退，不是官方 Inference Providers。日志完整保留了 fal-ai 402 和 hf-space 200，页面/README/总帖都如实说明；
- HF Space 的 ZeroGPU 免费额度可能排队或受限；回退路径依赖公开 Space，稳定性和可用性不由本项目控制；
- 本地 Flask 服务是单用户演示，没有登录、队列、并发控制；
- 图片生成可能需要几十秒，页面会显示加载状态；
- 如果 `huggingface.co` 在当前网络不可达，需要配置 `HF_PROXY` 或系统代理；
- 当前版本未实现多图批量生成、局部重绘、尺寸/步数参数调节。

## 9. 作业说明

- 这是 2026 秋软件工程第一次个人作业的补做：Hugging Face Flux 图像生成 + 前端交互；
- 博客会记录 API 调用成功记录、前端最终生成图像截图、提示词设计思路与修改过程、操作步骤和体验心得；
- 生成图片与 API 日志会在 `outputs/` 中保留，方便核对；
- 所有截图均来自真实运行，不使用合成或伪造结果。
