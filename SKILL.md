---
name: enterprise-risk-skill
description: >-
  基于公开司法诉讼、失信执行、破产重整、行政处罚、经营异常、税务欠税、动产抵押、知产出质与工商四级股权投资记录的企业经营风险盘点工具。
  分别列示当前存续或近 12 个月新增的事项和历史已结记录，支持单企风险核查及近期与历史风险核查（--mode dual）、
  多交易对手信用及准入比较（--compare）及集团股权穿透与核心子公司风险传导排查（--mode contagion）。
  统一交付可编辑Word 专报（.docx，含高分辨率嵌入图表与数据洞察）与结构化 data.json。
  触发词：企业风险、风控排查、司法涉诉、失信限高、经营异常、行政处罚、欠税公告、历史风险与当前风险区分、交易对手准入对比、交易对手信用审查、集团股权穿透、子公司风险传导。
---

# 企业经营风险盘点与关联传导（enterprise-risk-skill）

基于公开司法及信用记录核查企业涉诉与合规风险，比较交易对手的准入条件，并核实集团内相关子公司事项。交付可编辑 Word 报告和结构化 `data.json`。

## 1. 四大核心业务场景

| 模式 | CLI 参数 | 典型业务问题与核心产出 |
| --- | --- | --- |
| **企业经营风险核查（默认）** | `--enterprise "<企业>"` | 分列 7 类司法记录，核对近期与历史事项、当事人身份和常见案由，并核查抵质押、关联方及负面报道 |
| **近期与历史风险核查** | `--mode dual --enterprise "<企业>"` | 区分仍在列或近 12 个月新增的事项与更早已结记录，并核对评分与已查事实 |
| **交易对手信用准入对比** | `--compare "企业A,企业B,企业C"` | 提出按常规流程准入、补充核验后准入或暂缓准入的建议，并比较执行记录、抵质押和负面报道 |
| **集团股权风险传导排查** | `--mode contagion --enterprise "<企业>"` | 按四级股权关系核查实际控制人，筛选 6–8 家注册资本较高的存续子公司，逐家核对司法及限高记录 |

## 2. 命令用法示例

```bash
# 1) 默认企业经营风险核查（区分近期与历史记录）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --max-pages 6 \
  --output-dir <输出目录> --build

# 2) 近期与历史风险核查（--mode dual）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --mode dual --enterprise "<企业全称>" \
  --max-pages 6 \
  --output-dir <输出目录> --build

# 3) 多交易对手信用与风险准入对比（--compare，2–6 家企业逗号分隔）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --compare "<企业A>,<企业B>,<企业C>" \
  --output-dir <输出目录> --build

# 4) 集团股权穿透与核心子公司风险传导排查（--mode contagion）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --mode contagion --enterprise "<集团母公司全称>" \
  --probe-top 8 \
  --output-dir <输出目录> --build

# 5) 离线样例验证（四模式均支持 --dry-run，不消耗接口额度）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "示例科技有限公司" --dry-run \
  --output-dir <输出目录> --build
```

单企经营风险核查和近期与历史风险核查的明细默认每页 50 条，每类最多查询 6 页。可用 `--page-size` 调小页长，实际采集条数和未覆盖范围随报告记录。对比和集团传导排查按各自的单企业采集上限执行。

已有 `data.json` 时可单独重编译与复核交付质量：

```bash
python3 <SKILL_DIR>/scripts/build_deliverables.py --input <输出目录>/data.json --output-dir <输出目录>
python3 <SKILL_DIR>/scripts/verify_gate.py <输出目录>
```

可选参数：
- `--basic-only`：默认模式仅采基础维度，跳过欠税公告与破产重整，同步裁剪数据建模、融资承压口径、Word 正文/参考依据与附录术语表。
- `--no-deep-probe`：关闭默认模式关联方风险传导与负面舆情联动，同步裁剪数据建模、Word 封面/KPI/关联章节与附录术语表。
- `--probe-top N`：控制关联主体/子公司核查上限（默认 8）。
- 上述开关关闭后均由 `verify_gate.py` 强制执行零残留校验。

> **输出目录隔离提示**：`<输出目录>` 仅存放 V3 标准成品（`build_deliverables.py` 会清理且 `verify_gate.py` 会拦截目录内任何 `.html`/`.xlsx`/`.md`/`.pdf`/`.pptx`）。若用户任务额外要求将完整回应或自检结论写入 Markdown 文件，请写入 `<输出目录>` 之外的指定路径，并在 `verify_gate.py` 通过后原样引用其 JSON 结论。

## 3. 最终交付物清单（V3 规范）

