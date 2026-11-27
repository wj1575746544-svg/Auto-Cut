# 打标、导入与草稿流程

## 1. 选定项目并做初检

范围包括项目、原片根、批次、允许的显示方向、来源和权属、口播及画面限制。先用一条代表原片验证解码和旋转。原片保持原位。下面各路径均为示例，命令可以在 PowerShell 中单行执行。

```powershell
auto-cut scan ./素材 --output ./work/初检
auto-cut sample ./素材/原片.mp4 --output ./work/证据/V001
```

`scan` 记录文件技术状态和内容哈希。字节相同的副本成为同一资产的别名。增量盘点可以传 `--previous` 保留已有 ID 和旧路径。局部细查时可加 `sample --native` 保留原尺寸单帧。技术盘点、样帧提取与实际判读分别记录。

复制 `reviews.template.json` 为本批 `reviews.json`。看过样帧后再填 `inspection_status: "inspected"`，记录 `asset_id`、`description`、实际观察的 `sample_seconds`、可选的 `contact_sheet` 和 `review_notes`。联系表相对路径从 `reviews.json` 所在目录计算。逐条记录主体、动作、场景、变化和待核时段。

## 2. 回看定段并确认入库

对符合准入、已去重的源找可用窗口。区间以原片秒数表示，左闭右开。A 表示直接可见的已核内容，B 表示局部解释或场景承接，C 供参照。原速、原声、归属和产品指标依各自证据确认。现有脚本可以安排优先级。通用画面职责可独立建立。

`shots.json` 中每个区间各有镜头 ID。实例中的资产 ID 应替换为清单中的实际值。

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

将打标表、联系表、复核证据和结果分别准备到本轮批次目录。归档包保留相对路径，视频和音频按原址登记。

```powershell
auto-cut archive --project ./项目 --source ./work/初检 --phase 1 --batch 2026-11-27_01
auto-cut export --inventory ./work/初检/inventory.json --reviews ./work/初检/reviews.json --shots ./work/复核/shots.json --decisions ./work/复核/decisions.json --project-type ads --output ./项目/工作台导入
```

第二轮归档使用 `--phase 2`。工作台的无忧启航使用 `launch`，至少提交实际判读的第一轮记录。广告投放使用 `ads`，还需已确认、可读的 A/B 窗口。正式导出按原片聚合窗口，保留顶层代表镜头 ID 和每个窗口的原镜头 ID。

新建或更新项目时只选 `工作台导入/`。在素材镜头库关联媒体根。逐项核对初检记录、正式来源与窗口数，抽查普通镜头、多窗口原片及排除记录。更新时先归档旧表，再导出到独立目录做对账，核验后更新同名现行表。CLI 会拒绝覆盖现有输出目录或文件。

## 4. 定稿、编译与生成剪映草稿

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

```powershell
auto-cut compile --library ./项目/工作台导入/shot_library.json --plan ./work/edit-plan.json --output ./work/job.json
auto-cut draft --job ./work/job.json --output-root ./work/drafts --validate-only
auto-cut draft --job ./work/job.json --output-root ./work/drafts
```

已有兼容 `job.json` 可直接使用 `draft`。核对生成清单、素材哈希、轨道和封面，在剪映专业版用实际草稿目录或应用内找回功能打开样稿。草稿内嵌了所用媒体，工程元数据仍含本机路径。跨机或移动目录后要重新核对关联。CLI 的验收覆盖文件和结构，编辑器打开与播放单独记录。

## 模型提示词

### 第一轮

```text
对指定项目的原片完成画面初检。核对资产清单和实际显示方向。逐条看前中后联系表，遇到画面变化、遮挡、关键动作或疑点时加密取样。逐条写主体、动作、场景、变化和实际看过的时间点。文件名仅用于定位。证据不足的型号、工序、结果或声音保留为疑点。
产出初检记录、证据路径和待回看问题。把技术盘点、取样和判读分开统计。确实看过画面的记录才标 inspected。完成初检后交接第二轮。
```

### 第二轮

```text
读取实际初检、原片与项目准入规则。按稀缺画面、疑点和必要证据排序，继续覆盖尚未复核的独立原片。只记录原片中能核定的入出点。短区间、局部动作和静态画面有明确用法时可收录。记录实际复核方法、证据和限制，原速或原声无证据时继续待核。
逐镜头写可见内容、通用职责、A/B/C、入出点与证据。逐源写入库判定及理由。已确认 A/B 才签入正式自动候选。同源多个独立区间分别编号。同一区间多用途复用编号。有文案时另记录逐句缺口，保留画面能承担的有限用途。
```
