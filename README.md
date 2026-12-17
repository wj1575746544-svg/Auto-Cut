# Auto-Cut

把本地视频盘点、两轮打标、工作台资料导出和剪映草稿生成放进一个可独立运行的项目。素材判读和镜头签入由看过证据的人或模型完成。CLI 生成取样证据、校验决策、编排明确选定的镜头并生成可编辑草稿。

运行生成任务前，由用户指定仓库外的本地保存目录。脚本、素材副本、工程、预览、打标、归档和验收记录都存到该目录内。禁止将客户资料和生成产物加入 Git、推送或上传。[仓库规则](AGENTS.md)

## 安装

### Windows x64 一键安装

在源码目录打开 PowerShell，将 `-InstallRoot` 的示例路径换成你指定的仓库外安装目录。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -InstallRoot "D:/Auto-Cut-本地/工具"
```

安装脚本复用可运行的 Python 3.10+、FFmpeg 和 ffprobe。便携工具、虚拟环境和临时构建文件存放在指定安装目录内。首次安装需要联网和该目录的写权限。安装后可调用该目录下的 `.venv/Scripts/auto-cut.exe`。命令中的执行策略仅对启动的 PowerShell 进程生效。

在 `setup.ps1` 命令末尾加 `-SmokeTest`，可用合成素材验证从盘点到生成草稿和离线验收的完整流程。

### 从源码运行

已有 Python 3.10+、Pillow、FFmpeg 和 ffprobe 时，可以直接从源码目录运行。剪映草稿使用 `pyJianYingDraft==0.3.1`，在线配音需要 `edge-tts>=7.4.2,<8`。现场声混音及波形分析使用 `numpy>=1.24`。安装脚本包含这些依赖。

```powershell
py -3.11 -B -m auto_cut doctor
```

从源码运行时使用 `-B`，避免把 Python 字节码缓存写入仓库。在已安装 Auto-Cut 的环境也可直接调用 `auto-cut`。

## 素材打标与草稿

开工前由用户指定本批具体素材文件夹路径和 `采样` 文件夹路径。两轮都以同一素材目录为范围。工具拒绝磁盘或共享盘根、越界原片和链接路径。两轮的清单、样帧、联系表、日志和标注结果统一写入指定的 `采样`，目录缺失时自动创建。`采样` 位于素材目录内时跳过该目录的原片枚举。

| 阶段 | 命令与产物 |
| --- | --- |
| 盘点 | `auto-cut scan 原片目录 --output "$batch/采样/初检"`，生成带资产 ID、SHA-256、显示方向和音轨信息的清单，以及待判读模板。 |
| 取样与局部回看 | `auto-cut sample 原片目录/原片.mp4 --source-root 原片目录 --output "$batch/采样/初检/证据/V001"`，生成联系表和时间点。局部复查可用 `--start 2 --end 6 --times 2.1 3.5 5.8`。加 `--scene-threshold 0.35` 可记录候选切点。 |
| 签入与归档 | 按[两轮打标与交接流程](docs/workflow.md)填写初检与逐镜头记录。用 `archive` 复制明确选择的原始批次。 |
| 导出工作台资料 | 用 `export` 生成 `工作台导入/`。在工作台建项或更新时选择这一级，并关联原片目录。 |
| 草稿 | 用 `compile` 编译一条计划，`draft --validate-only` 预检，`draft` 自动写入本机剪映目录。多条脚本使用 [batch](docs/workflow.md#按配音时长自动配镜) 按实测旁白分镜，并按[规范 1.4](docs/draft-design.md)分配受众音色、拆分单行字幕、选镜去重、混音和选取封面。前三秒标题、卖点高亮和 CTA 按钮默认关闭，可分别开启。旧自动计划需在镜头窗口或候选里补上四项复核评分。 |

完整命令、输入示例和两轮提示词见[流程手册](docs/workflow.md)。带英语旁白和字幕的竖屏草稿参照[草稿设计规范](docs/draft-design.md)。历史模块用量和取舍见 [依赖审计](docs/dependency-audit.md)。[SKILL.md](SKILL.md) 是支持 Agent Skills 的宿主入口，CLI 可独立运行。

## 验证

```powershell
& "D:/Auto-Cut-本地/工具/.venv/Scripts/python.exe" -B tests/smoke.py
```

验证用 FFmpeg 生成合成素材，覆盖两轮交接、编排、预检与离线草稿验收。验收以本地草稿为准，核对工程元数据、媒体哈希、取用素材、原片切点、时间线和文本。草稿设计有原生字幕、字体或逐帧同步要求时，按规范补查适用字段和本地资源。
