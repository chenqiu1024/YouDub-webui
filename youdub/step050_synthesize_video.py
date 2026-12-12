# -*- coding: utf-8 -*-
import json
import os
import subprocess
import time

from dotenv import load_dotenv
from loguru import logger

load_dotenv()   # FFMPEG_BIN 等设置在 .env 里；只跑 synthesize 时没有别的模块先加载它
from functools import lru_cache

FFMPEG = os.getenv('FFMPEG_BIN', 'ffmpeg')


@lru_cache(maxsize=1)
def ffmpeg_has_subtitles_filter():
    """烧录字幕需要 ffmpeg 编译了 libass（subtitles 滤镜）。Homebrew 的 ffmpeg 默认不带，可装 ffmpeg-full。"""
    try:
        out = subprocess.run([FFMPEG, '-hide_banner', '-filters'], capture_output=True, text=True).stdout
    except FileNotFoundError:
        return False
    return any(line.split()[1:2] == ['subtitles'] for line in out.splitlines() if line.strip())


def split_text(input_data,
               punctuations=['，', '；', '：', '。', '？', '！', '\n', '”']):
    # Chinese punctuation marks for sentence ending

    # Function to check if a character is a Chinese ending punctuation
    def is_punctuation(char):
        return char in punctuations

    # Process each item in the input data
    output_data = []
    for item in input_data:
        start = item["start"]
        text = item["translation"]
        speaker = item.get("speaker", "SPEAKER_00")
        original_text = item["text"]
        sentence_start = 0

        # Calculate the duration for each character
        duration_per_char = (item["end"] - item["start"]) / len(text)
        for i, char in enumerate(text):
            # If the character is a punctuation, split the sentence
            if not is_punctuation(char) and i != len(text) - 1:
                continue
            if i - sentence_start < 5 and i != len(text) - 1:
                continue
            if i < len(text) - 1 and is_punctuation(text[i+1]):
                continue
            sentence = text[sentence_start:i+1]
            sentence_end = start + duration_per_char * len(sentence)

            # Append the new item
            output_data.append({
                "start": round(start, 3),
                "end": round(sentence_end, 3),
                "text": original_text,
                "translation": sentence,
                "speaker": speaker
            })

            # Update the start for the next sentence
            start = sentence_end
            sentence_start = i + 1

    return output_data
    
def format_timestamp(seconds):
    """Converts seconds to the SRT time format."""
    millisec = int((seconds - int(seconds)) * 1000)
    hours, seconds = divmod(int(seconds), 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millisec:03}"

def generate_srt(translation, srt_path, speed_up=1, max_line_char=30):
    translation = split_text(translation)
    with open(srt_path, 'w', encoding='utf-8') as f:
        for i, line in enumerate(translation):
            start = format_timestamp(line['start']/speed_up)
            end = format_timestamp(line['end']/speed_up)
            text = line['translation']
            line = len(text)//(max_line_char+1) + 1
            avg = min(round(len(text)/line), max_line_char)
            text = '\n'.join([text[i*avg:(i+1)*avg]
                             for i in range(line)])
            f.write(f'{i+1}\n')
            f.write(f'{start} --> {end}\n')
            f.write(f'{text}\n\n')


def get_aspect_ratio(video_path):
    command = ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
               '-show_entries', 'stream=width,height', '-of', 'json', video_path]
    result = subprocess.run(command, capture_output=True, text=True)
    dimensions = json.loads(result.stdout)['streams'][0]
    return dimensions['width'] / dimensions['height']


def convert_resolution(aspect_ratio, resolution='1080p'):
    if aspect_ratio < 1:
        width = int(resolution[:-1])
        height = int(width / aspect_ratio)
    else:
        height = int(resolution[:-1])
        width = int(height * aspect_ratio)
    # make sure width and height are divisibal by 2
    width = width - width % 2
    height = height - height % 2
    
    # return f'{width}x{height}'
    return width, height
    
def synthesize_video(folder, subtitles=True, speed_up=1.05, fps=30, resolution='1080p', bilingual=None):
    """bilingual：硬字幕是否中英双语；None 表示按字幕样式（subtitle_style.json 的 show_en，默认双语）。
    字体、字号、颜色、位置等样式见 youdub/subtitle_style.py，可用字幕编辑器（subtitle_editor.py）可视化调整。"""
    from .subtitle_style import load_style, write_ass
    if os.path.exists(os.path.join(folder, 'video.mp4')):
        logger.info(f'Video already synthesized in {folder}')
        return

    translation_path = os.path.join(folder, 'translation.json')
    input_audio = os.path.join(folder, 'audio_combined.wav')
    input_video = os.path.join(folder, 'download.mp4')
    if not os.path.exists(translation_path) or not os.path.exists(input_audio):
        return
    with open(translation_path, 'r', encoding='utf-8') as f:
        translation = json.load(f)

    aspect_ratio = get_aspect_ratio(input_video)
    width, height = convert_resolution(aspect_ratio, resolution)
    # 字幕文件用相对路径、在视频目录里运行 ffmpeg：目录名里的空格、引号、冒号不会破坏滤镜参数
    generate_srt(translation, os.path.join(folder, 'subtitles.srt'), speed_up)
    write_ass(translation, os.path.join(folder, 'subtitles.ass'), width, height, load_style(folder), speed_up,
              bilingual=bilingual)
    video_speed_filter = f"setpts=PTS/{speed_up}"
    audio_speed_filter = f"atempo={speed_up}"

    burn = subtitles and ffmpeg_has_subtitles_filter()
    if subtitles and not burn:
        logger.warning('当前 ffmpeg 没有 subtitles 滤镜（缺 libass），改为把中文字幕作为可开关的软字幕封装进 mp4。'
                       '需要硬字幕请安装带 libass 的 ffmpeg（如 brew install ffmpeg-full），并用 FFMPEG_BIN 指向它')
    v = f"[0:v]{video_speed_filter},scale={width}:{height}"
    if burn:
        v += ",subtitles=subtitles.ass"
    filter_complex = f"{v}[v];[1:a]{audio_speed_filter}[a]"
    soft = subtitles and not burn
    cmd = [FFMPEG, '-hide_banner', '-loglevel', 'error', '-stats',
           '-i', 'download.mp4', '-i', 'audio_combined.wav']
    if soft:
        cmd += ['-i', 'subtitles.srt']   # 软字幕时间轴已按 speed_up 生成
    cmd += ['-filter_complex', filter_complex, '-map', '[v]', '-map', '[a]']
    if soft:
        cmd += ['-map', '2:s', '-c:s', 'mov_text', '-metadata:s:s:0', 'language=chi']
    cmd += ['-r', str(fps), '-c:v', 'libx264', '-c:a', 'aac', 'video.mp4', '-y']
    subprocess.run(cmd, cwd=folder)
    time.sleep(1)


def synthesize_all_video_under_folder(folder, subtitles=True, speed_up=1.05, fps=30, resolution='1080p', bilingual=None):
    for root, dirs, files in os.walk(folder):
        if 'download.mp4' in files and 'video.mp4' not in files:
            synthesize_video(root, subtitles=subtitles,
                             speed_up=speed_up, fps=fps, resolution=resolution, bilingual=bilingual)
    return f'Synthesized all videos under {folder}'
if __name__ == '__main__':
    folder = r'videos\3Blue1Brown\20231207 Im still astounded this is true'
    synthesize_all_video_under_folder(folder, subtitles=True)
