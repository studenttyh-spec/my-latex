# 调用与校验

`scripts/review_layout.py` 使用 Python 3.8+ 标准库。PDF 模式需要安装 Poppler 工具（例如 Debian/Ubuntu 的 `poppler-utils`），版本可用 `pdftotext -v` 检查。使用提供的 `pdf-text-tool`、`pdf-render-tool` 或其他预装环境时，先看实际工具路径和 `-h` 的参数支持情况。Windows 可设置 `--pdftotext` 为支持 `-bbox-layout` 的 Poppler 可执行文件完整路径。脚本不联网。测试使用 Python 3.13.2 和 Poppler 26.09.0。

## 输入和结构化审阅索引

源文件用 `--pdf` 指定。每次写到独立 `--output` 路径，目标目录须已存在。一份材料优先用案例给定标识作为 `--source-label`，未指定时用 PDF 文件名。每份 PDF 或不重叠的页批次用独立 JSON 文件。默认 90 秒的单次 Poppler 超时可用 `--timeout` 修改。页码为从 1 起算的物理页。`--last-page` 是闭区间，提供后会校验提取页数。XML 模式的 `--first-page` 表示现有切片的物理起始页。

```sh
pdftotext -bbox-layout -cropbox -enc UTF-8 -f "$FIRST" -l "$LAST" "$SOURCE_PDF" /app/work/source.xhtml
python3 scripts/review_layout.py --bbox /app/work/source.xhtml --source-label "$MATERIAL_ID" \
  --first-page "$FIRST" --last-page "$LAST" --output /app/work/layout-review.json
```

| 字段 | 用法 |
| --- | --- |
| `source`, `extraction_warnings` | 原 PDF 标识、直接调用 Poppler 时收到的诊断。XML 模式另查运行该导出时的诊断。 |
| `physical_page`, `width`, `height` | 物理页码和 Poppler CropBox 页面尺寸。忽略印刷标签作为内部索引。 |
| `layout`, `gutter_x`, `flags` | `single_column`、`two_columns` 或 `unresolved` 的建议分类，候选分栏线位置和需核验信号。 |
| `source_block_order`, `word_count` | Poppler 原区块 ID 序列与解析的文字层词元计数。它们用于检查重排是否丢字，完整性仍以原页为准。 |
| `blocks[].id`, `source_index`, `proposed_index`, `role` | 区块稳定源 ID、原顺序、几何建议顺序和区块角色。ID 形如 `p0004-b0002`。 |
| `blocks[].bbox`, `lines[].bbox`, `words[].bbox` | 左上角为原点的 `[xMin, yMin, xMax, yMax]`，单位为 PDF 点。每个词的值来自 Poppler XML。 |
| `blocks[].text`, `lines[].text`, `words[].text` | 保留 Poppler 提取的词元。行显示值以空格拼合词元，区块显示值用换行拼合各行。原排版空白、字符编码、软连字符或 PDF 字形映射问题需要查原图。 |

工具在页宽中央 35%–65% 的范围尝试分栏线。只有分栏线两侧都存在足够宽且有纵向覆盖重叠的文本才采用双栏候选。区块可作为跨栏分隔，在其上下各自按左栏、右栏组织。明显位于栏外的页顶/页尾区块保留其前后位置。短跨栏或与侧栏同高的区块挂出复核标记，重叠区块在其所属分区末尾暂列。页或区块标记包括 `weak_column_candidate`、`no_extracted_words`、`page_edge`、`crosses_gutter`、`overlaps_columns`、`both_columns_in_block`、`suspect_characters`、`right_to_left_text`、`outside_crop_box` 等。精确角色归属以原页为准。

## 文字层结构清单

加 `--structured` 得到 `pdf-document-structure/1`。`outline` 按阅读次序记录标题层级、编号、父标题 ID 和原始定位。切片中缺少可核对的父标题时，`parent_id` 保持为空，并在相应元素提示 `unobserved_heading_parent`。`pages[].elements` 逐项保留 `role`、原文字层文本、候选编号及 `source`。`source` 包含 PDF 材料标识，从 1 起算的物理页及块内行范围，以及实际文字框。每一行只进入一个元素，`coverage.word_count` 与 Poppler 提取词元数核对。原词中的连字符、空格、希腊字母或上下标有疑问时，打开原页核对。

常见独立标题、数字章节、图表题注、式号、脚注标记和页码可作为候选。重复页边文字至少出现在两页同侧才判为运行页眉或页脚。`margin_candidate` 保留低把握页边内容。在已识别的参考文献区，带点编号和明确作者缩写的书目首行（如 `1. Smith, J.`）定位为独立条目，即使两条书目位于同一文字区块。标题字体及版式判断、正文和参考文献间的边界、跨行题注仍需源图复核。题注明确定位其文字框；图表实体矩形、单元格和多层表头按原页记录。带 `needs_visual_review` 的页只确认文字层缺口；渲染后才能区分实际留白和扫描件。`structure_status` 是候选状态，正式结果需依据当次合同及实际复核记录。

## 表格单元格

有文字层的表格可按已核实的行列边界提取。用 `pdftoppm -png -r 72 -cropbox` 或同一 CropBox 的原图查看表格。行边界是从页顶向下的 `y` 坐标，列边界是从页左向右的 `x` 坐标，均用 PDF 点。若按渲染像素测量，把像素偏移按 `PDF 页宽 ÷ 图像宽` 或 `PDF 页高 ÷ 图像高` 分别换算。边界数组包含表框外边及所有观测到的内部边界。合并格只登记原图证实的范围，从左上单元格开始按 1 起算。不确定的虚拟分隔线要留待确认。

