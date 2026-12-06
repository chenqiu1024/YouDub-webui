# -*- coding: utf-8 -*-
"""用本机 Codex CLI（`codex exec` 非交互模式）完成视频摘要和字幕翻译。

与 step030 的输出格式完全一致（summary.json / translation.json），可直接替换。

用法：
    # 单独作为脚本运行（处理某目录下所有尚未翻译的视频）
    python -m youdub.step031_translation_codex videos/某频道

    # 或在 .env 中设置 TRANSLATION_BACKEND=codex，step030 的 translate() 会自动改走这里

可选环境变量：
    CODEX_BIN        codex 可执行文件路径（默认依次查找 PATH、ChatGPT.app 内置的 codex）
    CODEX_MODEL      模型名，留空则用 Codex 默认模型
    CODEX_EFFORT     推理强度 minimal/low/medium/high，默认 low（翻译不需要深度推理）
    CODEX_CHUNK      每次请求翻译的字幕条数，默认 40
    CODEX_TIMEOUT    单次调用超时秒数，默认 600
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from dotenv import load_dotenv
from loguru import logger

load_dotenv()

_APP_BUNDLED = '/Applications/ChatGPT.app/Contents/Resources/codex'


def find_codex():
    candidates = [os.getenv('CODEX_BIN'), shutil.which('codex'), _APP_BUNDLED]
    for c in candidates:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    raise FileNotFoundError(
        '找不到 codex 可执行文件：请安装 Codex CLI（npm i -g @openai/codex），或在 .env 中设置 CODEX_BIN')


def run_codex(prompt, schema=None, timeout=None, retries=3):
    """以非交互方式调用 codex，返回其最终回复文本。

    提示词通过 stdin 传入：不受命令行参数长度上限限制，也不会出现在 ps 进程列表里。
    在一个空的临时目录、只读沙箱中运行，避免智能体读写仓库文件。
    """
    codex = find_codex()
    timeout = timeout or int(os.getenv('CODEX_TIMEOUT', '600'))
    effort = os.getenv('CODEX_EFFORT', 'low')
    model = os.getenv('CODEX_MODEL', '').strip()

    last_err = None
    for attempt in range(1, retries + 1):
        with tempfile.TemporaryDirectory(prefix='youdub_codex_') as work:
            out_path = os.path.join(work, 'last_message.txt')
            cmd = [
                codex, 'exec',
                '--ephemeral',                # 不保存会话记录
                '--skip-git-repo-check',
                '--ignore-user-config',       # 不加载 ~/.codex/config.toml 的插件和 xhigh 推理等设置
                '-s', 'read-only',
                '-C', work,
                '--color', 'never',
                '-c', f'model_reasoning_effort="{effort}"',
                '-o', out_path,
            ]
            if model:
                cmd += ['-m', model]
            if schema is not None:
                schema_path = os.path.join(work, 'schema.json')
                with open(schema_path, 'w', encoding='utf-8') as f:
                    json.dump(schema, f, ensure_ascii=False)
                cmd += ['--output-schema', schema_path]
            cmd.append('-')                   # 从 stdin 读取提示词

            t0 = time.time()
            try:
                proc = subprocess.run(cmd, input=prompt, capture_output=True,
                                      text=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                last_err = f'codex 超时（{timeout}s）'
                logger.warning(f'{last_err}，第 {attempt} 次')
                continue
            if proc.returncode != 0 or not os.path.exists(out_path):
                last_err = f'codex 退出码 {proc.returncode}: {proc.stderr[-1500:]}'
                logger.warning(f'{last_err}，第 {attempt} 次')
                time.sleep(2 * attempt)
                continue
            with open(out_path, 'r', encoding='utf-8') as f:
                text = f.read().strip()
            logger.info(f'codex 用时 {time.time() - t0:.1f}s')
            if text:
                return text
            last_err = 'codex 返回空内容'
    raise RuntimeError(f'codex 调用失败：{last_err}')


def run_codex_json(prompt, schema, retries=3):
    for attempt in range(1, retries + 1):
        text = run_codex(prompt, schema=schema)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # 兜底：截取第一个 { 到最后一个 }
            s, e = text.find('{'), text.rfind('}')
            if s != -1 and e > s:
                try:
                    return json.loads(text[s:e + 1])
                except json.JSONDecodeError:
                    pass
            logger.warning(f'codex 输出不是合法 JSON，第 {attempt} 次：{text[:200]}')
    raise RuntimeError('codex 多次未返回合法 JSON')


# ---------------------------------------------------------------- 摘要

SUMMARY_SCHEMA = {
    'type': 'object',
    'properties': {
        'title': {'type': 'string'},
        'summary': {'type': 'string'},
        'tags': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['title', 'summary', 'tags'],
    'additionalProperties': False,
}


def _strip_quotes(title):
    pairs = [('"', '"'), ('“', '”'), ('‘', '’'), ("'", "'"), ('《', '》')]
    for a, b in pairs:
        if title.startswith(a) and title.endswith(b) and len(title) >= 2:
            return title[1:-1]
    return title


def summarize(info, transcript, target_language='简体中文'):
    from .step030_translation import ensure_transcript_length
    text = ' '.join(line['text'] for line in transcript)
    text = ensure_transcript_length(text, max_length=8000)
    prompt = (
        f'你是这个视频所属领域的专家，也是以{target_language}为母语的编辑。\n'
        f'视频标题："{info["title"]}"，作者："{info["uploader"]}"。\n'
        f'原始标签：{info.get("tags")}\n\n'
        f'下面是视频的完整字幕：\n<transcript>\n{text}\n</transcript>\n\n'
        f'请完成：\n'
        f'1. title：一个吸引人但不夸张的{target_language}视频标题，不要加引号或书名号；\n'
        f'2. summary：用{target_language}详细总结视频内容；\n'
        f'3. tags：把原始标签翻译成{target_language}（可补充少量贴切标签）。\n'
        f'不要读取或修改任何文件，直接按 JSON 结构给出结果。'
    )
    data = run_codex_json(prompt, SUMMARY_SCHEMA)
    return {
        'title': _strip_quotes(data['title'].strip()),
        'author': info['uploader'],
        'summary': data['summary'].strip(),
        'tags': data['tags'],
        'language': target_language,
    }


# ---------------------------------------------------------------- 翻译

TRANSLATION_SCHEMA = {
    'type': 'object',
    'properties': {
        'translations': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'id': {'type': 'integer'},
                    'translation': {'type': 'string'},
                },
                'required': ['id', 'translation'],
                'additionalProperties': False,
            },
        },
    },
    'required': ['translations'],
    'additionalProperties': False,
}

TRANSLATION_RULES = (
    '翻译要求：\n'
    '- 不要带翻译腔，要自然、流畅、地道，注意信达雅；\n'
    '- 译文用于配音，必须简洁，长度尽量不超过原文的 0.75 倍（按字符计）；\n'
    '- 人工智能中的“agent”译为“智能体”；强化学习中是 Q-Learning 而不是 Queue Learning；\n'
    '- 数学公式写成 plain text，不要使用 LaTeX；译文会被拿去配音，希腊字母等符号写成中文读法（如 γ 写作“伽马”）；\n'
    '- 每条字幕单独翻译、一一对应，不要合并或拆分条目，不要遗漏；\n'
    '- 只输出译文本身，不要加引号、注释或“翻译：”之类的前缀。\n'
)


def _translate_chunk(summary, chunk, prev_pairs, target_language):
    info = f'视频标题："{summary["title"]}"。视频摘要：{summary["summary"]}'
    context = ''
    if prev_pairs:
        context = '上文（仅供参考，不需要翻译）：\n' + '\n'.join(
            f'- {src} => {dst}' for src, dst in prev_pairs) + '\n\n'
    items = json.dumps([{'id': i, 'text': t} for i, t in chunk], ensure_ascii=False, indent=0)
    prompt = (
        f'你是这个视频所属领域的专家和资深字幕翻译，请把字幕翻译成{target_language}。\n'
        f'{info}\n\n{TRANSLATION_RULES}\n{context}'
        f'待翻译字幕（JSON 数组，每条有 id 和 text）：\n{items}\n\n'
        f'不要读取或修改任何文件，按 JSON 结构返回，translations 中每个 id 对应一条译文。'
    )
    data = run_codex_json(prompt, TRANSLATION_SCHEMA)
    return {int(x['id']): x['translation'] for x in data['translations']}


def translate_lines(summary, texts, target_language='简体中文'):
    """批量翻译字幕列表，返回与 texts 等长的译文列表。"""
    from .step030_translation import translation_postprocess
    chunk_size = int(os.getenv('CODEX_CHUNK', '40'))
    results = [None] * len(texts)
    prev_pairs = []
    for start in range(0, len(texts), chunk_size):
        chunk = [(i, texts[i]) for i in range(start, min(start + chunk_size, len(texts)))]
        pending = chunk
        for attempt in range(3):
            got = _translate_chunk(summary, pending, prev_pairs, target_language)
            for i, _ in pending:
                t = (got.get(i) or '').replace('\n', '').strip()
                if t:
                    results[i] = translation_postprocess(t)
            pending = [(i, t) for i, t in chunk if not results[i]]
            if not pending:
                break
            logger.warning(f'有 {len(pending)} 条未返回译文，重试第 {attempt + 1} 次')
        if pending:
            raise RuntimeError(f'第 {start} 条起的字幕块翻译不完整：{[i for i, _ in pending]}')
        for i, t in chunk:
            logger.info(f'[{i}] {t}\n      => {results[i]}')
        prev_pairs = [(t, results[i]) for i, t in chunk[-5:]]
        logger.info(f'已翻译 {min(start + chunk_size, len(texts))}/{len(texts)}')
    return results


# ---------------------------------------------------------------- 与 step030 对齐的入口

def translate(folder, target_language='简体中文'):
    from .step030_translation import get_necessary_info, split_sentences
    translation_path = os.path.join(folder, 'translation.json')
    if os.path.exists(translation_path):
        logger.info(f'Translation already exists in {folder}')
        return True
    info_path = os.path.join(folder, 'download.info.json')
    if not os.path.exists(info_path):
        return False
    with open(info_path, 'r', encoding='utf-8') as f:
        info = get_necessary_info(json.load(f))
    with open(os.path.join(folder, 'transcript.json'), 'r', encoding='utf-8') as f:
        transcript = json.load(f)

    summary_path = os.path.join(folder, 'summary.json')
    if os.path.exists(summary_path):
        with open(summary_path, 'r', encoding='utf-8') as f:
            summary = json.load(f)
    else:
        summary = summarize(info, transcript, target_language)
        with open(summary_path, 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)

    translation = translate_lines(summary, [line['text'] for line in transcript], target_language)
    for line, t in zip(transcript, translation):
        line['translation'] = t
    transcript = split_sentences(transcript)
    with open(translation_path, 'w', encoding='utf-8') as f:
        json.dump(transcript, f, indent=2, ensure_ascii=False)
    return True


def translate_all_transcript_under_folder(folder, target_language='简体中文'):
    for root, dirs, files in os.walk(folder):
        if 'transcript.json' in files and 'translation.json' not in files:
            translate(root, target_language)
    return f'Translated all videos under {folder}'


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print('用法: python -m youdub.step031_translation_codex <视频目录> [目标语言]')
        sys.exit(1)
    print(translate_all_transcript_under_folder(
        sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else '简体中文'))
