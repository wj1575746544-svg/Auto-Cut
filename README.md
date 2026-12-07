# Auto-Cut

把本地视频盘点、两轮打标、工作台资料导出和剪映草稿生成放进一个可独立运行的项目。素材判读和镜头签入由看过证据的人或模型完成。CLI 生成取样证据、校验决策、编排明确选定的镜头并生成可编辑草稿。

## 项目说明

- [项目宪章](docs/charter.md)说明项目为何存在、长期愿景和边界。
- [基本方法论](docs/methodology.md)说明客户信息保全、证据复核和交付原则。
- [分模块需求与用例](docs/requirements.md)列出各模块的目标和验收条件。
- [当前实现](docs/implementation.md)记录代码入口、数据流和需求覆盖情况。
- [更新日志](CHANGELOG.md)记录已提交历史和未发布变更。

## 安装

在仓库外准备 Python 3.10+、Pillow、FFmpeg 和 ffprobe。需要生成剪映草稿时，在同一环境安装 `pyJianYingDraft==0.3.1`。从源码目录运行命令时可用 `python -B -m auto_cut` 作为入口。

```powershell
python -B -m auto_cut doctor
```

Windows 安装脚本的这版实现会写入源码目录。使用前应在仓库外准备独立的源码副本。仓库外安装目录参数仍在本地开发中，见[当前实现](docs/implementation.md)。

## 使用顺序

执行以下流程前，由用户指定仓库外的本地保存目录。示例中的输出路径以该目录为基准。客户资料和生成产物须遵循[仓库规则](AGENTS.md)。

开工前由用户指定本批具体素材文件夹路径和 `采样` 文件夹路径。两轮都以同一素材目录为范围。工具拒绝磁盘或共享盘根、越界原片和链接路径。两轮的清单、样帧、联系表、日志和标注结果统一写入指定的 `采样`，目录缺失时自动创建。`采样` 位于素材目录内时跳过该目录的原片枚举。

| 阶段 | 命令与产物 |
| --- | --- |
| 盘点 | `auto-cut scan 原片目录 --output 采样/批次01/初检`，生成带资产 ID、SHA-256、显示方向和音轨信息的清单，以及待判读模板。 |
| 取样与局部回看 | `auto-cut sample 原片目录/原片.mp4 --source-root 原片目录 --output 采样/批次01/初检/证据/V001`，生成联系表和时间点。局部复查可用 `--start 2 --end 6 --times 2.1 3.5 5.8`。加 `--scene-threshold 0.35` 可记录候选切点。 |
| 签入与归档 | 按[两轮打标与交接流程](docs/workflow.md)填写初检与逐镜头记录。用 `archive` 复制明确选择的原始批次。 |
| 导出工作台资料 | 用 `export` 生成 `工作台导入/`。在工作台建项或更新时选择这一级，并关联原片目录。 |
| 草稿 | 用 `compile` 将已定镜的时间轴编译为 `job.json`。用 `draft --validate-only` 预检，再用 `draft` 生成并离线验收。已有草稿可用 `auto-cut verify --job work/job.json --draft-dir work/drafts/草稿名` 复查。 |

完整命令、输入示例和两轮提示词见[流程手册](docs/workflow.md)。带英语旁白和字幕的竖屏草稿参照[草稿设计规范](docs/draft-design.md)。历史模块用量和取舍见 [依赖审计](docs/dependency-audit.md)。[SKILL.md](SKILL.md) 是支持 Agent Skills 的宿主入口，CLI 可独立运行。

## 验证

```powershell
python -B tests/smoke.py
```

验证用 FFmpeg 生成合成素材，覆盖两轮交接、编排、预检与离线草稿验收。验收以本地草稿为准，核对工程元数据、媒体哈希、取用素材、原片切点、时间线和文本。草稿设计有原生字幕、字体或逐帧同步要求时，按规范补查适用字段和本地资源。
