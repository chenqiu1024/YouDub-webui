# coding=utf-8
"""火山引擎（豆包语音）声音复刻：用原视频里每个说话人的人声训练复刻音色，再用该音色合成中文。

前提：
- .env 里有 BYTEDANCE_APPID、BYTEDANCE_ACCESS_TOKEN，并在控制台开通了「语音合成」和「声音复刻」。
- 控制台「声音复刻」页面里有可用的音色槽位（S_ 开头的音色 ID）。每个说话人占一个槽位（付费资源），
  接口不能自动分配，需要手动把 ID 写进视频目录的 volc_speakers.json：
      {"SPEAKER_00": "S_xxxxxxx", "SPEAKER_01": "S_yyyyyyy"}

用法：
    # 1. 上传每个说话人的样本并训练（训练一般几十秒）
    python -m youdub.step044_tts_volc_clone train "<视频目录>"
    # 2. 配音：TTS_BACKEND=volc_clone python run.py --folder "<视频目录>" --steps tts,synthesize
"""
import base64
import json
import os
import subprocess
import time
import uuid

import numpy as np
import requests
from dotenv import load_dotenv
from loguru import logger

load_dotenv()

HOST = 'https://openspeech.bytedance.com'
CLONE_URL = f'{HOST}/api/v3/tts/voice_clone'
STATUS_URL = f'{HOST}/api/v3/tts/get_voice'
TTS_URL = f'{HOST}/api/v3/tts/unidirectional'
SAMPLE_RATE = 24000
MAX_REF_SECONDS = 25           # 样本取前 25 秒（接口上限 10MB）
SPEAKERS_FILE = 'volc_speakers.json'
# 训练音频的语言：0 中文 1 英文 2 日语 …；原视频是英文就填 1
REF_LANGUAGE = int(os.getenv('VOLC_CLONE_REF_LANGUAGE', '1'))

STATUS_NAMES = {0: 'NotFound', 1: 'Training', 2: 'Success', 3: 'Failed', 4: 'Active'}


def _headers(resource_id=None):
    h = {
        'Content-Type': 'application/json',
        'X-Api-App-Key': os.getenv('BYTEDANCE_APPID'),
        'X-Api-App-Id': os.getenv('BYTEDANCE_APPID'),
        'X-Api-Access-Key': os.getenv('BYTEDANCE_ACCESS_TOKEN'),
        'X-Api-Request-Id': str(uuid.uuid4()),
    }
    if resource_id:
        h['X-Api-Resource-Id'] = resource_id
    return h


def _post(url, body, resource_id=None, timeout=120):
    r = requests.post(url, json=body, headers=_headers(resource_id), timeout=timeout)
    try:
        data = r.json()
    except ValueError:
        data = {'raw': r.text[:500]}
    if r.status_code != 200:
        raise RuntimeError(f'{url} -> HTTP {r.status_code} {data} (logid {r.headers.get("X-Tt-Logid")})')
    return data


def prepare_reference(speaker_wav, out_path, max_seconds=MAX_REF_SECONDS):
    """转成 24kHz 单声道 wav，截取前 max_seconds 秒。"""
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', speaker_wav, '-t', str(max_seconds),
                    '-ac', '1', '-ar', str(SAMPLE_RATE), out_path], check=True)
    return out_path


def upload(speaker_id, ref_wav, language=REF_LANGUAGE):
    with open(ref_wav, 'rb') as f:
        audio = base64.b64encode(f.read()).decode()
    body = {
        'speaker_id': speaker_id,
        'audio': {'data': audio, 'format': 'wav'},
        'language': language,
        'extra_params': {'enable_audio_denoise': True},
    }
    return _post(CLONE_URL, body)


def get_voice(speaker_id):
    return _post(STATUS_URL, {'speaker_id': speaker_id}, timeout=30)


def wait_ready(speaker_id, timeout=600, interval=5):
    start = time.time()
    while True:
        info = get_voice(speaker_id)
        status = info.get('status')
        logger.info(f'{speaker_id}: {STATUS_NAMES.get(status, status)}')
        if status in (2, 4):
            return info
        if status == 3:
            raise RuntimeError(f'{speaker_id} 训练失败: {info}')
        if time.time() - start > timeout:
            raise TimeoutError(f'{speaker_id} 训练超时')
        time.sleep(interval)


