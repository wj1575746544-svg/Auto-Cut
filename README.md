# Auto-Cut

把本地视频盘点、两轮打标、工作台资料导入和剪映草稿生成放进一个可独立运行的项目。素材判读和镜头签入由看过证据的人或模型完成。CLI 生成取样证据、校验决策、编排明确选定的镜头并生成可编辑草稿。

## 安装

需要 Python 3.10 或以上，以及 `PATH` 上的 FFmpeg 和 ffprobe。以下是 Windows PowerShell 命令。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[draft]"
.\.venv\Scripts\python.exe -m auto_cut doctor
```

只做盘点、取样、归档、工作台导出和已有草稿的离线复查时，安装 `.` 即可。生成草稿时安装 `.[draft]`。在已激活的虚拟环境也可直接调用 `auto-cut`。

## 使用顺序

开工前由用户指定本批具体素材文件夹路径和 `采样` 文件夹路径。两轮都以同一素材目录为范围。工具拒绝磁盘或共享盘根、越界原片和链接路径。两轮的清单、样帧、联系表、日志和标注结果统一写入指定的 `采样`，目录缺失时自动创建。`采样` 位于素材目录内时跳过该目录的原片枚举。

| 阶段 | 命令与产物 |
| --- | --- |
| 盘点 | `auto-cut scan 原片目录 --output 采样/批次01/初检`，生成带资产 ID、SHA-256、显示方向和音轨信息的清单，以及待判读模板。 |
| 取样与局部回看 | `auto-cut sample 原片目录/原片.mp4 --source-root 原片目录 --output 采样/批次01/初检/证据/V001`，生成联系表和时间点。局部复查可用 `--start 2 --end 6 --times 2.1 3.5 5.8`。加 `--scene-threshold 0.35` 可记录候选切点。 |
| 签入与归档 | 按[两轮打标与交接流程](docs/workflow.md)填写初检与逐镜头记录。用 `archive` 复制明确选择的原始批次。 |
| 导出工作台资料 | 用 `export` 生成 `工作台导入/`。在工作台建项或更新时选择这一级，并关联原片目录。 |
| 草稿 | 用 `compile` 将已定镜的时间轴编译为 `job.json`。用 `draft --validate-only` 预检，再用 `draft` 生成并离线验收。已有草稿可用 `auto-cut verify --job work/job.json --draft-dir work/drafts/草稿名` 复查。 |

完整命令、输入示例、两轮提示词和验收见 [流程手册](docs/workflow.md)。历史模块用量和取舍见 [依赖审计](docs/dependency-audit.md)。[SKILL.md](SKILL.md) 是支持 Agent Skills 的宿主入口，CLI 可独立运行。

## 验证

```powershell
.\.venv\Scripts\python.exe tests/smoke.py
```

验证用 FFmpeg 生成合成素材，覆盖两轮交接、编排、预检与离线草稿验收。验收核对工程元数据、媒体哈希、取用素材、原片切点、时间线和文本。剪映版本兼容性或专有编辑效果需要确认时，按风险抽查代表样稿。
