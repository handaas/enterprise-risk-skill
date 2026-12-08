---
name: enterprise-risk-skill
description: >-
  基于公开司法诉讼、失信执行、破产重整、行政处罚、经营异常、税务欠税、动产抵押与知产出质记录的企业经营风险盘点工具，支持 7 类司法维度分列计次、原被告角色拆解、融资承压评估及关联主体风险传导与负面舆情交叉核查。
  输出交互式 HTML 风险时间线看板（支持 A4 打印与 PDF 导出）、多工作表 Excel 风险台账、Markdown 摘要速报与结构化 data.json。
  触发词：企业风险、风控排查、司法涉诉、失信限高、经营异常、行政处罚、欠税公告、股权出质、关联方风险传导。
---

# 企业经营风险盘点与关联传导（enterprise-risk-skill）

基于公开司法与信用公示记录，系统盘点目标企业的涉诉风险、行政合规、资产受限压力及重点关联方的风险传导线索。

## 1. 适用业务场景

- **准入与授信前风控初筛**：分列核查裁判文书、立案、开庭公告、法院公告、被执行人、失信被执行人、限制高消费 7 类司法维度，以及严重违法、欠税与破产审查等高危记录。
- **诉讼地位与高频案由拆解**：区分企业作为原告（主动维权）与被告/被执行人（履约承压）的身份分布，汇总高频纠纷案由与年度涉诉趋势拐点。
- **资产抵质押与流动性观察**：梳理动产抵押、知识产权出质与在列/已移出经营异常记录，辅助评估融资承压与履约保障需求。
- **集团关联传导与舆情印证**：按需核查控股股东及核心子公司的风险暴露与负面舆情，识别潜在担保或母子公司风险外溢线索。

## 2. 支持的查询模式与命令参数示例

```bash
# 默认全维风险盘点（含关联方传导与负面舆情交叉核查）并一键生成交付物
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --max-pages 1 \
  --output-dir <输出目录> \
  --build

# 同步导出 A4 PDF
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --max-pages 3 \
  --output-dir <输出目录> \
  --build --pdf

# 可选参数：
#   --basic-only       仅采集基础风险评分与核心司法/处罚概览
#   --no-deep-probe    关闭关联方风险传导与负面舆情核查（仅保留本域拆解）
#   --probe-top N      控制关联主体核查上限（默认 10）

# 离线样例验证（不消耗接口额度）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output-dir <输出目录> \
  --build
```

已有 `data.json` 时可单独编译与复检：

```bash
python3 <SKILL_DIR>/scripts/build_deliverables.py --input <输出目录>/data.json --output-dir <输出目录> [--pdf]
python3 <SKILL_DIR>/scripts/verify_gate.py --dir <输出目录>
```

## 3. 交付物清单及用途

| 文件名 | 用途 |
| --- | --- |
| `企业风险事件时间线看板_<主体>.html` | 离线交互式 HTML 看板，展示风险模型评分、7 类司法分列、案由与诉讼角色拆解、时间轴及关联风险传导，支持 A4 打印 |
| `企业涉诉与失信风险台账_<主体>.xlsx` | 6 工作表 Excel 台账（含 `风险评分与7类司法分列`、`司法涉诉与限高明细`、`行政处罚经营异常与欠税`、`动产抵押与知产出质`、`全量风控事件时间轴`、`案由原被告拆解与关联传导`（或 `案由原被告与融资承压拆解`）） |
| `经营风险速报_<主体>.md` / `企业风控简要备忘录_<主体>.md` | 适合法务与业务沟通的 Markdown 风险摘要 |
| `data.json` | 清洗后的结构化风险数据与 `quality_report` |
| `企业风险事件时间线看板_<主体>.pdf` | 传入 `--pdf` 时导出的 A4 PDF |

## 4. 数据口径与边界

- **7 类司法独立计次**：同一案件可能同时出现在立案、开庭、裁判与执行等阶段，7 类记录严格分列展示、不跨类累加为独立案件总数。
- **评分参考边界**：风险模型评分与等级按原值展示，仅作单源参考；存在非零司法、限高、执行或欠税暴露时，须结合具体文书与当前履行状态核验，不能仅凭评分认定低风险。
- **诉讼身份边界**：仅按公开记录明确披露的当事人身份归类原被告，未明确披露身份的记录统一计入「未披露诉讼地位」，不作主观推断。
- **空值约定**：`-` 表示未披露，`0` 表示公开检索确认零命中。

## 5. 运行依赖与配置说明

- **运行环境**：Python 3.10+、Node.js（预渲染离线 SVG 图表）；导出 PDF 需 Chromium 或 Playwright。执行 `pip install -r enterprise-risk-skill/requirements.txt` 安装依赖。
- **服务配置**：远程模式配置专属环境变量 `ENTERPRISE_RISK_MCP_URL` 与 `ENTERPRISE_RISK_MCP_TOKEN`；未配置时自动连接本地 `handaas-mcp-server/enterprise-risk-mcp-server/server/mcp_server.py`。
- **凭证安全**：令牌仅通过受控环境变量或客户端密钥设置注入，切勿提交到 Git 仓库、写入 URL 或打印到日志中。

详见 [交付物规范](references/deliverable-spec.md) 与 [接口参考](references/mcp-tools-reference.md)。
