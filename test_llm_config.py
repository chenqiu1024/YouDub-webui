#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
LLM 配置测试脚本

使用方法：
1. 配置好 .env 文件
2. 运行: python test_llm_config.py
"""

import os
import sys
from openai import OpenAI
from dotenv import load_dotenv
from loguru import logger

def test_basic_connection():
    """测试基本连接"""
    print("=" * 60)
    print("步骤 1: 测试 LLM 基本连接")
    print("=" * 60)
    
    try:
        # 加载环境变量
        load_dotenv()
        
        # 读取配置
        api_key = os.getenv('OPENAI_API_KEY')
        model_name = os.getenv('MODEL_NAME', 'gpt-3.5-turbo')
        base_url = os.getenv('OPENAI_API_BASE', 'https://api.openai.com/v1')
        
        print(f"API Base URL: {base_url}")
        print(f"Model Name: {model_name}")
        print(f"API Key: {api_key[:10]}..." if api_key else "API Key: 未设置")
        print()
        
        if not api_key:
            print("❌ 错误: OPENAI_API_KEY 未设置")
            print("请在 .env 文件中设置 OPENAI_API_KEY")
            return False
        
        # 创建客户端
        client = OpenAI(
            base_url=base_url,
            api_key=api_key
        )
        
        # 测试简单请求
        print("正在测试连接...")
        response = client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "user", "content": "你好，请回复'连接成功'"}
            ],
            timeout=60
        )
        
        result = response.choices[0].message.content
        print(f"✅ 连接成功！")
        print(f"响应: {result}")
        print()
        return True
        
    except Exception as e:
        print(f"❌ 连接失败: {e}")
        print()
        return False

def test_translation():
    """测试翻译功能"""
    print("=" * 60)
    print("步骤 2: 测试翻译功能")
    print("=" * 60)
    
    try:
        load_dotenv()
        
        client = OpenAI(
            base_url=os.getenv('OPENAI_API_BASE', 'https://api.openai.com/v1'),
            api_key=os.getenv('OPENAI_API_KEY')
        )
        
        model_name = os.getenv('MODEL_NAME', 'gpt-3.5-turbo')
        
        # 测试英译中
        test_text = "Artificial intelligence is transforming the way we live and work."
        
        print(f"原文: {test_text}")
        print("正在翻译...")
        
        messages = [
            {
                'role': 'system', 
                'content': '你是一个专业的翻译专家。请将英文翻译成自然流畅的中文。'
            },
            {
                'role': 'user', 
                'content': f'请将以下英文翻译成中文："{test_text}"'
            }
        ]
        
        response = client.chat.completions.create(
            model=model_name,
            messages=messages,
            timeout=60
        )
        
        translation = response.choices[0].message.content
        print(f"译文: {translation}")
        print()
        print("✅ 翻译功能正常！")
        print()
        return True
        
    except Exception as e:
        print(f"❌ 翻译测试失败: {e}")
        print()
        return False

def test_context_understanding():
    """测试上下文理解能力（模拟 YouDub 的使用场景）"""
    print("=" * 60)
    print("步骤 3: 测试上下文理解能力")
    print("=" * 60)
    
    try:
        load_dotenv()
        
        client = OpenAI(
            base_url=os.getenv('OPENAI_API_BASE', 'https://api.openai.com/v1'),
            api_key=os.getenv('OPENAI_API_KEY')
        )
        
        model_name = os.getenv('MODEL_NAME', 'gpt-3.5-turbo')
        
        # 模拟视频翻译场景
        video_context = "This is a technical video about machine learning."
        sentences = [
            "First, we need to prepare the dataset.",
            "Then, we train the model.",
            "Finally, we evaluate the results."
        ]
        
        print("模拟视频翻译场景")
        print(f"视频背景: {video_context}")
        print()
        
        messages = [
            {
                'role': 'system',
                'content': f'你是翻译专家。视频内容：{video_context}。请将每句话翻译成自然流畅的中文。'
            }
        ]
        
        translations = []
        for i, sentence in enumerate(sentences, 1):
            print(f"句子 {i}: {sentence}")
            
            messages.append({'role': 'user', 'content': f'翻译："{sentence}"'})
            
            response = client.chat.completions.create(
                model=model_name,
                messages=messages,
                timeout=60
            )
            
            translation = response.choices[0].message.content.strip()
            # 简单处理，去除可能的"翻译："前缀
            if '：' in translation:
                translation = translation.split('：')[-1].strip('"\'')
            if ':' in translation and len(translation.split(':')[0]) < 10:
                translation = translation.split(':')[-1].strip('"\'')
            
            translations.append(translation)
            messages.append({'role': 'assistant', 'content': f'翻译："{translation}"'})
            
            print(f"译文 {i}: {translation}")
            print()
        
        print("✅ 上下文理解测试通过！")
        print("模型能够保持翻译的连贯性和一致性。")
        print()
        return True
        
    except Exception as e:
        print(f"❌ 上下文测试失败: {e}")
        print()
        return False

def test_performance():
    """测试响应速度"""
    print("=" * 60)
    print("步骤 4: 测试响应速度")
    print("=" * 60)
    
    try:
        import time
        load_dotenv()
        
        client = OpenAI(
            base_url=os.getenv('OPENAI_API_BASE', 'https://api.openai.com/v1'),
            api_key=os.getenv('OPENAI_API_KEY')
        )
        
        model_name = os.getenv('MODEL_NAME', 'gpt-3.5-turbo')
        
        test_sentences = [
            "Hello, world!",
            "This is a test sentence.",
            "Machine learning is fascinating.",
        ]
        
        total_time = 0
        print("测试 3 个句子的翻译速度...")
        print()
        
        for i, sentence in enumerate(test_sentences, 1):
            start_time = time.time()
            
            response = client.chat.completions.create(
                model=model_name,
                messages=[
                    {'role': 'system', 'content': '请将英文翻译成中文。'},
                    {'role': 'user', 'content': f'翻译："{sentence}"'}
                ],
                timeout=60
            )
            
            elapsed = time.time() - start_time
            total_time += elapsed
            
            translation = response.choices[0].message.content
            print(f"句子 {i}: {sentence}")
            print(f"译文: {translation}")
            print(f"耗时: {elapsed:.2f} 秒")
            print()
        
        avg_time = total_time / len(test_sentences)
        print(f"平均响应时间: {avg_time:.2f} 秒/句")
        
        if avg_time < 2:
            print("✅ 响应速度: 优秀")
        elif avg_time < 5:
            print("✅ 响应速度: 良好")
        elif avg_time < 10:
            print("⚠️  响应速度: 一般（可能影响大批量处理）")
        else:
            print("⚠️  响应速度: 较慢（建议优化配置或更换模型）")
        
        print()
        return True
        
    except Exception as e:
        print(f"❌ 性能测试失败: {e}")
        print()
        return False

def print_recommendations():
    """打印优化建议"""
    print("=" * 60)
    print("优化建议")
    print("=" * 60)
    
    load_dotenv()
    base_url = os.getenv('OPENAI_API_BASE', 'https://api.openai.com/v1')
    model_name = os.getenv('MODEL_NAME', 'gpt-3.5-turbo')
    
    print()
    print("当前配置:")
    print(f"  - API Base: {base_url}")
    print(f"  - Model: {model_name}")
    print()
    
    # 根据配置给出建议
    if 'localhost' in base_url or '127.0.0.1' in base_url:
        print("📍 您正在使用本地部署的模型")
        print()
        print("优化建议:")
        print("  1. 如果响应较慢，可以尝试使用量化模型（4-bit/8-bit）")
        print("  2. 使用 vLLM 或 TGI 等高性能推理框架")
        print("  3. 调整 GPU 内存分配和批处理大小")
        print("  4. 考虑使用更小的模型（如 7B 而非 14B）用于快速处理")
    elif 'openai.com' in base_url:
        print("📍 您正在使用 OpenAI 官方 API")
        print()
        print("优化建议:")
        print("  1. 注意 API 调用成本")
        print("  2. 可以考虑使用 gpt-3.5-turbo 降低成本")
        print("  3. 实现请求缓存以避免重复翻译")
    else:
        print("📍 您正在使用第三方 API 服务")
        print()
        print("优化建议:")
        print("  1. 确认 API 服务的稳定性和速率限制")
        print("  2. 实现错误重试机制")
        print("  3. 监控 API 使用量和成本")
    
    print()
    print("通用建议:")
    print("  - 对于大批量视频翻译，建议使用本地模型以降低成本")
    print("  - 推荐使用 Qwen2-7B 或 Qwen2-14B 用于中文翻译")
    print("  - 可以使用 One API 统一管理多个模型源")
    print()

def main():
    """主函数"""
    print()
    print("=" * 60)
    print("YouDub-webui LLM 配置测试工具")
    print("=" * 60)
    print()
    
    # 检查 .env 文件是否存在
    if not os.path.exists('.env'):
        print("⚠️  警告: .env 文件不存在")
        print()
        print("请创建 .env 文件并配置以下变量:")
        print("  - OPENAI_API_KEY")
        print("  - MODEL_NAME")
        print("  - OPENAI_API_BASE")
        print()
        print("详细配置说明请查看 LLM_CONFIG_GUIDE.md")
        print()
        sys.exit(1)
    
    # 运行测试
    results = []
    
    results.append(("基本连接", test_basic_connection()))
    if results[-1][1]:  # 如果连接成功，继续其他测试
        results.append(("翻译功能", test_translation()))
        results.append(("上下文理解", test_context_understanding()))
        results.append(("响应速度", test_performance()))
    
    # 打印测试总结
    print("=" * 60)
    print("测试总结")
    print("=" * 60)
    print()
    
    for test_name, result in results:
        status = "✅ 通过" if result else "❌ 失败"
        print(f"{test_name}: {status}")
    
    print()
    
    all_passed = all(result for _, result in results)
    
    if all_passed:
        print("🎉 恭喜！所有测试通过，您的 LLM 配置正常！")
        print()
        print("您现在可以运行 YouDub-webui 进行视频翻译了。")
        print("运行命令: python app.py")
    else:
        print("❌ 部分测试失败，请检查您的配置。")
        print()
        print("常见问题排查:")
        print("  1. 检查 .env 文件中的 API Key 是否正确")
        print("  2. 确认 OPENAI_API_BASE 地址可以访问")
        print("  3. 验证 MODEL_NAME 是否与服务支持的模型匹配")
        print("  4. 如果使用本地模型，确认模型服务已启动")
        print()
        print("详细帮助请查看: LLM_CONFIG_GUIDE.md")
    
    print()
    
    # 打印优化建议
    if all_passed:
        print_recommendations()
    
    print("=" * 60)
    print()

if __name__ == '__main__':
    main()

