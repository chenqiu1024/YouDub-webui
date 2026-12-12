# -*- coding: utf-8 -*-
"""YouDub 命令行入口：处理本地视频或在线链接，可任选要运行的步骤，默认不上传 B 站。

示例：
    # 处理一个已经下载好的视频（跳过下载，不上传）。默认在翻译后暂停，
    # 导出 subtitles_zh.srt / subtitles_en.srt / summary.json 供人工修改
    python run.py --input ~/Downloads/talk.mp4

    # 改好字幕后继续：配音、合成、生成投稿信息（会自动读入改过的字幕）
    python run.py --folder "videos/local/20261206 talk" --resume

    # 不暂停，一口气跑完
    python run.py --input ~/Downloads/talk.mp4 --no_review

    # 只跑到翻译为止，先检查译文
    python run.py --input ~/Downloads/talk.mp4 --steps separate,transcribe,translate

    # 成片出来后又改了字幕：再 --resume 一次即可，旧的配音和成片会自动删除重做

    # 在线链接：下载 + 全流程，最后上传 B 站
    python run.py --url https://www.ted.com/talks/xxx --steps all --upload

步骤（按顺序执行，每步都会跳过已有结果）：
    download    下载（只对 --url 有效）
    separate    人声 / 伴奏分离（demucs）
    transcribe  语音识别 + 说话人分离（whisperx）
    translate   摘要 + 字幕翻译（TRANSLATION_BACKEND 决定用 API 还是 Codex CLI）
    tts         配音（TTS_BACKEND，默认 volc_clone 火山声音复刻，见 docs/volc_voice_clone.md）
    synthesize  合成视频（配音 + 伴奏 + 字幕）
    info        生成标题、简介、封面
    upload      上传 B 站（仅在加 --upload 时执行）
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date

from loguru import logger

ALL_STEPS = ['download', 'separate', 'transcribe', 'translate', 'tts', 'synthesize', 'info', 'upload']
VIDEO_EXTS = {'.mp4', '.mkv', '.webm', '.mov', '.m4v', '.avi', '.flv'}


def sanitize(name):
    from youdub.step000_video_downloader import sanitize_title
    return sanitize_title(name).strip() or 'video'


def prepare_local_video(path, root):
    """把本地视频整理成流水线需要的目录结构，返回视频目录。

    目录：<root>/<作者>/<日期> <标题>/download.mp4 + download.info.json
    如果视频旁边有 yt-dlp 生成的同名 .info.json，会沿用其中的标题、作者、标签等信息。
    """
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    stem, ext = os.path.splitext(os.path.basename(path))

    info = {}
    for cand in (os.path.splitext(path)[0] + '.info.json', os.path.join(os.path.dirname(path), 'download.info.json')):
        if os.path.exists(cand):
            with open(cand, 'r', encoding='utf-8') as f:
                info = json.load(f)
            logger.info(f'使用已有的视频信息 {cand}')
            break
    info.setdefault('title', stem)
    info.setdefault('uploader', 'local')
    info.setdefault('upload_date', date.today().strftime('%Y%m%d'))
    info.setdefault('description', '')
    info.setdefault('tags', [])
    info.setdefault('categories', [])
    info.setdefault('webpage_url', path)

    folder = os.path.join(root, sanitize(info['uploader']), f'{info["upload_date"]} {sanitize(info["title"])}')
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, 'download.mp4')
    if not os.path.exists(target):
        if ext.lower() == '.mp4':
            try:
                os.link(path, target)           # 同一磁盘上用硬链接，不占额外空间
            except OSError:
                shutil.copy2(path, target)
        else:
            logger.info(f'转封装为 mp4：{path}')
            subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-i', path,
                            '-c', 'copy', target, '-y'], check=True)
    info_path = os.path.join(folder, 'download.info.json')
    if not os.path.exists(info_path):
        with open(info_path, 'w', encoding='utf-8') as f:
            json.dump(info, f, ensure_ascii=False, indent=2)
    thumb = os.path.splitext(path)[0] + '.jpg'
    if os.path.exists(thumb) and not os.path.exists(os.path.join(folder, 'download.jpg')):
        shutil.copy2(thumb, os.path.join(folder, 'download.jpg'))
    logger.info(f'本地视频已就位：{folder}')
    return folder


def expand_inputs(inputs):
    """--input 可以是文件，也可以是目录（目录下所有视频文件）。"""
    files = []
    for p in inputs:
        p = os.path.expanduser(p)
        if os.path.isdir(p):
            files += sorted(os.path.join(p, f) for f in os.listdir(p)
                            if os.path.splitext(f)[1].lower() in VIDEO_EXTS)
        else:
            files.append(p)
    return files


def parse_steps(text, upload):
    if text == 'all':
        steps = [s for s in ALL_STEPS if s != 'upload']
    else:
        steps = [s.strip() for s in text.split(',') if s.strip()]
        bad = [s for s in steps if s not in ALL_STEPS]
        if bad:
            raise SystemExit(f'未知步骤 {bad}，可选：{",".join(ALL_STEPS)}')
    if upload and 'upload' not in steps:
        steps.append('upload')
    return [s for s in ALL_STEPS if s in steps]   # 按固定顺序执行


def run_steps(folder, steps, args):
    timings = {}

    def timed(name, fn, *a, **k):
        from youdub.workdir import record, step_done
        t = time.time()
        fn(*a, **k)
        timings[name] = round(time.time() - t, 1)
        logger.info(f'==== {name} 完成（{timings[name]}s）：{folder}')
        if step_done(folder, name):     # 进度记录写进视频目录的 youdub_status.json
            record(folder, name, timings[name], **{x: y for x, y in k.items() if isinstance(y, (str, int, float, bool))})

    if 'separate' in steps:
        from youdub.step010_demucs_vr import separate_all_audio_under_folder
        timed('separate', separate_all_audio_under_folder, folder, model_name=args.demucs_model,
              device=args.device, shifts=args.shifts)
    if 'transcribe' in steps:
        from youdub.step020_whisperx import transcribe_all_audio_under_folder
        timed('transcribe', transcribe_all_audio_under_folder, folder, model_name=args.whisper_model,
              device=args.device, batch_size=args.whisper_batch_size, diarization=not args.no_diarization,
              min_speakers=args.min_speakers, max_speakers=args.max_speakers)
    if 'translate' in steps:
        from youdub.step030_translation import translate_all_transcript_under_folder
        from youdub.step035_subtitle_review import export_all_under_folder
        timed('translate', translate_all_transcript_under_folder, folder, target_language=args.target_language)
        export_all_under_folder(folder)
        later = [s for s in steps if ALL_STEPS.index(s) > ALL_STEPS.index('translate')]
        if later and not args.no_review:
            timings['paused'] = True
            return timings
    if any(s in steps for s in ('tts', 'synthesize')):
        # 继续流程前读入人工修改过的字幕；有改动时会删除旧的配音和成片
        from youdub.step035_subtitle_review import export_all_under_folder, import_all_under_folder
        export_all_under_folder(folder)
        import_all_under_folder(folder)
    if 'tts' in steps:
        from youdub.step040_tts import generate_all_wavs_under_folder
        timed('tts', generate_all_wavs_under_folder, folder, force_bytedance=False)
    if 'synthesize' in steps:
        from youdub.step050_synthesize_video import synthesize_all_video_under_folder
        timed('synthesize', synthesize_all_video_under_folder, folder, subtitles=not args.no_subtitles,
              speed_up=args.speed_up, fps=args.fps, resolution=args.resolution,
              bilingual=None if args.subtitle_lang is None else args.subtitle_lang == 'bilingual')
    if 'info' in steps:
        from youdub.step060_genrate_info import generate_all_info_under_folder
        timed('info', generate_all_info_under_folder, folder)
    if 'upload' in steps:
        from youdub.step070_upload_bilibili import upload_all_videos_under_folder
        timed('upload', upload_all_videos_under_folder, folder)
    return timings


def main():
    from dotenv import load_dotenv
    load_dotenv()   # 所有步骤都按 .env 的设置运行，与只跑其中某几步无关
    ap = argparse.ArgumentParser(description='YouDub 命令行：本地视频 / 在线链接，任选步骤',
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    src = ap.add_argument_group('输入（三选一，可重复）')
    src.add_argument('--input', action='append', default=[], help='本地视频文件或包含视频的目录')
    src.add_argument('--folder', action='append', default=[], help='已有的视频工作目录（含 download.mp4），用于重跑某几步')
    src.add_argument('--url', action='append', default=[], help='视频 / 播放列表链接（会先下载）')
    ap.add_argument('--root', default='videos', help='工作根目录，默认 videos')
    ap.add_argument('--steps', default='all', help=f'逗号分隔，默认 all（不含 upload）。可选：{",".join(ALL_STEPS)}')
    ap.add_argument('--upload', action='store_true', help='处理完后上传 B 站')
    ap.add_argument('--no_review', action='store_true', help='翻译后不暂停，直接继续配音和合成')
    ap.add_argument('--resume', action='store_true', help='审校完字幕后继续：等同 --steps tts,synthesize,info')
    ap.add_argument('--num_videos', type=int, default=5, help='链接为播放列表时最多下载几个')
    ap.add_argument('--resolution', default='1080p')
    ap.add_argument('--device', default='auto')
    ap.add_argument('--demucs_model', default='htdemucs_ft')
    ap.add_argument('--shifts', type=int, default=1, help='demucs 随机平移次数，越大越慢越好，默认 1')
    ap.add_argument('--whisper_model', default='large')
    ap.add_argument('--whisper_batch_size', type=int, default=8)
    ap.add_argument('--no_diarization', action='store_true', help='不区分说话人')
    ap.add_argument('--min_speakers', type=int)
    ap.add_argument('--max_speakers', type=int)
    ap.add_argument('--target_language', default='简体中文')
    ap.add_argument('--no_subtitles', action='store_true')
    ap.add_argument('--subtitle_lang', choices=['bilingual', 'zh'],
                    help='硬字幕语言：bilingual 中英双语，zh 只有中文；不指定则按字幕样式（默认双语）')
    ap.add_argument('--speed_up', type=float, default=1.05)
    ap.add_argument('--fps', type=int, default=30)
    args = ap.parse_args()

    if not (args.input or args.folder or args.url):
        ap.error('请至少指定 --input、--folder 或 --url 之一')
    if args.resume:
        args.steps = 'tts,synthesize,info'
    steps = parse_steps(args.steps, args.upload)
    if not args.url and 'download' in steps:
        steps.remove('download')
    logger.info(f'执行步骤：{steps}')

    folders = [os.path.abspath(f) for f in args.folder]
    for f in expand_inputs(args.input):
        folders.append(prepare_local_video(f, args.root))
    if args.url:
        from youdub.step000_video_downloader import get_info_list_from_url, download_single_video
        for info in get_info_list_from_url(args.url, args.num_videos):
            if 'download' in steps:
                folder = download_single_video(info, args.root, args.resolution)
            else:
                from youdub.step000_video_downloader import get_target_folder
                folder = get_target_folder(info, args.root)
            if folder:
                folders.append(folder)

    results = {}
    for folder in folders:
        if not os.path.exists(os.path.join(folder, 'download.mp4')):
            logger.warning(f'跳过（没有 download.mp4）：{folder}')
            continue
        results[folder] = run_steps(folder, steps, args)
    paused = [f for f, t in results.items() if t.pop('paused', False)]
    if paused:
        print('\n已在翻译后暂停。请检查并修改以下文件（用任意文本编辑器或字幕软件）：')
        for f in paused:
            print(f'  {os.path.join(f, "subtitles_zh.srt")}   中文字幕（配音和成片以它为准）')
            print(f'  {os.path.join(f, "subtitles_en.srt")}   英文原文，供对照')
            print(f'  {os.path.join(f, "summary.json")}       标题、简介、标签')
        print('改好后运行下面的命令继续：')
        for f in paused:
            print(f'  .venv/bin/python run.py --folder "{f}" --resume' + (' --upload' if args.upload else ''))
        print()
    for folder, t in results.items():
        print(f'{folder}\n    {t}')
        out = os.path.join(folder, 'video.mp4')
        if os.path.exists(out):
            print(f'    成片：{out}')


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    main()
