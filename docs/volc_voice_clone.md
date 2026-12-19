# 火山引擎声音复刻配音（TTS_BACKEND=volc_clone，默认）

用火山引擎（豆包语音）「声音复刻 2.0」为视频里每个说话人复刻一个音色，再用这个音色合成中文配音。
代码在 `youdub/step044_tts_volc_clone.py`，由 `youdub/step040_tts.py` 调用。这是默认配音后端，
`python run.py --input xxx.mp4 --no_review` 就会走完下面整个流程，不需要任何手工步骤。

## 固化的执行流程（配音步骤内自动完成）

1. **分配槽位**：视频目录没有 `volc_speakers.json` 时，按各说话人在原片里的说话总时长从多到少，
   依次分配 `VOLC_CLONE_SLOTS`（默认是账号里的 10 个槽位）里的槽位，写入 `volc_speakers.json`。
   槽位不够时，说话最少的那些人记为 `null`，改用 CosyVoice 直接配音（日志里有警告）。
2. **生成中文候选**：对每个有槽位的说话人，用本地 CosyVoice 以其英文原声片段零样本克隆，
   配出他自己约 45 秒的译文（优先 2~12 秒、字数多的句子），存在 `volc_ref/cosy/<说话人>/`。
   不足 20 秒时再补录 `EXTRA_SENTENCES` 8 句 × 2 遍。
3. **挑样本**：每个候选用 Whisper large-v3 判语种，「判为中文」的置信度当作发音地道程度；
   从高到低拼接、同一句只取一遍，凑够约 20 秒，写成 `volc_ref/<说话人>_zh.wav`。
4. **训练**：上传这段中文样本（language=0）训练该槽位，记录写入 `volc_voices.json`，
   槽位归属写入项目根目录 `volc_slot_owner.json`。
5. **配音**：用复刻音色合成全片，按下面的规则调整超时长的句子，再对齐时间轴。
   只给新分到槽位的说话人训练，已训练且归属没变的直接沿用；每训完一个就写入 `volc_voices.json`，中断后可以接着训。

槽位被另一个视频重训后，回到旧视频重新配音时会发现归属不符，自动重新训练（会再消耗一次训练次数）。
想手工指定，就在视频目录写 `volc_speakers.json`（值为 `null` 表示该说话人用 CosyVoice）。

## 变速规则与按字数重译（`step040_tts.py`、`step045_fit_length.py`，所有后端通用）

- 先裁掉每句 TTS 输出首尾的静音（两端各留 0.05 秒）。
- 目标时长 = 英文原句时长（`orig_end - orig_start`，第一次配音时从 `start/end` 记下，之后重配、改字幕也以它为准）。
- **可用窗口**：Whisper 给的英文句子结束时间常偏早，所以配音可以延伸进到下一句开始前的空隙（留 0.1 秒间隔，
  最多比原句多 `TTS_MAX_EXTEND` 秒，默认 1.0）。配音时长落在 [原句时长, 可用时长] 之内的句子不变速。
- 需要的倍速 = 配音时长 / 窗口（太长按可用时长算，太短按原句时长算），允许范围 `TTS_MIN_SPEED`～`TTS_MAX_SPEED`（默认 **0.9～1.1**）。
- **超出范围的句子先重译**：用这句配音实测的语速（字/秒；短于 1.5 秒的句子用该说话人的中位语速）估算
  字数范围 `[ceil(语速×原句时长×0.9), floor(语速×可用时长×1.1)]`，上限至少 `TTS_FIT_MIN_CHARS` 字（默认 4，极短的句子不再硬压；
  已经不超过 4 字还嫌长的句子不重译），连同英文、原译文、前后各两句上下文、视频摘要交给翻译模型
  （`TRANSLATION_BACKEND`，默认 Codex），要求在字数范围内重新翻译，同时忠实原意、语法正确、口语自然、术语和称谓与上下文一致；
  再短也要主谓完整、意思完整，放不下时宁可略超上限，加长时不补原文没有的信息。
  被拆成多条字幕的同一句英文会注明其余部分的译文，只改写本条。重新配音、重新测量，仍超出的进入下一轮，
  最多 `TTS_FIT_ROUNDS` 轮（默认 3），每次请求 `TTS_FIT_CHUNK` 句（默认 25）。每句保留各轮中最接近范围的版本，
  原译文存在 `translation_first`，旧配音存在 `wavs/attempts/`。
- **不会覆盖人工修改**：在 `subtitles_zh.srt` 或字幕编辑器里改过（或新增）的中文句子，导入时标记 `locked`，
  之后配音不再自动重译它，超出范围只靠变速和顺延；已经自动重译过的句子（有 `fit_rounds`）也不再重试。
  所以改完字幕 `--resume`，只会重配改过的句子，其余译文和配音保持不变。
- 最终仍超出范围的句子：快的只加速到 1.1，这句自然变长，后面的句子如果和它重叠就整体顺延，由句间空隙逐步吸收；
  慢的只放慢到 0.9，余下留成静音。差异小于 2% 不处理。
- `translation.json` 的 `start/end` 改写为配音实际时间（字幕跟着配音走），`orig_start/orig_end` 保留英文原始时间；
  重译后的中文会重新导出到 `subtitles_zh.srt`。
- 统计写入视频目录的 `tts_timing.json`：重译各轮的句数（`retranslation`），最终超出范围的句数（`too_long` / `too_short`），
  顺延的句数、最大顺延秒数等。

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

## 手工用法（可选，旧流程）

```shell
# 1. 先用 CosyVoice 跑完整流程（TTS_BACKEND=cosyvoice），得到 <中文参考目录>
python run.py --input talk.mp4

# 2. 在视频目录写 volc_speakers.json，然后训练（样本取自 --zh-ref 目录的 CosyVoice 配音）
python -m youdub.step044_tts_volc_clone train "<视频目录>" --zh-ref "<中文参考目录>"
python -m youdub.step044_tts_volc_clone status "<视频目录>"     # 查看训练状态

# 3. 用复刻音色配音并出片
python run.py --folder "<视频目录>" --steps tts,synthesize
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

## 配音与背景声的音量比例

配音轨的响度按“有声部分的 RMS”对齐到原片人声（`match_voice_level`，youdub/step040_tts.py），这样配音和伴奏的比例与原片一致。以前按峰值对齐，合成语音会比原人声响 6dB 左右，盖住片头音乐。想再轻一点或重一点，在 `.env` 里设 `TTS_VOICE_GAIN_DB`（单位 dB，默认 0，负数更轻）。已配好音的目录可以用 `remix(folder)` 只重做混音，再跑 `run.py --folder <目录> --steps synthesize,info`。
