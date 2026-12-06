# -*- coding: utf-8 -*-
"""翻译之后的人工审校环节：把字幕导出成 SRT 供编辑，继续流程前再把改动导回。

导出（翻译完成后自动进行）：
    subtitles_zh.srt   中文字幕，每条对应一句配音。改这里的文字（也可以改时间、拆分或合并条目），
                       配音和成片字幕都以它为准。
    subtitles_en.srt   英文原文字幕（语音识别结果），供对照；改动会写回 transcript.json。
    summary.json       中文标题、简介、标签，可直接编辑（投稿信息和上传会用到）。

导入（继续流程、开始配音之前自动进行）：
    检测到 SRT 有改动时，重建 translation.json / transcript.json，
    并删除旧的配音和成片（wavs/、audio_tts.wav、audio_combined.wav、subtitles.srt、video.mp4），
    让后面的步骤按新字幕重做。没有改动则什么都不做。
"""
import hashlib
import json
import os
import re
import shutil

from loguru import logger

ZH_SRT = 'subtitles_zh.srt'
EN_SRT = 'subtitles_en.srt'
STATE = '.subtitle_review.json'          # 记录上次导出/导入时 SRT 的指纹
DOWNSTREAM = ['wavs', 'audio_tts.wav', 'audio_combined.wav', 'subtitles.srt', 'video.mp4']

_TIME = re.compile(r'(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)')


# ---------------------------------------------------------------- SRT 读写

def _ts(sec):
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f'{h:02}:{m:02}:{s:02},{ms:03}'


def write_srt(items, path, key):
    with open(path, 'w', encoding='utf-8') as f:
        for i, it in enumerate(items, 1):
            f.write(f'{i}\n{_ts(it["start"])} --> {_ts(it["end"])}\n{it[key].strip()}\n\n')


def read_srt(path, joiner):
    with open(path, 'r', encoding='utf-8-sig') as f:
        blocks = re.split(r'\n\s*\n', f.read().replace('\r\n', '\n').strip())
    items = []
    for b in blocks:
        lines = [x for x in b.split('\n') if x.strip()]
        for k, line in enumerate(lines):
            m = _TIME.search(line)
            if m:
                g = [int(x) for x in m.groups()]
                start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
                end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
                text = joiner.join(x.strip() for x in lines[k + 1:]).strip()
                if text:
                    items.append({'start': round(start, 3), 'end': round(end, 3), 'text': text})
                break
    return items


def _hash(path):
    with open(path, 'rb') as f:
        return hashlib.sha1(f.read()).hexdigest()


def _load_state(folder):
    p = os.path.join(folder, STATE)
    if os.path.exists(p):
        with open(p, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def _save_state(folder):
    state = {name: _hash(os.path.join(folder, name))
             for name in (ZH_SRT, EN_SRT) if os.path.exists(os.path.join(folder, name))}
    with open(os.path.join(folder, STATE), 'w', encoding='utf-8') as f:
        json.dump(state, f, indent=2)


# ---------------------------------------------------------------- 导出

def export_subtitles(folder, force=False):
    """把 translation.json / transcript.json 导出为可编辑的 SRT。已存在则不覆盖（除非 force）。"""
    tr_path = os.path.join(folder, 'translation.json')
    ts_path = os.path.join(folder, 'transcript.json')
    if not os.path.exists(tr_path):
        return False
    zh, en = os.path.join(folder, ZH_SRT), os.path.join(folder, EN_SRT)
    if os.path.exists(zh) and not force:
        return True
    with open(tr_path, 'r', encoding='utf-8') as f:
        write_srt(json.load(f), zh, 'translation')
    with open(ts_path, 'r', encoding='utf-8') as f:
        write_srt(json.load(f), en, 'text')
    _save_state(folder)
    logger.info(f'字幕已导出，可编辑后继续：\n  {zh}\n  {en}\n  {os.path.join(folder, "summary.json")}')
    return True


def export_all_under_folder(root):
    for r, d, files in os.walk(root):
        if 'translation.json' in files:
            export_subtitles(r)


# ---------------------------------------------------------------- 导入

def _overlap(a, b):
    return max(0.0, min(a['end'], b['end']) - max(a['start'], b['start']))


def _nearest(item, pool):
    best = max(pool, key=lambda x: (_overlap(item, x), -abs(x['start'] - item['start'])))
    return best


def _invalidate(folder):
    removed = []
    for name in DOWNSTREAM:
        p = os.path.join(folder, name)
        if os.path.isdir(p):
            shutil.rmtree(p)
            removed.append(name)
        elif os.path.exists(p):
            os.remove(p)
            removed.append(name)
    if removed:
        logger.info(f'字幕有改动，已删除旧的配音和成片：{", ".join(removed)}')


def import_subtitles(folder):
    """若 SRT 自上次导出/导入后被修改，则写回 JSON 并清理下游产物。返回是否有改动。"""
    zh, en = os.path.join(folder, ZH_SRT), os.path.join(folder, EN_SRT)
    if not os.path.exists(zh):
        return False
    state = _load_state(folder)
    zh_changed = state.get(ZH_SRT) != _hash(zh)
    en_changed = os.path.exists(en) and state.get(EN_SRT) != _hash(en)
    if not (zh_changed or en_changed):
        return False

    ts_path = os.path.join(folder, 'transcript.json')
    with open(ts_path, 'r', encoding='utf-8') as f:
        transcript = json.load(f)

    if en_changed:
        en_items = read_srt(en, ' ')
        for it in en_items:
            src = _nearest(it, transcript)
            it['speaker'] = src.get('speaker', 'SPEAKER_00')
        transcript = en_items
        with open(ts_path, 'w', encoding='utf-8') as f:
            json.dump(transcript, f, indent=4, ensure_ascii=False)
        logger.info(f'已把 {EN_SRT} 的修改写回 transcript.json（{len(transcript)} 条）')
        # 参考音频的文字来自原文，原文改了就重新挑选
        for name in os.listdir(os.path.join(folder, 'SPEAKER')) if os.path.isdir(os.path.join(folder, 'SPEAKER')) else []:
            if name.endswith('_ref.wav') or name.endswith('_ref.json'):
                os.remove(os.path.join(folder, 'SPEAKER', name))

    zh_items = read_srt(zh, '')
    translation = []
    for it in zh_items:
        src = _nearest(it, transcript)
        translation.append({
            'start': it['start'], 'end': it['end'],
            'text': src['text'], 'speaker': src.get('speaker', 'SPEAKER_00'),
            'translation': it['text'],
        })
    with open(os.path.join(folder, 'translation.json'), 'w', encoding='utf-8') as f:
        json.dump(translation, f, indent=2, ensure_ascii=False)
    logger.info(f'已把 {ZH_SRT} 导入 translation.json（{len(translation)} 条）')

    _invalidate(folder)
    _save_state(folder)
    return True


def import_all_under_folder(root):
    for r, d, files in os.walk(root):
        if ZH_SRT in files:
            import_subtitles(r)
