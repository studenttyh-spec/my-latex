---
name: biological-mechanism-pathway
description: 从给定论文、图注、表格或已有 SVG 绘制和修订生物机制图与信号通路图。辨明实体、证据、条件、调控方向、区室和图例，保留可编辑 SVG、实测 PNG/PDF、逐项出处和修订记录。Use for source-bound biological pathway illustration and exact edits.
---

# 从证据到机制图

版本 2.1.0 · [GitHub 公开源码、图例规则与可运行示例](https://github.com/studenttyh-spec/my-latex/tree/main/bohrium-zzu-p2/challenge-83d4f050)

提交包根目录的 `GITHUB_URL.txt` 指向本版的固定提交。运行仅使用随包文件，无需联网。

你负责读原文、判断机制、决定画什么以及看图复核。脚本负责布局、按 ID 修改、核对出处、渲染和写文件。仅处理非敏感科研可视化。不要做实验设计、危险生物流程优化或凭空补机制。不要调用外部模型或把示例当成输入。

## 先判读工单，再定图稿

官方环境下，每个 shell 都从绝对路径调用。先执行

```sh
S=/skills/weekly-skill
mkdir -p /app/work /app/output
cat /input/case.json /input/task.md
test ! -f /input/artifacts/figure-workorder.json || cat /input/artifacts/figure-workorder.json
python3 -B "$S/scripts/run_case.py" --inspect
```

- 查阅 `/app/work/inventory.json` 里列出的真实源文件。对照工单提取交付文件名、尺寸、字号、背景、物种、条件、保留项、改动项、禁画项及 `output_contract` 每个字段的类型。材料另有路径就按案例走。标题和文件名不能充当证据。
- PDF 文本按实际页序写入工作区。先读相关段落及相邻限定语，再读方法中涉及的条件、原图注、必要的表格和补充材料。用 PyMuPDF 或 pdftoppm 打开原页图核实面板、符号和箭头。扫描页要看原图或 OCR 后复核。原文与工单冲突要明确记录，不能替换原数据。
- 在工作区写 `spec.json`。没有现成图谱时由你读材料构建，脚本不猜论文含义。每个图元先回答“在什么条件下，谁对谁做了什么，依据在哪，证据允许说到哪一步”。重要信息不只放进 JSON，读者看图就应能区分条件、方向和不确定性。复杂或多条件图先读 [图稿检查表](references/CHECKLIST.md)。

## 单独记录必画项与排除项

先从原文和工单另列 /app/work/claims.json。用简短的原始定位和独立预期核对读图，避免把同一错误在底稿和检查表里复制两遍。实际关联、修饰、方向、状态、条件与数据按原文逐个判断。优先处理主结论、全部分支、反馈回路、限定条件和反例。示例格式如下。

~~~json
[
 {"basis":"source.txt line 1","match":{"from":"A","rel":"inhibition","to":"B"},"evidence":"S1"},
 {"basis":"source.txt line 1, no evidence for the reverse sign","match":{"from":"A","rel":"activation","to":"B"},"forbid":true}
]
~~~

默认核对 edges，也可用 section 指定 nodes、groups、elements 或 encodings。只匹配列出的字段，使用统一 ID。无向边按底稿顺序登记，仍需看两端符号。每一项必须有 basis。没有相关硬性约束时可省略此文件和 --claims。不会自动从论文生成清单。见 [例子](fixtures/demo_claims.json)。

## 一份结构化底稿

下例只示范字段。用真实文件和短定位片段替换。完整可运行的教学例见 `fixtures/demo_graph.json`。

```json
{
  "title":"Condition-specific response",
  "groups":[{"id":"cy","label":"Cytosol","evidence":"S1"}],
  "nodes":[
    {"id":"A","label":"Protein A","type":"protein","compartment":"cy","evidence":"S1"},
    {"id":"B","label":"Protein B","type":"protein","compartment":"cy","evidence":"S1"}
  ],
  "edges":[{"id":"e1","from":"A","to":"B","rel":"inhibition","evidence":"S1"}],
  "citations":[{"id":"S1","file":"source.txt","locator":"line 1","quote":"A inhibits B"}]
}
```

- `id` 用短英文、数字、点、下划线或连字符。图上 `label` 用原文命名。保留基因、蛋白、复合物、家族或细胞类型区别。别名、物种、数据库 ID 和状态写入相应节点，原文没给的不要编。用 `evidence` 引用一个或多个出处 ID。每条出处的 `file` 相对输入根目录。PDF 加从 1 开始的 `page` 和图号/段落 `locator`。纯图像证据用 `observation` 描述亲眼见到的局部，不能伪引文。
- `rel` 选 activation、inhibition、binding、modification、transport、association、causal、sequence 或 unknown。修饰写清 `label`，不能把磷酸化自动画成激活。结合和关联没有单向因果。转运用同一 `identity` 在不同区室的两个状态，终点仍是被转运者。反馈保留正负号，另加 `feedback:true`。方向不明用无向关系或暂不绘制，证据待定设 `uncertain:true`，在 `uncertainty` 解释。
- `groups` 按真实空间顺序排，膜区域设 `type:"membrane"`。同列跨区室的实体用同一个从 0 起的 `col`，同区室多行可设 `row`。没有定位不要新增区室。按需写 `subtitle`、`caption`、`conditions`、`interpretation`、`omissions` 及逐项决策依据。数值、条件编码和编辑模式详见检查表。
- 案例若需要精细形态、多面板或特殊输出，可以用本地代码在工作区定制矢量图。保留稳定 ID、真实文本和导出核验。不要强行套用通用布局。

## 实际出图，保留修订

先落盘一版可用图，随后围绕同一底稿修正。在新的 shell 中使用完整路径。

```sh
python3 -B /skills/weekly-skill/scripts/run_case.py --spec /app/work/spec.json --claims /app/work/claims.json
```

需要精准修改已有图时先读检查表的“原图编辑”，对原件副本使用 `--source-svg /input/实际文件.svg --edits /app/work/edits.json --spec /app/work/spec.json`。不要重画未要求改的部分。新绘图首次出图后将第一稿另存为 `/app/work/first.svg`，依据实际图面修订底稿，填写 `revision_note` 并在重跑时加 `--before /app/work/first.svg`。记清变动的元素、理由、保留项与对应证据。若确实无需改动就说明，仅记录副本上的可编辑性检查。

## 从成品反查证据

查 /app/output/semantic-audit.json 的 requirements、observed、issues 和 by_source。用每条来源 ID 找回实际 SVG 对象，再从 by_element 反查出处。核对每条分支的方向和证据，逐条解释缺失项。机器只核对你写下的判断。回到原文核查因果强度和条件，尤其注意把相关写成直接作用、把状态变化写成数量变化等误读。

本包新图可读回区室几何、可见标注、端点形状与朝向、图例、数据颜色和线宽。已有 SVG 只校验声明的文字和属性、目标存在及未授权改动，需额外看其原始符号与变换。外图在 elements 用 text 或 attrs 写最终预期。生成图如要改科学关系，修改底稿并用 --before 留存首稿。对外图使用 --source-svg，保留原结构。对照工单要求演示真实源文件返修，不能仅以可编辑性探针代替指定改动。

## 交付前必须看实物

1. 打开 `/app/output/result.json` 和 `/app/work/run_log.json`。检查每个必需字段的实际值、类型、文件名与原始案例一致。脚本会检查常见嵌套类型、必需字段和枚举，不能覆盖实测字段。额外合同字段在底稿 `contract_values` 中填入真实值。不要复述字段说明冒充数值。保留原 `case_id` 与工单指定文件名。
2. 打开 PNG，并把 **最终 PDF** 首页栅格化后查看，放大检查关键局部。顺着原文逐条复核边的方向、端点、每个并行支路和反馈、膜与区室、标签、图例和数据刻度。检查裁切、文字缺字、替换字体、遮挡及阅读尺寸。像素相近不能证明科学结论正确。
3. 修正问题后同步重导两种格式。对最终图写 `/app/work/review.json`，记录真实 `svg_sha256`、observations（看过的局部、逐项结论与处理经过）和未解决项 `unresolved` 数组，运行 `python3 -B /skills/weekly-skill/scripts/run_case.py --finalize --review /app/work/review.json`。它比对实际输入、图稿和导出件的散列再写复核记录，避免再画一次。自定义路径要沿用同一组 --input、--output、--work。文件有变或有遗留缺项就修复后重建再看图。
4. 最终产物存于 `/app/output`。脚本返回 1 表示有缺项，先看具体原因再修复。缺材料、证据无法判断、导出工具失败要分开说明。保留已核实成果和异常，缺少必需结果就报 partial。严禁声称看过未打开的图片、捏造对照增益或正式评分。
