# 《速速炼金》BrewUp! 素材生产管线与工具使用指南

本文档说明仓库内置的 **4 件套自动化素材流水线**（`tools/` + `addons/brewup_assets/`）与 **Google Colab GPU 素材工坊**（`notebooks/brewup_colab_foundry.ipynb`）的使用方法。

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Luca5702/BrewUp/blob/main/notebooks/brewup_colab_foundry.ipynb)

---

## 1. 架构分工：Agent 自动调度 Colab CLI 重算力 + 本地管线确定性入库

- **云端重算力层（由 Agent 通过官方 `google-colab-cli` 自动按需租用与释放）**：无需手动打开浏览器操作 Notebook。当需要生成新的 3D 设备低模或动态分层音乐时，Agent 直接在终端调用 `colab new -s brewup --gpu L4` → `colab upload` → `colab exec -f tools/colab_workers/...` → `colab download` → `colab stop -s brewup`（用完立即释放，避免空烧计算单元）。仓库仍保留 `notebooks/brewup_colab_foundry.ipynb` 供人工调试备查。
- **本地/仓库标准化层（`tools/` + `addons/`）**：对任何生成或下载的原始素材执行确定性清洗，自动更新根目录的 `assets_manifest.json` 商用协议与 AI 披露台账。

---

## 2. 四大工具命令行速查

### 工具 1：2D 抠图、去白边、卡牌裁切与序列帧打包（`tools/img_pipe.py`）

```bash
# 1) 单张或整目录 AI 图去背景 + 消除半透明白边 + 自动裁切居中 + 4px 深棕描边
python3 tools/img_pipe.py cutout raw_potion.jpg assets/icons/potion.png \
  --model isnet-general-use --size 256x256 --padding 14 --outline 4 --outline-color "#241812"

# 2) 命运卡牌立绘标准裁切（512x768 + 圆角蒙版）
python3 tools/img_pipe.py card raw_goblin.jpg assets/cards/greedy_goblin.png --size 512x768 --radius 28

# 3) 视频或序列图片转稳定化 Godot SpriteSheet 图集（自动锁定联合包围盒防抖动）
python3 tools/img_pipe.py sheet raw_anim.mp4 assets/vfx/fire_sheet.png \
  --frame-size 128x128 --fps 12 --cutout-model chroma
```

> **商用协议护栏**：`img_pipe.py` 默认内置协议检查，主动拦截非商业权重的 `rmbg-2.0` / `bria-rmbg`，默认使用 MIT 协议的 `isnet-general-use` 或 `birefnet-general`。

---

### 工具 2：Blender 无头 3D 网格减面与 1m 网格原点对齐（`tools/mesh_pipe.py`）

无需手写复杂的 Blender 启动参数，直接用 `python3` 调用即可自动拉起后台无头 Blender：

```bash
# 将外部或 TRELLIS 生成的 .glb/.fbx/.obj 自动减面、底部几何中心归零 (0,0,0)、缩放到 1m 网格尺寸
python3 tools/mesh_pipe.py normalize raw_cauldron.glb assets/models/cauldron.glb \
  --footprint 0.88 --max-height 1.0 --max-tris 1600 --license MIT-TRELLIS --ai-generated

# 生成测试用原始 3D 模型样本
python3 tools/mesh_pipe.py make-samples /tmp/raw_meshes
```

---

### 工具 3：FFmpeg 切静音、响度标准化与动态 BGM 分轨对齐（`tools/audio_pipe.py`）

```bash
# 1) 批量处理音效：自动切掉首尾静音（零播放延迟）+ 统一 -16 LUFS 响度 + 输出 44.1kHz .wav
python3 tools/audio_pipe.py process raw_sfx_dir/ assets/audio/sfx/ --kind sfx --license CC0

# 2) 将多条 BGM 分轨对齐到严格一致的采样时长并转码 .ogg（供 Godot AudioStreamSynchronized 使用）
python3 tools/audio_pipe.py align-stems assets/audio/bgm/ base.wav drums.wav melody.wav --ai-generated

# 3) 生成 5 个零版权程序化炼金占位音效（咕嘟声、研磨声、玻璃瓶碰撞、过熬警报、金币声）
python3 tools/audio_pipe.py synth-placeholders /tmp/raw_sfx
```

---

### 工具 4：Godot 4 自动导入插件、程序化 Q 弹动画与 3D 拍图标台（`addons/brewup_assets/`）

1. **一键把 `.glb` 3D 模型批量拍成 2D 透明底描边图标**：
   ```bash
   bash tools/bake_icons.sh res://assets/models assets/icons/baked 256
   ```
   内部在 Godot 4 中搭建正交等距视角 `SubViewport` 三点布光摄影棚，渲染出无背景色污染的透明 PNG，再串联 `img_pipe.py` 自动加上描边并登记 `assets_manifest.json`。
2. **设备与史莱姆零骨骼程序化动画组件（`SquashStretch3D`）**：
   在任意 3D 设备或史莱姆节点下挂载 `SquashStretch3D`，切换 `mode`（`IDLE_BREATHE` / `WORKING_BOIL` / `REFINE_JITTER` / `SLIME_HOP`）或调用 `play_pop()`，无需外部动画文件即可获得《速速上菜》式 Q 弹反馈。
3. **角色骨骼导入后处理（`scene_post_import.gd`）**：
   在 Godot 导入面板将 `.glb` 的 Import Script 指向 `res://addons/brewup_assets/scene_post_import.gd`，可自动为角色右手骨骼挂载 `RightHandSlot`（`BoneAttachment3D`）端物插槽，并为静态工坊设备写入 `1m × 1m` 网格占位元数据。

---

## 3. 角色骨骼动画获取标准流程（零手 K 动画）

1. **获取/绑定骨骼**：将学徒或冒险者 `.glb` 模型导入开源网页工具 **[Mesh2Motion](https://mesh2motion.org/)**（代码 MIT，内置骨骼与 124+ 动作全 CC0），对齐人形骨架后一键导出带动画 `.glb`；或直接选用 **Quaternius `Universal Animation Library`** / **KayKit `Character Animations`**（均 CC0）。
2. **Godot 4 骨骼重定向**：选中角色 `.glb` → Import 面板 → 为 `Skeleton3D` 新建 `BoneMap` 并选择 `SkeletonProfileHumanoid` → Reimport。一套动作库即可在学徒、战士、矮人等不同体型间完全复用。
3. **端药瓶/拿扫帚**：使用 `AnimationTree` 的 `AnimationNodeBlend2` 勾选上半身骨骼遮罩，下半身播放行走/冲刺/滑行，上半身混合静态托举姿势，将物品挂到 `RightHandSlot` 即可。
