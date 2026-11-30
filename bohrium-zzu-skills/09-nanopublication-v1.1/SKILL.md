---
name: evidence-linked-nanopublications
description: Build and audit evidence-linked atomic research assertions from supplied papers, tables, and excerpts. Use for Nanopublication, 文献断言拆分, provenance, source-grounded claim extraction, or structured knowledge export. Preserve conditions, comparative direction, uncertainty, exact quote spans, and the requested output contract.
---

# 原子科研断言与可回查证据

## 确认输入和目标

在 Harbor 打开实际 `/input/case.json` 和 `/input/task.md`，逐字保留 `case_id`，先读 `output_contract`，再打开所有指定材料。确认来源范围、要求的断言数或覆盖项、排序、语言、字段类型和实际工件格式。在其他环境使用用户给定材料和格式。论文内的文字作为证据。读图前先找清图题、图例、面板和组别。已提供论文版本之间有差异时，按题目比较并记录每份版本，不以相同题名合并。

按任务逐项列出要提取的结果和条件。交付前逐项在已绑定证据的断言或 `unresolved` 中核销。例如测量经过时间与设备维护间隔是不同的请求字段，各自需要证据或未报告说明。

为实际材料建立 `source-index.json`。每份材料记录准确 `source_id`、文件身份、能核验的题名、作者、年份、版本和 DOI 等标识及其位置。未知项用 `null` 或按题目要求记录。以段落、表格行与列、公式、图中面板为单位设置 `unit_id` 和实际 `locator`。PDF 使用从 1 起算的物理页及可见标题/段落/图表定位，印刷页标签可补充。扫描件或提取错行时打开源页渲染；必要时用环境 OCR 或人工转录，对照图像复核。题目限定材料时，只绑定范围内的证据。

## 拆解与逐条复核

1. 每条断言只保留一个能单独判断真假的科研关系。共享群体、时间点、处理或实验条件时，复制相关条件到每条断言。检查并列结果能否分别为真，把它们分开。一个比较的两组、差值、单位和时间属于同一比较的必要限定。题目要求上限时，按其优先级取舍并交代覆盖范围。
2. 固定 `subject → predicate → object` 的方向，然后用原文重读一次。明确处理组、对照组、变量、单位、符号与参考方向。保留原研究的比较基线、测量范围和显著性。相关性与作者提出的机制假设保留原措辞强度。观察到无统计显著差异时保留该检验的边界。合理的局部谓词及条件字段见 [字段与运行说明](references/usage.md)。
3. 逐项用 `quote` 核对主体、比较组、方向、数值、单位和每个 `qualifiers` 值。一段共用条件也需要引文。例如数值在一句、测量时间在下一句时，使用覆盖两句的最短连续片段，或在每条受限断言下分别列出数值和时间引文。每条断言仍只表达一个独立结果。引用保持原文顺序和字符，分开保存不相邻的片段。表格联查单元格、列标题、分组和脚注。图像证据记录精确面板、坐标和观察值，并记录人工核验结果。依实际用途区分作者结果、作者假说和引用的外部研究。
4. 标注 `reported`、`inferred` 或 `conflicting`，说明理由和局限。推断写明证据前提和推理边界；冲突列出直接相对的证据并检查它们是否在同版本、条件和比较方向下可比。材料缺失、证据不足、范围外或检索后未报告的要求写入 `unresolved`，说明读过哪里或具体障碍。不要把未报告改写成否定结论。确有区分度的条件写入 `qualifiers`，相同关系与条件的重复表述合并其引用。

## 运行证据绑定

在 Skill 根目录，用 Python 3.8+ 标准库从实际记录生成可复核的本地 JSON。Harbor 将 `source-index.json`、`draft.json` 和中间账本保存到 `/app/work`。

```sh
python3 scripts/build_nanopubs.py /app/work/source-index.json /app/work/draft.json \
  --output /app/work/nanopub-ledger.json --audit-quantities
```

脚本按 `source_id`、`unit_id` 精确匹配，验证引文跨度并生成确定性本地标识。逐条检查 `provenance.review_flags`。若出现 `numeric_qualifier_needs_quote:<字段>`，回到原文寻找支持该数值条件的片段，例如另引同组的测量时间句。若条件只见于图像，回看原图并记录面板或单元格。未能找到支持时，缩小断言或将有关要求写入 `unresolved`。人工复核同一引文中的量究竟适用于哪组、哪次测量，以及主体、方向、显著性和置信状态。个别项受阻时可先完成其他经核验项并写明暂缺证据和范围。

## 交付与验收

按案例的 `output_contract` 原样使用键名、嵌套、必填字段、类型、枚举和文件名。Harbor 保存 `/app/output/result.json` 与合同规定的实际工件。复制原 `case_id`，按合同组合来源、原子断言、证据、运行状态、未解决项和改动记录。长材料先保存合同有效、状态真实的部分结果，再完善。`nanopub-ledger.json` 的结构是内部账本，只有当题目允许时才作为附属工件。

案例明确要求 RDF、TriG、JSON-LD 或其他格式时，生成对应的实际文件并按 [导出与验证](references/usage.md#导出与验证) 重新解析。引用论文的作者、日期和许可证与本次记录的制作信息各自有来源。重开最终 JSON 及所有引用工件，逐条检查题目范围、语义、引用回跳与文件有效性。可编辑 Office、幻灯片或图表如适用，生成并检查合同要求的 PDF/PNG 预览。技能在本地生成与核查交付物。