def resource_id_for(info):
    """复刻 2.0（model_type 4/5）用 seed-icl-2.0，其余用 seed-icl-1.0；可用 VOLC_CLONE_RESOURCE_ID 覆盖。"""
    if os.getenv('VOLC_CLONE_RESOURCE_ID'):
        return os.getenv('VOLC_CLONE_RESOURCE_ID')
    types = [s.get('model_type') for s in info.get('speaker_status') or []]
    return 'seed-icl-2.0' if any(t in (4, 5) for t in types) else 'seed-icl-1.0'


def load_speakers(folder):
    path = os.path.join(folder, SPEAKERS_FILE)
    if not os.path.exists(path):
        raise FileNotFoundError(f'缺少 {path}：请写入 {{"SPEAKER_00": "S_xxx", ...}}（控制台声音复刻页的音色 ID）')
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def train_folder(folder, speakers=None):
    """为目录里每个说话人上传样本并训练，结果写回 volc_speakers.json 旁的 volc_voices.json。"""
    speakers = speakers or load_speakers(folder)
    voices = {}
    for speaker, speaker_id in speakers.items():
        ref = prepare_reference(os.path.join(folder, 'SPEAKER', f'{speaker}.wav'),
                                os.path.join(folder, 'volc_ref', f'{speaker}.wav'))
        t0 = time.time()
        logger.info(f'上传 {speaker} -> {speaker_id}')
        upload(speaker_id, ref)
        info = wait_ready(speaker_id)
        voices[speaker] = {'speaker_id': speaker_id, 'resource_id': resource_id_for(info),
                           'train_seconds': round(time.time() - t0, 1)}
        logger.info(f'{speaker} 训练完成：{voices[speaker]}')
    with open(os.path.join(folder, 'volc_voices.json'), 'w', encoding='utf-8') as f:
        json.dump(voices, f, indent=2, ensure_ascii=False)
    return voices


_voice_cache = {}


def _voice_for(folder, speaker):
    if folder not in _voice_cache:
        path = os.path.join(folder, 'volc_voices.json')
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                _voice_cache[folder] = json.load(f)
        else:
            _voice_cache[folder] = train_folder(folder)
    return _voice_cache[folder][speaker]


def synthesize(text, speaker_id, resource_id, speed_ratio=0):
    body = {
        'user': {'uid': 'youdub'},
        'req_params': {
            'text': text,
            'speaker': speaker_id,
            'audio_params': {'format': 'pcm', 'sample_rate': SAMPLE_RATE, 'speech_rate': speed_ratio},
        },
    }
    with requests.post(TTS_URL, json=body, headers=_headers(resource_id), stream=True, timeout=120) as r:
        if r.status_code != 200:
            raise RuntimeError(f'TTS HTTP {r.status_code}: {r.text[:300]} (logid {r.headers.get("X-Tt-Logid")})')
        chunks = []
        for line in r.iter_lines():
            if not line:
                continue
            msg = json.loads(line)
            code = msg.get('code', 0)
            if msg.get('data'):
                chunks.append(base64.b64decode(msg['data']))
            if code == 20000000:
                break
            if code not in (0, 20000000):
                raise RuntimeError(f'TTS 失败: {msg}')
    pcm = b''.join(chunks)
    if not pcm:
        raise RuntimeError('TTS 没有返回音频')
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768


def tts(text, output_path, speaker_wav):
    """与其他后端同签名：speaker_wav 形如 <folder>/SPEAKER/SPEAKER_00.wav。"""
    if os.path.exists(output_path):
        logger.info(f'火山复刻TTS {text} 已存在')
        return
    from .utils import save_wav
    folder = os.path.dirname(os.path.dirname(speaker_wav))
    speaker = os.path.splitext(os.path.basename(speaker_wav))[0]
    voice = _voice_for(folder, speaker)
    for retry in range(3):
        try:
            wav = synthesize(text, voice['speaker_id'], voice['resource_id'])
            save_wav(wav, output_path)
            logger.info(f'火山复刻TTS [{speaker}] {text}')
            return
        except Exception as e:
            logger.warning(f'火山复刻TTS 第 {retry + 1} 次失败: {e}')
            time.sleep(1 + retry)
    raise RuntimeError(f'火山复刻TTS 失败: {text}')


if __name__ == '__main__':
    import sys
    if len(sys.argv) >= 3 and sys.argv[1] == 'train':
        print(json.dumps(train_folder(sys.argv[2]), indent=2, ensure_ascii=False))
    elif len(sys.argv) >= 3 and sys.argv[1] == 'status':
        for spk, sid in load_speakers(sys.argv[2]).items():
            print(spk, json.dumps(get_voice(sid), ensure_ascii=False)[:300])
    else:
        print(__doc__)
