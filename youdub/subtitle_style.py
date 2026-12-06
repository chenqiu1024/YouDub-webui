# -*- coding: utf-8 -*-
"""硬字幕样式：读写样式配置，按样式把 translation.json 渲染成 ASS 字幕。

样式查找顺序（后者被前者覆盖）：
    代码里的 DEFAULT_STYLE
    项目根目录的 subtitle_style.json（字幕编辑器里“设为默认样式”保存到这里）
    视频目录里的 subtitle_style.json（字幕编辑器里“保存”写到这里，只影响这一条视频）

尺寸类数值（字号、描边、边距、行距等）都以 1080p 画面为基准，渲染时按画面短边等比缩放，
所以同一套样式用于预览（小分辨率）和成片（1080p）效果一致。

每一行字幕单独定位（\\an + \\pos），行距、中英文间距、字幕框位置都能精确控制。
"""
import json
import math
import os

STYLE_FILE = 'subtitle_style.json'
PROJECT_STYLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), STYLE_FILE)

DEFAULT_STYLE = {
    'show_en': True,            # 是否显示英文（双语）
    'order': 'zh_first',        # zh_first：中文在上；en_first：英文在上
    'zh_font': 'PingFang SC',
    'zh_size': 52,
    'zh_color': '#FFFFFF',
    'zh_bold': False,
    'en_font': 'Helvetica Neue',
    'en_size': 36,
    'en_color': '#E6E6E6',
    'en_bold': False,
    'outline': 2.5,             # 描边宽度
    'outline_color': '#000000',
    'shadow': 1.5,              # 阴影偏移
    'shadow_color': '#000000',
    'shadow_opacity': 0.6,
    'box': False,               # 字幕底框（开启后每行文字带一个半透明底框，描边不再显示）
    'box_color': '#000000',
    'box_opacity': 0.55,
    'box_padding': 10,
    'align': 'bottom',          # bottom：贴底；top：贴顶
    'margin_v': 40,             # 距画面底部（或顶部）的距离
    'offset_x': 0,              # 水平偏移，正数向右
    'max_width': 0.88,          # 字幕区域最大宽度（占画面宽度的比例），超出自动换行
    'line_spacing': 6,          # 同一语言多行之间的额外间距
    'lang_gap': 10,             # 中文和英文之间的间距
}

FONT_CHOICES = ['PingFang SC', 'Hiragino Sans GB', 'Heiti SC', 'STHeiti', 'Songti SC', 'STSong', 'Kaiti SC',
                'Yuanti SC', 'Weibei SC', 'Arial Unicode MS', 'Helvetica Neue', 'Helvetica', 'Arial', 'Avenir Next',
                'Futura', 'Georgia', 'Times New Roman', 'Menlo']


# ---------------------------------------------------------------- 读写

def _read(path):
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def load_style(folder=None):
    style = dict(DEFAULT_STYLE)
    style.update(_read(PROJECT_STYLE))
    if folder:
        style.update(_read(os.path.join(folder, STYLE_FILE)))
    return {k: style[k] for k in DEFAULT_STYLE}


def save_style(style, folder=None):
    """folder 为 None 时保存为项目默认样式。返回写入的路径。"""
    path = os.path.join(folder, STYLE_FILE) if folder else PROJECT_STYLE
    clean = {k: style.get(k, v) for k, v in DEFAULT_STYLE.items()}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)
    return path


# ---------------------------------------------------------------- 渲染

def _color(hex_color, opacity=1.0):
    """#RRGGBB（或 rgba(...)）→ ASS 的 &HAABBGGRR。"""
    c = (hex_color or '#FFFFFF').strip()
    if c.startswith('rgb'):
        nums = [float(x) for x in c[c.index('(') + 1:c.index(')')].split(',')]
        r, g, b = (int(round(x)) for x in nums[:3])
    else:
        c = c.lstrip('#')
        if len(c) == 3:
            c = ''.join(ch * 2 for ch in c)
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    a = 255 - int(round(max(0.0, min(1.0, opacity)) * 255))
    return f'&H{a:02X}{b:02X}{g:02X}{r:02X}'


