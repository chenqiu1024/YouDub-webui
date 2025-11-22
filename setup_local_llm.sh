#!/bin/bash
# -*- coding: utf-8 -*-
# YouDub-webui 本地 LLM 快速设置脚本
# 支持 macOS 和 Linux

set -e

echo "=========================================="
echo "YouDub-webui 本地 LLM 快速设置"
echo "=========================================="
echo ""

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# 检查操作系统
OS="$(uname -s)"
case "${OS}" in
    Linux*)     MACHINE=Linux;;
    Darwin*)    MACHINE=Mac;;
    *)          MACHINE="UNKNOWN:${OS}"
esac

echo "检测到操作系统: $MACHINE"
echo ""

# 函数：检查命令是否存在
command_exists() {
    command -v "$1" >/dev/null 2>&1
}

# 函数：安装 Ollama
install_ollama() {
    echo "=========================================="
    echo "步骤 1: 安装 Ollama"
    echo "=========================================="
    echo ""
    
    if command_exists ollama; then
        echo -e "${GREEN}✓${NC} Ollama 已安装"
        ollama --version
    else
        echo "正在安装 Ollama..."
        
        if [ "$MACHINE" = "Mac" ] || [ "$MACHINE" = "Linux" ]; then
            curl -fsSL https://ollama.com/install.sh | sh
            echo -e "${GREEN}✓${NC} Ollama 安装完成"
        else
            echo -e "${RED}✗${NC} 不支持的操作系统"
            echo "请访问 https://ollama.com/download 手动下载安装"
            exit 1
        fi
    fi
    echo ""
}

# 函数：启动 Ollama 服务
start_ollama() {
    echo "=========================================="
    echo "步骤 2: 启动 Ollama 服务"
    echo "=========================================="
    echo ""
    
    # 检查 Ollama 是否已经在运行
    if curl -s http://localhost:11434/api/tags >/dev/null 2>&1; then
        echo -e "${GREEN}✓${NC} Ollama 服务已在运行"
    else
        echo "正在启动 Ollama 服务..."
        
        if [ "$MACHINE" = "Mac" ]; then
            # macOS 上 Ollama 通常作为应用运行
            open -a Ollama 2>/dev/null || ollama serve &
        else
            # Linux 上在后台启动
            nohup ollama serve > /dev/null 2>&1 &
        fi
        
        echo "等待服务启动..."
        sleep 3
        
        if curl -s http://localhost:11434/api/tags >/dev/null 2>&1; then
            echo -e "${GREEN}✓${NC} Ollama 服务启动成功"
        else
            echo -e "${RED}✗${NC} Ollama 服务启动失败"
            echo "请手动运行: ollama serve"
            exit 1
        fi
    fi
    echo ""
}

# 函数：选择并下载模型
download_model() {
    echo "=========================================="
    echo "步骤 3: 选择并下载模型"
    echo "=========================================="
    echo ""
    
    echo "推荐的中文翻译模型:"
    echo "  1. qwen2:7b       - 7B 参数，性能好，推荐 (约 4.4GB)"
    echo "  2. qwen2:14b      - 14B 参数，效果更好 (约 8.5GB)"
    echo "  3. qwen2:72b      - 72B 参数，效果最好 (约 41GB，需要强大硬件)"
    echo "  4. gemma2:9b      - Google Gemma 9B (约 5.5GB)"
    echo "  5. deepseek-coder - 适合技术内容 (约 6.7GB)"
    echo "  6. 跳过（手动下载）"
    echo ""
    
    read -p "请选择模型 [1-6] (默认: 1): " choice
    choice=${choice:-1}
    
    case $choice in
        1)
            MODEL="qwen2:7b"
            ;;
        2)
            MODEL="qwen2:14b"
            ;;
        3)
            MODEL="qwen2:72b"
            ;;
        4)
            MODEL="gemma2:9b"
            ;;
        5)
            MODEL="deepseek-coder"
            ;;
        6)
            echo "跳过模型下载"
            echo "您可以稍后运行: ollama pull <model-name>"
            return
            ;;
        *)
            echo "无效选择，使用默认模型 qwen2:7b"
            MODEL="qwen2:7b"
            ;;
    esac
    
    echo ""
    echo "正在下载模型: $MODEL"
    echo "这可能需要几分钟，请耐心等待..."
    echo ""
    
    ollama pull $MODEL
    
    if [ $? -eq 0 ]; then
        echo ""
        echo -e "${GREEN}✓${NC} 模型下载完成: $MODEL"
    else
        echo ""
        echo -e "${RED}✗${NC} 模型下载失败"
        exit 1
    fi
    echo ""
}

