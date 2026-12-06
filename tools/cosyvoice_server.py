# -*- coding: utf-8 -*-
"""CosyVoice3 本地 TTS 服务（在 .venv-cosyvoice 环境中运行）。

CosyVoice 的依赖（transformers 4.51、torch 2.3）与主环境冲突，因此单独起一个常驻进程，
模型只加载一次，主程序通过 HTTP 调用。一般不需要手动启动：
youdub/step043_tts_cosyvoice.py 在第一次合成时会自动拉起本服务。

手动启动：
    .venv-cosyvoice/bin/python tools/cosyvoice_server.py --port 50021

接口：
    GET  /health                       -> {"ok": true}
    POST /tts  JSON:
        text         要合成的中文文本
        output_path  输出 wav 路径（绝对路径）
        prompt_wav   参考音频路径（3~15 秒为宜）
        prompt_text  参考音频对应的文字；为空则走跨语种模式（不需要文字稿）
        speed        语速，默认 1.0
      -> {"ok": true, "duration": 秒数}
"""
import argparse
import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COSYVOICE_DIR = os.getenv('COSYVOICE_DIR', os.path.join(ROOT, 'third_party', 'CosyVoice'))
sys.path.insert(0, COSYVOICE_DIR)
sys.path.insert(0, os.path.join(COSYVOICE_DIR, 'third_party', 'Matcha-TTS'))

import torch  # noqa: E402
import torchaudio  # noqa: E402
from cosyvoice.cli.cosyvoice import AutoModel  # noqa: E402

SYSTEM_PREFIX = 'You are a helpful assistant.<|endofprompt|>'

model = None
lock = threading.Lock()          # 模型不是线程安全的，串行合成
spk_cache = {}                   # (prompt_wav, mtime, prompt_text) -> zero_shot_spk_id


def load(model_dir):
    global model
    t = time.time()
    model = AutoModel(model_dir=model_dir)
    print(f'[cosyvoice] 模型已加载 {model_dir}，用时 {time.time() - t:.1f}s，采样率 {model.sample_rate}', flush=True)


def _spk_id(prompt_wav, prompt_text):
    key = (prompt_wav, os.path.getmtime(prompt_wav), prompt_text)
    if key not in spk_cache:
        spk_id = f'spk{len(spk_cache)}'
        model.add_zero_shot_spk(SYSTEM_PREFIX + prompt_text, prompt_wav, spk_id)
        spk_cache[key] = spk_id
    return spk_cache[key]


def synthesize(text, output_path, prompt_wav, prompt_text='', speed=1.0):
    with lock:
        spk_id = _spk_id(prompt_wav, prompt_text)
        if prompt_text:
            gen = model.inference_zero_shot(text, SYSTEM_PREFIX + prompt_text, prompt_wav,
                                            zero_shot_spk_id=spk_id, stream=False, speed=speed)
        else:
            gen = model.inference_cross_lingual(SYSTEM_PREFIX + text, prompt_wav,
                                                zero_shot_spk_id=spk_id, stream=False, speed=speed)
        chunks = [out['tts_speech'] for out in gen]
    wav = torch.cat(chunks, dim=1)
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    torchaudio.save(output_path, wav, model.sample_rate)
    return wav.shape[1] / model.sample_rate


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/health':
            self._send(200, {'ok': True, 'sample_rate': model.sample_rate})
        else:
            self._send(404, {'ok': False})

    def do_POST(self):
        if self.path != '/tts':
            return self._send(404, {'ok': False})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
            t = time.time()
            dur = synthesize(req['text'], req['output_path'], req['prompt_wav'],
                             req.get('prompt_text', ''), float(req.get('speed', 1.0)))
            print(f'[cosyvoice] {dur:.1f}s 音频，用时 {time.time() - t:.1f}s：{req["text"][:40]}', flush=True)
            self._send(200, {'ok': True, 'duration': dur})
        except Exception as e:
            traceback.print_exc()
            self._send(500, {'ok': False, 'error': str(e)})

    def log_message(self, *args):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=int(os.getenv('COSYVOICE_PORT', '50021')))
    ap.add_argument('--model_dir', default=os.getenv(
        'COSYVOICE_MODEL_DIR', os.path.join(COSYVOICE_DIR, 'pretrained_models', 'Fun-CosyVoice3-0.5B')))
    args = ap.parse_args()
    load(args.model_dir)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f'[cosyvoice] 服务已启动 http://{args.host}:{args.port}', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
