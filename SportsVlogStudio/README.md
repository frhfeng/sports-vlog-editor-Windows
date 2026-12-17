# Sports Vlog Studio（Windows 桌面版）

把运动相机 / 手机跑步视频 + Garmin / COROS / Stryd `.fit` 或 Garmin 账号活动，一键做成带平滑数据 HUD 的成片。
基于 `sports-vlog-editor` 技能改写为 PySide6 桌面软件（源码在 `slv/`，已用 PyInstaller 打包）。

## 下载（普通用户，无需安装 Python）

1. 打开 Release 页面：<https://github.com/frhfeng/sports-vlog-editor-Windows/releases/latest>
2. 下载 **`SportsVlogStudio-win64.zip`**（约 219 MB，已内置 `ffmpeg.exe` / `ffprobe.exe`）
3. 解压后**双击 `SportsVlogStudio.exe`** 即可使用

- 系统要求：Windows 10 / 11 x64
- 首次打开是欢迎页 → 「新建项目」选保存位置与标题；或「打开项目」选已有项目 / 含 `01_raw/` 的素材文件夹
  （会自动识别里面的 `.fit` 与 `.mp4/.mov` 并接管为项目，不需要 project.json）

## 快速上手（5 步）

1. 【① 素材 / 导出】「＋ 添加视频」→「导入 .fit 文件」或「Garmin 账号…」登录后下载所选活动的 FIT
2. 【② 布局编辑】拖动组件摆位置、滚轮缩放；天气自动获取（含城市名）
3. 【③ 封面】选视频帧、调缩放/位置与比例
4. 回【① 素材 / 导出】按需设置开场轨迹卡 / 原声增益 / 码率 → 点「▶ 生成成片」
5. 成片输出到项目目录 `<标题>.mp4`，封面输出 `封面_<标题>_<比例>.jpg`

## 从源码运行（开发者）

要求：Python 3.10+（3.13 测试通过）；`ffmpeg` / `ffprobe` 可用（`winget install Gyan.FFmpeg`，或把两个 exe 放进程序目录的 `bin/`）。

```powershell
git clone https://github.com/frhfeng/sports-vlog-editor-Windows.git
cd sports-vlog-editor-Windows\SportsVlogStudio
pip install pillow fitparse PySide6 garminconnect
python run.py
```

> 源码入口在 `SportsVlogStudio/` 子目录（`run.py` 与 `slv/` 同级）；根目录的 `run.py` 只是重复文件，单独运行会报 `No module named slv`。

## 三个页签

### ① 素材 / 导出
- 项目标题（同时决定成片文件名与默认封面标题）、添加/移除/排序视频片段
- 运动数据：`导入 .fit 文件` 或 `Garmin 账号…`
- 渲染设置：画面方向（自动 / 竖屏 9:16 1080×1920 / 横屏 16:9 1920×1080）、开场轨迹卡（1–8s，默认 3.5s）、
  原声音量（-6 ~ +15 dB，默认 +6 dB）、去鼻音/呼吸杂音（desniff，默认开）、码率（8/12/16/20 Mbps）
- **不含背景音乐**（BGM 功能已按要求移除，只保留原声 + 开场卡静音）
- 「生成成片」输出到项目根目录 `<标题>.mp4`，可取消、有进度条和帧数

### ② 布局编辑
所有 HUD 组件都是独立图层，**可自由拖动位置、缩放、显示/隐藏**：
`距离 distance`、`配速 pace`、`心率 hr`、`功率/步频 power`、`海拔 elevation`、`坡度 slope`、`温度 temp`、
`天气 weather`、`小地图 minimap`、`总距离进度条 totaldist`、`时间 timestamp`

操作：
- 在左边列表勾选显示 / 单击选中；画布上左键拖动移动
- 鼠标滚轮缩放所选组件（35%–250%），或拖「所选缩放」滑条
- 方向键微调 1px，Shift+方向键 10px
- 右键组件 → 恢复该组件默认位置/大小；「重置默认布局」恢复全部
- 顶部选择预览片段与时间点，画布实时显示该帧视频 + 组件叠加效果
- 每个画面方向（竖屏/横屏）各自保存一套布局，自动写入 `project.json`

**天气组件**（Open-Meteo，免费、无需注册、无需 Key；也支持填写可选 API Key）
- 内容：天气状况矢量图标 + 气温 + 天气描述（晴/多云/阴/雾/雨/雪/雷…）+ **城市名称** + 体感温度 + 湿度 + 风向箭头/风向/风力等级
  （例如「18° 多云 · 上海 / 体感 17° · 湿度 60% / ↖ 东北风 2级 8km/h」）
- 城市名：按轨迹中心坐标免费反向地理编码（BigDataCloud 中文优先，Photon 兜底；无 Key），结果随天气一起缓存；
  城市、图标、气温、描述、体感、湿度、风都以同一时刻采样为准，刷新天气时同步更新
- 数据粒度 15 分钟（`minutely_15`，无则降级小时）；按**拍摄绝对时间**取最近采样点，坐标取轨迹中心点（活动轨迹范围小）
- 每 10 分钟自动刷新一次，也可点「刷新天气」；结果缓存在项目 `02_assets/weather/`
- 超过 92 天的活动自动改用 Open-Meteo 历史存档（小时粒度）

