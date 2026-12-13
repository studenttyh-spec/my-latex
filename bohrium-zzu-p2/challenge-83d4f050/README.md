# 生物机制与通路图绘制 · 2.1.0

给 Agent 使用的本地科学绘图工具。给定一篇文章、一份图稿工单或需要精确改动的 SVG，由使用者从原始证据建立图谱，脚本生成带可编辑文字的分层 SVG、真实 PNG 与 PDF，并记录依据、修改和导出检查。仅用于非敏感机制的图示表达。

## 从一份示例开始

安装 Python 3.9+。核心布局与精确编辑只用标准库。完整本地检查建议安装 PyMuPDF 和 Pillow。CairoSVG 可选，需系统 Cairo。环境已具备依赖时无需重复安装。字体由系统提供，中文图稿须在当前渲染环境确认字形覆盖，按需指定已安装的 Noto Sans CJK SC。依赖均来自相应 PyPI 项目，按各项目许可证使用。脚本和教学素材随附，运行不访问网络。

```sh
python3 -m pip install "PyMuPDF>=1.23" "Pillow>=10"
python3 -B scripts/smoke_demo.py --out ./example-local --dpi 300
python3 -B scripts/check_failures.py
```

**仅为演示**　输入 `fixtures/source.txt` 描述一个虚构的信号分支、反馈及转运过程。`fixtures/demo_graph.json` 是人工判读后的绘图指令。例子有 7 个实体状态、8 条边和 4 个空间区室，未涉及真实研究或计分案例。预期 `example-local/out/` 包含 diagram.svg、preview.png、preview.pdf、source-map.json、semantic-audit.json、claims.json 和 result.json。结果结构节选如下，路径因工作目录而异。

```json
{"case_id":"SYNTHETIC-EXAMPLE","status":"ok","editable_source":"…/diagram.svg","export_artifact":{"png":"…/preview.png","pdf":"…/preview.pdf"},"exceptions":[]}
```

第二条调用只操作合成副本。它分别改错端点形状、箭头朝向、区室属性、图例色、读数与连接目标，检查每次图元 ID 集合仍相同，并要求回读脚本准确报告差异。另测删掉整条支路、误改保留项和嵌套字段不合规。可用这些例子判断改动是否破坏复查能力。它们只验证所列错误模式，不能衡量实际材料的科学判断。

## 使用自己的材料

1. 读 [SKILL.md](SKILL.md) 与 [检查表](references/CHECKLIST.md)。输入目录含 case.json、task.md 和原始材料。可另有 artifacts/figure-workorder.json。先运行 `python3 -B scripts/run_case.py --input ./input --work ./work --output ./out --inspect`。工作区中有清单、页码索引和可编辑 ID。PDF 提取优先用 PyMuPDF，也可用系统 pdftotext。扫描图需查看原始页。
2. 根据原文创建 work/spec.json。保留每条证据的文件位置，按工单指定输出格式。运行 `python3 -B scripts/run_case.py --input ./input --work ./work --output ./out --spec ./work/spec.json`。可用 --svg-name、--png-name、--pdf-name、--dpi 或 --width-px 指定交付属性。每次运行请用独立输出目录，重跑会替换同名导出。不要让输入路径和输出路径重合。
3. 修改以前的 SVG 时，在上述命令后增加 `--source-svg ./input/original.svg --edits ./work/edits.json`。外部文件只改能唯一识别的元素，检查 source-map 和变更前后的真实差异。按图像尺寸、字体、色彩、证据内容和关系端点复核，保存 review.json。只有实际打开图后才填写人工或 Agent 复核记录。
4. 从 `out/result.json` 看 case_id、status、editable_source、export_artifact、content_map、compliance_checks、exceptions 和案例的额外字段。出错时读取 partial_notes 逐项修复。缺少出处、不可判定、渲染失败分别说明。脚本返回 1 表示需检查部分结果。

## 组成与边界

- inspect_svg.py 读取保存后的图元、端点和图例并生成来源反查索引。对外图记录明确修改及范围检查。自定义绘图库需要新建符号识别规则。\n- records.py 做资料清点、引文定位、合同字段适配。英文大小写及空白归一的片段检索不能判断科学因果。图像观察要保留页码和面板位置。
- figure.py 和 layout.py 共享关系符号与图例，按区室、层次和节点边界布线。布局不代表测量尺度。拥挤网络、任意曲面、多面板或原图非正交连线需要人工微调。脚本会报告无法连接的边或空间不足的标签。
- drawkit.py 保留原始文本中未选中的内容。修改带复杂 tspan 的标签优先选具体子元素。外部链接、脚本、需 CSS 引擎的滤镜图稿不在默认支持范围。
- proof.py 优先用 CairoSVG，备选 PyMuPDF 矢量转换后从 PDF 栅格化 PNG。同源像素一致只验证导出流程。检查实际文件、页面尺寸、文字、字体、空白和像素差异。采样时单通道差超过 24 记录为不匹配，低于 95% 一致度提示复核。这是工程诊断，不能替代看图。渲染器可能有 1 像素的取整差。不提供推测的对照分数。
- 添加图元时同步修改关系表、端点与示例，并以相同输入检查图、数据与图例。报告问题请在本项目 Issues 附脱敏最小输入、系统/依赖版本与 partial_notes，不要上传未获授权的论文或数据。
