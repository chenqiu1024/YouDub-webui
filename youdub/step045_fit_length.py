# -*- coding: utf-8 -*-
"""配音时长不合适时，按字数约束重新翻译再配音（在 step040 配音步骤里自动调用）。

每句配音（裁掉首尾静音后）要放进英文原句的时长里，倍速只允许在 TTS_MIN_SPEED～TTS_MAX_SPEED（默认 0.9～1.1）。
需要的倍速超出范围时：
    1. 用这句配音实测的语速（字/秒）估算能落在范围内的中文字数 [lo, hi]；
    2. 把这些句子连同上下文、原译文、字数范围一起交给翻译模型重新翻译（仍要求忠实、自然、上下文一致）；
    3. 用新译文重新配音、重新测量；还超出的进入下一轮，最多 TTS_FIT_ROUNDS 轮（默认 3）。
每句保留各轮里最接近范围的那一版（译文 + 配音）。最终仍超出的句子由 step040 按变速上限处理并顺延。

可选环境变量：
    TTS_FIT_ROUNDS   重译轮数，默认 3；0 表示不重译
    TTS_FIT_CHUNK    每次请求重译的句数，默认 25
"""
import json
import math
import os
import re
import shutil

from loguru import logger

ROUNDS = int(os.getenv('TTS_FIT_ROUNDS', '3'))
MIN_CHARS = int(os.getenv('TTS_FIT_MIN_CHARS', '4'))   # 极短的句子至少给这么多字，不再硬压
CHUNK = int(os.getenv('TTS_FIT_CHUNK', '25'))
_PUNCT = re.compile(r'[\s，。！？、；：,.!?;:“”"‘’\'（）()《》【】\[\]—…\-·~～]')


def count_chars(text):
    """配音字数：去掉标点和空格后的字符数（数字已在 preprocess_text 里转成汉字）。"""
    from .step040_tts import preprocess_text
    return len(_PUNCT.sub('', preprocess_text(text)))


def miss(need, lo, hi):
    """需要的倍速离允许范围有多远（对数距离，0 表示在范围内）。"""
    if need > hi:
        return math.log(need / hi)
    if need < lo:
        return math.log(lo / need)
    return 0.0


SCHEMA = {
    'type': 'object',
    'properties': {
        'translations': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {'id': {'type': 'integer'}, 'translation': {'type': 'string'}},
                'required': ['id', 'translation'],
                'additionalProperties': False,
            },
        },
    },
    'required': ['translations'],
    'additionalProperties': False,
}


def _llm_json(prompt):
    if os.getenv('TRANSLATION_BACKEND', '').lower() == 'codex':
        from .step031_translation_codex import run_codex_json
        return run_codex_json(prompt, SCHEMA)
    from openai import OpenAI
    client = OpenAI(base_url=os.getenv('OPENAI_API_BASE') or None, api_key=os.getenv('OPENAI_API_KEY'))
    r = client.chat.completions.create(model=os.getenv('MODEL_NAME', 'gpt-4o-mini'),
                                       messages=[{'role': 'user', 'content': prompt + '\n只输出 JSON。'}],
                                       response_format={'type': 'json_object'})
    return json.loads(r.choices[0].message.content)


def _context(lines, i, k=2):
    out = []
    for j in range(max(0, i - k), min(len(lines), i + k + 1)):
        if j != i:
            out.append(f'  [{"上" if j < i else "下"}文] {lines[j]["text"]} => {lines[j]["translation"]}')
    return '\n'.join(out)