把下列合成网格配置保存为 `table-regions.json`。第二页第一行第二列开始的标题横跨两列。`rowspan` 与 `colspan` 均可省略，默认 1。

```json
{"tables":[{"id":"table-1-p2","physical_page":2,"row_edges":[155,195,235,275],"column_edges":[50,170,285,395],"spans":[{"row":1,"column":2,"colspan":2}]}]}
```

```sh
python3 examples/make_demo_pdf.py --table-example "$DEMO/table.pdf"
python3 scripts/review_layout.py --pdf "$DEMO/table.pdf" --first-page 2 --last-page 2 \
  --structured --table-regions "$DEMO/table-regions.json" --output "$DEMO/table.json"
```

该例在 `tables[0].cells` 中得到八个单元格。第 1 行第 2 列的 `Measured drift` 跨两列，第 2 行第 2 列是 `-1.25 mV`，第 3 行第 3 列是 `N/A`。每个词保留原始 `block_id`、块内行号 `line`、行内词号 `word` 和文字框。单元格 `bbox` 是网格范围，同表的材料和物理页适用于各格。将 `spans` 删去重跑时，横穿第 2 和第 3 列分隔线的 `Measured` 进入 `unassigned_words`，受影响单元格标为 `ambiguous_boundary`。结构清单中，网格内的源行用 `table_body` 保留，部分入表的行标为 `table_adjacent` 待核验。正文大纲不采集这些行，各页提取词元统计保持不变。把 `tables` 和源码位置索引汇成单一交付时避免重复列出表格词元。

`text_layer_candidates` 表示按配置找到了文字候选，仍须核对源图。`no_extracted_words` 可能是源格留白、图片或提取遗漏。跨页表格按物理页分别保存并经人工确认续接，旋转、右至左或无可靠网格的表格使用原图复核。输出 JSON 与两份输入分开。重叠表框、越界和相互覆盖的显式合并格会报错。

### 源图复核记录

- 分栏：复核栏起点、栏底、每个横向分隔上下、页边元素和下一页起点。保留源 ID 序列与复核后序列。证据示例写法为 `<材料标识> / PDF p.<物理页> / <区块 ID> / <坐标或可验证印刷标签> / <原文短引>`。使用原图转录时记录图中实际矩形和短引，不伪造脚本 ID。
- 数值或结构：核验原页表/图/式号、章节、读到的行列位置、精确文本和单位。源图与文字层不一致时记录两者与采用依据。读不全时记录受影响的位置及能够确定的部分。
- 失败：命令返回 2 时查看错误，确认文件是否存在、密码权限、Poppler 版本、页边界及 XHTML 是否完整。处理后可按小批次重跑。空页面先用渲染确认确实为空，或者标成需 OCR / 无法复核。只在合同容许的状态值内描述已完成范围。

## 合成 PDF 自测

在 Skill 根目录运行。例子通过文本脚本生成独立 PDF，使用全新的临时目录（`$DEMO`）存放生成物。样例使用自写文字，供验证工具调用和布局，不属于正式案例。

```sh
DEMO=$(mktemp -d)
python3 examples/make_demo_pdf.py "$DEMO/demo.pdf"
python3 scripts/review_layout.py --pdf "$DEMO/demo.pdf" --output "$DEMO/review.json"
pdftotext -layout -f 1 -l 1 "$DEMO/demo.pdf" "$DEMO/row-baseline.txt"
python3 -m json.tool "$DEMO/review.json"
```

预期示例输出的第 1 页识别出上下两个双栏区。只追踪正文行标签时，普通 `-layout` 按行从左至右会得到 `L1 R1 L2 R2 L3 R3 | L4 R4 L5 R5`，几何候选给出 `L1 L2 L3 R1 R2 R3 | L4 L5 R4 R5`。竖线处有跨栏隔断，页首和页尾文字仍能定位。第 2 页的 `S1`、`S2` 顺排。第 3 页保留物理页码，显示 `unresolved` 和 `no_extracted_words`，渲染后可判定此自测页留白。

示意输出节选（省略其余字段）：

```json
{
  "source": "demo.pdf",
  "pages": [
    {"physical_page": 1, "layout": "two_columns", "word_count": 112},
    {"physical_page": 2, "layout": "single_column", "word_count": 35},
    {"physical_page": 3, "layout": "unresolved", "word_count": 0, "flags": ["no_extracted_words"]}
  ]
}
```

第二个合成示例含标题、上下级章节、重复页眉、脚注、图表题注、带编号式子、文献条目和一页留白。它的文字、布局和内容由生成脚本独立构造。

```sh
python3 examples/make_demo_pdf.py --structured-example "$DEMO/structure.pdf"
python3 scripts/review_layout.py --pdf "$DEMO/structure.pdf" --structured --output "$DEMO/structure.json"
```

预期 `1.1 Acquisition` 的 `parent_id` 指向 `1 Introduction`，`Table 1. Drift by sensor group.` 是 `table_caption` 并保留编号 `1`，`E = mc^2 (1)` 标记为 `equation` 并可按行返回原块。第三页在查看图像前为 `needs_visual_review`。示例用于检验方法运行与数据流。
