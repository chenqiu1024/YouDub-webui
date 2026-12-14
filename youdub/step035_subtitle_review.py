# -*- coding: utf-8 -*-
"""翻译之后的人工审校环节：把字幕导出成 SRT 供编辑，继续流程前再把改动导回。

导出（翻译完成后自动进行）：
    subtitles_zh.srt   中文字幕，每条对应一句配音。改这里的文字（也可以改时间、拆分或合并条目），
                       配音和成片字幕都以它为准。
    subtitles_en.srt   英文字幕，与中文逐条对应（条数相同时按序号对应）。只改英文时不需要重新配音，
                       只会重做字幕和成片。
    summary.json       中文标题、简介、标签，可直接编辑（投稿信息和上传会用到）。

导入（继续流程、开始配音之前自动进行）：
    检测到 SRT 有改动时重建 translation.json。中文有改动：删除旧的配音和成片
    （audio_tts.wav、audio_combined.wav、subtitles.*、video.mp4）让后面按新字幕重做，
    wavs/ 里中文没变的句子保留，只重新合成改过的句子；
    只改了英文：只删除字幕和成片。没有改动则什么都不做。

字幕编辑器（subtitle_editor.py）也通过本模块的 save_translation 保存，规则相同。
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
VIDEO_OUTPUTS = ['subtitles.srt', 'subtitles.ass', 'video.mp4']
# translation.json 里随句子保留的记录：locked 人工改过、不再自动重译；fit_rounds / translation_first 自动重译的记录
META_KEYS = ['locked', 'fit_rounds', 'translation_first']
DOWNSTREAM = ['audio_tts.wav', 'audio_combined.wav'] + VIDEO_OUTPUTS   # wavs/ 由 _reuse_wavs 按句处理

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
    """把 translation.json 导出为可编辑的中英文 SRT（逐条对应）。已存在则不覆盖（除非 force）。"""
    tr_path = os.path.join(folder, 'translation.json')
    if not os.path.exists(tr_path):
        return False
    zh, en = os.path.join(folder, ZH_SRT), os.path.join(folder, EN_SRT)
    if os.path.exists(zh) and not force:
        return True
    with open(tr_path, 'r', encoding='utf-8') as f:
        items = json.load(f)
    write_srt(items, zh, 'translation')
    write_srt(items, en, 'text')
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


def _invalidate(folder, names=DOWNSTREAM):
    removed = []
    for name in names:
        p = os.path.join(folder, name)
        if os.path.isdir(p):
            shutil.rmtree(p)
            removed.append(name)
        elif os.path.exists(p):
            os.remove(p)
            removed.append(name)
    if removed:
        logger.info(f'字幕有改动，已删除需要重做的产物：{", ".join(removed)}')
    return removed


def _load_translation(folder):
    with open(os.path.join(folder, 'translation.json'), 'r', encoding='utf-8') as f:
        return json.load(f)


def _reuse_wavs(folder, old, new):
    """中文没变的句子保留已合成的配音（按新序号改名），只有改过的句子需要重新合成。"""
    wav_dir = os.path.join(folder, 'wavs')
    if not os.path.isdir(wav_dir):
        return 0
    pool = {}
    for i, x in enumerate(old):
        p = os.path.join(wav_dir, f'{i:04}.wav')
        if os.path.exists(p):
            pool.setdefault((x.get('speaker'), x['translation'].strip()), []).append(p)
    tmp = os.path.join(folder, '.wavs_keep')
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    kept = 0
    for i, x in enumerate(new):
        cands = pool.get((x.get('speaker'), x['translation'].strip()))
        if cands:
            shutil.move(cands.pop(0), os.path.join(tmp, f'{i:04}.wav'))
            kept += 1
    shutil.rmtree(wav_dir)
    os.rename(tmp, wav_dir)
    return kept


def save_translation(folder, rows):
    """保存新的字幕条目（start、end、text 英文、translation 中文、可选 speaker）。

    与原 translation.json 比较：中文或时间有变化 → 删除配音和成片；只有英文变化 → 只删除字幕和成片。
    同时重新导出 subtitles_zh.srt / subtitles_en.srt。返回 'audio'、'video' 或 None（无变化）。
    """
    old = _load_translation(folder)
    pool = old
    try:
        with open(os.path.join(folder, 'transcript.json'), 'r', encoding='utf-8') as f:
            pool = json.load(f) or old
    except (OSError, ValueError):
        pass
    old_by_zh = {(x.get('speaker'), x['translation'].strip()): x for x in old}
    new = []
    for i, r in enumerate(rows):
        zh, en = str(r.get('translation', '')).strip(), str(r.get('text', '')).strip()
        if not zh and not en:
            continue
        item = {'start': round(float(r['start']), 3), 'end': round(float(r['end']), 3)}
        if item['end'] <= item['start']:
            item['end'] = round(item['start'] + 0.5, 3)
        speaker = r.get('speaker') or (old[i].get('speaker') if i < len(old) and len(rows) == len(old)
                                        else _nearest(item, pool).get('speaker')) or 'SPEAKER_00'
        item.update(text=en or _nearest(item, pool).get('text', ''), speaker=speaker, translation=zh)
        # 条数不变、时间没改：保留英文原句时间（配音变速的目标），否则以新时间为目标
        same_row = len(rows) == len(old)
        if same_row and 'orig_start' in old[i] and \
                (round(old[i]['start'], 3), round(old[i]['end'], 3)) == (item['start'], item['end']):
            item['orig_start'], item['orig_end'] = old[i]['orig_start'], old[i]['orig_end']
        # 中文没变的句子沿用自动重译的记录；人工改过（或新增）的句子锁定，配音时不再按字数自动重译
        src = old[i] if same_row and old[i]['translation'].strip() == zh else old_by_zh.get((speaker, zh))
        if src:
            item.update({k: src[k] for k in META_KEYS if k in src})
        else:
            item['locked'] = True
        new.append(item)
    new.sort(key=lambda x: x['start'])

    key_audio = lambda rs: [(round(x['start'] * 1000), round(x['end'] * 1000), x['translation'].strip(), x.get('speaker')) for x in rs]
    key_video = lambda rs: [x['text'].strip() for x in rs]
    if key_audio(new) != key_audio(old):
        level = 'audio'
    elif key_video(new) != key_video(old):
        level = 'video'
    else:
        level = None
    if level:
        with open(os.path.join(folder, 'translation.json'), 'w', encoding='utf-8') as f:
            json.dump(new, f, indent=2, ensure_ascii=False)
        if level == 'audio':
            kept = _reuse_wavs(folder, old, new)
            if kept:
                logger.info(f'保留 {kept}/{len(new)} 句没改动的配音，只重新合成其余句子')
        _invalidate(folder, DOWNSTREAM if level == 'audio' else VIDEO_OUTPUTS)
    export_subtitles(folder, force=True)
    return level


def import_subtitles(folder):
    """若 SRT 自上次导出/导入后被修改，则写回 translation.json 并清理下游产物。返回是否有改动。"""
    zh, en = os.path.join(folder, ZH_SRT), os.path.join(folder, EN_SRT)
    if not os.path.exists(zh):
        return False
    state = _load_state(folder)
    zh_changed = state.get(ZH_SRT) != _hash(zh)
    en_changed = os.path.exists(en) and state.get(EN_SRT) != _hash(en)
    if not (zh_changed or en_changed):
        return False

    old = _load_translation(folder)
    zh_items = read_srt(zh, '')
    en_items = read_srt(en, ' ') if os.path.exists(en) else []
    aligned = len(en_items) == len(zh_items)
    rows = []
    for i, it in enumerate(zh_items):
        if aligned:
            text = en_items[i]['text']
        elif en_items:
            text = _nearest(it, en_items)['text']
        else:
            text = _nearest(it, old)['text']
        rows.append({'start': it['start'], 'end': it['end'], 'translation': it['text'], 'text': text,
                     'speaker': _nearest(it, old).get('speaker', 'SPEAKER_00')})
    level = save_translation(folder, rows)
    logger.info(f'已把 {ZH_SRT} / {EN_SRT} 导入 translation.json（{len(rows)} 条，'
                f'{"需要重新配音" if level == "audio" else "只需重做字幕和成片" if level else "内容无变化"}）')
    return bool(level)


def import_all_under_folder(root):
    for r, d, files in os.walk(root):
        if ZH_SRT in files:
            import_subtitles(r)
