# 字段、运行与验证

`scripts/build_nanopubs.py` 使用 Python 3.8+ 标准库。输入和输出使用 UTF-8 JSON。输出目录须已存在。返回 0 表示已绑定和生成本地账本，返回 2 表示输入或写入错误，错误给出需要核对的断言、引文或来源。只读本地输入，结果写到指定路径。来源索引的文献身份、原图观察和断言的科学含义由审阅确认。

## 来源索引

顶层为 `sources`、`units` 两个数组。以真实材料为准，可记录一页中的多个段落或表图单元。

| 字段 | 含义 |
| --- | --- |
| `sources[].source_id`, `material` | 原材料标识、可找到的实际文件名或材料身份。 |
| `title`, `authors`, `year`, `version`, `identifiers`, `metadata_locator` | 可核验的题名、作者字符串数组、整数年份、版本、如 `{"doi":"实际标识"}` 的对象、这些元数据的定位。未知值为 `null`。 |
| `units[].source_id`, `unit_id`, `locator` | 来源、原位单元 ID 和供读者回跳的定位。如 PDF 物理页 + Results 第 2 段，或 PDF 物理页 + 表号/行/列。两 ID 的组合严格区分大小写。 |
| `kind`, `text` | `kind` 默认 `text`，需要录入核过的原文字串。`visual` 可绑定人工观察，来源定位为对应面板、表格区域或坐标。 |

## 草稿与账本

草稿顶层为 `case_id`、`claims`、可选 `unresolved`、可选 `publicationInfo`。每条记录包含自己的 `draft_id`，用于映射回任务覆盖项。

| 草稿字段 | 规则 |
| --- | --- |
| `assertion` | `subject`、`predicate`、`object`、`statement` 均为非空字符串。`polarity` 用 `affirmed` 或 `negated`。`qualifiers` 是字符串到字符串的对象，装入相关条件、结局、时间、数值、单位、组别或对照。 |
| `certainty` | `status` 为 `reported`、`inferred` 或 `conflicting`，`rationale` 说明判定根据。`limitations` 为字符串数组，推断必须说明边界。 |
| `evidence` | 每条证据提供 `source_id`、`unit_id` 和 `relation`。`supports` 表示直接支持；`premise` 是推断前提；`contradicts` 对应相反证据。`mode` 默认为 `quote`，写入连续原文 `quote`。`mode: visual` 绑定视觉单元，填写 `observation`。 |
| `unresolved` | 每项有 `draft_id`、`query`、`status`、`reason`、可选 `searched`。`status` 为 `not_reported`、`unavailable`、`insufficient_evidence` 或 `out_of_scope`。`not_reported` 必须列出实际审阅过的 `source_id` 与 `unit_id`。 |
| `publicationInfo` | 可提供 `creator`、`created_at`、`license`。仅写已知且适用的记录元数据，缺少的值保留 `null`。源论文作者或年份写在 `sources`。 |

