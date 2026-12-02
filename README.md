# BrewUp!（速速炼金）

一款 1–4 人合作动作经营游戏：在地下城入口经营魔药工坊，白天为冒险者熬药、装瓶、洗瓶、处理炼金事故并抽空研究蓝图，夜里选购设备、规划布局、抽取命运卡牌。

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Luca5702/BrewUp/blob/main/notebooks/brewup_colab_foundry.ipynb)

## 文档与管线

- [游戏设计文档 GDD v1.3](docs/GDD.md)
- [全素材自动化生产管线与工具指南](docs/ASSET_PIPELINE.md)
- [Colab GPU 素材工坊 Notebook](notebooks/brewup_colab_foundry.ipynb)
- [原始立项提案 v0](docs/proposal_v0.md)

## 素材自动化工具链（`tools/` & `addons/brewup_assets/`）

- `tools/img_pipe.py`：2D 生图自动去背景（MIT 协议 `isnet-general-use` / `birefnet-general`）、边缘去白边污染、居中裁切、平滑描边与序列帧 SpriteSheet 打包
- `tools/mesh_pipe.py`：无头 Blender 3D 低模自动减面、底部几何中心归零 `(0,0,0)` 与 `1m × 1m` 网格尺寸标准化
- `tools/audio_pipe.py`：FFmpeg 首尾切静音、`-16 / -18 LUFS` 响度标准化、动态 BGM 分轨对齐与程序化占位音效合成
- `addons/brewup_assets/`：Godot 4.7.2 自动导入插件（骨骼端物插槽与网格占位元数据）、零骨骼 `SquashStretch3D` 程序化动画组件，以及 `tools/bake_icons.sh` 3D 模型一键拍 2D 透明底图标
- `assets_manifest.json`：自动记录每件入库素材的哈希、生成工具、商用协议与 Steam AI 披露标记

## 技术栈

- 引擎：Godot 4（`4.7.2-stable` 起步，4.8 正式版发布后升级并锁定）
- 平台：仅 PC（Steam），不做主机版