def _ass_time(sec):
    cs = int(round(max(0.0, sec) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f'{h}:{m:02}:{s:02}.{cs:02}'


def _escape(text):
    return text.replace('\\', '＼').replace('{', '（').replace('}', '）').replace('\n', ' ').strip()


def _wrap_zh(text, max_px, size):
    per_line = max(4, int(max_px // size))
    if len(text) <= per_line:
        return [text]
    n = math.ceil(len(text) / per_line)
    avg = math.ceil(len(text) / n)
    return [text[i:i + avg] for i in range(0, len(text), avg)]


def _wrap_en(text, max_px, size):
    per_line = max(10, int(max_px // (size * 0.5)))   # 英文平均字宽约为字号的一半
    lines, cur = [], ''
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > per_line:
            lines.append(cur)
            cur = word
        else:
            cur = f'{cur} {word}' if cur else word
    if cur:
        lines.append(cur)
    return lines or ['']


def split_for_display(translation):
    """按中文标点把长句拆成多条显示（沿用原来 step050 的拆法），英文显示整句原文。"""
    from .step050_synthesize_video import split_text
    return split_text([t for t in translation if t.get('translation', '').strip()])


def build_ass(translation, width, height, style=None, speed_up=1.0, offset=0.0, bilingual=None):
    """返回 ASS 字幕文本。

    translation：translation.json 的条目（start、end、text 英文、translation 中文）
    speed_up：成片加速倍数，时间轴除以它；offset：时间整体减去的秒数（预览片段用）
    bilingual：None 时按样式里的 show_en
    """
    st = dict(DEFAULT_STYLE)
    st.update(style or {})
    show_en = st['show_en'] if bilingual is None else bilingual
    k = min(width, height) / 1080.0
    zh_size, en_size = st['zh_size'] * k, st['en_size'] * k
    max_px = width * float(st['max_width'])
    cx = width / 2 + st['offset_x'] * k
    bottom = st['align'] != 'top'
    border_style = 3 if st['box'] else 1
    if st['box']:
        outline_w, outline_c = st['box_padding'] * k, _color(st['box_color'], st['box_opacity'])
    else:
        outline_w, outline_c = st['outline'] * k, _color(st['outline_color'])
    back_c = _color(st['shadow_color'], st['shadow_opacity'])
    shadow = st['shadow'] * k

    def style_line(name, font, size, color, bold):
        return (f'Style: {name},{font},{size:.0f},{_color(color)},&H000000FF,{outline_c},{back_c},'
                f'{-1 if bold else 0},0,0,0,100,100,0,0,{border_style},{outline_w:.1f},{shadow:.1f},2,0,0,0,1')

    out = [
        '[Script Info]', 'ScriptType: v4.00+', f'PlayResX: {width}', f'PlayResY: {height}',
        'WrapStyle: 2', 'ScaledBorderAndShadow: yes', '',
        '[V4+ Styles]',
        'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, '
        'Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, '
        'MarginL, MarginR, MarginV, Encoding',
        style_line('ZH', st['zh_font'], zh_size, st['zh_color'], st['zh_bold']),
        style_line('EN', st['en_font'], en_size, st['en_color'], st['en_bold']),
        '', '[Events]', 'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text',
    ]
    gap_line = st['line_spacing'] * k
    gap_lang = st['lang_gap'] * k
    for item in split_for_display(translation):
        start = item['start'] / speed_up - offset
        end = item['end'] / speed_up - offset
        if end <= 0:
            continue
        groups = [('ZH', zh_size, _wrap_zh(_escape(item['translation']), max_px, zh_size))]
        if show_en and item.get('text', '').strip():
            groups.append(('EN', en_size, _wrap_en(_escape(item['text']), max_px, en_size)))
        if st['order'] == 'en_first':
            groups.reverse()
        # 自上而下排好每一行的 (样式, 字号, 文字)，再从贴边的一侧开始累加位置
        rows = []
        for gi, (name, size, lines) in enumerate(groups):
            for li, line in enumerate(lines):
                gap_before = 0 if (gi == 0 and li == 0) else (gap_lang if li == 0 else gap_line)
                rows.append((name, size, line, gap_before))
        if bottom:
            y = height - st['margin_v'] * k
            placed = []
            for name, size, line, gap_before in reversed(rows):
                placed.append((name, line, 2, y))
                y -= size * 1.2 + gap_before
        else:
            y = st['margin_v'] * k
            placed = []
            for name, size, line, gap_before in rows:
                y += gap_before
                placed.append((name, line, 8, y))
                y += size * 1.2
        for name, line, an, yy in placed:
            out.append(f'Dialogue: 0,{_ass_time(start)},{_ass_time(end)},{name},,0,0,0,,'
                       f'{{\\an{an}\\pos({cx:.0f},{yy:.0f})}}{line}')
    return '\n'.join(out) + '\n'


def write_ass(translation, ass_path, width, height, style=None, speed_up=1.0, offset=0.0, bilingual=None):
    with open(ass_path, 'w', encoding='utf-8') as f:
        f.write(build_ass(translation, width, height, style, speed_up, offset, bilingual))
    return ass_path
