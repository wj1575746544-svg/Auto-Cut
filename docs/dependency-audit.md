# 依赖模块使用情况

审计依据包括现有两轮打标、归档和草稿规范，已完成批次的产物与调用脚本，以及两个安装包的代码。项目代码中对盘点脚本和草稿构建脚本有直接调用记录。取样和复核有联系表、补样文件及复核结果作为依据。记录只能证明能力而无法确认上游入口的地方，按能力记载。

| 来源与模块 | 现有流程用量 | Auto-Cut 中的落点 |
| --- | --- | --- |
| Video Agent Kit `env-setup` | 规范使用环境检查确认 FFmpeg、ffprobe 和实际判读能力。 | `doctor` 检查两个程序。判读能力仍由操作者用样片确认。 |
| Video Agent Kit `inspect_media` | 原片探测、方向、音轨和读取异常是首轮输入。实际批次也直接使用 FFprobe。 | `media.metadata` 提取编码及显示尺寸、旋转和音轨。 |
| Video Agent Kit `video_observe.video_ingest` | 取样记录包含全片抽帧、联系表及时间戳。 | `sample` 生成定量时间取样、原图缩略帧、联系表和取样清单。 |
| Video Agent Kit `video_watch_segment`、`frame_zoom` | 历史复核保留按原片秒点加密取帧和细查的证据。具体函数入口随批次不同。 | `sample --start/--end/--times` 做局部补样。原画、原速播放和听审由复核者确认。 |
| Video Agent Kit `detect_shots`、场景分析 | 有变化检测与补样记录，自动切点用作导航。 | `sample --scene-threshold` 输出候选变化点。 |
| `jianying-script-to-draft/inspect_assets.py` | 批次脚本直接调用素材盘点和选定素材核验。 | 保留 MIT 模块，`scan` 复用类型识别与 SHA-256 实现，并建立独立工作流清单。 |
| `jianying-script-to-draft/build_jianying_draft.py` | 多个草稿批次直接调用预检和草稿构建。 | 保留 MIT 构建器，接入 `compile`、`draft` 以及媒体哈希和结构复验。 |
| `analyze_reference.py` | 通用规范列为参考视频可选入口。本次核验的批次脚本以已定脚本和已打标素材为主。 | 独立包提供候选切点和取样。参考视频音轨拆取未打包。 |
| `register_jianying_draft.py` | 可选的版本相关登记分支。已核对流程可生成后通过剪映刷新或人工找回。 | 草稿生成到用户选择的目录，由剪映打开验收。 |
| 宿主插件、云 ASR/TTS、BGM、体育或影视解说、渲染导出 | 本次没有用到这些上游模块作为通用打标和建库的必需环节。成品旁白音频可作为输入。 | 基础项目运行只需本地依赖。 |

工作台导出和两轮历史归档来自项目流程，原始技能中没有这套导入表。基础运行依赖为 Python、FFmpeg／ffprobe 和 Pillow。草稿生成另使用 `pyJianYingDraft==0.3.1`。

Video Agent Kit 的视觉证据能力在本项目中用 FFmpeg 和 Pillow 实现，没有复制其插件源码。复制的两个上游 Python 文件来自已安装的 `jianying-script-to-draft` 1.1.0，保留原文及 MIT 许可证。

- [wayyet/video-agent-kit](https://github.com/wayyet/video-agent-kit)
- [skychentian/jianying-script-to-draft](https://github.com/skychentian/jianying-script-to-draft)
- [上游 MIT 许可](../auto_cut/_vendor/LICENSE.txt)