- 引文匹配将找到区间输出为 `start_char` 与 `end_char`，按 Unicode 码点从 0 起算，尾部开区间。直接校验 `unit.text[start_char:end_char] == quote`。允许原文换行直接出现在引文中。引文有多处时，扩展到唯一的最短充分片段或提供已核对的 `start_char`。数字、单词截断及不存在的拼接跨度会报错。相同原句所在的文献版本以 `source_id` 区分。
- JSON 中每条 `nanopublications` 项有 `assertion`、`provenance` 和 `publicationInfo`。`provenance` 包含证据、引文定位、引用材料元数据、置信和复核标记。`urn:local-nanopub:sha256:…` 从 `case_id` 与三部分的规范化 JSON 确定。证据输入顺序改变时输出稳定。断言、引文、位置或记录元数据修改会生成新的本地 ID。这个标识的用途是本地版本比对，Trusty URI 应由要求该格式的工具链生成并验证。
- 检查每条断言中的条件、主语、对象与否定或统计强度是否都得到证据覆盖。作者的原假设、从实验所得的观察和当前抽取者的推断应能由置信理由区分。存在相反结果时，只有取样范围、处理和时间等条件足够可比才标为冲突；条件变化可各写一条限定断言。数值核查同时取原值、单位、误差和比较方向。
- 建榜时可加 `--audit-quantities`。对 `reported` 断言，脚本检查 `qualifiers` 中可识别的数值与单位是否在该断言的 `supports` 文字引文中同时出现。支持常见时间、温度、压力、功率、体积、流量、长度、质量、频率和百分比单位，以及 `5 min`、`5 minutes`、`5-minute` 等写法。单位换算、范围、比较方向、条件归属和图像仍需人工确认。`numeric_qualifier_needs_quote:duration` 提示复查 `duration`。例如同段第一句报告流量，第二句说在 5 分钟后记录，只引第一句时会收到提示。补上真正适用于该组的时间原句后重跑。该选项保留带提示的内部记录供复核，写入最终工件前处理提示。省略该选项时原账本输出保持兼容。

### 关系选择

优先使用实际案例指定词表。可选本地谓词如下。

| 论文用语 | 适用关系与方向 |
| --- | --- |
| A 的测量值高于/低于 B | `higher_than` / `lower_than`，主体 A 指向参照 B，`qualifiers.outcome` 记录测量值名称，`effect` 写实际报告的差。 |
| A 与 B 有关联 | `associated_with`，保留相关系数方向、群体和条件。 |
| 作者报告 A 提高、降低或引起 B | `increases`、`decreases`、`causes`，主体为 A，B 为受影响结局，核对证据设计和原措辞。 |
| 未检测到指定差异 | `difference_not_detected`，锁定对照和检验条件，保留检验信息及不确定性。 |
| A 的指标在某时段无变化 | `unchanged_during`，对象为指标，限定时段。 |

## 导出与验证

本地账本供 JSON 合同映射、语义审阅和后续导出使用。如果合同要求正式 nanopublication RDF，则将每条选定记录导出为真实 RDF 数据集，使用实际文件名与序列化格式。每条记录使用不同的 nanopublication/head/assertion/provenance/publicationInfo 标识。head 按规范连接三图，provenance 引到 assertion 和对应来源，publicationInfo 引到记录本身。条件、取值和否定在断言建模中保持原意；空值按请求格式处理。 [Nanopublication 格式指南](https://nanopub.net/docs/guidelines/) · [W3C RDF 1.1 TriG](https://www.w3.org/TR/trig/)

交付 TriG 时用运行环境已有的 RDF 解析器重开实际文件。例如有 RDFLib 时使用 `Dataset().parse(<实际文件路径>, format="trig")`，再检查每条记录恰有一个 head 类型、三个必需链接、各目标图确实存在、provenance 指向 assertion、publicationInfo 指向记录，以及期望的记录数与原文证据。其他 RDF 格式用相应解析器与数据形状校验。如合同要求 Trusty URI 或签名，采用环境真实支持的工具验证；如果相应依赖不可用，在允许的状态和字段中提交经核验的完成部分与具体缺口。制作本地结果时保持实际发布状态。

## 合成自测

`examples/source-index.json` 和 `examples/draft.json` 是自写的合成面板测量材料及调用示例。输出路径用临时目录内的绝对路径。

```sh
DEMO=$(mktemp -d)
python3 scripts/build_nanopubs.py examples/source-index.json examples/draft.json --output "$DEMO/ledger.json" --audit-quantities
python3 -m json.tool "$DEMO/ledger.json"
```

示意输出节选如下。运行出的两条断言包含具体本地 ID、各自的证据跨度和来源元数据。

```json
{
  "case_id": "synthetic-panel-example",
  "schema": "local-nanopub-ledger/1",
  "unresolved": [{"draft_id": "durability", "status": "not_reported"}]
}
```