# 函数：创建 .env 配置文件
create_env_file() {
    echo "=========================================="
    echo "步骤 4: 配置环境变量"
    echo "=========================================="
    echo ""
    
    if [ -f ".env" ]; then
        read -p ".env 文件已存在，是否覆盖? [y/N]: " overwrite
        if [ "$overwrite" != "y" ] && [ "$overwrite" != "Y" ]; then
            echo "保留现有 .env 文件"
            echo ""
            return
        fi
    fi
    
    # 如果没有选择模型，使用默认值
    if [ -z "$MODEL" ]; then
        MODEL="qwen2:7b"
    fi
    
    cat > .env << EOF
# ==================== LLM 配置 ====================
# 使用本地 Ollama
OPENAI_API_KEY=ollama
MODEL_NAME=$MODEL
OPENAI_API_BASE=http://localhost:11434/v1

# ==================== 其他配置 ====================
# Hugging Face Token（用于 speaker diarization）
# 请访问 https://huggingface.co/settings/tokens 获取
HF_TOKEN=your-huggingface-token

# Hugging Face 镜像（国内用户推荐使用）
HF_ENDPOINT=https://hf-mirror.com

# 火山引擎 TTS 凭据（可选）
# APPID=your-volcengine-appid
# ACCESS_TOKEN=your-volcengine-access-token

# Bilibili 上传凭据（可选）
# BILI_BASE64=your-bilibili-credentials
EOF
    
    echo -e "${GREEN}✓${NC} .env 文件创建成功"
    echo ""
    echo "配置内容:"
    echo "  - API Base: http://localhost:11434/v1"
    echo "  - Model: $MODEL"
    echo ""
    echo -e "${YELLOW}注意:${NC} 请记得在 .env 中设置 HF_TOKEN"
    echo "访问 https://huggingface.co/settings/tokens 获取"
    echo ""
}

# 函数：测试配置
test_configuration() {
    echo "=========================================="
    echo "步骤 5: 测试配置"
    echo "=========================================="
    echo ""
    
    read -p "是否运行测试? [Y/n]: " run_test
    run_test=${run_test:-Y}
    
    if [ "$run_test" = "y" ] || [ "$run_test" = "Y" ]; then
        if [ -f "test_llm_config.py" ]; then
            echo "正在运行测试..."
            echo ""
            python test_llm_config.py
        else
            echo -e "${YELLOW}警告:${NC} 找不到 test_llm_config.py"
            echo "请手动测试配置"
        fi
    else
        echo "跳过测试"
    fi
    echo ""
}

# 函数：显示完成信息
show_completion() {
    echo "=========================================="
    echo "设置完成！"
    echo "=========================================="
    echo ""
    echo -e "${GREEN}✓${NC} 本地 LLM 已配置完成"
    echo ""
    echo "下一步:"
    echo "  1. 确保在 .env 中设置了 HF_TOKEN"
    echo "  2. 运行测试: python test_llm_config.py"
    echo "  3. 启动应用: python app.py"
    echo ""
    echo "常用命令:"
    echo "  - 查看已安装模型: ollama list"
    echo "  - 下载其他模型: ollama pull <model-name>"
    echo "  - 删除模型: ollama rm <model-name>"
    echo "  - 与模型对话测试: ollama run $MODEL"
    echo ""
    echo "更多帮助请查看: LLM_CONFIG_GUIDE.md"
    echo ""
}

# 主流程
main() {
    # 检查是否在项目目录
    if [ ! -f "app.py" ]; then
        echo -e "${RED}错误:${NC} 请在 YouDub-webui 项目根目录下运行此脚本"
        exit 1
    fi
    
    install_ollama
    start_ollama
    download_model
    create_env_file
    test_configuration
    show_completion
}

# 运行主流程
main