def retranslate(summary, lines, jobs):
    """jobs: [(i, lo, hi)]。返回 {i: 新译文}。"""
    result = {}
    for s in range(0, len(jobs), CHUNK):
        part = jobs[s:s + CHUNK]
        items = []
        for i, lo, hi in part:
            x = lines[i]
            cur = count_chars(x['translation'])
            same = [y['translation'] for y in lines[max(0, i - 3):i + 4] if y is not x and y['text'] == x['text']]
            note = (f'\n  注意：这条只是整句英文被拆成的几条字幕之一，同一句的其余部分已译为：{" / ".join(same)}。'
                    f'只改写本条对应的那部分意思，不要重复其余部分。') if same else ''
            items.append(f'id={i}\n  英文：{x["text"]}\n  原译文（{cur} 字）：{x["translation"]}\n'
                         f'  要求：{lo}～{hi} 字（{"缩短" if cur > hi else "加长"}）{note}\n{_context(lines, i)}')
        prompt = (
            f'你是资深的中文配音字幕译者。视频标题：{summary.get("title", "")}。视频摘要：{summary.get("summary", "")[:600]}\n\n'
            '下面这些句子的中文译文配成语音后，和英文原句的时长差得太多。请重新翻译每条英文，使译文字数落在给定范围内'
            '（按字数计：汉字、数字读法各算一个字，不算标点）。\n'
            '要求：\n'
            '- 忠实于英文原意，不添加原文没有的信息；需要缩短时删去可省略的修饰和虚词、用更紧凑的说法，'
            '需要加长时用更完整自然的表达，不要硬凑无意义的字；\n'
            '- 语法正确，口语自然，像中文母语者说的话；再短的句子也要主谓完整、意思完整，不要省成电报体，'
            '实在放不下时宁可略超字数上限；\n'
            '- 加长时不要补出原文没有的人名、细节或重复的话；\n'
            '- 与上下文的人名、称谓、术语、语气保持一致，衔接通顺；\n'
            '- 只输出译文本身，不加引号或注释。\n\n'
            + '\n\n'.join(items) +
            '\n\n不要读取或修改任何文件，按 JSON 结构返回，translations 里每个 id 对应一条新译文。'
        )
        try:
            data = _llm_json(prompt)
        except Exception as e:
            logger.warning(f'重译失败（{len(part)} 句）：{e}')
            continue
        for x in data.get('translations', []):
            t = (x.get('translation') or '').replace('\n', '').strip()
            if int(x['id']) in {i for i, _, _ in part} and t:
                result[int(x['id'])] = t
    return result