**总距离进度条**
- 起点固定显示 `0.00km`，终点固定显示总距离（如 `25.18km`）
- 已跑部分以薄荷色填充；实时位置圆点随数据移动，圆点上方气泡同步显示当前实时距离（如 `22.01 km`）并跟随标记
- 位置点始终留在进度条圆角内（起点/终点不越界），近端气泡自动贴边避让，文字带描边阴影 + 半透明底保证清晰

### ③ 封面
- 左侧选片段、时间滑条或「◀ 上一帧 / 下一帧 ▶」逐帧挑帧
- 缩放 1.00×–3.00×、水平 / 垂直位置（-1.00 ~ +1.00）自由构图；实时预览
- 比例（9 种常见平台尺寸，各自有专门的构图排版）：
  | 比例 | 像素 | 常见用途 |
  |---|---|---|
  | 9:16 | 1080×1920 | 抖音 / 快手 / 视频号竖屏 |
  | 3:4 | 1080×1440 | 小红书 |
  | 4:5 | 1080×1350 | Instagram |
  | 1:1 | 1080×1080 | 方形 / 朋友圈九宫格 |
  | 2:3 | 1080×1620 | 竖版海报 |
  | 4:3 | 1440×1080 | 横图 / B站 |
  | 3:2 | 1620×1080 | 摄影横图 |
  | 16:9 | 1920×1080 | 横屏 / 视频号 / YouTube |
  | 21:9 | 2520×1080 | 宽银幕 / 公众号首图 |
- 标题可改；切换比例后预览自适应缩放，保存时按该比例原生分辨率输出
- 「生成并保存封面」输出到项目根目录 `封面_<标题>_<比例>.jpg`（冒号换成 x，如 `封面_晨跑10K_3x4.jpg`）

## Garmin 直连
`素材 / 导出 → Garmin 账号…`：
- 选择 中国区 (garmin.cn) 或 国际区 (garmin.com)，输入邮箱 + 密码登录（验证码通过弹窗输入）
- 列出最近 20 条活动，选中一条 → 「下载所选活动的 FIT 并导入」→ 自动导入 FIT 并刷新天气
- 登录会话（token）保存在 `%LOCALAPPDATA%/SportsVlogStudio/garmin_tokens_cn.json`（或 `_global.json`），下次可免密复用
- 依赖社区库 `garminconnect`（已随包打入）

## 数据与项目结构
```
<项目>/
  project.json      # 标题、片段、FIT 路径、布局、渲染选项、天气缓存信息、封面构图
  01_raw/           # 原始视频与 .fit（不改动用户源文件）
  02_assets/weather/weather_latest.json
  <标题>.mp4        # 成片
  封面_<标题>_9x16.jpg
```
配置文件（最近项目、Garmin 邮箱/区域）在 `%LOCALAPPDATA%/SportsVlogStudio/config.json`。

## 仓库与贡献
- 项目主页 / 分支上游：<https://github.com/gooin/sports-vlog-editor>
- 克隆：`git clone https://github.com/gooin/sports-vlog-editor.git`
- 问题反馈 / PR：<https://github.com/gooin/sports-vlog-editor/issues>
- 说明：本目录为桌面版实现，基于上游 `sports-vlog-editor`（MIT License，见 `LICENSE`）。界面的示例截图不随仓库提供，请用自己或可公开的演示素材生成。

## 源码结构
```
run.py                 入口
slv/fitcore.py         FIT 解析、1Hz 表、GPS 投影、字体、文字阴影、小地图/标记合成
slv/weather.py         Open-Meteo 拉取/缓存、WMO→中文+图标、风力/风向、矢量天气图标
slv/components.py      11 个组件 sprite 渲染 + 默认布局
slv/overlay.py         Scene：任意时间采样 + 逐帧合成叠加层；轨迹开场卡
slv/video.py           ffmpeg 定位、探测、取帧、编码（含 desniff）、拼接
slv/cover.py           封面渲染（取帧 + 缩放/平移 + 轨迹/遥测）
slv/garmin.py          garminconnect 登录 / 活动列表 / FIT 下载解包
slv/project.py         项目模型与自动保存
slv/canvas.py          可拖拽/缩放/键盘微调的布局画布
slv/gui.py             PySide6 主窗口与三个页签、Garmin 对话框、后台线程
```
重新打包（已装 PyInstaller + PySide6）：
```
python -m PyInstaller --noconfirm --clean --windowed --name SportsVlogStudio ^
  --icon slv/assets/icon.ico --add-data "slv/assets;slv/assets" ^
  --collect-all garminconnect --collect-data fitparse --hidden-import fitparse run.py
```
打包后把 `ffmpeg.exe`、`ffprobe.exe` 放入 `dist/SportsVlogStudio/bin/`（本次已放好）。
自测：`SportsVlogStudio.exe --selftest` 与 `SportsVlogStudio.exe --smoketest <素材文件夹> [--render]`。

## 与旧命令行流程的差异
- 保留：HUD 组件、轨迹开场卡、desniff 去鼻音、原声增益、无损拼接、封面、竖/横屏与多帧率
- 移除：BGM 混音（按要求）
- 未纳入桌面版：Gemini 语音识别字幕（需 API Key，可后续加）、2.5s「正片开始」标题卡、过马路/回头段自动检测裁剪
