# -*- coding: utf-8 -*-
"""用本地 CosyVoice3-0.5B 做中文配音和声音克隆，替代火山引擎（step041）和 XTTS（step042）。

接口与 step041/step042 相同：tts(text, output_path, speaker_wav)。

CosyVoice3 在独立环境 .venv-cosyvoice 中以常驻 HTTP 服务运行（tools/cosyvoice_server.py），
本模块第一次被调用时会自动拉起它，进程结束时自动关闭。

参考音频：从 audio_vocals.wav 中为每个说话人挑一段 3~15 秒、内容完整的原声片段，
连同 transcript.json 里对应的原文一起作为克隆提示（零样本模式），保存为
SPEAKER/<说话人>_ref.wav 和 SPEAKER/<说话人>_ref.json，可手动替换成更干净的片段。

可选环境变量：
    COSYVOICE_PYTHON   CosyVoice 环境的 python（默认 .venv-cosyvoice/bin/python）
    COSYVOICE_PORT     服务端口，默认 50021
    COSYVOICE_URL      已有服务的地址（设置后不再自动启动）
    COSYVOICE_MODE     zero_shot（默认，用参考音+原文）或 cross_lingual（只用参考音）
"""
import atexit
import json
import os
import subprocess
import time

import librosa
import numpy as np
import requests
import soundfile as sf
from dotenv import load_dotenv
from loguru import logger

load_dotenv()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.getenv('COSYVOICE_PORT', '50021'))
URL = os.getenv('COSYVOICE_URL', f'http://127.0.0.1:{PORT}')
MODE = os.getenv('COSYVOICE_MODE', 'zero_shot')

_server_proc = None
_server_log = None


def _healthy():
    try:
        return requests.get(f'{URL}/health', timeout=2).ok
    except requests.RequestException:
        return False


def _stop_server():
    global _server_proc
    if _server_proc and _server_proc.poll() is None:
        logger.info('关闭 CosyVoice 服务')
        _server_proc.terminate()
        try:
            _server_proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _server_proc.kill()
    _server_proc = None


def ensure_server(timeout=600):
    """确保 CosyVoice 服务可用；若没有运行且未指定 COSYVOICE_URL，则自动启动。"""
    global _server_proc, _server_log
    if _healthy():
        return
    if os.getenv('COSYVOICE_URL'):
        raise RuntimeError(f'无法连接 CosyVoice 服务 {URL}')
    if _server_proc is None or _server_proc.poll() is not None:
        python = os.getenv('COSYVOICE_PYTHON', os.path.join(ROOT, '.venv-cosyvoice', 'bin', 'python'))
        if not os.path.exists(python):
            raise FileNotFoundError(f'找不到 CosyVoice 环境 {python}，请先按 README 安装')
        log_path = os.path.join(ROOT, 'cosyvoice_server.log')
        _server_log = open(log_path, 'a', encoding='utf-8')
        logger.info(f'启动 CosyVoice 服务（首次加载模型约需 10~30 秒），日志：{log_path}')
        _server_proc = subprocess.Popen(
            [python, os.path.join(ROOT, 'tools', 'cosyvoice_server.py'), '--port', str(PORT)],
            cwd=ROOT, stdout=_server_log, stderr=subprocess.STDOUT)
        atexit.register(_stop_server)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if _healthy():
            logger.info(f'CosyVoice 服务就绪（{time.time() - t0:.0f}s）')
            return
        if _server_proc.poll() is not None:
            raise RuntimeError('CosyVoice 服务启动失败，请查看 cosyvoice_server.log')
        time.sleep(2)
    raise TimeoutError('CosyVoice 服务启动超时')


def init_TTS():
    ensure_server()


# ---------------------------------------------------------------- 参考音频

def _pick_segment(segments, min_len=3.0, max_len=15.0, target=8.0):
    """在一个说话人的字幕段里挑最适合做克隆提示的一段（必要时合并相邻段）。"""
    candidates = []
    n = len(segments)
    for i in range(n):
        start, texts = segments[i]['start'], []
        for j in range(i, n):
            if j > i and segments[j]['start'] - segments[j - 1]['end'] > 0.6:
                break                                    # 中间停顿太长，不合并
            texts.append(segments[j]['text'])
            dur = segments[j]['end'] - start
            if dur > max_len:
                break
            if dur >= min_len:
                candidates.append((abs(dur - target), start, segments[j]['end'], ' '.join(texts)))
    if candidates:
        _, s, e, text = min(candidates)
        return s, e, text
    seg = max(segments, key=lambda x: x['end'] - x['start'])  # 都太短/太长：取最长的一段，截断后不带文字
    return seg['start'], min(seg['end'], seg['start'] + max_len), ''


def get_reference(folder, speaker):
    """返回 (参考音频路径, 参考文字)。结果缓存在 SPEAKER/<speaker>_ref.*"""
    speaker_dir = os.path.join(folder, 'SPEAKER')
    os.makedirs(speaker_dir, exist_ok=True)
    ref_wav = os.path.join(speaker_dir, f'{speaker}_ref.wav')
    ref_json = os.path.join(speaker_dir, f'{speaker}_ref.json')
    if os.path.exists(ref_wav) and os.path.exists(ref_json):
        with open(ref_json, 'r', encoding='utf-8') as f:
            return ref_wav, json.load(f).get('text', '')

    with open(os.path.join(folder, 'transcript.json'), 'r', encoding='utf-8') as f:
        transcript = json.load(f)
    segments = [x for x in transcript if x.get('speaker', 'SPEAKER_00') == speaker] or transcript
    start, end, text = _pick_segment(segments)
    wav, sr = librosa.load(os.path.join(folder, 'audio_vocals.wav'), sr=24000,
                           offset=max(0.0, start - 0.1), duration=end - start + 0.2)
    peak = np.max(np.abs(wav)) or 1.0
    sf.write(ref_wav, wav / peak * 0.9, sr)
    with open(ref_json, 'w', encoding='utf-8') as f:
        json.dump({'start': start, 'end': end, 'text': text}, f, ensure_ascii=False, indent=2)
    logger.info(f'{speaker} 参考音频 {start:.1f}-{end:.1f}s：{text[:60]}')
    return ref_wav, text


# ---------------------------------------------------------------- 合成

def tts(text, output_path, speaker_wav, speed=1.0):
    if os.path.exists(output_path):
        logger.info(f'CosyVoice {text} 已存在')
        return
    folder = os.path.dirname(os.path.dirname(output_path))
    speaker = os.path.basename(speaker_wav).replace('.wav', '')
    ref_wav, ref_text = get_reference(folder, speaker)
    if MODE == 'cross_lingual':
        ref_text = ''
    ensure_server()
    payload = {
        'text': text,
        'output_path': os.path.abspath(output_path),
        'prompt_wav': os.path.abspath(ref_wav),
        'prompt_text': ref_text,
        'speed': speed,
    }
    last = None
    for retry in range(3):
        try:
            r = requests.post(f'{URL}/tts', json=payload, timeout=600)
            data = r.json()
            if data.get('ok'):
                logger.info(f'CosyVoice {text}（{data["duration"]:.1f}s）')
                return
            last = data.get('error')
        except requests.RequestException as e:
            last = e
            ensure_server()
        logger.warning(f'CosyVoice 合成失败，第 {retry + 1} 次：{last}')
    raise RuntimeError(f'CosyVoice 合成失败：{text}：{last}')
