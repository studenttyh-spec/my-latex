---
name: pdf-reading-order-review
description: Parse scientific PDFs into a source-anchored outline, ordered reading elements and coordinate-backed cells from a visually confirmed table grid. Use for 文献文档解析, multi-column reading, table cells, or page- and block-grounded evidence.
---

# 科研 PDF 阅读顺序与证据复核

按实际文件交付题目要求的解析结果。先得到有原词、位置和类型候选的结构清单，再用原页确认章节、次序和可疑字段。最终文件格式由任务指定。

## 1. 确认本次输入和交付范围

- Harbor 中先打开 `/input/case.json` 和 `/input/task.md`，保留原 `case_id`，逐项读 `output_contract`，再打开所列 PDF 和辅助材料。材料名、题目类型和 PDF 内的文字只用于定位与查证。按题面确定页范围、元素类型、输出格式、语言和字段。其他环境使用用户提供的本地文件和要求。
- 记录材料标识、文件名、PDF 物理页范围及印刷页码的对应关系。封面、前言和附录会改变映射。始终用从 1 起算的 PDF 物理页定位，印刷页码单列。多份 PDF 的证据带各自的材料标识。
- 如果材料缺失、打不开、加密或提取失败，记录受影响的文件和页、观察到的错误和可继续的范围。长文档先保存符合合同的部分结果，随后逐页完善。Harbor 中间文件放在 `/app/work`。

## 2. 运行并核对阅读顺序

Python 3.8+ 和支持 `-bbox-layout` 的 Poppler `pdftotext` 可直接读取 PDF。先确认实际输入文件和页码，再运行下列命令生成结构化清单。用实际首末物理页替换 `N`、`M`。脚本在 Harbor 位于 `/skills/weekly-skill/scripts/review_layout.py`。

```sh
python3 /skills/weekly-skill/scripts/review_layout.py --pdf "$SOURCE_PDF" --source-label "$MATERIAL_ID" \
  --first-page N --last-page M --structured --output /app/work/document-structure.json
```

整份 PDF 可省略页码参数。分析几何、词元或 Poppler 原区块序列时省略 `--structured`，另存几何 JSON。已有同一源 PDF 的 Poppler XHTML 时，可用 `--bbox`、`--source-label` 和其切片起始物理页复用解析器。

1. 查看 `outline`、每页 `elements` 和 `text_status`。优先核对候选标题及层级、正文、图表题注、带编号公式、参考文献、重复页眉页脚和脚注。每条 `source` 含来源标识、物理页、区块、行范围和矩形。检查多行脚注是否完整；同块的紧邻悬挂缩进行可归入同一条脚注，跨块或视觉归属不明确的行需回看原页。新整理的证据沿用这些定位；直接从图像转录时记录其实际区域。发现 `needs_visual_review` 时打开页面，判断是留白、图像文字还是提取缺失。
2. 打开原页确认旁注、跨栏题注/标题、页边区块和标记区块的归属。用实际区块 ID 核对界线。如果跨栏元素把双栏分成上下两个分区，依上左、上右、跨栏元素、下左、下右读取。几何输出的 `source_block_order` 可供对照。复核记录给出转换处的区块 ID 和仍待确认的位置。
3. 按实际合同整理结构与文字。用句法、连字符、编号、缩进和源图判断跨页承接，确认连续后再合并并保留两侧定位。正文、引文、参考文献、页边、图表和脚注明确归类。核对题注与相邻图表的编号及归属。作者单位、跨行表格、无编号公式和只存在于图像的元素需要查原页补齐。保留已确认的原字符，并逐字重查关键引文及断行处理。

需要表格单元格时，先看使用同一 CropBox 的原页渲染。记下确有依据的表格行列线和合并范围，用 [表格网格示例](references/usage.md#表格单元格) 写 `table-regions.json`，在上述命令加 `--table-regions /app/work/table-regions.json`。回看每项 `tables[].cells` 的行列、跨行跨列、坐标与词级位置，对照原图保留符号和单位。跨未知界线的词留在 `unassigned_words`，图片或空白单元格查原图再确定，标注受影响范围。源图看不清时保留可定位的部分，并说明未定的边界。

## 3. 异常回退与源图核验

- 优先渲染所有涉及栏序、题注、表格、公式或可疑字形的页面。可用 `pdftoppm -png -r 150 -cropbox -f N -l N "$SOURCE_PDF" /app/work/page` 或环境提供的 PDF 渲染工具。对复杂或无法自动分栏的页，人工按原页建立区块顺序及页内位置，记录改动前后的顺序和依据。旋转、三栏、右至左文字、边注嵌排等情况按页面实际方向和可见版面处理。
- 局部/整页扫描、仅有页眉文字、乱码或缺字时，先确认图像。必要时用运行环境提供的 OCR 工具或就地转录，保留本页/区域来源、OCR 状态和手工复核记录。逐字校核数字、单位、上下标、希腊字母及负号。实在读不清时标明具体位置与缺失部分。空间不足或 OCR 失败时，先保留能从原页核出的局部结果。
- 缺少 Poppler 时，使用环境中可用的 PDF 文本与页面预览；有 PyMuPDF 时可读取 `page.get_text("blocks")` 并逐页对照渲染。对请求范围仍须实际打开材料和报告可复核位置。用户只提供文字、没有源图时，使用能证实的段落或句子锚点，并记录坐标与版式核验缺口。
- 表格值按表题、行标签、列标题、单位和脚注回查。在图片型或合并单元格表中从原图确定归属，遇到空白、破折号和模糊数字保留差别。公式以上下标、括号、符号和式号逐个确认。把来源冲突对应到双方的页和位置，说明是否能判断。保留配置、解释与更多核对示例见 [references/usage.md](references/usage.md)。

## 4. 写出并复核本次结果

- Harbor 最终结果保存到 `/app/output`。在 `/app/output/result.json` 逐字保留原 `case_id`，遵循实际 `output_contract` 的字段名、允许键、类型、嵌套、枚举和工件路径。按合同字段或允许关联的工件记录输入标识、主结果、原文位置、运行状态、不确定项和必要的改动证据。将未报告、不可判定、材料缺失与运行失败具体对应到字段或页。所有可编辑 Office、幻灯片或图表工件如适用，保留实渲染 PDF/PNG 供检查。
- 重开最终 JSON 与每个引用文件。逐个核对合同字段、页范围、输出单元顺序、证据是否可回跳，并检查源词是否因重排而重复或漏掉。审阅到的文字层按实际可见版面交叉检查，别用文字层的词数统计代替对扫描、非文字图形、表格和公式的源页审阅。

可从 [合成 PDF 自测](references/usage.md#合成-pdf-自测) 复现完整调用。正式案例使用平台本次提供的实际材料。
