# 企业经营风险盘点与关联传导（enterprise-risk-skill）

基于公开司法诉讼、失信执行、行政处罚、经营异常、税务欠税、动产抵押与股权/知产出质记录的风险排查工具，输出交互式 HTML 风险时间线看板、6 工作表 Excel 风险台账、Markdown 摘要速报与结构化 `data.json`。

## 一句话安装

```bash
pip install -r enterprise-risk-skill/requirements.txt
# （可选）配置远程服务专属环境变量；未配置时自动连接本地 handaas-mcp-server
export ENTERPRISE_RISK_MCP_URL="https://mcp.handaas.com/enterprise_risk/enterprise_risk_insight"
export ENTERPRISE_RISK_MCP_TOKEN="<你的专属令牌>"
```

> **令牌安全提示**：专属 `ENTERPRISE_RISK_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 快速上手

### 1. 环境检查与离线样例验通（不消耗接口额度）

`--dry-run` 仅使用内置示例数据验证脚本与输出流程，不调用真实数据接口：

```bash
python3 enterprise-risk-skill/scripts/validate_config.py --allow-placeholders
python3 enterprise-risk-skill/scripts/collect_data.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output-dir enterprise-risk-skill/output/dry_demo \
  --build
```

### 2. 真实企业风险盘点（含可选 PDF）

```bash
python3 enterprise-risk-skill/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --max-pages 1 \
  --output-dir enterprise-risk-skill/output/case1 \
  --build --pdf

# 基于已有 data.json 重编译与质量复检
python3 enterprise-risk-skill/scripts/build_deliverables.py \
  --input enterprise-risk-skill/output/case1/data.json \
  --output-dir enterprise-risk-skill/output/case1 \
  --pdf

python3 enterprise-risk-skill/scripts/verify_gate.py --dir enterprise-risk-skill/output/case1
```

## 交付物清单

| 文件 | 用途 |
| --- | --- |
| `企业风险事件时间线看板_<主体>.html` | 离线交互式风控时间线看板（内嵌 SVG 图表，支持 A4 打印） |
| `企业涉诉与失信风险台账_<主体>.xlsx` | 6 工作表 Excel 风险台账（7 类司法分列、处罚/异常/欠税、抵质押、时间轴与关联传导） |
| `经营风险速报_<主体>.md` / `企业风控简要备忘录_<主体>.md` | 精简 Markdown 风险摘要 |
| `data.json` | 清洗后的结构化风险数据与 `quality_report` |
| `企业风险事件时间线看板_<主体>.pdf` | 传入 `--pdf` 时导出的 A4 PDF |
