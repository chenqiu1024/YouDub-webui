# -*- coding: utf-8 -*-
"""YouDub 字幕编辑器（Gradio 网页）。

    .venv/bin/python subtitle_editor.py            # 打开 http://127.0.0.1:7861
    .venv/bin/python subtitle_editor.py --root videos --port 7861

用法：
    1. 选择（或粘贴）一条视频的工作目录，点“载入”。目录里要有 download.mp4 和 translation.json
       （也就是至少跑完翻译这一步，run.py 默认就停在这里等审校）。
    2. 在表格里逐条修改中文、英文和时间；也可以切到“双语 SRT 文本”整段编辑。
       点表格里的某一行，右侧预览会跳到这句。中文、英文都清空的行会在保存时删除；表格底部可以加行。
    3. 在右侧调整字体、字号、颜色、描边、阴影、底框、位置、宽度、行距，预览帧实时更新；
       “渲染预览片段”生成一段带字幕的短视频。
    4. “保存”把字幕写回 translation.json / subtitles_zh.srt / subtitles_en.srt，样式写进 subtitle_style.json。
       改了中文或时间：之后需要重新配音；只改英文或样式：只重新合成视频。
    5. “生成成片”在后台运行 run.py --folder <目录> --resume（配音 → 合成 → 投稿信息），日志显示在下方。

所有内容都读写在视频工作目录里，和命令行流程完全互通：在这里保存后，也可以用 run.py --resume 继续。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import gradio as gr
import gradio_client.utils as _gcu

# gradio 4.44 与 pydantic >= 2.11 的已知不兼容：JSON Schema 里出现布尔值时生成 API 说明会报错
_orig_schema_to_type = _gcu._json_schema_to_python_type


def _schema_to_type(schema, defs=None):
    if isinstance(schema, bool):
        return 'Any'
    return _orig_schema_to_type(schema, defs)


_gcu._json_schema_to_python_type = _schema_to_type

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT_DIR)

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT_DIR, '.env'))
except ImportError:
    pass

from youdub.step035_subtitle_review import save_translation, export_subtitles, VIDEO_OUTPUTS, _ts  # noqa: E402
from youdub.subtitle_style import (DEFAULT_STYLE, FONT_CHOICES, load_style, save_style,  # noqa: E402
                                   write_ass, PROJECT_STYLE, STYLE_FILE)
from youdub.workdir import find_workdirs, progress_text, is_workdir  # noqa: E402

FFMPEG = os.getenv('FFMPEG_BIN', 'ffmpeg')
FFPROBE = os.path.join(os.path.dirname(FFMPEG), 'ffprobe') if os.path.dirname(FFMPEG) else 'ffprobe'
PREVIEW_DIR = os.path.join(tempfile.gettempdir(), 'youdub_subtitle_editor')
os.makedirs(PREVIEW_DIR, exist_ok=True)
HEADERS = ['#', '开始', '结束', '中文', 'English']
STYLE_KEYS = list(DEFAULT_STYLE.keys())


# ---------------------------------------------------------------- 工具函数

def fmt_time(sec):
    ms = int(round(float(sec) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f'{h}:{m:02}:{s:02}.{ms:03}' if h else f'{m:02}:{s:02}.{ms:03}'


def parse_time(text):
    text = str(text).strip().replace(',', '.')
    if not text:
        raise ValueError('时间为空')
    if ':' not in text:
        return float(text)
    parts = [float(x) for x in text.split(':')]
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec


def probe(video):
    out = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                          'stream=width,height:format=duration', '-of', 'json', video],
                         capture_output=True, text=True).stdout
    info = json.loads(out)
    s = info['streams'][0]
    return s['width'], s['height'], float(info['format']['duration'])


def preview_size(w, h, short=540):
    if w >= h:
        ph, pw = short, int(w * short / h)
    else:
        pw, ph = short, int(h * short / w)
    return pw - pw % 2, ph - ph % 2


def rows_from_translation(items):
    return [[i + 1, fmt_time(t['start']), fmt_time(t['end']), t.get('translation', ''), t.get('text', '')]
            for i, t in enumerate(items)]


def table_to_items(table):
    """表格 → translation 条目（未保存的当前内容）。"""
    rows = table.values.tolist() if hasattr(table, 'values') else (table or [])
    items = []
    for r in rows:
        if len(r) < 5:
            continue
        zh, en = str(r[3] or '').strip(), str(r[4] or '').strip()
        if not zh and not en:
            continue
        try:
            start, end = parse_time(r[1]), parse_time(r[2])
        except ValueError as e:
            raise gr.Error(f'第 {r[0]} 行时间格式不对：{r[1]} / {r[2]}（{e}）')
        items.append({'start': start, 'end': end, 'translation': zh, 'text': en})
    return items


def style_from_values(values):
    st = dict(zip(STYLE_KEYS, values))
    for k, v in DEFAULT_STYLE.items():
        if isinstance(v, bool):
            st[k] = bool(st[k])
        elif isinstance(v, (int, float)):
            st[k] = float(st[k]) if st[k] is not None else v
    return st


def bilingual_srt(items):
    out = []
    for i, t in enumerate(items, 1):
        out.append(f"{i}\n{_ts(t['start'])} --> {_ts(t['end'])}\n"
                   f"{t.get('translation', '').strip()}\n{t.get('text', '').strip()}\n")
    return '\n'.join(out)


_TIME = re.compile(r'([\d:.,]+)\s*-->\s*([\d:.,]+)')


def parse_bilingual_srt(text):
    items = []
    for block in re.split(r'\n\s*\n', text.replace('\r\n', '\n').strip()):
        lines = [x for x in block.split('\n') if x.strip()]
        for k, line in enumerate(lines):
            m = _TIME.search(line)
            if m:
                rest = lines[k + 1:]
                items.append({'start': parse_time(m.group(1)), 'end': parse_time(m.group(2)),
                              'translation': rest[0].strip() if rest else '',
                              'text': ' '.join(x.strip() for x in rest[1:])})
                break
    return items


# ---------------------------------------------------------------- 事件

def list_folders(root):
    root = os.path.abspath(os.path.expanduser(root or 'videos'))
    if not os.path.isdir(root):
        return gr.update(choices=[], value=None)
    dirs = [d for d in find_workdirs(root) if os.path.exists(os.path.join(d, 'translation.json'))]
    return gr.update(choices=dirs, value=dirs[0] if dirs else None)


def load_folder(folder):
    folder = os.path.abspath(os.path.expanduser((folder or '').strip()))
    if not is_workdir(folder):
        raise gr.Error(f'不是视频工作目录（缺 download.mp4）：{folder}')
    tr = os.path.join(folder, 'translation.json')
    if not os.path.exists(tr):
        raise gr.Error('这个目录还没有 translation.json，请先跑完翻译：run.py --folder <目录> --steps translate')
    export_subtitles(folder)
    with open(tr, 'r', encoding='utf-8') as f:
        items = json.load(f)
    w, h, dur = probe(os.path.join(folder, 'download.mp4'))
    style = load_style(folder)
    final = os.path.join(folder, 'video.mp4')
    meta = {'folder': folder, 'w': w, 'h': h, 'duration': dur}
    first = items[0]['start'] + 0.3 if items else 0
    has_own = os.path.exists(os.path.join(folder, STYLE_FILE))
    msg = (f'已载入 {len(items)} 条字幕，视频 {w}x{h}，{dur:.0f} 秒。'
           f'样式来自{"本视频的 " + STYLE_FILE if has_own else "默认样式"}。')
    return ([meta, rows_from_translation(items), bilingual_srt(items), progress_text(folder),
             gr.update(maximum=round(dur, 1), value=round(first, 1)),
             final if os.path.exists(final) else None, msg]
            + [style[k] for k in STYLE_KEYS])


def render_frame(meta, table, t, *style_values):
    if not meta:
        return None
    folder = meta['folder']
    items = table_to_items(table)
    pw, ph = preview_size(meta['w'], meta['h'])
    t = float(t or 0)
    ass = os.path.join(PREVIEW_DIR, 'frame.ass')
    write_ass(items, ass, pw, ph, style_from_values(style_values), 1.0, offset=t)
    out = os.path.join(PREVIEW_DIR, f'frame_{int(time.time() * 1000)}.jpg')
    for old in os.listdir(PREVIEW_DIR):
        if old.startswith('frame_') and old.endswith('.jpg'):
            try:
                os.remove(os.path.join(PREVIEW_DIR, old))
            except OSError:
                pass
    r = subprocess.run([FFMPEG, '-hide_banner', '-loglevel', 'error', '-ss', f'{t:.3f}',
                        '-i', os.path.join(folder, 'download.mp4'),
                        '-vf', f'scale={pw}:{ph},subtitles=frame.ass', '-frames:v', '1', '-q:v', '3', out, '-y'],
                       cwd=PREVIEW_DIR, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out):
        raise gr.Error(f'预览失败：{r.stderr[-300:]}')
    return out


def render_clip(meta, table, t, length, *style_values):
    if not meta:
        raise gr.Error('请先载入一个视频目录')
    folder = meta['folder']
    items = table_to_items(table)
    pw, ph = preview_size(meta['w'], meta['h'])
    t = float(t or 0)
    ass = os.path.join(PREVIEW_DIR, 'clip.ass')
    write_ass(items, ass, pw, ph, style_from_values(style_values), 1.0, offset=t)
    out = os.path.join(PREVIEW_DIR, f'clip_{int(time.time() * 1000)}.mp4')
    for old in os.listdir(PREVIEW_DIR):
        if old.startswith('clip_'):
            try:
                os.remove(os.path.join(PREVIEW_DIR, old))
            except OSError:
                pass
    r = subprocess.run([FFMPEG, '-hide_banner', '-loglevel', 'error', '-ss', f'{t:.3f}', '-t', str(length),
                        '-i', os.path.join(folder, 'download.mp4'),
                        '-vf', f'scale={pw}:{ph},subtitles=clip.ass', '-c:v', 'libx264', '-preset', 'veryfast',
                        '-crf', '26', '-c:a', 'aac', '-movflags', '+faststart', out, '-y'],
                       cwd=PREVIEW_DIR, capture_output=True, text=True)
    if r.returncode != 0:
        raise gr.Error(f'渲染失败：{r.stderr[-300:]}')
    return out


def on_select(table, evt: gr.SelectData):
    rows = table.values.tolist() if hasattr(table, 'values') else table
    try:
        return round(parse_time(rows[evt.index[0]][1]) + 0.3, 1)
    except (ValueError, IndexError, TypeError):
        return gr.update()


def text_to_table(text):
    items = parse_bilingual_srt(text)
    if not items:
        raise gr.Error('没有解析出字幕条目，请检查格式（序号 / 时间 / 中文一行 / 英文一行）')
    return rows_from_translation(items)


def table_to_text(table):
    return bilingual_srt(table_to_items(table))


def save_all(meta, table, *style_values):
    if not meta:
        raise gr.Error('请先载入一个视频目录')
    folder = meta['folder']
    items = table_to_items(table)
    if not items:
        raise gr.Error('字幕为空，未保存')
    old_style = load_style(folder)
    style = style_from_values(style_values)
    level = save_translation(folder, items)
    save_style(style, folder)
    notes = []
    if level == 'audio':
        notes.append('中文或时间有改动：“生成成片”会重新合成改过的句子的配音（没改的句子沿用），再重新混音和合成。')
    elif level == 'video':
        notes.append('只改了英文：旧的成片已删除，“生成成片”只会重新合成视频。')
    if style != old_style and level is None:
        removed = []
        for name in VIDEO_OUTPUTS:
            p = os.path.join(folder, name)
            if os.path.exists(p):
                os.remove(p)
                removed.append(name)
        notes.append('样式有改动' + ('：旧的成片已删除，“生成成片”会按新样式重新合成。' if removed else '。'))
    if not notes:
        notes.append('内容没有变化。')
    with open(os.path.join(folder, 'translation.json'), 'r', encoding='utf-8') as f:
        saved = json.load(f)
    final = os.path.join(folder, 'video.mp4')
    return (rows_from_translation(saved), bilingual_srt(saved), progress_text(folder),
            final if os.path.exists(final) else None,
            f'已保存到 {folder}\n' + '\n'.join(notes))


def save_default_style(*style_values):
    path = save_style(style_from_values(style_values))
    return f'已设为默认样式：{path}（没有自己 {STYLE_FILE} 的视频都会使用）'


def reset_style():
    return [DEFAULT_STYLE[k] for k in STYLE_KEYS]


def run_pipeline(meta):
    if not meta:
        raise gr.Error('请先载入并保存')
    folder = meta['folder']
    cmd = [sys.executable, os.path.join(ROOT_DIR, 'run.py'), '--folder', folder, '--resume']
    log = f'$ {" ".join(cmd)}\n'
    yield log, gr.update(), gr.update()
    proc = subprocess.Popen(cmd, cwd=ROOT_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    lines = []
    for line in proc.stdout:
        lines.append(line.rstrip())
        lines = lines[-300:]
        yield log + '\n'.join(lines), gr.update(), gr.update()
    proc.wait()
    final = os.path.join(folder, 'video.mp4')
    done = '\n\n完成。' if proc.returncode == 0 and os.path.exists(final) else f'\n\n结束（返回码 {proc.returncode}）'
    yield log + '\n'.join(lines) + done, progress_text(folder), final if os.path.exists(final) else None


# ---------------------------------------------------------------- 界面

def build_ui(default_root):
    with gr.Blocks(title='YouDub 字幕编辑器', css='#tbl textarea{font-size:14px}') as demo:
        meta = gr.State(None)
        gr.Markdown('## YouDub 字幕编辑器\n编辑双语字幕、调整硬字幕样式并实时预览，保存后可直接生成成片。')
        with gr.Row():
            root = gr.Textbox(value=default_root, label='工作根目录', scale=2)
            folder = gr.Dropdown(label='视频工作目录（可直接粘贴路径）', allow_custom_value=True, scale=6)
            refresh = gr.Button('刷新列表', scale=1)
            load = gr.Button('载入', variant='primary', scale=1)
        msg = gr.Textbox(label='提示', interactive=False, lines=2)
        with gr.Row():
            with gr.Column(scale=11):
                with gr.Tabs():
                    with gr.Tab('逐条编辑'):
                        table = gr.Dataframe(headers=HEADERS, datatype=['number', 'str', 'str', 'str', 'str'],
                                             col_count=(5, 'fixed'), row_count=(1, 'dynamic'), interactive=True,
                                             wrap=True, height=620, elem_id='tbl',
                                             column_widths=['5%', '12%', '12%', '35%', '36%'])
                    with gr.Tab('双语 SRT 文本'):
                        gr.Markdown('每条：序号、时间、中文一行、英文一行（可多行）。改完点“文本 → 表格”。')
                        srt_text = gr.Textbox(lines=26, max_lines=40, show_label=False)
                        with gr.Row():
                            t2t = gr.Button('文本 → 表格')
                            tb2t = gr.Button('表格 → 文本')
                with gr.Row():
                    save = gr.Button('保存字幕和样式', variant='primary')
                    run = gr.Button('生成成片（配音 → 合成）')
                with gr.Accordion('进度', open=False):
                    status = gr.Textbox(show_label=False, lines=9, interactive=False)
                log = gr.Textbox(label='运行日志', lines=10, max_lines=20, interactive=False, autoscroll=True)
            with gr.Column(scale=9):
                frame = gr.Image(label='预览帧（原视频时间轴，未加速）', type='filepath', interactive=False, height=360)
                t = gr.Slider(0, 600, value=0, step=0.1, label='预览时间（秒）')
                with gr.Row():
                    clip_len = gr.Slider(3, 30, value=8, step=1, label='片段长度（秒）', scale=3)
                    clip_btn = gr.Button('渲染预览片段', scale=1)
                clip = gr.Video(label='预览片段', height=300, interactive=False)
                with gr.Accordion('字幕样式', open=True):
                    s = {}
                    with gr.Row():
                        s['show_en'] = gr.Checkbox(label='显示英文（双语）')
                        s['order'] = gr.Radio([('中文在上', 'zh_first'), ('英文在上', 'en_first')], label='顺序')
                        s['align'] = gr.Radio([('底部', 'bottom'), ('顶部', 'top')], label='位置')
                    with gr.Row():
                        s['zh_font'] = gr.Dropdown(FONT_CHOICES, label='中文字体', allow_custom_value=True)
                        s['zh_size'] = gr.Slider(16, 120, step=1, label='中文字号')
                        s['zh_color'] = gr.ColorPicker(label='中文颜色')
                        s['zh_bold'] = gr.Checkbox(label='中文加粗')
                    with gr.Row():
                        s['en_font'] = gr.Dropdown(FONT_CHOICES, label='英文字体', allow_custom_value=True)
                        s['en_size'] = gr.Slider(12, 100, step=1, label='英文字号')
                        s['en_color'] = gr.ColorPicker(label='英文颜色')
                        s['en_bold'] = gr.Checkbox(label='英文加粗')
                    with gr.Row():
                        s['outline'] = gr.Slider(0, 10, step=0.5, label='描边宽度')
                        s['outline_color'] = gr.ColorPicker(label='描边颜色')
                        s['shadow'] = gr.Slider(0, 10, step=0.5, label='阴影距离')
                        s['shadow_color'] = gr.ColorPicker(label='阴影颜色')
                        s['shadow_opacity'] = gr.Slider(0, 1, step=0.05, label='阴影不透明度')
                    with gr.Row():
                        s['box'] = gr.Checkbox(label='字幕底框')
                        s['box_color'] = gr.ColorPicker(label='底框颜色')
                        s['box_opacity'] = gr.Slider(0, 1, step=0.05, label='底框不透明度')
                        s['box_padding'] = gr.Slider(0, 40, step=1, label='底框内边距')
                    with gr.Row():
                        s['margin_v'] = gr.Slider(0, 500, step=1, label='距底部 / 顶部')
                        s['offset_x'] = gr.Slider(-800, 800, step=1, label='水平偏移')
                        s['max_width'] = gr.Slider(0.3, 1.0, step=0.01, label='字幕框宽度（占画面比例）')
                    with gr.Row():
                        s['line_spacing'] = gr.Slider(-20, 60, step=1, label='行距')
                        s['lang_gap'] = gr.Slider(-20, 80, step=1, label='中英文间距')
                    gr.Markdown('尺寸以 1080p 画面为基准，预览和成片按比例缩放。')
                    with gr.Row():
                        default_btn = gr.Button('设为默认样式')
                        reset_btn = gr.Button('恢复内置样式')
                final = gr.Video(label='成片 video.mp4', height=300, interactive=False)

        style_inputs = [s[k] for k in STYLE_KEYS]
        frame_inputs = [meta, table, t] + style_inputs

        refresh.click(list_folders, root, folder)
        demo.load(list_folders, root, folder)
        load.click(load_folder, folder, [meta, table, srt_text, status, t, final, msg] + style_inputs) \
            .then(render_frame, frame_inputs, frame)
        for comp in style_inputs + [t]:
            comp.change(render_frame, frame_inputs, frame, trigger_mode='always_last', show_progress='hidden')
        table.input(render_frame, frame_inputs, frame, trigger_mode='always_last', show_progress='hidden')
        table.select(on_select, table, t)
        clip_btn.click(render_clip, [meta, table, t, clip_len] + style_inputs, clip)
        t2t.click(text_to_table, srt_text, table).then(render_frame, frame_inputs, frame)
        tb2t.click(table_to_text, table, srt_text)
        save.click(save_all, [meta, table] + style_inputs, [table, srt_text, status, final, msg])
        default_btn.click(save_default_style, style_inputs, msg)
        reset_btn.click(reset_style, None, style_inputs)
        run.click(run_pipeline, meta, [log, status, final])
    return demo


def main():
    ap = argparse.ArgumentParser(description='YouDub 字幕编辑器')
    ap.add_argument('--root', default='videos', help='视频工作根目录，默认 videos')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=7861)
    ap.add_argument('--allow', action='append', default=[],
                    help='允许网页播放的额外目录（成片在工作根目录以外时需要），可重复')
    args = ap.parse_args()
    root = os.path.abspath(os.path.expanduser(args.root))
    demo = build_ui(args.root)
    demo.queue().launch(server_name=args.host, server_port=args.port, inbrowser=False,
                        allowed_paths=[root, PREVIEW_DIR] + [os.path.abspath(p) for p in args.allow])


if __name__ == '__main__':
    main()
