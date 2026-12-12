# coding=utf-8
"""火山引擎（豆包语音）声音复刻：用原视频里每个说话人的人声训练复刻音色，再用该音色合成中文。

前提：
- .env 里有 BYTEDANCE_APPID、BYTEDANCE_ACCESS_TOKEN，并在控制台开通了「语音合成」和「声音复刻」。
- 控制台「声音复刻」页面里有可用的音色槽位（S_ 开头的音色 ID）。每个说话人占一个槽位（付费资源），
  接口不能自动分配，需要手动把 ID 写进视频目录的 volc_speakers.json：
      {"SPEAKER_00": "S_xxxxxxx", "SPEAKER_01": "S_yyyyyyy"}

样本语言很重要：复刻音色会连同口音一起复刻。直接用英文原声训练，合成的中文声调错乱、像外国人说中文；
训练时把 language 设成中文也没用（反而发音更乱）。所以默认用「中文参考音频」训练：
先用本地 CosyVoice 把视频配一遍中文（音色已接近原声、声调地道），再从中截取每个说话人约 20 秒的中文配音上传。

默认流程（TTS_BACKEND=volc_clone，无需手工步骤）：
    python run.py --input talk.mp4 --no_review
    配音步骤第一次遇到该视频时自动：分配音色槽位 → 用 CosyVoice 以原声克隆，配出每个说话人的中文候选句 →
    Whisper 打分挑出最地道的约 20 秒 → 上传训练（language=0）→ 用复刻音色配全片。
    槽位不够的说话人（按说话时长排序，最少的排在后面）改用 CosyVoice 直接配音。

手工命令（可选）：
    python -m youdub.step044_tts_volc_clone train "<视频目录>" [--zh-ref "<已用 CosyVoice 配好的目录>"]
    python -m youdub.step044_tts_volc_clone status "<视频目录>"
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
# 样本语言：0 中文 1 英文 2 日语 …，须与上传样本的实际语言一致
LANG_ZH, LANG_EN = 0, 1
ZH_REF_SECONDS = 20

# 可用的复刻音色槽位（控制台「声音复刻」页的 S_ 音色 ID），逗号分隔；视频目录里的 volc_speakers.json 优先
SLOTS = [x.strip() for x in os.getenv('VOLC_CLONE_SLOTS', 'S_hA3YLVWn2,S_9quXLVWn2,S_3jcXLVWn2,S_5kWWLVWn2,S_V8DWLVWn2,'
                                            'S_LXjWLVWn2,S_NY3WLVWn2,S_PZNVLVWn2,S_Z8AVLVWn2,S_5elVLVWn2').split(',') if x.strip()]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 记录每个槽位当前训练的是哪个视频：槽位被别的视频重训后，回到旧视频重配时会自动重训
SLOT_OWNER_FILE = os.path.join(ROOT, 'volc_slot_owner.json')
ZH_CAND_SECONDS = 45           # 自动模式下每个说话人先用 CosyVoice 配这么多秒的候选句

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


def upload(speaker_id, ref_wav, language):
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


def speaker_seconds(folder):
    """各说话人在原视频里的说话总时长（秒），从多到少排列。"""
    name = 'translation.json' if os.path.exists(os.path.join(folder, 'translation.json')) else 'transcript.json'
    with open(os.path.join(folder, name), encoding='utf-8') as f:
        lines = json.load(f)
    total = {}
    for x in lines:
        spk = x.get('speaker', 'SPEAKER_00')
        total[spk] = total.get(spk, 0) + x.get('orig_end', x['end']) - x.get('orig_start', x['start'])
    return dict(sorted(total.items(), key=lambda kv: -kv[1]))


def load_speakers(folder, auto=True):
    """{说话人: 槽位 ID 或 None}。None 表示没有槽位，用 CosyVoice 配音。
    优先读视频目录的 volc_speakers.json；没有时按说话时长从多到少依次分配 VOLC_CLONE_SLOTS，并写入该文件。"""
    path = os.path.join(folder, SPEAKERS_FILE)
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    if not auto or not SLOTS:
        raise FileNotFoundError(f'缺少 {path}，也没有设置 VOLC_CLONE_SLOTS')
    secs = speaker_seconds(folder)
    speakers = {spk: (SLOTS[i] if i < len(SLOTS) else None) for i, spk in enumerate(secs)}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(speakers, f, indent=2, ensure_ascii=False)
    for spk, sec in secs.items():
        logger.info(f'{spk} 说话 {sec:.0f}s -> {speakers[spk] or "无槽位，用 CosyVoice"}')
    if len(secs) > len(SLOTS):
        logger.warning(f'{len(secs)} 个说话人，只有 {len(SLOTS)} 个复刻槽位；其余 {len(secs) - len(SLOTS)} 个用 CosyVoice 配音')
    return speakers


# 说话人在视频里的中文配音不足 ZH_REF_SECONDS 时，用 CosyVoice 以其音色补录这些句子当候选
EXTRA_SENTENCES = [
    '后来法医的报告出来了，证实了我们最担心的事情。', '这种案子，最初的四十八小时是最关键的。',
    '我们一直没有放弃，因为我们欠她的家人一个交代。', '说实话，当时我们心里都很清楚，情况不太妙。',
    '我们把周围几个街区都走访了一遍，每户人家都问过。', '我们到现场的时候，停车场里只剩下她那一辆车。',
    '我们询问了商场里所有的店员，但没有人看到她离开。', '车钥匙还插在点火开关上，钱包和书包都放在座位上。',
]
_whisper = None


def mandarin_score(path):
    """Whisper 判定为普通话的置信度（0~1），用来衡量口音/声调是否地道。"""
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        _whisper = WhisperModel('large-v3', download_root='models/ASR/whisper', device='cpu', compute_type='int8')
    _, info = _whisper.transcribe(path, beam_size=1)
    return info.language_probability if info.language == 'zh' else 0.0


def _cosy(folder, speaker, text, path):
    """用 CosyVoice 以该说话人的原声片段零样本克隆，合成一句中文到 path。"""
    from .step043_tts_cosyvoice import ensure_server, get_reference, URL
    ref_wav, ref_text = get_reference(folder, speaker)
    ensure_server()
    r = requests.post(f'{URL}/tts', json={'text': text, 'output_path': os.path.abspath(path),
                                         'prompt_wav': os.path.abspath(ref_wav), 'prompt_text': ref_text,
                                         'speed': 1.0}, timeout=600).json()
    return bool(r.get('ok'))


def _cosyvoice_takes(zh_ref_folder, speaker, out_dir, takes=2):
    paths = []
    for i, text in enumerate(EXTRA_SENTENCES):
        for k in range(takes):          # CosyVoice 每次采样不同，多录几遍挑最好的
            path = os.path.abspath(os.path.join(out_dir, f'{speaker}_extra_{i}_{k}.wav'))
            if os.path.exists(path) or _cosy(zh_ref_folder, speaker, text, path):
                paths.append(path)
    return paths


def _cosyvoice_own_lines(folder, speaker, out_dir, seconds=ZH_CAND_SECONDS):
    """自动模式：用 CosyVoice 以该说话人原声零样本克隆，配出他自己的若干句译文，当训练样本候选。
    挑 2~12 秒、字数较多的句子，配到约 seconds 秒为止。"""
    from .step040_tts import preprocess_text
    with open(os.path.join(folder, 'translation.json'), encoding='utf-8') as f:
        lines = json.load(f)
    own = [(i, x) for i, x in enumerate(lines) if x['speaker'] == speaker]
    dur = lambda x: x.get('orig_end', x['end']) - x.get('orig_start', x['start'])
    good = sorted((p for p in own if 2 <= dur(p[1]) <= 12), key=lambda p: -len(p[1]['translation']))
    good += [p for p in own if p not in good]
    os.makedirs(out_dir, exist_ok=True)
    paths, total = [], 0.0
    import librosa
    for i, x in good:
        if total >= seconds:
            break
        path = os.path.join(out_dir, f'{i:04d}.wav')
        if not os.path.exists(path) and not _cosy(folder, speaker, preprocess_text(x['translation']), path):
            logger.warning(f'CosyVoice 候选句 {i} 失败')
            continue
        paths.append(path)
        total += librosa.get_duration(path=path)
    return paths


def build_zh_reference(zh_ref_folder, speaker, out_path, max_seconds=ZH_REF_SECONDS, min_score=0.9, cands=None):
    """拼出该说话人约 max_seconds 秒、发音最地道的中文样本。
    候选 = cands（自动模式：CosyVoice 新配的句子），或中文参考目录里该说话人的配音（translation.json + wavs/NNNN.wav）；
    不够时用 CosyVoice 补录 EXTRA_SENTENCES。
    按 mandarin_score 从高到低挑选，低于 min_score 的尽量不用（CosyVoice 偶尔也会带出原声口音）。"""
    import librosa
    from .utils import save_wav
    if cands is None:
        with open(os.path.join(zh_ref_folder, 'translation.json'), encoding='utf-8') as f:
            lines = json.load(f)
        cands = [os.path.join(zh_ref_folder, 'wavs', f'{i:04d}.wav') for i, line in enumerate(lines)
                 if line['speaker'] == speaker and os.path.exists(os.path.join(zh_ref_folder, 'wavs', f'{i:04d}.wav'))]
    cands = list(cands)
    if sum(librosa.get_duration(path=c) for c in cands) < max_seconds:
        logger.info(f'{speaker} 中文配音不足 {max_seconds}s，用 CosyVoice 补录候选')
        cands += _cosyvoice_takes(zh_ref_folder, speaker, os.path.dirname(out_path))
    if not cands:
        return None
    scored = sorted(((mandarin_score(c), c) for c in cands), reverse=True)
    parts, total, used, seen = [], 0.0, [], set()
    for score, path in scored:
        if total >= max_seconds or (score < min_score and total >= max_seconds / 2):
            break
        key = path.rsplit('_', 1)[0] if '_extra_' in path else path
        if key in seen:                  # 同一句只取一遍，样本内容更丰富
            continue
        seen.add(key)
        wav, _ = librosa.load(path, sr=SAMPLE_RATE)
        wav, _ = librosa.effects.trim(wav, top_db=35)
        parts += [wav, np.zeros(int(0.3 * SAMPLE_RATE))]
        total += len(wav) / SAMPLE_RATE
        used.append(f'{os.path.basename(path)}:{score:.2f}')
    wav = np.concatenate(parts)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    save_wav(wav * 0.9 / max(1e-4, np.abs(wav).max()), out_path)
    logger.info(f'{speaker} 中文参考 {total:.1f}s：{", ".join(used)}')
    return out_path


def _load_owner():
    if os.path.exists(SLOT_OWNER_FILE):
        with open(SLOT_OWNER_FILE, encoding='utf-8') as f:
            return json.load(f)
    return {}


def _set_owner(slot, folder, speaker):
    owner = _load_owner()
    owner[slot] = {'folder': os.path.abspath(folder), 'speaker': speaker, 'time': time.strftime('%Y-%m-%d %H:%M:%S')}
    with open(SLOT_OWNER_FILE, 'w', encoding='utf-8') as f:
        json.dump(owner, f, indent=2, ensure_ascii=False)


def train_folder(folder, speakers=None, zh_ref_folder=None, auto_zh=True, only=None, voices=None):
    """为目录里每个有槽位的说话人上传样本并训练，结果写入 volc_voices.json。
    样本来源（按优先级）：zh_ref_folder 里已配好的中文；auto_zh 时现场用 CosyVoice 配候选句（默认）；都没有时用英文原声。
    only：只训练这些说话人，其余沿用 voices 里已有的结果。"""
    speakers = speakers or load_speakers(folder)
    voices = dict(voices or {})
    for speaker, speaker_id in speakers.items():
        if not speaker_id:
            voices[speaker] = None
            continue
        if only is not None and speaker not in only:
            continue
        t0 = time.time()
        ref, language = None, LANG_ZH
        out = os.path.join(folder, 'volc_ref', f'{speaker}_zh.wav')
        if zh_ref_folder:
            ref = build_zh_reference(zh_ref_folder, speaker, out)
        elif auto_zh:
            cands = _cosyvoice_own_lines(folder, speaker, os.path.join(folder, 'volc_ref', 'cosy', speaker))
            ref = build_zh_reference(folder, speaker, out, cands=cands)
        if ref is None:
            logger.warning(f'{speaker} 用英文原声训练，合成中文会带口音')
            ref = prepare_reference(os.path.join(folder, 'SPEAKER', f'{speaker}.wav'),
                                    os.path.join(folder, 'volc_ref', f'{speaker}.wav'))
            language = LANG_EN
        t1 = time.time()
        try:
            left = get_voice(speaker_id).get('available_training_times')
            logger.info(f'{speaker_id} 剩余训练次数：{left}')
        except Exception as e:
            logger.warning(f'查询 {speaker_id} 失败：{e}')
        logger.info(f'上传 {speaker} -> {speaker_id}（样本 {ref}）')
        upload(speaker_id, ref, language)
        info = wait_ready(speaker_id)
        _set_owner(speaker_id, folder, speaker)
        voices[speaker] = {'speaker_id': speaker_id, 'resource_id': resource_id_for(info), 'reference': ref,
                           'reference_seconds': round(t1 - t0, 1), 'train_seconds': round(time.time() - t1, 1)}
        logger.info(f'{speaker} 训练完成：{voices[speaker]}')
        with open(os.path.join(folder, 'volc_voices.json'), 'w', encoding='utf-8') as f:   # 每训完一个就存，中断可续
            json.dump(voices, f, indent=2, ensure_ascii=False)
    with open(os.path.join(folder, 'volc_voices.json'), 'w', encoding='utf-8') as f:
        json.dump(voices, f, indent=2, ensure_ascii=False)
    return voices


def _needs_training(folder, speakers, voices):
    """返回需要（重新）训练的说话人：有槽位但没训练过、槽位变了，或槽位后来被别的视频重训过。"""
    owner = _load_owner()
    todo = set()
    for spk, slot in speakers.items():
        if not slot:
            continue
        v = voices.get(spk)
        o = owner.get(slot)
        if not v or v.get('speaker_id') != slot:
            todo.add(spk)
        elif o and (o['folder'] != os.path.abspath(folder) or o['speaker'] != spk):
            logger.warning(f'{slot} 现在是 {o["folder"]} 的 {o["speaker"]}，重新训练')
            todo.add(spk)
    return todo


_voice_cache = {}


def _voice_for(folder, speaker):
    if folder not in _voice_cache:
        speakers = load_speakers(folder)
        path = os.path.join(folder, 'volc_voices.json')
        voices = {}
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                voices = json.load(f)
        todo = _needs_training(folder, speakers, voices)
        if todo or set(speakers) - set(voices):
            voices = train_folder(folder, speakers, only=todo, voices=voices)
        _voice_cache[folder] = voices
    return _voice_cache[folder].get(speaker)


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
    if voice is None:                    # 没分到槽位的说话人
        from .step043_tts_cosyvoice import tts as cosy_tts
        return cosy_tts(text, output_path, speaker_wav)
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
        zh_ref = sys.argv[sys.argv.index('--zh-ref') + 1] if '--zh-ref' in sys.argv else None
        print(json.dumps(train_folder(sys.argv[2], zh_ref_folder=zh_ref), indent=2, ensure_ascii=False))
    elif len(sys.argv) >= 3 and sys.argv[1] == 'status':
        for spk, sid in load_speakers(sys.argv[2], auto=False).items():
            if not sid:
                print(spk, '无槽位（CosyVoice）')
                continue
            print(spk, json.dumps(get_voice(sid), ensure_ascii=False)[:300])
    else:
        print(__doc__)
