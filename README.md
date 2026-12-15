# sports-vlog-editor

一个面向 **运动相机（Insta360 / GoPro / DJI Action）或手机拍摄（横屏 / 9:16 竖屏）+ Garmin / 高驰（COROS）/ Stryd `.fit` 文件** 的开源运动（跑步 / 骑行 / 徒步）Vlog 自动化剪辑 Agent Skill，兼容 Antigravity、Claude Code、Codex 等 AI 编程与创作助手。

> Turn phone or action-camera MP4/MOV clips (landscape 16:9 or vertical 9:16) and a Garmin / COROS / Stryd `.fit` activity file into an organized project folder with a smooth multi-fps HUD, firefly GPS intro, de-sniffed audio, CC0 BGM loop, 16:9 / 4:3 / 9:16 covers, and no-sub / hard-sub deliverables.

---

## 成品效果展示 / Showcase

### 1. 横屏 25fps 平滑数据浮层 + 硬字幕效果（运动相机实拍）

- **左侧**：实时跳动的公里数（`.01 km`）、配速、心率、功率、风阻百分比与本地时间戳；
- **右侧**：平台水印安全避让后的海拔、坡度、Stryd 温湿度与实时 GPS 小地图指针；
- **底部**：Gemini 识别 + Pillow 硬件烧录居中硬字幕，清晰且不遮挡任意浮层。

