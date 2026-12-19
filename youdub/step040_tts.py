import json
import os
import re
import librosa

from loguru import logger
import numpy as np

from .utils import save_wav, save_wav_norm

# TTS 后端：volc_clone（默认，火山引擎声音复刻，自动用 CosyVoice 中文样本训练，见 docs/volc_voice_clone.md）
# / cosyvoice（本地 CosyVoice3 声音克隆）/ bytedance（火山引擎预置音色）/ xtts
TTS_BACKEND = os.getenv('TTS_BACKEND', 'volc_clone').lower()


def bytedance_tts(*args, **kwargs):
    from .step041_tts_bytedance import tts  # 按需导入：会加载 pyannote 并需要火山引擎密钥
    return tts(*args, **kwargs)


def volc_clone_tts(*args, **kwargs):
    from .step044_tts_volc_clone import tts
    return tts(*args, **kwargs)


def xtts_tts(*args, **kwargs):
    from .step042_tts_xtts import tts
    return tts(*args, **kwargs)


def cosyvoice_tts(*args, **kwargs):
    from .step043_tts_cosyvoice import tts
    return tts(*args, **kwargs)


def init_TTS():
    if TTS_BACKEND == 'cosyvoice':
        from .step043_tts_cosyvoice import init_TTS as init
    elif TTS_BACKEND == 'xtts':
        from .step042_tts_xtts import init_TTS as init
    else:
        return
    init()
from .cn_tx import TextNorm
try:
    from audiostretchy.stretch import stretch_audio
except ImportError:  # audiostretchy >= 1.3 把函数移到了 audiostretchy.core
    from audiostretchy.core import stretch_audio
normalizer = TextNorm()
def preprocess_text(text):
    text = text.replace('AI', '人工智能')
    text = re.sub(r'(?<!^)([A-Z])', r' \1', text)
    text = normalizer(text)
    # 使用正则表达式在字母和数字之间插入空格
    text = re.sub(r'(?<=[a-zA-Z])(?=\d)|(?<=\d)(?=[a-zA-Z])', ' ', text)
    return text
    
    
# 配音变速范围（倍速，>1 加快）。超出范围的句子先按字数约束重新翻译再配音（step045，最多 TTS_FIT_ROUNDS 轮）；
# 仍超出的不硬压/硬拉，句子自然延长，后面的句子整体顺延，由句间空隙吸收偏移
MIN_SPEED = float(os.getenv('TTS_MIN_SPEED', '0.9'))
MAX_SPEED = float(os.getenv('TTS_MAX_SPEED', '1.1'))
SILENCE_PAD = 0.05   # 裁掉首尾静音后两端各留的秒数
# 英文句子结束时间常偏早，后面还有停顿：配音可以延伸进到下一句开始前的空隙（最多 MAX_EXTEND 秒，并留 NEXT_GAP 秒间隔）
MAX_EXTEND = float(os.getenv('TTS_MAX_EXTEND', '1.0'))
NEXT_GAP = 0.1


def time_window(lines, i):
    """第 i 句可用的时长 (原句时长, 最长可用时长)。在 [原句时长, 最长可用时长] 之内的配音不用变速。"""
    x = lines[i]
    orig = x['orig_end'] - x['orig_start']
    limit = x['orig_end'] + MAX_EXTEND
    if i + 1 < len(lines):
        limit = min(limit, lines[i + 1]['orig_start'] - NEXT_GAP)
    return orig, max(orig, limit - x['orig_start'])


def needed_speed(length, orig, avail):
    """配音时长 length 放进窗口 [orig, avail] 需要的倍速：窗口内为 1，太长按 avail 算，太短按 orig 算。"""
    if length <= 0 or orig <= 0:
        return 1.0
    return length / min(max(length, orig), avail)


def trim_silence(wav, sample_rate, top_db=40, pad=SILENCE_PAD):
    """去掉 TTS 输出首尾的静音（通常各有 0.2～0.4 秒），减少无谓的变速。"""
    if len(wav) == 0:
        return wav
    _, (a, b) = librosa.effects.trim(wav, top_db=top_db)
    p = int(pad * sample_rate)
    return wav[max(0, a - p):min(len(wav), b + p)]


def adjust_audio_length(wav_path, desired_length, sample_rate=24000,
                        min_speed=MIN_SPEED, max_speed=MAX_SPEED, max_length=None):
    """把一句配音尽量调到 desired_length 秒（给了 max_length 时，落在 [desired_length, max_length] 内即可），
    倍速限制在 [min_speed, max_speed]。
    返回 (音频, 实际时长, 需要的倍速)；实际时长可能比 desired_length 长或短（需要的倍速超出范围时）。"""
    wav, sample_rate = librosa.load(wav_path, sr=sample_rate)
    wav = trim_silence(wav, sample_rate)
    current_length = len(wav) / sample_rate
    if current_length <= 0 or desired_length <= 0:
        return wav, current_length, 1.0
    need = needed_speed(current_length, desired_length, max_length or desired_length)
    speed = min(max(need, min_speed), max_speed)
    if abs(speed - 1) < 0.02:
        return wav, current_length, need
    trimmed_path = wav_path.replace('.wav', '_trimmed.wav')
    target_path = wav_path.replace('.wav', '_adjusted.wav')
    save_wav(wav, trimmed_path)
    stretch_audio(trimmed_path, target_path, ratio=1 / speed, sample_rate=sample_rate)
    wav, sample_rate = librosa.load(target_path, sr=sample_rate)
    os.remove(trimmed_path)
    return wav, len(wav) / sample_rate, need

