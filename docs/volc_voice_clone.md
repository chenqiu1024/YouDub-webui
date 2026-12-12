# 火山引擎声音复刻配音（TTS_BACKEND=volc_clone）

用火山引擎（豆包语音）「声音复刻 2.0」为视频里每个说话人复刻一个音色，再用这个音色合成中文配音。
代码在 `youdub/step044_tts_volc_clone.py`，由 `youdub/step040_tts.py` 在 `TTS_BACKEND=volc_clone` 时调用。

## 和原版 YouDub-webui 的区别

原版的 `step041_tts_bytedance.py` 并不复刻声音：它用 pyannote 声纹从十几个火山**预置中文音色**（BV001 等）里挑最像的一个。
声调一定标准，但音色不是原声。本方案真正复刻原说话人的音色。

## 关键结论：必须用「中文」样本训练

复刻音色会连同口音一起学进去。实测（Whisper 识别配音再与译文比对，25 句全片）：

| 训练样本 | 字错率 | 判为普通话的置信度 | 与原声音色相似度（CAM++） |
|---|---|---|---|
| 英文原声，language=1 | 79% | 0.14 | 0.71 |
| 英文原声，language=0 | 更差（几乎听不出内容） | — | — |
| CosyVoice 中文配音片段，language=0 | 1.5% | 0.99 | 0.61 |
| （对照）CosyVoice 直接配音 | 10% | 0.78 | 0.69 |

所以流程是：**先用本地 CosyVoice 以原声零样本克隆配出中文** → 从中挑每个说话人约 20 秒发音最地道的片段 →
用这段中文训练火山音色（language=0）→ 用火山音色重新配音。代价是音色相似度比 CosyVoice 略低（复刻的复刻）。

### 样本的挑选（`build_zh_reference`）

- 候选：中文参考目录里该说话人已配好的句子（`wavs/NNNN.wav`）。
- 如果不足 20 秒（例如只说了一两句的受访者），用 CosyVoice 以该说话人的音色补录 `EXTRA_SENTENCES` 里的 8 句，每句录 2 遍。
- 每个候选用 Whisper large-v3 判语种，取「判为中文」的置信度作为发音地道程度的分数；按分数从高到低拼接，同一句只取一遍，凑够 20 秒。
- 原因：CosyVoice 用英文原声克隆时偶尔也会带出口音。TheNewDetectives 里警探只有一句 9.6 秒的配音，这句本身得分 0.84，
  拿它训练出的火山音色把“搜了车”读成“收了车”；换成补录挑选的 29 秒（得分 0.92~0.97）后，同一句得分 0.97、识别零错字。

## 前提

- `.env`：`BYTEDANCE_APPID`、`BYTEDANCE_ACCESS_TOKEN`；控制台已开通「语音合成」和「声音复刻」。
- 音色槽位：控制台「声音复刻」页的 `S_` 开头的音色 ID，每个说话人一个（付费资源）。接口不能分配槽位，
  用 appid+token 也列不出来（列表接口要 AK/SK 签名），所以要手工写进视频目录的 `volc_speakers.json`：
  ```json
  {"SPEAKER_01": "S_xxxxxxxx", "SPEAKER_00": "S_yyyyyyyy"}
  ```
  同一个槽位可以反复重新训练（每个槽位有训练次数上限，`status` 命令会显示 `available_training_times`）。
- 账号目前只有复刻 2.0（资源 `seed-icl-2.0`）；1.0（`seed-icl-1.0`、V1 `volcano_icl`）返回 “requested resource not granted”。

## 用法

```shell
# 1. 先跑完整流程（CosyVoice 配音），得到 <中文参考目录>
python run.py --input talk.mp4

# 2. 在视频目录写 volc_speakers.json，然后训练（样本取自 --zh-ref 目录的 CosyVoice 配音）
python -m youdub.step044_tts_volc_clone train "<视频目录>" --zh-ref "<中文参考目录>"
python -m youdub.step044_tts_volc_clone status "<视频目录>"     # 查看训练状态

# 3. 用复刻音色配音并出片
TTS_BACKEND=volc_clone python run.py --folder "<视频目录>" --steps tts,synthesize
```

训练结果写在视频目录的 `volc_voices.json`（音色 ID、资源 ID、样本路径），样本在 `volc_ref/`。
已存在的 `wavs/NNNN.wav` 不会重新合成；换了音色要先删掉 `wavs/`、`audio_tts.wav`、`audio_combined.wav`、`video.mp4`。

### 与 CosyVoice 版并排对比

要保留 CosyVoice 版，就另建一个目录：把 `audio_vocals.wav`、`audio_instruments.wav`、`download.mp4`、`transcript.json`、
字幕等软链接过去，复制 `SPEAKER/*.wav` 和 `translation.json`（`start/end` 要还原成 `transcript.json` 的原始时间，
因为配音步骤会改写它），`--zh-ref` 指向原目录。示例：
`videos/local/20261206 Criminals Plan Backfires ... The New Detectives [火山复刻]/`。

## 接口要点（2026-12 实测）

| 用途 | 接口 | 关键参数 |
|---|---|---|
| 上传训练 | `POST https://openspeech.bytedance.com/api/v3/tts/voice_clone` | 头 `X-Api-App-Key`、`X-Api-Access-Key`、`X-Api-Request-Id`；体 `speaker_id`、`audio{data(base64),format}`、`language`（0 中文）、`extra_params.enable_audio_denoise` |
| 查询状态 | `POST .../api/v3/tts/get_voice` | `speaker_id`；`status` 2 或 4 可用 |
| 合成 | `POST .../api/v3/tts/unidirectional`（流式 JSON 行） | 头加 `X-Api-Resource-Id: seed-icl-2.0`；体 `req_params{text, speaker, audio_params{format:pcm, sample_rate:24000}}`；结束码 `20000000` |

`additions.explicit_language` 对改善英文样本的口音无效。

## 耗时（3 分 41 秒视频，25 句，两个说话人）

训练每个音色 8~15 秒，配音 25 句约 35 秒，烧字幕出片约 53 秒；补录警探样本（CosyVoice 16 遍 + Whisper 打分）约 7 分钟。