> 🎬 **完整成片观看（Bilibili）**：[西安城墙内圈跑步（BV1kpCDzrEd6）](https://www.bilibili.com/video/BV1kpCDzrEd6/) — 点击链接或下方动图跳转观看完整成片（含萤火虫轨迹开场、25fps 数据浮层、降吸鼻音、硬字幕与 CC0 BGM）。

[![25fps HUD & Hardsub Demo](./assets/hud_demo.gif)](https://www.bilibili.com/video/BV1kpCDzrEd6/)

<details>
<summary>点击查看 1080p 高清成片截图</summary>

![1080p HUD Preview](./assets/hud_preview.jpg)

</details>

### 2. 横屏 60fps iPhone HLG 10-bit 色彩保留 + 3× 超采样高清小地图

- **原生帧率与色彩空间**：直接保留手机 60fps 帧率与 10-bit HLG HDR（`hevc Main 10` / `bt2020nc` / `arib-std-b67`），同时支持自动或指定 `--hdr-mode sdr` 转换 BT.709；
- **3× 超采样高清轨迹**：`LANCZOS` 3× 超采样渲染 GPS 小地图路径与实时方向箭头，绕圈密集轨迹依然平滑锐利；
- **纯手表 FIT 适配**：无 Stryd 功率计时自动切换显示 **步频（Cadence Spm）**，保持版面信息均衡。

![60fps HLG & 3x Minimap Demo](./assets/hlg_60fps_demo.gif)

<details>
<summary>点击查看 1080p 高清成片截图</summary>

![1080p HLG HUD Preview](./assets/hlg_60fps_preview.jpg)

</details>

### 3. 手机 9:16 竖屏：萤火虫轨迹开场 + 顶部紧凑 HUD + 竖屏封面

- **竖拍自动适配**：自动读取 `rotation=90` 手机竖拍方向，生成 3.5 秒独立暗底青绿萤火虫全程轨迹开场卡；
- **顶部紧凑双栏浮层**：`1080×720` 顶部紧凑排版彻底避开中央跑步主体与底部平台文案/字幕区；
- **竖屏封面**：同步生成适配抖音/小红书/视频号的 9:16 封面图。

| 9:16 萤火虫开场 + 顶部 HUD 动图演示 | 9:16 竖屏封面（1080×1920） |
| :---: | :---: |
| <img src="./assets/portrait_demo.gif" width="320" alt="9:16 Portrait Firefly & HUD Demo"> | <img src="./assets/cover_9x16.jpg" width="320" alt="9:16 Portrait Cover"> |

<details>
<summary>点击查看 9:16 竖屏开场与实拍浮层高清截图</summary>

| 独立 9:16 萤火虫轨迹开场卡 | 9:16 绿道实拍顶部 HUD 截图 |
| :---: | :---: |
| <img src="./assets/portrait_intro.jpg" width="320" alt="9:16 Firefly Route Intro"> | <img src="./assets/portrait_preview.jpg" width="320" alt="9:16 Portrait HUD Preview"> |

</details>

### 4. 自动生成的横屏 / 信息流封面图（16:9 + 4:3）

根据 `.fit` 全程数据与实拍风景帧自动生成，含顶部平滑暗角、2× 抗锯齿青绿发光轨迹与实测遥测指标：

| 16:9 横屏封面（1920×1080） | 4:3 多端信息流封面（1440×1080） |
| :---: | :---: |
| [![16:9 Cover](./assets/cover_16x9.jpg)](https://www.bilibili.com/video/BV1kpCDzrEd6/) | ![4:3 Cover](./assets/cover_4x3.jpg) |

---

## 用户需要准备的输入 / Required & Optional Inputs

| 类型 | 输入内容 | 说明与注意事项 |
| :--- | :--- | :--- |
| **必选** | **视频片段（`.mp4` / `.mov`）** | 支持 **手机竖拍（9:16，自动处理 `rotation=90` 旋转信息）** 与 **运动相机横屏（16:9）**，自适应 `25 / 30 / 60 fps` 原生帧率。<br>⚠️ **请保留带时间戳的原文件名**（如 `VID_20261213_163105.mp4`）或原始文件的 `creation_time` 元数据，避免通过微信等压缩传输导致拍摄时间丢失。 |
| **必选** | **运动数据文件（`.fit`）** | 来自 Garmin 佳明 / COROS 高驰 / Stryd 等平台导出的 `.fit` 活动文件；自动解析距离、配速、心率、**步频（Cadence Spm）**、功率、风阻百分比、海拔、坡度、温湿度与 GPS 轨迹。 |
| **可选** | **标题文案 / 封面指定底图** | 不指定时结合路线、里程与实测数据自动生成，并优先从风景/跟拍背影帧选取封面底图。 |
| **可选** | **片头口播片段 / 降噪与配乐偏好** | 可指定某段出镜口播作为片头并叠加萤火虫轨迹；竖屏无口播片段时可自动生成 3.5 秒全程轨迹开场卡；支持按需开启降吸鼻音、Gemini 字幕与 CC0 BGM 混音。 |

---

## 核心能力 / Features

1. **横屏 16:9 / 手机竖屏 9:16 全兼容 + HLG HDR 无损保留 (`01_raw / 02_assets` + 根目录直出成品)**
   - 自动识别手机竖拍 `rotation=90` 与横竖屏分辨率，并匹配原生帧率（`25 / 30 / 60 fps`）。
   - 自动保留 iPhone 10-bit HLG HDR 色彩空间（`hevc Main 10` + `bt2020nc`），遇到不支持 10-bit HEVC 的设备（如部分 Windows 环境）或传 `--hdr-mode sdr` 时自动降级转 SDR BT.709，并自动筛选主立体声音轨（跳过 `apple_apac`）。
   - 原始素材与中间资产收纳进 `01_raw/` 与 `02_assets/`，**封面图与最终无字幕版 / 硬字幕版 / `.srt` 直接放在项目根目录**，方便一键上传。
2. **时间戳对齐、传感器适配与智能轨迹截断 (`inspect_session.py`)**
   - 自动解析 `VID_YYYYMMDD_HHMMSS_*` 或 MP4/MOV `creation_time`，按时间线匹配多段视频与 `.fit` 轨迹。
   - **智能截断判断**：仅在末段视频结束后为低速散步时才自动截断尾段多余轨迹；若输入仅是长跑途中的几段精彩跟拍，会自动保留完整全程轨迹。
3. **多帧率平滑数据浮层 + 萤火虫开场 (`render_hud.py`)**
   - 子帧平滑插值，公里数 `.01 km` 线性推进；横屏采用左右平台水印安全条带，**竖屏采用 `1080×720` 顶部紧凑双栏布局**（彻底避开中央跑步主体与底部平台文案区）。
   - 优雅降级传感器支持：有 Stryd 时显示 **Power + Wind %**，纯手表 FIT 时自动切换显示 **Cadence（步频 Spm）**。
   - 2× 超采样抗锯齿青绿萤火虫 GPS 轨迹开场动画 + 居中平铺实时里程跳数，支持 3.5 秒独立暗底竖屏轨迹开场与 `"正片开始"` 转场卡。
4. **三频段侧链降吸鼻音 (`build_vlog.py` & `audio-desniff.md`)**
   - 保留 `<=250Hz` 真实落地脚步声，仅对高频吸鼻涕/气流嘶声做快速侧链压缩，并严格跳过口播片段不损人声。
5. **过马路 / 低速回头自动粗剪 (`detect_crossings.py`)**
   - 结合 FIT 低速区间与 4fps 画面中心抖动检测，生成缩略图拼图人工复核后，用 FFmpeg 无损裁剪拼接。
6. **Gemini 字幕与自适应硬字幕压制 (`burn_subtitles.py` & `subtitles-gemini.md`)**
   - 提取 16kHz 单声道 MP3 上传大模型低成本转 `.srt`，并在项目根目录产出 **无字幕版 MP4**、**独立 `.srt`** 与 **像素宽度感知自动换行（横竖屏通用，自动避让底部 UI）硬字幕压制版 MP4**。
7. **CC0 免费可商用 BGM 无缝循环与混音 (`make_bgm_loop.py`)**
   - 多首曲目响度统一（`loudnorm`）+ 交叉淡入淡出合成母带循环，口播段低音量垫底，视频与字幕全流无损拷贝（`-c:v copy`）。
8. **16:9 / 4:3 / 9:16 三比例封面图生成 (`make_cover.py`)**
   - 一键输出适配横屏（`1920×1080`）、信息流（`1440×1080`）与手机竖屏（`1080×1920`）的干净纪录片风格封面图。

---

## 标准项目输出结构 / Project Structure

```text
<ActivityProject>/
├── 01_raw/                  # 原始相机/手机 MP4/MOV + .fit 数据文件
├── 02_assets/               # BGM 曲库/循环母带、单独浮层、模型记录、清单 JSON
├── 封面_xxx_16x9.jpg        # 16:9 横屏封面 (1920x1080)
├── 封面_xxx_4x3.jpg         # 4:3 封面 (1440x1080) —— 或竖屏项目输出 封面_xxx_9x16.jpg (1080x1920)
├── xxx_无字幕版.mp4         # 干净无字幕成片
├── xxx_硬字幕压制版.mp4     # 烧录硬字幕成片
└── xxx.srt                  # 独立外部 SRT 字幕
```

---

## 仓库目录结构 / Skill Repository Tree

```text
sports-vlog-editor/
├── SKILL.md                      # Agent Skill 核心工作流规范
├── README.md                     # 项目说明文档
├── LICENSE                       # MIT License
├── assets/                       # README 展示动图、截图与三比例封面样例
├── scripts/
│   ├── inspect_session.py        # 视频与 FIT 时间线对齐、HDR 检测及智能截断
│   ├── render_hud.py             # 多帧率 HUD（3x 超采样轨迹）/ 萤火虫开场渲染
│   ├── build_vlog.py             # 批量并行渲染、HLG 保留 / SDR 回退与降吸鼻音合成
│   ├── detect_crossings.py       # 过马路/回头片段检测与无损裁剪
│   ├── make_bgm_loop.py          # CC0 BGM 响度均衡循环与无损混音
│   ├── burn_subtitles.py         # 通用硬字幕压制（横竖屏自适应换行，兼容 HLG/SDR）
│   └── make_cover.py             # 16:9 / 4:3 / 9:16 三比例封面图生成
└── references/
    ├── audio-desniff.md          # 三频段侧链降吸鼻音调参指南
    ├── subtitles-gemini.md       # Gemini CLI 长视频字幕提取与三版本封装指南
    └── bgm-sources.md            # 免费可商用 CC0 音乐与混音建议
```

---

## 环境依赖 / Prerequisites

- **FFmpeg & FFprobe**（macOS 自动使用 `h264_videotoolbox` 硬件加速，Linux/Windows 自动兼容 `libx264`）
- **[uv](https://docs.astral.sh/uv/)**（自动管理 `pillow` 与 `fitparse` 依赖）
- 可选：`gemini-api` CLI（用于长视频低成本生成 `.srt` 字幕或 AI 生成 BGM）

---

## 安装为本地 Agent Skill

```bash
git clone https://github.com/gooin/sports-vlog-editor.git ~/.agents/skills/sports-vlog-editor
```

或在支持 `skills` CLI 的环境直接安装：

```bash
npx skills add gooin/sports-vlog-editor
```

---

## License

[MIT](./LICENSE)
