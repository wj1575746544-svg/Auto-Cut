# Auto-Cut

Auto-Cut 可以从客户资料生成有原文依据的剪辑脚本，也可以盘点本地素材、完成两轮打标并生成可编辑的剪映草稿。素材判读和镜头签入由看过画面证据的人或模型完成。

运行生成任务前，由用户指定仓库外的本地保存目录。脚本、素材副本、工程、预览、打标、归档和验收记录都存到该目录内。禁止将客户资料和生成产物加入 Git、推送或上传。[仓库规则](AGENTS.md)

## 从客户资料到剪映草稿

首次使用请先[安装](#安装)，再按[快速操作](#快速操作)分步执行。全流程有两次人工确认，分别是选题和文案。

1. **核对事实与产品识别线索。** 用 `distill` 核对产品资料，生成 `客户知识.json`、`素材识别指南.md` 和 `素材识别库.json`。按产品确认型号、外观结构、相似款差异、工序和标识，供两轮打标对照。
2. **确认选题。** `script` 围绕采购角色和买家问题生成目标数量三倍的候选，按六项指标评分、去重。查看评分表，确认本批选题。
3. **确认文案。** 用 `--approve-topics` 生成六段式双语待审稿，核对证据、口播和画面要求。用 `--approve-scripts` 确认定稿，生成拍摄清单和配镜计划。
4. **准备镜头。** 按清单集中拍摄或补拍，完成素材初检和逐镜复核，导出正式镜头库。按素材缺口补齐配镜计划。
5. **生成草稿。** 用 `batch --validate-only` 按实际配音时长预检配镜，再用 `draft` 逐条生成可编辑的剪映草稿并离线验收。也可直接用 `batch` 批量生成。

已有审核素材可在选题时传入 `--library`，持续运营时用 `--history` 避免重复。可选的 `--viral-reports` 只借鉴本地拆解报告的表达结构。详见[文案生成与交接](docs/b2b-workflow.md)和[素材打标与草稿流程](docs/workflow.md)。

## 安装

### Windows x64 一键安装

在源码目录打开 PowerShell，将 `-InstallRoot` 的示例路径换成你指定的仓库外安装目录。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -InstallRoot "D:/Auto-Cut-本地/工具"
```

安装脚本复用可运行的 Python 3.10+、FFmpeg 和 ffprobe。便携工具、虚拟环境和临时构建文件存放在指定安装目录内。首次安装需要联网和该目录的写权限。安装后可调用该目录下的 `.venv/Scripts/auto-cut.exe`。命令中的执行策略仅对启动的 PowerShell 进程生效。

在 `setup.ps1` 命令末尾加 `-SmokeTest`，可用合成素材验证从盘点到生成草稿和离线验收的完整流程。

### 从源码运行

已有 Python 3.10+、Pillow、openpyxl、FFmpeg 和 ffprobe 时，可以直接从源码目录运行。剪映草稿使用 `pyJianYingDraft==0.3.1`，在线配音需要 `edge-tts>=7.4.2,<8`，波形分析与混音使用 `numpy>=1.24`。安装脚本包含这些依赖。

```powershell
py -3.11 -B -m auto_cut doctor
```

从源码运行时使用 `-B`，避免把 Python 字节码缓存写入仓库。在已安装 Auto-Cut 的环境也可直接调用 `auto-cut`。

## 快速操作

在同一个 PowerShell 窗口中分步执行。将工具目录、批次目录和输入文件换成实际路径。每次运行的 `--output` 都要指向新目录。先登录 Codex CLI，读取原始资料还需 Node.js 和本地 My Wiki。只使用获准交给模型及在线配音服务的内容。

### 从客户资料生成脚本

**1. 核对事实，提取产品识别线索。** 用 `doctor` 核对剪映草稿目录。已有 `客户知识.json` 时可跳过 `distill`，把 `$knowledge` 指向现有文件。

```powershell
$env:Path = "D:/Auto-Cut-本地/工具/.venv/Scripts;$env:Path"
$batch = "D:/Auto-Cut-本地/批次01"
auto-cut doctor
auto-cut distill "$batch/输入/客户基础信息.csv" "$batch/输入/产品手册.pdf" --output "$batch/客户资料"
$knowledge = "$batch/客户资料/客户知识.json"
```

打开 `客户资料/素材识别指南.md`，按事实编号回查 `客户知识.json` 的原文引文，核对品名、型号、外观细节、铭牌和工序。程序同步生成 `素材识别库.json`，无需手动维护。旧版知识文件缺少识别线索时，可用原始资料在新目录重跑 `distill`。

- **已有原片**时，先用同一份 `客户知识.json` 盘点素材。把 `$source` 和示例文件名换成已确认的原片目录和文件名。
- **已有正式镜头库**时，直接进入第 2 步。**先写稿再拍摄**时，等第 5 步补拍后再执行下面的打标流程。

```powershell
$source = "D:/素材/原片目录"
auto-cut scan "$source" --knowledge "$knowledge" --output "$batch/采样/初检"
auto-cut sample "$source/原片.mp4" --source-root "$source" --output "$batch/采样/初检/证据/V001"
```

逐条取样，查看画面后在 `reviews.json` 记录时间和所见。回看原片，在 `shots.json` 逐镜填写可确认的事实编号，存疑时留空。按[逐镜核对与导出示例](docs/workflow.md#产品识别与逐镜核对)运行 `export`，得到正式镜头库 `shot_library.json`。

**2. 生成候选选题。** 核对引文和冲突项后运行。已有正式镜头库时，在命令末尾加 `--library "$batch/工作台导入/shot_library.json"`，让选题参考已复核的镜头。

```powershell
auto-cut script --knowledge "$knowledge" --output "$batch/01选题"
```

**3. 确认选题后写稿。** 打开 `01选题/候选选题及评分.xlsx`，确认推荐清单后执行。

```powershell
auto-cut script --approve-topics "$batch/01选题/选题方案.json" --output "$batch/02审稿"
```

**4. 确认文案后定稿。** 审阅 `02审稿/待审脚本.md` 和 `文案审核报告.md`，核对采购问题、证据和口播后执行。

```powershell
auto-cut script --approve-scripts "$batch/02审稿/待审脚本.json" --output "$batch/03定稿"
```

### 从定稿生成剪映草稿

**5. 补齐镜头并批量生成。** 按 `03定稿/集中拍摄清单.xlsx` 和 `素材缺口.json` 核对画面。没有正式镜头库时，按[素材复核与导出流程](docs/workflow.md)生成 `shot_library.json`。在 `03定稿/素材匹配计划.json` 填好客户名 `client`，确保每段 `shots` 都有已审核、已评分的候选镜头，并将计划与 `视频脚本.json` 放在同一目录。

```powershell
auto-cut batch --library "$batch/工作台导入/shot_library.json" --plan "$batch/03定稿/素材匹配计划.json" --output "$batch/04配音与任务"
```

打开 `04配音与任务/batch.json`，逐条查看 `draft_dir` 和 `offline_verified`。草稿保存在剪映目录。若只想先配音和预检，在上述命令末尾加 `--validate-only`，通过后可用 `auto-cut draft --job "$batch/04配音与任务/001.json"` 生成第一条，无需重新配音。

## 文案生成选项

`distill` 生成 `客户知识.json`，可先核对原文引文、规格冲突和待确认项。也可把原始资料传给 `auto-cut script` 完成蒸馏与首轮选题。默认 B 端流程先生成三倍候选选题，确认选题后编写待审稿，确认文案后交付 `视频脚本.json` 和 `视频脚本.md`。详见[采购需求驱动的三种模式与本地拆解报告接口](docs/b2b-workflow.md)。

`script` 默认使用[工厂 B 端营销短视频脚本编写规范](auto_cut/b2b_factory_standard.md)。每条围绕一个采购问题安排可核验的证据和一个行动引导。默认目标为 10 条，每条预估 21 秒、6 段，提供画面动作、英文口播／字幕、中文释义和片尾行动句。`--seconds 15` 使用 3 秒开头、9 秒正文和 3 秒行动句。`--profile general` 保留通用脚本直接生成模式。

用 `--reference 旧稿.md` 保留旧稿里按 `V01` 等编号标记的受众及选题角度。用 `--audience` 逐一指定必覆盖的受众，用 `--focus "工厂生产与交付"` 切换侧重点。`--count`、`--seconds` 和 `--language zh` 可调整条数、时长和口播语言。

知识文件保留公司、产品、生产、质检与交付等独立事实及原文引文。脚本用编号回查采用的事实，镜头状态区分待核验素材、需补拍和流程示意。编辑人员可在[配镜计划](docs/workflow.md#4-定稿编译与生成剪映草稿)中绑定定稿，编译和草稿验收会核对定稿字幕和段落。

蒸馏、策划及撰稿使用已登录的 Codex CLI。蒸馏还需要 Node.js 和本地 My Wiki，可通过 `--my-wiki` 或 `MY_WIKI_HOME` 指定项目根目录。蒸馏支持 UTF-8 CSV、TXT、Markdown、PDF、DOCX、PPTX、XLSX 和常见图片，依赖 My Wiki 已配置的解析及 OCR 引擎。只使用获准交给模型的资料、历史文案与镜头描述。生成评分表和拍摄清单使用安装包中的 openpyxl。每次使用新建输出目录。

## 素材打标与草稿

开工前由用户指定本批具体素材文件夹路径和 `采样` 文件夹路径。两轮都以同一素材目录为范围。工具拒绝磁盘或共享盘根、越界原片和链接路径。两轮的清单、样帧、联系表、日志和标注结果统一写入指定的 `采样`，目录缺失时自动创建。`采样` 位于素材目录内时跳过该目录的原片枚举。

| 阶段 | 命令与产物 |
| --- | --- |
| 盘点 | `auto-cut scan 原片目录 --knowledge "$batch/客户资料/客户知识.json" --output "$batch/采样/初检"`，生成资产清单、识别指南和待判读模板。无资料时可省略 `--knowledge`。 |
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
