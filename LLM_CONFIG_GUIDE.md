# YouDub-webui LLM 配置指南

## 概述

YouDub-webui 已经支持多种 LLM API 和本地部署模型！通过配置环境变量，您可以使用任何兼容 OpenAI API 格式的服务。

## 配置方法

1. 复制下面的配置模板
2. 创建 `.env` 文件（在项目根目录）
3. 根据您的需求选择一种配置，取消注释并填入相应的值

## 配置模板

### 1. OpenAI 官方 API
```bash
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
MODEL_NAME=gpt-4
OPENAI_API_BASE=https://api.openai.com/v1
```

### 2. Azure OpenAI
```bash
OPENAI_API_KEY=your-azure-api-key
MODEL_NAME=gpt-4
OPENAI_API_BASE=https://your-resource.openai.azure.com/openai/deployments/your-deployment-name
```

### 3. 国内大模型 API

#### 阿里云通义千问
```bash
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
MODEL_NAME=qwen-turbo
OPENAI_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
```

#### 智谱 AI (ChatGLM)
```bash
OPENAI_API_KEY=your-zhipu-api-key
MODEL_NAME=glm-4
OPENAI_API_BASE=https://open.bigmodel.cn/api/paas/v4
```

#### 月之暗面 Kimi
```bash
OPENAI_API_KEY=your-moonshot-api-key
MODEL_NAME=moonshot-v1-8k
OPENAI_API_BASE=https://api.moonshot.cn/v1
```

#### 深度求索 DeepSeek
```bash
OPENAI_API_KEY=your-deepseek-api-key
MODEL_NAME=deepseek-chat
OPENAI_API_BASE=https://api.deepseek.com/v1
```

### 4. 本地部署模型（推荐方案）

#### 方案 A: Ollama（最简单，推荐新手）

**安装步骤：**
```bash
# 1. 下载并安装 Ollama
# macOS/Linux
curl -fsSL https://ollama.com/install.sh | sh

# Windows: 访问 https://ollama.com/download

# 2. 启动 Ollama
ollama serve

# 3. 下载模型（推荐中文模型）
ollama pull qwen2:7b        # 7B 参数，性能较好
ollama pull qwen2:14b       # 14B 参数，效果更好
ollama pull deepseek-coder  # 适合技术内容
```

**配置：**
```bash
OPENAI_API_KEY=ollama
MODEL_NAME=qwen2:7b
OPENAI_API_BASE=http://localhost:11434/v1
```

**优点：**
- 安装简单，一键启动
- 支持多种开源模型
- 自动管理模型下载和更新
- 资源占用合理

#### 方案 B: vLLM（高性能，推荐有 GPU）

**安装步骤：**
```bash
# 1. 安装 vLLM
pip install vllm

# 2. 启动 vLLM 服务（以 Qwen2-7B 为例）
python -m vllm.entrypoints.openai.api_server \
  --model Qwen/Qwen2-7B-Instruct \
  --served-model-name Qwen2-7B-Instruct \
  --host 0.0.0.0 \
  --port 8000
```

**配置：**
```bash
OPENAI_API_KEY=your-token
MODEL_NAME=Qwen2-7B-Instruct
OPENAI_API_BASE=http://localhost:8000/v1
```

**优点：**
- 推理速度极快
- 支持批处理
- 内存占用优化
- 适合生产环境

#### 方案 C: LM Studio（GUI 界面，适合 Windows/Mac 用户）

**安装步骤：**
1. 下载 LM Studio: https://lmstudio.ai/
2. 在 LM Studio 中下载模型（推荐 Qwen2、ChatGLM、Yi 等中文模型）
3. 启动本地服务器（在 LM Studio 的 "Local Server" 标签页）

**配置：**
```bash
OPENAI_API_KEY=lm-studio
MODEL_NAME=your-model-name
OPENAI_API_BASE=http://localhost:1234/v1
```

**优点：**
- 图形界面友好
- 无需命令行操作
- 模型管理方便
- 跨平台支持

#### 方案 D: Xinference（多模型管理）

**安装步骤：**
```bash
# 1. 安装 Xinference
pip install xinference

# 2. 启动 Xinference
xinference-local --host 0.0.0.0 --port 9997

# 3. 通过 Web UI 部署模型
# 访问 http://localhost:9997
```

**配置：**
```bash
OPENAI_API_KEY=your-token
MODEL_NAME=your-model-name
OPENAI_API_BASE=http://localhost:9997/v1
```

**优点：**
- 支持多个模型同时运行
- Web UI 管理
- 支持模型热切换

#### 方案 E: api-for-open-llm（推荐用于 Hugging Face 模型）

**安装步骤：**
```bash
# 1. 安装
pip install api-for-open-llm

# 2. 启动服务
python -m api.app \
  --model-name Qwen/Qwen2-7B-Instruct \
  --port 8000
```

**配置：**
```bash
OPENAI_API_KEY=EMPTY
MODEL_NAME=Qwen/Qwen2-7B-Instruct
OPENAI_API_BASE=http://localhost:8000/v1
```

### 5. 多模型聚合平台

#### One API / New API（推荐用于管理多个 API）

One API 和 New API 是开源的多模型聚合平台，可以统一管理多个 LLM API。

**安装步骤：**
```bash
# 使用 Docker 部署 One API
docker run -d \
  --name one-api \
  -p 3000:3000 \
  justsong/one-api:latest

# 访问 http://localhost:3000 进行配置
```

**配置：**
```bash
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
MODEL_NAME=gpt-4  # 或其他已配置的模型
OPENAI_API_BASE=http://localhost:3000/v1
```

