# -*- coding: utf-8 -*-
"""
LLM 提供商封装模块（可选）

这个模块提供了一个更高级的 LLM 提供商抽象层，
方便在未来添加特殊的 API 处理逻辑。

注意：当前的 YouDub-webui 已经通过 OpenAI 客户端支持大多数 LLM API，
     这个模块是可选的扩展，用于处理特殊情况。
"""

import os
from abc import ABC, abstractmethod
from openai import OpenAI
from dotenv import load_dotenv
from loguru import logger

load_dotenv()


class LLMProvider(ABC):
    """LLM 提供商基类"""
    
    @abstractmethod
    def create_completion(self, messages, **kwargs):
        """创建聊天完成"""
        pass
    
    @abstractmethod
    def get_model_name(self):
        """获取模型名称"""
        pass


class OpenAICompatibleProvider(LLMProvider):
    """
    兼容 OpenAI API 的提供商
    
    适用于：
    - OpenAI 官方
    - Azure OpenAI
    - 本地部署（Ollama、vLLM、LM Studio 等）
    - 国内大模型（通义千问、DeepSeek、Kimi 等）
    """
    
    def __init__(self, api_key=None, base_url=None, model_name=None):
        self.api_key = api_key or os.getenv('OPENAI_API_KEY')
        self.base_url = base_url or os.getenv('OPENAI_API_BASE', 'https://api.openai.com/v1')
        self.model_name = model_name or os.getenv('MODEL_NAME', 'gpt-3.5-turbo')
        
        self.client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url
        )
        
        logger.info(f"使用 OpenAI 兼容 API: {self.base_url}")
        logger.info(f"模型: {self.model_name}")
    
    def create_completion(self, messages, **kwargs):
        """创建聊天完成"""
        # 设置默认参数
        params = {
            'model': self.model_name,
            'messages': messages,
            'timeout': kwargs.get('timeout', 240),
        }
        
        # 添加额外参数
        if 'extra_body' in kwargs:
            params['extra_body'] = kwargs['extra_body']
        
        if 'temperature' in kwargs:
            params['temperature'] = kwargs['temperature']
        
        if 'max_tokens' in kwargs:
            params['max_tokens'] = kwargs['max_tokens']
        
        response = self.client.chat.completions.create(**params)
        return response.choices[0].message.content
    
    def get_model_name(self):
        """获取模型名称"""
        return self.model_name


class AnthropicProvider(LLMProvider):
    """
    Anthropic Claude 提供商（示例）
    
    注意：需要安装 anthropic 包
    pip install anthropic
    """
    
    def __init__(self, api_key=None, model_name=None):
        try:
            from anthropic import Anthropic
            
            self.api_key = api_key or os.getenv('ANTHROPIC_API_KEY')
            self.model_name = model_name or os.getenv('ANTHROPIC_MODEL', 'claude-3-sonnet-20240229')
            
            self.client = Anthropic(api_key=self.api_key)
            
            logger.info(f"使用 Anthropic Claude API")
            logger.info(f"模型: {self.model_name}")
        except ImportError:
            raise ImportError("请安装 anthropic 包: pip install anthropic")
    
    def create_completion(self, messages, **kwargs):
        """创建聊天完成"""
        # 转换消息格式（Claude 的格式略有不同）
        system_message = None
        converted_messages = []
        
        for msg in messages:
            if msg['role'] == 'system':
                system_message = msg['content']
            else:
                converted_messages.append({
                    'role': msg['role'],
                    'content': msg['content']
                })
        
        params = {
            'model': self.model_name,
            'messages': converted_messages,
            'max_tokens': kwargs.get('max_tokens', 1024),
        }
        
        if system_message:
            params['system'] = system_message
        
        if 'temperature' in kwargs:
            params['temperature'] = kwargs['temperature']
        
        response = self.client.messages.create(**params)
        return response.content[0].text
    
    def get_model_name(self):
        """获取模型名称"""
        return self.model_name


class GeminiProvider(LLMProvider):
    """
    Google Gemini 提供商（示例）
    
    注意：需要安装 google-generativeai 包
    pip install google-generativeai
    """
    
    def __init__(self, api_key=None, model_name=None):
        try:
            import google.generativeai as genai
            
            self.api_key = api_key or os.getenv('GOOGLE_API_KEY')
            self.model_name = model_name or os.getenv('GEMINI_MODEL', 'gemini-pro')
            
            genai.configure(api_key=self.api_key)
            self.client = genai.GenerativeModel(self.model_name)
            
            logger.info(f"使用 Google Gemini API")
            logger.info(f"模型: {self.model_name}")
        except ImportError:
            raise ImportError("请安装 google-generativeai 包: pip install google-generativeai")
    
    def create_completion(self, messages, **kwargs):
        """创建聊天完成"""
        # 转换消息格式
        prompt_parts = []
        for msg in messages:
            role_prefix = f"[{msg['role']}]: " if msg['role'] != 'user' else ""
            prompt_parts.append(f"{role_prefix}{msg['content']}")
        
        prompt = "\n\n".join(prompt_parts)
        
        generation_config = {}
        if 'temperature' in kwargs:
            generation_config['temperature'] = kwargs['temperature']
        if 'max_tokens' in kwargs:
            generation_config['max_output_tokens'] = kwargs['max_tokens']
        
        response = self.client.generate_content(
            prompt,
            generation_config=generation_config if generation_config else None
        )
        
        return response.text
    
    def get_model_name(self):
        """获取模型名称"""
        return self.model_name


def get_llm_provider(provider_type=None):
    """
    获取 LLM 提供商实例
    
    参数:
        provider_type: 提供商类型 ('openai', 'anthropic', 'gemini', 'auto')
                      如果为 None 或 'auto'，将自动检测
    
    返回:
        LLMProvider 实例
    """
    
    if provider_type is None or provider_type == 'auto':
        # 自动检测提供商类型
        base_url = os.getenv('OPENAI_API_BASE', 'https://api.openai.com/v1')
        
        if os.getenv('ANTHROPIC_API_KEY'):
            provider_type = 'anthropic'
        elif os.getenv('GOOGLE_API_KEY'):
            provider_type = 'gemini'
        else:
            provider_type = 'openai'
    
    provider_type = provider_type.lower()
    
    if provider_type == 'openai':
        return OpenAICompatibleProvider()
    elif provider_type == 'anthropic':
        return AnthropicProvider()
    elif provider_type == 'gemini':
        return GeminiProvider()
    else:
        raise ValueError(f"不支持的提供商类型: {provider_type}")


# 使用示例
if __name__ == '__main__':
    """
    使用示例
    """
    
    # 示例 1: 使用默认配置（从 .env 读取）
    provider = get_llm_provider()
    
    messages = [
        {'role': 'system', 'content': '你是一个专业的翻译专家。'},
        {'role': 'user', 'content': '请将以下英文翻译成中文：Hello, world!'}
    ]
    
    try:
        response = provider.create_completion(messages)
        print(f"模型: {provider.get_model_name()}")
        print(f"响应: {response}")
    except Exception as e:
        print(f"错误: {e}")
    
    # 示例 2: 手动指定配置
    # provider = OpenAICompatibleProvider(
    #     api_key='your-api-key',
    #     base_url='http://localhost:11434/v1',
    #     model_name='qwen2:7b'
    # )
    
    # 示例 3: 使用不同的提供商
    # provider = get_llm_provider('anthropic')  # 使用 Claude
    # provider = get_llm_provider('gemini')     # 使用 Gemini

