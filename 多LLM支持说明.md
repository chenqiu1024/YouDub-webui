# YouDub-webui 多 LLM 支持说明

## 📌 简介

**好消息！** YouDub-webui 已经支持多种 LLM API 和本地部署模型，无需修改任何代码！

通过简单的环境变量配置，您可以使用：
- ✅ OpenAI 官方 API（GPT-4、GPT-3.5 等）
- ✅ 国内大模型 API（通义千问、DeepSeek、Kimi 等）
- ✅ 本地部署模型（Ollama、vLLM、LM Studio 等）
- ✅ 任何兼容 OpenAI API 格式的服务

## 🚀 快速开始

### 方案一：本地模型（推荐，完全免费）

**Linux/macOS：**
```bash
./setup_local_llm.sh
```

**Windows：**
```cmd
setup_local_llm.bat
```

脚本会自动：
1. 安装 Ollama
2. 下载 Qwen2-7B 模型（或您选择的其他模型）
3. 配置 `.env` 文件
4. 测试配置

### 方案二：使用云端 API

创建 `.env` 文件：

**OpenAI 官方：**
```bash
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
MODEL_NAME=gpt-4
OPENAI_API_BASE=https://api.openai.com/v1
```

**DeepSeek（便宜）：**
```bash
OPENAI_API_KEY=your-deepseek-api-key
MODEL_NAME=deepseek-chat
OPENAI_API_BASE=https://api.deepseek.com/v1
```

**通义千问：**
```bash
OPENAI_API_KEY=your-qwen-api-key
MODEL_NAME=qwen-turbo
OPENAI_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
```

## 📁 新增文件

为了帮助您更好地使用多 LLM 功能，我们添加了以下文件：

1. **LLM_CONFIG_GUIDE.md** - 详细的配置指南
   - 所有支持的 LLM 服务配置方法
   - 本地部署详细教程
   - 推荐模型和硬件要求
   - 常见问题解答

2. **setup_local_llm.sh** - Linux/macOS 自动设置脚本
   - 一键安装 Ollama
   - 自动下载模型
   - 配置环境变量

3. **setup_local_llm.bat** - Windows 自动设置脚本
   - 同上，Windows 版本

4. **test_llm_config.py** - 配置测试工具
   - 测试 LLM 连接
   - 验证翻译功能
   - 检查响应速度
   - 提供优化建议

5. **youdub/llm_providers.py** - LLM 提供商封装（可选）
   - 高级 LLM 提供商抽象层
   - 支持 Anthropic Claude、Google Gemini 等
   - 方便未来扩展

## 🧪 测试配置

配置完成后，运行测试：

```bash
python test_llm_config.py
```

测试将验证：
- ✅ 基本连接
- ✅ 翻译功能
- ✅ 上下文理解
- ✅ 响应速度

## 💡 推荐方案

### 个人用户
使用 **Ollama + Qwen2-7B**
- 完全免费
- 隐私保护
- 翻译质量优秀

### 中小团队
使用 **DeepSeek API**
- 性价比极高
- 稳定可靠
- 按需付费

### 商业项目
使用 **OpenAI GPT-4**
- 翻译质量最佳
- 支持专业术语
- 官方技术支持

## 📊 支持的 LLM 服务

### 国际服务
- OpenAI (GPT-4, GPT-3.5)
- Anthropic (Claude)
- Google (Gemini)
- Azure OpenAI

### 国内服务
- 阿里云通义千问
- 智谱 AI (ChatGLM)
- 月之暗面 (Kimi)
- 深度求索 (DeepSeek)
- 百度文心一言
- 讯飞星火

### 本地部署
- Ollama ⭐（推荐）
- vLLM
- LM Studio
- Text Generation WebUI
- Xinference
- LocalAI

### 多模型管理
- One API
- New API

## 🔧 技术原理

YouDub-webui 使用标准的 OpenAI API 客户端，通过配置 `base_url` 参数，可以连接到任何兼容 OpenAI API 格式的服务。

```python
from openai import OpenAI

client = OpenAI(
    api_key=os.getenv('OPENAI_API_KEY'),
    base_url=os.getenv('OPENAI_API_BASE')
)
```

这意味着：
- ✅ 无需修改代码
- ✅ 只需配置环境变量
- ✅ 支持任何兼容服务
- ✅ 易于切换不同提供商

## 📖 详细文档

- **配置指南**：[LLM_CONFIG_GUIDE.md](LLM_CONFIG_GUIDE.md)
- **项目 README**：[README.md](README.md)

## ❓ 常见问题

**Q: 需要修改代码吗？**  
A: 不需要！只需配置 `.env` 文件即可。

**Q: 本地模型翻译质量如何？**  
A: 现代开源模型（如 Qwen2-14B）的中文翻译质量已接近甚至超过 GPT-3.5。

**Q: 本地部署需要什么硬件？**  
A: 
- Qwen2-7B: 最低 8GB 显存（推荐 12GB）
- Qwen2-14B: 最低 16GB 显存（推荐 24GB）
- 可以使用 4-bit 量化降低显存需求

**Q: 如何切换不同的模型？**  
A: 只需修改 `.env` 文件中的 `MODEL_NAME` 和 `OPENAI_API_BASE` 即可。

**Q: 支持同时使用多个模型吗？**  
A: 可以使用 One API 或 New API 等多模型管理平台实现。

## 🎯 下一步

1. 选择适合您的 LLM 方案
2. 运行设置脚本或手动配置 `.env`
3. 运行测试验证配置
4. 开始使用 YouDub-webui！

```bash
# 1. 设置 LLM（选择其一）
./setup_local_llm.sh        # 本地模型（推荐）
# 或手动编辑 .env 文件

# 2. 测试配置
python test_llm_config.py

# 3. 启动应用
python app.py
```

## 💬 获取帮助

如有问题，请：
1. 查看 [LLM_CONFIG_GUIDE.md](LLM_CONFIG_GUIDE.md)
2. 运行 `python test_llm_config.py` 进行诊断
3. 提交 GitHub Issue

---

**祝您使用愉快！🎉**