**Word 版式**随业务场景确定。交易对手比较采用文件与放大镜，集团风险传导采用网络节点，历史与近期风险采用档案卡片，关联方风险核查采用楼宇轮廓。同一场景沿用对应的构图和配色。A4 封面文字用可编辑段落排版，禁用表格和文本框。正文表格不设可见边框，保留业务图表、数据来源和统计口径。按 `requirements.txt` 安装依赖，Pillow 用于绘制封面插图。使用 `scripts/build_deliverables.py` 生成，并由 `scripts/verify_gate.py` 校验。

全部四大模式统一严格仅交付 **可编辑Word 专报（`.docx`）+ 结构化数据包（`data.json`）**（已退场格式不再生成，编译时自动清理）：

- **可编辑Word 专报（`.docx`）**：遵循 V3 排版要求——含**独立 A4 报告封面**（首页隐藏页眉页脚，采用场景插图）、**中文字体使用微软雅黑，语言设为 `zh-CN`**、核心 KPI 卡与**顶部「数据洞察」**（先列事实，再写结论）、高分辨率 2x Retina 嵌入图表（内存中由本地 ECharts 矢量图光栅化嵌入）、近期与历史风险、交易对手准入或子公司风险对照表，以及**文末两个附录**（`附录一：口径与边界` + `附录二：指标口径与专业术语注释`）。
  - 默认全维：`企业经营风险核查专报_<主体>.docx`
  - `--mode dual`：`企业当前与历史风险双轨核查专报_<主体>.docx`
  - `--compare`：`交易对手信用与风险准入对比专报_<主体>.docx`
  - `--mode contagion`：`集团股权穿透与风险传导专报_<主体>.docx`
- **结构化数据包（`data.json`）**：含全量风控事件、`data_insights`、`risk_dual_track`、`quality_report`、`data_hygiene` 及领域建模结果。
- **质量检查（`verify_gate.py`）**：内置 **V3 检查项**，强制核验独立封面、全包字体锁定、顶部「数据洞察」、文末两个附录、2x 高清图表嵌入、关闭模块零残留与演练标签隔离、跨文件口径一致、已退场格式清零及零底层技术术语泄露。

## 4. 数据口径与边界

- **近期与历史记录**。日期以近 12 个月为界。尚未移出的经营异常和严重违法记录列为当前存续。开庭日期缺失时按案号年份归类。更早已结束的事项单独列示。
- **7 类司法独立计次**：开庭、立案、法院公告、裁判文书、被执行、限高与失信严禁跨类累加为独立案件总数。
- **高分背离校核**：风险模型评分与等级按原值展示；若国企/大型主体获高分但近 12 个月存在新增被执行、限高或欠税，严禁仅凭评分认定低风险。
- **数值与空值纪律**：股权比例保留接口原始有效精度；`-` 表示未披露，`0` 表示确认零命中。

## 5. 运行依赖与配置

- **环境**：Python 3.10+、Node.js（预渲染离线 SVG 图表）、Playwright + Chromium（将 ECharts 矢量图光栅化为 2x Retina 高清图表嵌入 Word）。安装依赖：`pip install -r enterprise-risk-skill/requirements.txt`。
- **服务配置**：远程模式设置专属环境变量 `ENTERPRISE_RISK_MCP_URL` 与 `ENTERPRISE_RISK_MCP_TOKEN`；未配置时自动连接本地 `handaas-mcp-server/enterprise-risk-mcp-server/server/mcp_server.py`（严格单服务闭环）。
- **凭证安全**：令牌仅通过环境变量注入，严禁提交到仓库、写入 URL 或打印日志。

详见 [交付物规范](references/deliverable-spec.md) 与 [接口参考](references/mcp-tools-reference.md)。

## 无数据早退约定

- 若实时查询在当前业务维度全库 0 命中（含主体未匹配或双主体对比中任一方无数据），脚本将**直接终止报告生成**，输出结构化 `status="no_data"` 提示并以退出码 `2` 结束。（例外：风控/合规类场景若已确权主体存在且所有风险项确认为 0，属于「本次核查未发现相关公开记录」，正常生成报告，不触发终止。）
- 遇到退出码 `2` 时，请直接向用户说明无法分析的原因与排查建议（核对工商全称、切换核心运营子公司或放宽检索条件），严禁编造数据或强行生成空报告。

## 报告写法

先写当前仍在执行或仍在列的事项，再列历史已结记录。标注案号、时间和履行状态，避免把累计案数当成当前未结案数。

标题直接写所查事项。正文先列事实与统计范围，再写判断或待核实的材料。保留原始名称和披露精度，避免用颜色代替具体建议。
