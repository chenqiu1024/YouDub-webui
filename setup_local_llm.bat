@echo off
REM YouDub-webui 本地 LLM 快速设置脚本 (Windows)
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ==========================================
echo YouDub-webui 本地 LLM 快速设置
echo ==========================================
echo.

REM 检查是否在项目目录
if not exist "app.py" (
    echo [错误] 请在 YouDub-webui 项目根目录下运行此脚本
    pause
    exit /b 1
)

REM 步骤 1: 检查 Ollama
echo ==========================================
echo 步骤 1: 检查 Ollama
echo ==========================================
echo.

where ollama >nul 2>&1
if %errorlevel% equ 0 (
    echo [✓] Ollama 已安装
    ollama --version
) else (
    echo [!] Ollama 未安装
    echo.
    echo 请访问以下网址下载并安装 Ollama:
    echo https://ollama.com/download/windows
    echo.
    echo 安装完成后，请重新运行此脚本
    pause
    exit /b 1
)
echo.

REM 步骤 2: 启动 Ollama 服务
echo ==========================================
echo 步骤 2: 检查 Ollama 服务
echo ==========================================
echo.

curl -s http://localhost:11434/api/tags >nul 2>&1
if %errorlevel% equ 0 (
    echo [✓] Ollama 服务已在运行
) else (
    echo [!] Ollama 服务未运行
    echo 正在尝试启动服务...
    start "" "ollama" serve
    timeout /t 3 /nobreak >nul
    
    curl -s http://localhost:11434/api/tags >nul 2>&1
    if !errorlevel! equ 0 (
        echo [✓] Ollama 服务启动成功
    ) else (
        echo [✗] 无法自动启动 Ollama 服务
        echo 请手动启动 Ollama 应用，然后重新运行此脚本
        pause
        exit /b 1
    )
)
echo.

REM 步骤 3: 选择并下载模型
echo ==========================================
echo 步骤 3: 选择并下载模型
echo ==========================================
echo.

echo 推荐的中文翻译模型:
echo   1. qwen2:7b       - 7B 参数，性能好，推荐 (约 4.4GB)
echo   2. qwen2:14b      - 14B 参数，效果更好 (约 8.5GB)
echo   3. qwen2:72b      - 72B 参数，效果最好 (约 41GB，需要强大硬件)
echo   4. gemma2:9b      - Google Gemma 9B (约 5.5GB)
echo   5. deepseek-coder - 适合技术内容 (约 6.7GB)
echo   6. 跳过（手动下载）
echo.

set /p choice="请选择模型 [1-6] (默认: 1): "
if "%choice%"=="" set choice=1

if "%choice%"=="1" (
    set MODEL=qwen2:7b
) else if "%choice%"=="2" (
    set MODEL=qwen2:14b
) else if "%choice%"=="3" (
    set MODEL=qwen2:72b
) else if "%choice%"=="4" (
    set MODEL=gemma2:9b
) else if "%choice%"=="5" (
    set MODEL=deepseek-coder
) else if "%choice%"=="6" (
    echo 跳过模型下载
    echo 您可以稍后运行: ollama pull ^<model-name^>
    goto :create_env
) else (
    echo 无效选择，使用默认模型 qwen2:7b
    set MODEL=qwen2:7b
)

echo.
echo 正在下载模型: %MODEL%
echo 这可能需要几分钟，请耐心等待...
echo.

ollama pull %MODEL%
if %errorlevel% equ 0 (
    echo.
    echo [✓] 模型下载完成: %MODEL%
) else (
    echo.
    echo [✗] 模型下载失败
    pause
    exit /b 1
)
echo.

:create_env
REM 步骤 4: 创建 .env 配置文件
echo ==========================================
echo 步骤 4: 配置环境变量
echo ==========================================
echo.

if exist ".env" (
    set /p overwrite="env 文件已存在，是否覆盖? [y/N]: "
    if /i not "!overwrite!"=="y" (
        echo 保留现有 .env 文件
        echo.
        goto :test_config
    )
)

if "%MODEL%"=="" set MODEL=qwen2:7b

(
echo # ==================== LLM 配置 ====================
echo # 使用本地 Ollama
echo OPENAI_API_KEY=ollama
echo MODEL_NAME=%MODEL%
echo OPENAI_API_BASE=http://localhost:11434/v1
echo.
echo # ==================== 其他配置 ====================
echo # Hugging Face Token（用于 speaker diarization）
echo # 请访问 https://huggingface.co/settings/tokens 获取
echo HF_TOKEN=your-huggingface-token
echo.
echo # Hugging Face 镜像（国内用户推荐使用）
echo HF_ENDPOINT=https://hf-mirror.com
echo.
echo # 火山引擎 TTS 凭据（可选）
echo # APPID=your-volcengine-appid
echo # ACCESS_TOKEN=your-volcengine-access-token
echo.
echo # Bilibili 上传凭据（可选）
echo # BILI_BASE64=your-bilibili-credentials
) > .env

echo [✓] .env 文件创建成功
echo.
echo 配置内容:
echo   - API Base: http://localhost:11434/v1
echo   - Model: %MODEL%
echo.
echo [注意] 请记得在 .env 中设置 HF_TOKEN
echo 访问 https://huggingface.co/settings/tokens 获取
echo.

:test_config
REM 步骤 5: 测试配置
echo ==========================================
echo 步骤 5: 测试配置
echo ==========================================
echo.

set /p run_test="是否运行测试? [Y/n]: "
if "%run_test%"=="" set run_test=Y

if /i "%run_test%"=="y" (
    if exist "test_llm_config.py" (
        echo 正在运行测试...
        echo.
        python test_llm_config.py
    ) else (
        echo [警告] 找不到 test_llm_config.py
        echo 请手动测试配置
    )
) else (
    echo 跳过测试
)
echo.

REM 显示完成信息
echo ==========================================
echo 设置完成！
echo ==========================================
echo.
echo [✓] 本地 LLM 已配置完成
echo.
echo 下一步:
echo   1. 确保在 .env 中设置了 HF_TOKEN
echo   2. 运行测试: python test_llm_config.py
echo   3. 启动应用: python app.py
echo.
echo 常用命令:
echo   - 查看已安装模型: ollama list
echo   - 下载其他模型: ollama pull ^<model-name^>
echo   - 删除模型: ollama rm ^<model-name^>
echo   - 与模型对话测试: ollama run %MODEL%
echo.
echo 更多帮助请查看: LLM_CONFIG_GUIDE.md
echo.

pause