**优点：**
- 统一管理多个 API
- 支持负载均衡
- API 密钥管理
- 使用统计和监控

## 推荐的本地模型

### 中文翻译任务推荐

1. **Qwen2-7B-Instruct** / **Qwen2-14B-Instruct**
   - 阿里开源，中文能力强
   - 翻译质量高
   - 推荐用于 YouDub

2. **ChatGLM3-6B**
   - 清华开源
   - 中文理解好
   - 资源占用较低

3. **Yi-34B-Chat**
   - 零一万物开源
   - 翻译质量优秀
   - 需要较大显存

4. **DeepSeek-V2**
   - 深度求索开源
   - 性价比高
   - 支持长上下文

### 硬件要求参考

| 模型 | 最低显存 | 推荐显存 | 备注 |
|-----|---------|---------|------|
| Qwen2-7B | 8GB | 12GB | 可使用 4-bit 量化 |
| Qwen2-14B | 16GB | 24GB | 推荐 8-bit 量化 |
| ChatGLM3-6B | 6GB | 10GB | 轻量级选择 |
| Yi-34B | 24GB | 48GB | 需要高端显卡 |

## 完整的 .env 配置示例

创建 `.env` 文件并填入以下内容（根据您的选择取消注释）：

```bash
# ==================== LLM 配置 ====================
# 选择下面其中一组配置

# OpenAI 官方（需要付费）
# OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
# MODEL_NAME=gpt-4
# OPENAI_API_BASE=https://api.openai.com/v1

# 本地 Ollama（免费，推荐）
OPENAI_API_KEY=ollama
MODEL_NAME=qwen2:7b
OPENAI_API_BASE=http://localhost:11434/v1

# 国内 API - DeepSeek（便宜）
# OPENAI_API_KEY=your-deepseek-api-key
# MODEL_NAME=deepseek-chat
# OPENAI_API_BASE=https://api.deepseek.com/v1

# ==================== 其他必需配置 ====================
# Hugging Face Token（用于 speaker diarization）
HF_TOKEN=your-huggingface-token

# Hugging Face 镜像（国内用户推荐）
HF_ENDPOINT=https://hf-mirror.com

# 火山引擎 TTS 凭据
APPID=your-volcengine-appid
ACCESS_TOKEN=your-volcengine-access-token

# Bilibili 上传凭据
BILI_BASE64=your-bilibili-credentials
```

## 测试配置

配置完成后，可以运行一个简单的测试：

```python
# test_llm.py
from openai import OpenAI
import os
from dotenv import load_dotenv

load_dotenv()

client = OpenAI(
    base_url=os.getenv('OPENAI_API_BASE'),
    api_key=os.getenv('OPENAI_API_KEY')
)

response = client.chat.completions.create(
    model=os.getenv('MODEL_NAME'),
    messages=[
        {"role": "user", "content": "请将以下英文翻译成中文：Hello, how are you?"}
    ]
)

print(response.choices[0].message.content)
```

运行测试：
```bash
python test_llm.py
```

## 常见问题

### 1. 如何选择合适的方案？

- **预算充足，追求质量**：使用 OpenAI GPT-4
- **国内用户，预算有限**：使用 DeepSeek、通义千问等国内 API
- **完全免费，有显卡**：使用 Ollama + Qwen2
- **技术要求高，需要高性能**：使用 vLLM
- **新手，想要简单**：使用 LM Studio 或 Ollama

### 2. 本地模型的翻译质量如何？

现代开源模型（如 Qwen2-14B、Yi-34B）的翻译质量已经接近 GPT-3.5，部分场景甚至超过。对于中文翻译任务，Qwen2 系列表现优秀。

### 3. 需要修改代码吗？

**不需要！** YouDub-webui 已经支持通过环境变量配置不同的 LLM API，只需要修改 `.env` 文件即可。

### 4. 如何优化本地模型性能？

- 使用量化模型（4-bit、8-bit）降低显存占用
- 使用 vLLM 等高性能推理框架
- 调整 batch_size 参数
- 使用更快的存储（SSD）

### 5. 多个模型可以同时使用吗？

可以使用 Xinference 或 One API 等多模型管理平台，同时部署多个模型并在它们之间切换。

## 推荐配置方案

### 方案一：完全免费（适合个人用户）
```bash
# 使用 Ollama + Qwen2
OPENAI_API_KEY=ollama
MODEL_NAME=qwen2:7b
OPENAI_API_BASE=http://localhost:11434/v1
```

### 方案二：性价比最高（适合中小团队）
```bash
# 使用 DeepSeek API（非常便宜）
OPENAI_API_KEY=your-deepseek-api-key
MODEL_NAME=deepseek-chat
OPENAI_API_BASE=https://api.deepseek.com/v1
```

### 方案三：追求质量（适合商业项目）
```bash
# 使用 OpenAI GPT-4
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
MODEL_NAME=gpt-4
OPENAI_API_BASE=https://api.openai.com/v1
```

## 相关资源

- [Ollama 官网](https://ollama.com/)
- [vLLM 文档](https://docs.vllm.ai/)
- [LM Studio](https://lmstudio.ai/)
- [Xinference](https://github.com/xorbitsai/inference)
- [One API](https://github.com/songquanpeng/one-api)
- [api-for-open-llm](https://github.com/xusenlinzy/api-for-open-llm)
- [Qwen2 模型](https://huggingface.co/Qwen)
- [ChatGLM](https://github.com/THUDM/ChatGLM3)

## 更新日志

- 2024-11: 添加了对多种本地部署方案的支持说明
- 支持所有兼容 OpenAI API 格式的服务

