# sports-vlog-editor

一个面向 **运动相机（Insta360 / GoPro / DJI Action）+ Garmin / 高驰（COROS）/ Stryd `.fit` 文件** 的开源运动（跑步 / 骑行 / 徒步）Vlog 自动化剪辑 Agent Skill，兼容 Antigravity、Claude Code、Codex 等 AI 编程与创作助手。

> Turn raw action-camera MP4 clips and a Garmin / COROS / Stryd `.fit` activity file into an organized project folder with a 25fps HUD, firefly GPS intro, de-sniffed audio, CC0 BGM loop, 16:9 + 4:3 covers, and no-sub / hard-sub deliverables.

---

## 成品效果展示 / Showcase

### 1. 25fps 平滑数据浮层 + 硬字幕效果（实拍演示）

- **左侧**：实时跳动的公里数（`.01 km`）、配速、心率、功率、风阻百分比与本地时间戳；
- **右侧**：平台水印安全避让后的海拔、坡度、Stryd 温湿度与实时 GPS 小地图指针；
- **底部**：Gemini 识别 + Pillow 硬件烧录居中硬字幕，清晰且不遮挡任意浮层。

![25fps HUD & Hardsub Demo](./assets/hud_demo.gif)

<details>
<summary>点击查看 1080p 高清成片截图</summary>

![1080p HUD Preview](./assets/hud_preview.jpg)

</details>

### 2. 自动生成的双比例封面图（16:9 + 4:3）

根据 `.fit` 全程数据与实拍风景帧自动生成，含顶部平滑暗角、2× 抗锯齿青绿发光轨迹与实测遥测指标：

| 16:9 横屏封面（1920×1080） | 4:3 多端信息流封面（1440×1080） |
| :---: | :---: |
| ![16:9 Cover](./assets/cover_16x9.jpg) | ![4:3 Cover](./assets/cover_4x3.jpg) |

---

## 核心能力 / Features

1. **简洁合理的工程目录 (`01_raw / 02_assets` + 根目录直出成品)**
   - 原始素材（相机 MP4 + `.fit`）与中间资产（BGM / 单独浮层 / 清单）收纳进 `01_raw/` 与 `02_assets/`，**双比例封面图与全套最终成片 / `.srt` 直接放在项目根目录**，方便拖拽上传平台。
2. **时间戳对齐与 FIT 传感器解析 (`inspect_session.py`)**
   - 自动解析 `VID_YYYYMMDD_HHMMSS_*` 或 MP4 `creation_time`，按时间线匹配多段相机视频与 `.fit` 轨迹。
   - 自动截取最后一段视频结束后的多余散步轨迹（`--auto-truncate`），统计真实总里程、平均配速、心率、功率、温度与湿度。
3. **25fps 平滑数据浮层 + 开场萤火虫轨迹 (`render_hud.py`)**
   - 采用 **25fps 子帧插值**，公里数 `.01 km` 线性流畅推进，配速 / 心率 / 功率 / 风阻百分比 / 海拔 / 坡度快响应平滑跳动。
   - 左右双条带水印安全排版，支持无风阻/无功率表设备的自动降级排版。
   - 2× 超采样抗锯齿青绿萤火虫 GPS 轨迹开场动画 + 居中平铺实时里程跳数，支持 `"正片开始"` 淡入淡出转场卡。
4. **三频段侧链降吸鼻音 (`build_vlog.py` & `audio-desniff.md`)**
   - 保留 `<=250Hz` 真实落地脚步声，仅对高频吸鼻涕/气流嘶声做快速侧链压缩，并严格跳过口播片段不损人声。
5. **过马路 / 低速回头自动粗剪 (`detect_crossings.py`)**
   - 结合 FIT 低速区间与 4fps 画面中心抖动检测，生成缩略图拼图人工复核后，用 FFmpeg 无损裁剪拼接。
6. **Gemini 字幕与干净成品导出 (`burn_subtitles.py` & `subtitles-gemini.md`)**
   - 提取 16kHz 单声道 MP3 上传大模型低成本转 `.srt`，并在项目根目录一键产出 **无字幕版 MP4**、**独立 `.srt` 字幕** 与 **零依赖 Pillow+FFmpeg 硬字幕压制版 MP4**。
7. **CC0 免费可商用 BGM 无缝循环与混音 (`make_bgm_loop.py`)**
   - 多首曲目响度统一（`loudnorm`）+ 交叉淡入淡出合成母带循环，口播段低音量垫底，视频与字幕全流无损拷贝（`-c:v copy`）。
8. **16:9 + 4:3 双比例封面图生成 (`make_cover.py`)**
   - 同时输出适配横屏（`1920×1080`）与信息流/小红书/B站多端（`1440×1080`）的干净纪录片风格封面图。

---

## 标准项目输出结构 / Project Structure

```text
<ActivityProject>/
├── 01_raw/                  # 原始相机 MP4 + .fit 数据文件
├── 02_assets/               # BGM 曲库/循环母带、单独浮层、模型记录、清单 JSON
├── 封面_xxx_16x9.jpg        # 16:9 横屏封面 (1920x1080)
├── 封面_xxx_4x3.jpg         # 4:3 封面 (1440x1080)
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
├── scripts/
│   ├── inspect_session.py        # 视频与 FIT 时间线对齐及统计
│   ├── render_hud.py             # 25fps 双条带 HUD / 萤火虫开场 / 转场卡渲染
│   ├── build_vlog.py             # 批量并行渲染、降吸鼻音与粗剪合成
│   ├── detect_crossings.py       # 过马路/回头片段检测与无损裁剪
│   ├── make_bgm_loop.py          # CC0 BGM 响度均衡循环与无损混音
│   ├── burn_subtitles.py         # 通用硬字幕压制（无需 libass/drawtext）
│   └── make_cover.py             # 16:9 + 4:3 双比例封面图生成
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