def fit_lengths(folder, lines, synth, measure, min_speed, max_speed):
    """lines: translation.json 的条目（会就地改写 translation）。
    synth(i) 按 lines[i]['translation'] 合成 wavs/NNNN.wav；measure(i) 返回该句裁静音后的时长（秒）。
    返回统计信息。"""
    wav_dir = os.path.join(folder, 'wavs')
    att_dir = os.path.join(wav_dir, 'attempts')
    summary = {}
    if os.path.exists(os.path.join(folder, 'summary.json')):
        with open(os.path.join(folder, 'summary.json'), encoding='utf-8') as f:
            summary = json.load(f)
    from .step040_tts import time_window, needed_speed
    win = [time_window(lines, i) for i in range(len(lines))]
    target = [w[0] for w in win]
    avail = [w[1] for w in win]
    dur = [measure(i) for i in range(len(lines))]
    need = [needed_speed(dur[i], target[i], avail[i]) for i in range(len(lines))]
    # 每句的各版本：(偏差, 译文, 配音文件)
    best = {}
    out_all = [i for i in range(len(lines)) if miss(need[i], min_speed, max_speed) > 0]
    # 人工改过的句子（locked）和以前已经自动重译过的句子（fit_rounds）不再重译，超出部分交给变速和顺延
    locked = [i for i in out_all if lines[i].get('locked')]
    done = [i for i in out_all if 'fit_rounds' in lines[i] and not lines[i].get('locked')]
    out0 = [i for i in out_all if i not in set(locked) | set(done)]
    stats = {'initial_out_of_range': len(out_all), 'skipped_locked': len(locked), 'skipped_done': len(done),
             'rounds': []}
    logger.info(f'按 {min_speed}～{max_speed} 倍：{len(out_all)}/{len(lines)} 句超出范围，其中人工改过 {len(locked)} 句、'
                f'以前重译过 {len(done)} 句不再重译，需要重译 {len(out0)} 句')
    if ROUNDS <= 0 or not out0:
        return stats

    # 说话人平均语速，用于很短的句子（单句实测不稳定）
    rate_spk = {}
    for i, x in enumerate(lines):
        c = count_chars(x['translation'])
        if dur[i] > 1.5 and c:
            rate_spk.setdefault(x['speaker'], []).append(c / dur[i])
    rate_spk = {k: sorted(v)[len(v) // 2] for k, v in rate_spk.items()}

    pending = out0
    for rnd in range(1, ROUNDS + 1):
        jobs = []
        for i in pending:
            c = count_chars(lines[i]['translation'])
            rate = c / dur[i] if dur[i] > 1.5 and c else rate_spk.get(lines[i]['speaker'], 4.5)
            hi = max(min(MIN_CHARS, c), math.floor(rate * avail[i] * max_speed))
            lo = min(hi, max(1, math.ceil(rate * target[i] * min_speed)))
            if need[i] > max_speed and c <= MIN_CHARS:
                continue                 # 已经够短了，不再硬压，交给变速和顺延
            jobs.append((i, lo, hi))
            best.setdefault(i, [(miss(need[i], min_speed, max_speed), lines[i]['translation'],
                                 os.path.join(wav_dir, f'{i:04d}.wav'))])
        if not jobs:
            break
        logger.info(f'第 {rnd} 轮重译 {len(jobs)} 句')
        new = retranslate(summary, lines, jobs)
        os.makedirs(att_dir, exist_ok=True)
        still = []
        for i, lo, hi in jobs:
            if i not in new or new[i] == lines[i]['translation']:
                still.append(i)
                continue
            wav = os.path.join(wav_dir, f'{i:04d}.wav')
            keep = os.path.join(att_dir, f'{i:04d}_r{rnd - 1}.wav')
            shutil.move(wav, keep)
            best[i] = [(m, t, keep if p == wav else p) for m, t, p in best[i]]
            lines[i].setdefault('translation_first', lines[i]['translation'])
            lines[i]['translation'] = new[i]
            try:
                synth(i)
            except Exception as e:
                logger.warning(f'第 {i} 句重配失败：{e}')
                shutil.copy(keep, wav)
                lines[i]['translation'] = best[i][0][1]
                still.append(i)
                continue
            dur[i] = measure(i)
            need[i] = needed_speed(dur[i], target[i], avail[i])
            m = miss(need[i], min_speed, max_speed)
            best[i].append((m, new[i], wav))
            logger.info(f'[{i}] {lo}～{hi} 字 -> {count_chars(new[i])} 字，需 {need[i]:.2f}x：{new[i]}')
            if m > 0:
                still.append(i)
        stats['rounds'].append({'round': rnd, 'asked': len(jobs), 'still_out': len(still)})
        logger.info(f'第 {rnd} 轮后仍超出范围：{len(still)} 句')
        pending = still
        if not pending:
            break

    # 每句取最接近范围的版本
    restored = 0
    for i, vers in best.items():
        m, t, p = min(vers, key=lambda v: v[0])
        wav = os.path.join(wav_dir, f'{i:04d}.wav')
        if p != wav:
            shutil.copy(p, wav)
            lines[i]['translation'] = t
            restored += 1
        lines[i]['fit_rounds'] = len(vers) - 1
    final_out = sum(1 for i in range(len(lines))
                    if (min(v[0] for v in best[i]) if i in best else miss(need[i], min_speed, max_speed)) > 0)
    stats.update(retranslated=len(best), reverted_to_earlier=restored, final_out_of_range=final_out)
    logger.info(f'重译完成：{len(best)} 句参与，最终仍超出 {final_out} 句（{restored} 句采用了更早的版本）')
    return stats