def _speech_rms(wav, sr=24000, floor_db=-45.0):
    """只统计有声帧（高于 floor_db）的均方根，避免停顿多少影响响度估计。"""
    n = sr // 20
    frames = wav[:len(wav) // n * n].reshape(-1, n)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
    active = rms[rms > 10 ** (floor_db / 20)]
    return float(np.sqrt(np.mean(active ** 2))) if len(active) else 0.0


def match_voice_level(tts_wav, vocal_wav):
    """把配音的响度（有声部分的 RMS）对齐到原片人声，使配音与伴奏的比例和原片一致。

    以前按峰值对齐：合成语音的峰均比低，同样峰值下比原人声响 6dB 左右，盖住了片头音乐等背景声。
    TTS_VOICE_GAIN_DB 可在此基础上再微调（默认 0，负数更轻）。"""
    ref, cur = _speech_rms(vocal_wav), _speech_rms(tts_wav)
    if ref <= 0 or cur <= 0:
        return tts_wav / max(1e-6, np.max(np.abs(tts_wav))) * np.max(np.abs(vocal_wav))
    gain = ref / cur * 10 ** (float(os.getenv('TTS_VOICE_GAIN_DB', '0')) / 20)
    logger.info(f'配音响度对齐原人声：增益 {20 * np.log10(gain):.1f} dB')
    return tts_wav * gain


def remix(folder):
    """不重新配音，只按当前响度规则重做 audio_tts.wav / audio_combined.wav（之后需重跑 synthesize）。"""
    tts_wav, _ = librosa.load(os.path.join(folder, 'audio_tts.wav'), sr=24000)
    vocal_wav, _ = librosa.load(os.path.join(folder, 'audio_vocals.wav'), sr=24000)
    instruments_wav, _ = librosa.load(os.path.join(folder, 'audio_instruments.wav'), sr=24000)
    tts_wav = match_voice_level(tts_wav, vocal_wav)
    n = max(len(tts_wav), len(instruments_wav))
    tts_wav = np.pad(tts_wav, (0, n - len(tts_wav)))
    instruments_wav = np.pad(instruments_wav, (0, n - len(instruments_wav)))
    save_wav(tts_wav, os.path.join(folder, 'audio_tts.wav'))
    save_wav_norm(tts_wav + instruments_wav, os.path.join(folder, 'audio_combined.wav'))
    logger.info(f'已重新混音 {folder}')


def save_timing_report(folder, stats, fit=None):
    """变速统计写入 tts_timing.json：多少句需要的倍速超出 [MIN_SPEED, MAX_SPEED]、顺延了多少。"""
    fast = [x for x in stats if x['need'] > MAX_SPEED]
    slow = [x for x in stats if x['need'] < MIN_SPEED]
    shifted = [x for x in stats if x['shift'] > 0.05]
    worst = max(stats, key=lambda x: x['shift'], default=None)
    report = {
        'lines': len(stats), 'min_speed': MIN_SPEED, 'max_speed': MAX_SPEED,
        'too_long': len(fast), 'too_short': len(slow), 'shifted_lines': len(shifted),
        'max_shift': worst and worst['shift'], 'max_shift_line': worst and worst['i'],
        'mean_shift_of_shifted': round(sum(x['shift'] for x in shifted) / len(shifted), 3) if shifted else 0,
        'max_need': max((x['need'] for x in stats), default=None),
        'retranslation': fit,
        'per_line': stats,
    }
    with open(os.path.join(folder, 'tts_timing.json'), 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    logger.info(f'变速统计：{len(stats)} 句，需超过 {MAX_SPEED}x 的 {len(fast)} 句，需低于 {MIN_SPEED}x 的 {len(slow)} 句；'
                f'顺延 {len(shifted)} 句，最大顺延 {report["max_shift"]}s（第 {report["max_shift_line"]} 句）')
    return report


def generate_wavs(folder, force_bytedance=False):
    transcript_path = os.path.join(folder, 'translation.json')
    output_folder = os.path.join(folder, 'wavs')
    if not os.path.exists(output_folder):
        os.makedirs(output_folder)
    with open(transcript_path, 'r', encoding='utf-8') as f:
        transcript = json.load(f)
    speakers = set()
    
    for line in transcript:
        speakers.add(line['speaker'])
    num_speakers = len(speakers)
    logger.info(f'Found {num_speakers} speakers')
    
    def synth(i):
        line = transcript[i]
        speaker = line['speaker']
        text = preprocess_text(line['translation'])
        output_path = os.path.join(output_folder, f'{str(i).zfill(4)}.wav')
        speaker_wav = os.path.join(folder, 'SPEAKER', f'{speaker}.wav')
        if force_bytedance or TTS_BACKEND == 'bytedance':
            if num_speakers == 1:
                bytedance_tts(text, output_path, speaker_wav, voice_type='BV701_streaming')
            else:
                bytedance_tts(text, output_path, speaker_wav)
        elif TTS_BACKEND == 'volc_clone':
            volc_clone_tts(text, output_path, speaker_wav)
        elif TTS_BACKEND == 'xtts':
            xtts_tts(text, output_path, speaker_wav)
        else:
            cosyvoice_tts(text, output_path, speaker_wav)

    def measure(i):
        wav, sr = librosa.load(os.path.join(output_folder, f'{i:04d}.wav'), sr=24000)
        return len(trim_silence(wav, sr)) / sr

    for i, line in enumerate(transcript):
        # 原句时间只记一次：重跑配音时仍以英文原句时间为目标，而不是上次顺延后的时间
        line.setdefault('orig_start', line['start'])
        line.setdefault('orig_end', line['end'])
        synth(i)

    from .step045_fit_length import fit_lengths
    fit = fit_lengths(folder, transcript, synth, measure, MIN_SPEED, MAX_SPEED)
    with open(transcript_path, 'w', encoding='utf-8') as f:   # 先存一次重译结果，中途失败也不丢
        json.dump(transcript, f, indent=2, ensure_ascii=False)

    full_wav = np.zeros((0, ))
    stats = []
    for i, line in enumerate(transcript):
        speaker = line['speaker']
        output_path = os.path.join(output_folder, f'{str(i).zfill(4)}.wav')
        orig_start, orig_end = line['orig_start'], line['orig_end']
        last_end = len(full_wav) / 24000
        if orig_start > last_end:
            full_wav = np.concatenate((full_wav, np.zeros((int((orig_start - last_end) * 24000), ))))
        start = len(full_wav) / 24000          # 前一句超时则顺延到它结束
        orig, avail = time_window(transcript, i)
        wav, length, need = adjust_audio_length(output_path, orig, max_length=avail)
        full_wav = np.concatenate((full_wav, wav))
        line['start'] = round(start, 3)
        line['end'] = round(start + length, 3)
        shift = line['start'] - orig_start
        stats.append({'i': i, 'speaker': speaker, 'need': round(need, 3), 'shift': round(shift, 3),
                      'over': round(max(0.0, line['end'] - orig_end), 3)})
        if shift > 0.05 or abs(length - (orig_end - orig_start)) > 0.3:
            logger.info(f'第 {i} 句：原 {orig_start:.2f}-{orig_end:.2f}，配音 {line["start"]:.2f}-{line["end"]:.2f}'
                        f'（顺延 {shift:.2f}s）')

    save_timing_report(folder, stats, fit)
    vocal_wav, sr = librosa.load(os.path.join(folder, 'audio_vocals.wav'), sr=24000)
    full_wav = match_voice_level(full_wav, vocal_wav)
    save_wav(full_wav, os.path.join(folder, 'audio_tts.wav'))
    with open(transcript_path, 'w', encoding='utf-8') as f:
        json.dump(transcript, f, indent=2, ensure_ascii=False)
    # 重译改了中文、配音改了时间：重新导出字幕供审校（并更新指纹，下次 --resume 不会误判为人工修改）
    from .step035_subtitle_review import export_subtitles
    export_subtitles(folder, force=True)

    instruments_wav, sr = librosa.load(os.path.join(folder, 'audio_instruments.wav'), sr=24000)
    len_full_wav = len(full_wav)
    len_instruments_wav = len(instruments_wav)
    
    if len_full_wav > len_instruments_wav:
        # 如果 full_wav 更长，将 instruments_wav 延伸到相同长度
        instruments_wav = np.pad(
            instruments_wav, (0, len_full_wav - len_instruments_wav), mode='constant')
    elif len_instruments_wav > len_full_wav:
        # 如果 instruments_wav 更长，将 full_wav 延伸到相同长度
        full_wav = np.pad(
            full_wav, (0, len_instruments_wav - len_full_wav), mode='constant')
    combined_wav = full_wav + instruments_wav
    # combined_wav /= np.max(np.abs(combined_wav))
    save_wav_norm(combined_wav, os.path.join(folder, 'audio_combined.wav'))
    logger.info(f'Generated {os.path.join(folder, "audio_combined.wav")}')
        

def generate_all_wavs_under_folder(root_folder, force_bytedance=False):
    for root, dirs, files in os.walk(root_folder):
        if 'translation.json' in files and 'audio_combined.wav' not in files:
            generate_wavs(root, force_bytedance)
    return f'Generated all wavs under {root_folder}'

if __name__ == '__main__':
    folder = r'videos\TED-Ed\20211214 Would you raise the bird that murdered your children？ - Steve Rothstein'
    generate_wavs(folder, force_bytedance=False)
