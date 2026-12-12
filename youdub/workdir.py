# -*- coding: utf-8 -*-
"""视频工作目录约定。

每条视频的所有输入、中间产物、进度记录都放在同一个目录里（<root>/<作者>/<日期> <标题>/），
各步骤只通过这个目录里的文件交接，所以流程可以从任何一步接着跑，换台机器拷走目录也能继续。

    download.mp4 / download.info.json / download.jpg    输入视频与元数据（000 下载或 run.py --input 导入）
    audio.wav / audio_vocals.wav / audio_instruments.wav 010 人声分离
    transcript.json                                      020 语音识别（英文原文 + 说话人）
    summary.json / translation.json                      030 摘要与翻译
    subtitles_zh.srt / subtitles_en.srt / .subtitle_review.json   035 人工审校
    subtitle_style.json                                  硬字幕样式（字幕编辑器保存，050 读取）
    SPEAKER/ / wavs/ / audio_tts.wav / audio_combined.wav 040 配音（含声音克隆参考片段）
    tts_timing.json / wavs/attempts/                     040/045 变速统计、按字数重译前的旧配音
    volc_speakers.json / volc_voices.json / volc_ref/    044 火山复刻：槽位分配、训练记录、中文样本
    subtitles.srt / subtitles.ass / video.mp4            050 合成
    video.txt / video.png                                060 投稿信息
    bilibili.json                                        070 上传结果
    youdub_status.json                                   进度记录：每一步的完成时间、耗时、参数

某一步是否完成以产物文件是否存在为准（删掉产物即可让那一步重做）；
youdub_status.json 只是记录，方便查看和排查。
"""
import json
import os
import time

STATUS_FILE = 'youdub_status.json'

# 步骤 → 判断完成的产物（全部存在才算完成）
STEP_OUTPUTS = {
    'download': ['download.mp4'],
    'separate': ['audio_vocals.wav', 'audio_instruments.wav'],
    'transcribe': ['transcript.json'],
    'translate': ['translation.json', 'summary.json'],
    'review': ['subtitles_zh.srt', 'subtitles_en.srt'],
    'tts': ['audio_combined.wav'],
    'synthesize': ['video.mp4'],
    'info': ['video.txt'],
    'upload': ['bilibili.json'],
}
STEP_NAMES = {
    'download': '下载', 'separate': '人声分离', 'transcribe': '语音识别', 'translate': '摘要翻译',
    'review': '字幕审校', 'tts': '配音', 'synthesize': '合成视频', 'info': '投稿信息', 'upload': '上传',
}


def is_workdir(folder):
    return os.path.isfile(os.path.join(folder, 'download.mp4'))


def find_workdirs(root):
    """root 下所有视频工作目录（含 download.mp4），按修改时间倒序。"""
    found = []
    for r, d, files in os.walk(root):
        if 'download.mp4' in files:
            found.append(r)
            d[:] = []
    return sorted(found, key=lambda p: os.path.getmtime(p), reverse=True)


def load_status(folder):
    p = os.path.join(folder, STATUS_FILE)
    if os.path.exists(p):
        try:
            with open(p, 'r', encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    return {'steps': {}, 'history': []}


def record(folder, step, seconds=None, **params):
    """记录某一步的完成情况。"""
    st = load_status(folder)
    entry = {'finished_at': time.strftime('%Y-%m-%d %H:%M:%S')}
    if seconds is not None:
        entry['seconds'] = round(seconds, 1)
    if params:
        entry['params'] = params
    st.setdefault('steps', {})[step] = entry
    st.setdefault('history', []).append(dict(entry, step=step))
    st['history'] = st['history'][-200:]
    with open(os.path.join(folder, STATUS_FILE), 'w', encoding='utf-8') as f:
        json.dump(st, f, ensure_ascii=False, indent=2)


def step_done(folder, step):
    return all(os.path.exists(os.path.join(folder, f)) for f in STEP_OUTPUTS[step])


def progress(folder):
    """[(步骤, 中文名, 是否完成, 记录)]"""
    st = load_status(folder).get('steps', {})
    return [(s, STEP_NAMES[s], step_done(folder, s), st.get(s)) for s in STEP_OUTPUTS]


def progress_text(folder):
    lines = []
    for s, name, done, rec in progress(folder):
        mark = '✅' if done else '⬜'
        extra = ''
        if rec and done:
            extra = f"  {rec.get('finished_at', '')}"
            if 'seconds' in rec:
                extra += f"，{rec['seconds']}s"
        lines.append(f'{mark} {name}（{s}）{extra}')
    return '\n'.join(lines)
