# 打标、导入与草稿流程

首次在 Windows x64 使用时，从源码目录运行 [安装脚本](../README.md#windows-x64-一键安装)。`doctor` 通过后开始盘点。以下示例假定已启用安装在仓库外的 `auto-cut` 命令。生成任务须先由用户指定仓库外的本地保存目录，所有批次产物和临时文件写入该目录。客户资料和产物不得加入 Git 或上传。

## 客户资料与脚本定稿

有工厂客户资料时，按[工厂 B 端营销短视频脚本编写规范](../auto_cut/b2b_factory_standard.md)运行 `auto-cut distill`。核对 `客户知识.json` 中的公开口径，再按[三步文案流程](b2b-workflow.md)策划选题、确认选题、确认文案。修改受众、时长或主题时可复用知识文件。定稿后用 `视频脚本.md` 和 `集中拍摄清单.xlsx` 排取样优先级，核对 `素材缺口.json` 后补全配镜计划，用 `视频脚本.json` 绑定定稿。

## 1. 选定项目并做初检

开始打标前，由用户指定或确认本批具体素材文件夹路径。路径缺失、无效或不可访问时暂停并请用户确认。盘点、探测、取样、复看和补标仅限该文件夹及其真实子目录。指定的 `采样` 目录若位于素材文件夹内，盘点和取样时跳过它。全量指该素材范围内全量。禁止扫盘、选用磁盘或共享盘根、搜索父目录或同级目录，以及跟随符号链接和目录联接。增补其他文件夹时由用户另行指定。

开工时同时确认本批仓库外保存目录下的 `采样` 文件夹路径。该文件夹不存在时新建。两轮产生的资产清单、样帧、联系表、临时代理、日志、初检记录、复核证据、镜头表和入库台账等统一存入 `采样` 下的批次目录。`--output` 指向该目录内本次要新建的结果子目录。

任务单还记录项目、批次、允许的显示方向、来源和权属、口播及画面限制。先在指定文件夹里选一条代表原片验证解码和旋转。原片保持原位。下面各路径均为示例，命令可以在 PowerShell 中单行执行。

```powershell
$batch = "D:/Auto-Cut-本地/批次01"
$source = "D:/素材/原片目录"
auto-cut scan "$source" --knowledge "$batch/客户资料/客户知识.json" --output "$batch/采样/初检"
auto-cut sample "$source/原片.mp4" --source-root "$source" --output "$batch/采样/初检/证据/V001"
```

`scan` 记录文件技术状态和内容哈希。字节相同的副本成为同一资产的别名。增量盘点可以传 `--previous` 保留已有 ID 和旧路径。历史路径仅用于追溯。局部细查时可加 `sample --native` 保留原尺寸单帧。技术盘点、样帧提取与实际判读分别记录。

复制 `reviews.template.json` 为本批 `reviews.json`。看过样帧后再填 `inspection_status: "inspected"`，记录 `asset_id`、`description`、实际观察的 `sample_seconds`、可选的 `contact_sheet` 和 `review_notes`。联系表相对路径从 `reviews.json` 所在目录计算。逐条记录主体、动作、场景、变化和待核时段。

### 产品识别与逐镜核对

`distill` 和 B 端首轮策划同步输出 `素材识别指南.md` 与 `素材识别库.json`。指南按资料中的产品或对象分组，记录识别词、可对照的画面、事实编号、资料编号和提取文本行号。回到 `客户知识.json` 查看对应的 `evidence` 引文。优先检查以下线索。

| 识别对象 | 在画面中核对 |
|---|---|
| 产品身份 | 品名与别称、品牌标志、标签上的系列、完整型号及后缀 |
| 相似型号 | 颜色、轮廓、截面、连接件、开合方式和有区分力的局部结构 |
| 规格与工序 | 铭牌、量具、读数单位、设备、工具、工件和连续操作 |
| 检测与交付 | 试样、检测装置、仪表、包装防护和追溯字段，遮挡敏感标识 |

初检时传入 `--knowledge`，程序把识别库快照写入 `inventory.json`，同时在初检目录输出指南和识别库。未提供时沿用普通盘点，增量扫描也须明确指定本次知识文件。旧知识文件没有 `visual_cues` 时只从少量明确字段中查找能对应原文的值。要完整提取线索，请用原始资料重新运行 `distill` 并指定新的输出目录。

看过画面后，在 `reviews.json` 对应原片的 `recognition` 数组中记录观察。下例中的秒数必须出现在该行的 `sample_seconds`。在 `shots.json` 对应镜头中也可独立填写此数组，秒数使用原片时间且须在该镜头区间内，不含结束点。

```json
{
  "recognition": [
    {"time": 1.2, "observed": "侧边有两个卡扣，铭牌可读 PX-100", "fact_ids": ["F003"]},
    {"time": 1.6, "observed": "蓝色圆环可见，型号被遮挡", "fact_ids": []}
  ]
}
```

示例编号须替换为本批指南中的编号。先记实际所见，再填写复核过的关联。不确定时留空。`export` 只在观察文字中检索识别词，把命中项写入 `suggested_fact_ids`。它不会自动看视频、执行 OCR 或认定产品型号。查看 `review_records.json` 和 `shot_library.json` 区分候选与人工关联。没有直接证据时不推断材料、性能、认证和产能。

初检结论不会复制给整条原片的所有镜头。后续 B 端选题仅读取同一份知识下正式 A/B 窗口明确关联的事实编号，供匹配参考；自动建议不进入选题依据，识别标注不改变 `evidence_verified`。

## 2. 回看定段并确认入库

沿用第一轮已确认的素材文件夹。历史记录引用范围外原片时，标记为范围外，留待另行指定目录后处理。对范围内符合准入、已去重的源找可用窗口。区间以原片秒数表示，左闭右开。A 表示直接可见的已核内容，B 表示局部解释或场景承接，C 供参照。原速、原声、归属和产品指标依各自证据确认。现有脚本可以安排优先级。通用画面职责可独立建立。

继续在同一批次的 `采样/复核/` 目录保存第二轮打标结果。其中 `shots.json` 的每个区间各有镜头 ID。实例中的资产 ID 应替换为清单中的实际值。若初检时未传 `--knowledge`，请省略示例中的 `recognition` 字段。

```json
[
  {
    "asset_id": "AC-实际编号",
    "shot_id": "S001",
    "source_in": 0.5,
    "source_out": 2.5,
    "review_status": "approved",
    "grade": "B",
    "description": "可见手持样板转动和侧缘。",
    "duty": "外观承接",
    "review_method": "已核连续画面",
    "evidence": "原片 0.5–2.5 秒",
    "recognition": [
      {"time": 1.6, "observed": "可见样板侧缘，铭牌被遮挡", "fact_ids": []}
    ],
    "limits": "型号未核。"
  }
]
```

`decisions.json` 每源最多一条。可用结论为 `approved`、`pending`、`reference`、`duplicate` 和 `excluded`。待核、排除与同源项保留具体原因、相应区间或代表片 ID。遗漏的源自动记为待核。

```json
[
  {"asset_id": "AC-实际编号", "decision": "approved", "reason": "S001 已核定原片区间"}
]
```

## 3. 归档和导入工作台

从 `采样` 下的批次目录取用打标表、联系表、复核证据和结果。归档包保留相对路径，视频和音频按原址登记。`export` 生成的 `shot_library.json` 可直接用于草稿编译。需要在工作台建项时，再导入交接目录并关联媒体。

```powershell
auto-cut archive --project "$batch" --source "$batch/采样/初检" --phase 1 --batch 2026-11-27_01
auto-cut export --inventory "$batch/采样/初检/inventory.json" --reviews "$batch/采样/初检/reviews.json" --shots "$batch/采样/复核/shots.json" --decisions "$batch/采样/复核/decisions.json" --project-type ads --output "$batch/工作台导入"
```

第二轮归档使用 `--phase 2`。工作台的无忧启航使用 `launch`，至少提交实际判读的第一轮记录。广告投放使用 `ads`，还需已确认、可读的 A/B 窗口。正式导出按原片聚合窗口，保留顶层代表镜头 ID 和每个窗口的原镜头 ID。

**导出后检查识别结果**

1. 打开 `工作台导入/review_records.json`，对照样帧检查观察时间和文字。只将核实过的编号填入 `fact_ids`，忽略误匹配的建议。
2. 在 `工作台导入/shot_library.json` 中按镜头 ID 查找对应时间段，核对人工填写的 `fact_ids`。需要更正时修改源记录，再导出到新目录。
3. 如果尚未策划选题，回到[快速操作第 2 步](../README.md#从客户资料生成脚本)，同时传入打标时的 `--knowledge` 和导出的 `--library`。如果已经定稿，直接按[第 5 步](../README.md#从定稿生成剪映草稿)补齐配镜计划。

新建或更新项目时只选 `工作台导入/`。在素材镜头库关联媒体根。逐项核对初检记录、正式来源与窗口数，抽查普通镜头、多窗口原片及排除记录。更新时先归档旧表，再导出到独立目录做对账，核验后更新同名现行表。CLI 会拒绝覆盖现有输出目录或文件。

## 4. 定稿、编译与生成剪映草稿

### 按配音时长自动配镜

先用 `auto-cut doctor` 查看本机剪映目录、规范版本、CC-Glee、受众对应的音色和 Edge-TTS 版本。请用安装了 `draft` 依赖的环境运行。填写 `client`、`audience`（B 或 C）、`number` 和 `topic`。B 端默认 Brian，C 端默认 Jenny，均为 1.2 倍速。明确的多人对话设置 `"dialogue": true` 后可逐段指定 `speaker`。受众未标明时尝试按脚本受众、编号和声音判断，无法识别则按 B 端。客户缺失时使用“未指定客户”并提示。主题和编号可继承定稿标题和视频号，缺失时使用原计划名与批内序号。

单条计划是一个 JSON 对象，批量计划 `plans.json` 是对象数组。下面的例子使用合成文案，镜头号须来自本批批准的镜头库。

```json
[
  {
    "client": "示例",
    "audience": "B",
    "number": "01",
    "topic": "色卡",
    "segments": [
      {"kind": "question", "spoken": "Which color do you prefer?", "shots": ["S001", "S002"]},
      {"kind": "fact", "spoken": "The first card is blue.", "shots": ["S003", "S004"]},
      {"kind": "fact", "spoken": "The second card is red.", "shots": ["S005", "S006"]},
      {"kind": "cta", "spoken": "Contact us for details.", "shots": ["S007", "S008"]}
    ]
  }
]
```

Edge-TTS 在线处理每段 `spoken`。仅对允许发送的文本使用在线配音，不得上传客户资料。须在本机处理时，逐段提供 `"audio": "配音/01.wav"`，路径相对于计划文件。提供音频的段落跳过在线合成。服务失败时报告错误，不自动更换引擎。

在 `segments` 模式绑定 `script` 时按定稿顺序逐段给出 `shots` 即可，程序从定稿读取编号与口播。候选必须来自批准的窗口。每个候选需有 0–100 分的 `scores`，可在审核窗口给出，或在本段候选中按实际匹配关系填写。旧版只有镜头号且窗口无评分的计划需要补分。下面是替换单个镜头号的示例。

```json
{"shot_id":"S003","source_start":0.5,"action_end":2.6,
 "scores":{"semantic":92,"subject":95,"action":88,"quality":90},
 "sound_duty":"机加工声","sound_level":"key"}
```

- `action_end` 是原片中动作完成的秒数。程序优先选可行的动作切点和短句边界，单镜 1.5–4 秒，短口播按实长。4–8 秒（不含 4）使用两段不同原片，再长按每 4 秒增加一段计算。同镜头一片一次，一批最多两次且中间至少隔三条。预检不写历史。跨批新鲜度取自目标根目录中近 30 天的 `verification.json`。
- 评分权重与门槛见[草稿设计规范](draft-design.md#43-匹配分类)。语义备选写明 `difference`。性能、测试、资质等主张在对应段填 `"requires_evidence":true` 或 `claim_type` 为 `performance`、`test`、`qualification`。程序会补查常见关键词。候选须有 `evidence` 证据引用及 `"evidence_verified":true`。程序不替代人工核证。缺可用镜头时报告段号与原因。
- 在复核窗口上用 `"product_complete":true` 标明完整产品画面。只有实听过的声音才填 `sound_duty`，如机加工、喷水、燃烧。普通声用 `normal`，关键动作声用 `key`，无职责时留空。原 `sound_volume` 改由独立现场声 WAV 的动态增益控制。
- 前三秒标题、卖点高亮、CTA 按钮默认全部关闭。每条计划可在与 `segments` 同级的 `marketing` 中单独开启，例如 `"marketing": {"cta": true}` 只生成 CTA 按钮。三个开关分别为 `hook`、`selling_points`、`cta`，未填或填 `false` 均关闭。口播和基础字幕不受影响。
- 仅启用的文字轨读取文案。标题取定稿 `hook`、计划标题或首句，卖点取最多三段事实原文，按钮取末段行动句。可在计划顶层用 `selling_points` 提供 2–3 个来自不同事实段的原文片段，`cta` 使用已核准的行动句。绑定定稿时校对来源。缺少启用项的内容时在 `warnings` 中记录。可在 `style.hook`、`style.selling_points`、`style.cta` 调整 `size`、`y`、`background`。单独提供文案或样式不会启用对应文字轨。
- 每个编号的 `_voice` 文件夹内含逐段配音、完整 `narration.wav`、`captions.srt` 和适用的现场声音轨。口播按实测音频决定总时长，每段可含多条单行字幕。工程名按日期、客户、受众、编号、主题和递增版本组成，封面选自实际使用的画面。另建工作目录可重复生成，无需删除旧草稿。

```powershell
auto-cut batch --library "$batch/工作台导入/shot_library.json" --plan "$batch/plans.json" --output "$batch/新批次"
```

`batch` 默认生成配音、编译、预检并写入本机剪映目录。添加 `--validate-only` 会生成配音与编号任务文件，但不会写入剪映目录。之后可逐条执行 `auto-cut draft --job "$batch/新批次/001.json"`，无需重新合成。单条计划走下方 `compile` 和 `draft` 命令。自动配镜和手工时间线字段不要混用。

### 手工时间线

按脚本逐段做人工或模型配镜，核查画面事实、相同源的占用，以及旁白真实时长。定稿后准备 `edit-plan.json`。每个画面段使用批准的 `shot_id`，明确时间线起点与时长，可以用 `source_start` 指定窗口内的切点。

```json
{
  "draft_name": "样稿01",
  "canvas": {"width": 1080, "height": 1920, "fps": 30},
  "visuals": [{"shot_id": "S001", "start": 0, "duration": 1.5, "source_start": 0.5}],
  "captions": [{"start": 0, "duration": 1.5, "text": "样板外观"}],
  "voice": [],
  "titles": []
}
```

旁白项使用 `path`、`start`、`duration` 和可选 `volume`，相对媒体路径以配镜计划所在目录为准。画面音量默认静音。素材或证据不足时先记录缺口并确认替代方案，再编译已锁定的时间轴。

使用 Auto-Cut 的 `视频脚本.json` 时，在配镜计划的顶层加 `"script": {"file": "./视频脚本.json", "video_id": "V01"}`。手工时间线的每条 `visuals` 再填相应的 `"script_segment": "S1"`。手工模式按实际时间排序的 `captions` 与定稿段落一一对应，`text` 使用对应的 `spoken` 原文。自动配镜按短句拆分后合并核对同一段原文。编译会锁定脚本文件指纹、视频号、规范信息和段落事实编号。实际时长以定稿配音和锁定时间线为准。逐段的实拍证据、语义替代和缺口仍按源镜头时间窗核对。

```powershell
auto-cut compile --library "$batch/工作台导入/shot_library.json" --plan "$batch/edit-plan.json" --output "$batch/job.json"
auto-cut draft --job "$batch/job.json" --validate-only
auto-cut draft --job "$batch/job.json"
```

正式生成优先读剪映 `Config/globalSetting` 的 `currentCustomDraftPath`，没有自定义路径时使用已有的本地默认草稿目录。若要覆盖，传入 `--output-root`。不改剪映根索引，不覆盖同名工程。可用命令返回的 `draft_dir` 进行复查。

已有兼容的 `job.json` 可直接使用 `draft`。生成后自动离线核对工程路径、ID、画布、时长、封面和内嵌媒体哈希，并对照构建输入逐段检查素材引用、时间线、原片入点、音量与字幕文本。`verification.json` 中的 `offline_verified: true` 表示 Auto-Cut 内置检查通过。适用[草稿设计规范](draft-design.md)的批次，还应逐条核对本地草稿的原生字幕类型、单行布局字段、不透明度、字体引用和配音对齐。已有 Auto-Cut 草稿可执行 `auto-cut verify --job "$batch/job.json" --draft-dir "$batch/drafts/样稿01"` 复查。复查使用锁定的构建输入和可读原片。

每条做离线验收。离线质量抽查可按已批准的切点从内嵌媒体抽帧、试听旁白或查看独立播放器中的代理。交付状态依据本地核查结果填写。按交付要求迁移工程时，在新位置复查草稿文件及媒体、字体引用。

## 模型提示词

### 第一轮

```text
开工前确认用户指定的 [素材文件夹路径]。路径缺失、无效或不可访问时暂停并请用户提供有效路径。只在该文件夹及其真实子目录内盘点、探测和取样。禁止扫盘、搜索父级或同级目录、跟随链接及目录联接。旧清单的范围外路径仅用于追溯。
确认指定的仓库外 [采样文件夹路径]，不存在则新建。清单、样帧、联系表、临时代理、日志、初检记录和待回看清单均写入该文件夹下的批次目录。若它在素材文件夹内，盘点和取样时跳过它。
对指定范围内的原片完成画面初检。核对资产清单和实际显示方向。逐条看前中后联系表，遇到画面变化、遮挡、关键动作或疑点时加密取样。逐条写主体、动作、场景、变化和实际看过的时间点。若有识别指南，对照完整型号和区分特征，在 recognition 中记录原片时间、实际所见及核定的事实编号。文件名仅用于定位。证据不足的型号、工序、结果或声音保留为疑点。
产出初检记录、证据路径和待回看问题。把技术盘点、取样和判读分开统计。确实看过画面的记录才标 inspected。完成初检后交接第二轮。
```

### 第二轮

```text
开工前核对用户指定并在第一轮确认的 [素材文件夹路径]。路径缺失、无效或不可访问时暂停并请用户确认。只读取和复核该文件夹及其真实子目录内的原片。禁止扫盘、搜索父级或同级目录、跟随链接及目录联接。旧记录引用范围外原片时标记范围外并跳过。
沿用第一轮指定的 [采样文件夹路径]，不存在则新建。补采样帧、联系表、临时代理、日志、复核证据、镜头表、逐源台账和职责索引均写入该文件夹下的本批目录。若它在素材文件夹内，只将其中产物用作交接证据。
读取实际初检、原片与项目准入规则。按稀缺画面、疑点和必要证据排序，继续覆盖尚未复核的独立原片。只记录原片中能核定的入出点。短区间、局部动作和静态画面有明确用法时可收录。记录实际复核方法、证据和限制，原速或原声无证据时继续待核。
逐镜头写可见内容、通用职责、A/B/C、入出点与证据。逐源写入库判定及理由。已确认 A/B 才签入正式自动候选。同源多个独立区间分别编号。同一区间多用途复用编号。有文案时另记录逐句缺口，保留画面能承担的有限用途。
```
