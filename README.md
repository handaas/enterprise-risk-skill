# 企业经营风险盘点与关联传导（enterprise-risk-skill）

基于公开司法诉讼、失信执行、行政处罚、经营异常、税务欠税、动产抵押、知产出质与四级股权穿透记录的企业风控分析工具。内置 **当前存续/近12个月新增 vs 12个月前历史已结** 双轨时效分层，支持单企业全维风控、双轨深度核查、多交易对手准入建议对比及集团股权风险传导排查四大场景，统一交付**可编辑 Word 专报（`.docx`，含高分辨率嵌入图表）+ 结构化 `data.json`**。

## 一句话安装

### 给智能体的一句话安装指引（旷湖 SKILL 平台）

将下方整段复制给你的 AI 智能体，仅替换最后一行的 Token 即可完成安装、配置并按需正式执行真实查询：

```text
请帮我安装并配置 enterprise-risk-skill：
1. 阅读并遵循本 Skill 的 SKILL.md 与 README.md，仓库地址按网络环境二选一：
   国外环境：https://github.com/handaas/enterprise-risk-skill
   国内环境：https://gitee.com/handaas/enterprise-risk-skill
   按当前环境规范安装到实际包含 SKILL.md 的目录；保留已有配置，不默认全局注册。
2. 使用旷湖 SKILL 平台在线 MCP：配置 ENTERPRISE_RISK_MCP_URL（默认地址 https://mcp.handaas.com/enterprise_risk/enterprise_risk_insight，平台返回地址优先）；不部署本地 MCP，不索要 INTEGRATOR_ID / SECRET_ID / SECRET_KEY。
3. 将下方提供的完整 ENTERPRISE_RISK_MCP_TOKEN 仅作为本 Skill 专属环境变量 ENTERPRISE_RISK_MCP_TOKEN 注入运行 Python 的进程，不要配置或复用其他共享或跨 Skill 令牌变量；环境变量必须真正到达该进程，原样保留逗号等字符，不拆分、不解码、不放进 URL、不手动加 Bearer，不写入仓库、README、SKILL.md、示例配置、报告或终端历史，也不回显 Token 或原始鉴权错误。
4. 按本指引正式执行真实查询：使用 collect_data.py --build 按业务场景生成 Word 专报（.docx）、结构化 data.json，并通过 verify_gate.py 完成交付质量验收。安装依赖后在 Skill 目录运行 scripts/install_charts.py 校验离线 ECharts（隔离网络可用 --from-dir 指定本地资源目录），生成离线图表需要 Node.js，Word 高清图谱嵌入需本机可用 Chromium / Chrome / Edge。
5. 仅返回脱敏结果：安装目录、服务连接与工具元数据状态、真实查询数据范围与交付文件路径；缺少地址或 Token 时明确指出缺失项。

ENTERPRISE_RISK_MCP_TOKEN：<在此粘贴本人在旷湖 SKILL 平台获取的 enterprise-risk-skill 专属完整 Token>
```

### 命令行手动安装与环境变量配置

```bash
python3 -m pip install -r enterprise-risk-skill/requirements.txt
python3 enterprise-risk-skill/scripts/install_charts.py

# （可选）配置远程在线 MCP 服务地址与专属令牌；未配置时自动连接本地 handaas-mcp-server
export ENTERPRISE_RISK_MCP_URL="https://mcp.handaas.com/enterprise_risk/enterprise_risk_insight"
export ENTERPRISE_RISK_MCP_TOKEN="<你的专属令牌>"
```

独立检出时从 Skill 根目录运行同一组命令，路径去掉前面的 `enterprise-risk-skill/` 前缀即可。隔离网络可用 `python3 scripts/install_charts.py --from-dir <本地图表资源目录>` 校验并安装 ECharts 及许可证；图表生成和成品查看均支持离线。

> **令牌安全提示**：专属 `ENTERPRISE_RISK_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 运行环境与接入说明

- **运行依赖**：Python 3.10+（核心依赖见 [requirements.txt](requirements.txt)）；Node.js（推荐当前 LTS，用于本地 ECharts 静态 SVG 预渲染及 HTML 内联脚本校验；查看已生成成品无需 Node.js）；Word 专报依赖 `python-docx` 与 `Pillow`（本地生成 A4 场景封面插图），2x 高清图表通过 Playwright Chromium 或本机 Chrome / Edge 确定性软件渲染；若尚未安装浏览器，可执行 `python3 -m playwright install chromium`。
- **远程在线接入（推荐）**：在运行 Python 的进程中注入 `ENTERPRISE_RISK_MCP_URL` 与 `ENTERPRISE_RISK_MCP_TOKEN`；客户端直接读取进程环境变量，不从 Skill 目录配置文件读取密钥。接入后可运行 `python3 scripts/validate_config.py --allow-placeholders` 与 `python3 scripts/mcp_client.py ping` 核验连通与工具元数据。
- **本地 STDIO 联调（可选）**：未配置远程 URL 时，通过 `scripts/mcp_server_wrapper.py` 自动拉起相邻仓库 `handaas-mcp-server` 下的专属服务；网关凭据保留在服务端 `.env` 中（可用 `HANDAAS_MCP_SERVER_ROOT` 与 `HANDAAS_UNIFIED_ENV` 指定路径），本 Skill 不读取、不复制、不打印密钥。
- **查询边界与质量口径**：传入 `--dry-run` 仅使用离线样例验证链路、不消耗接口额度；省略 `--dry-run` 且连接配置就绪时将发起真实业务查询。所有示例命令中的 `output/` 路径均为本机输出目录，不包含在远端 Git 仓库中；`data.json` 在 `data_source.quality_report` 中分列章节覆盖率（`section_coverage_pct`）、各范围明细覆盖（`detail_coverage`）与字段完整率（`field_completeness`），并在 `data_source.call_usage` 记录调用统计与 `BILLING_UNKNOWN` 保护状态；分页与断点环境变量支持 `HANDAAS_TAIL_PAGES`（0–10，调整满足条件时的尾页补采上限）、`HANDAAS_STRATIFIED_PAGES=1`（超百页大样本场景按位置分段抽样）、`HANDAAS_CHECKPOINT_BATCH`（同自然日同条件复用已校验分页断点，存放在本机 `output/.page-checkpoints/`）。
- **Word 跨平台版式与零截断门禁**：Word 专报采用场景化 A4 全出血封面、跨平台无衬线字体回退链（`微软雅黑` → `PingFang SC` / `Noto Sans CJK SC`，避免 macOS/Linux 字体变形）与分句完整性保护；每次构建由 `scripts/verify_gate.py` 自动核验文件组合、图文一致、括号闭合、无截断残尾与零内部工程术语泄露。

## 快速上手

### 1. 离线样例验通（不消耗接口额度）

```bash
python3 enterprise-risk-skill/scripts/validate_config.py --allow-placeholders

# 默认全维模式 / 双轨模式 / 对标模式 / 传导模式均支持 --dry-run
python3 enterprise-risk-skill/scripts/collect_data.py \
  --enterprise "示例科技有限公司" --dry-run \
  --output-dir enterprise-risk-skill/output/dry_demo --build
```

### 2. 四大实时分析模式

```bash
# 模式 A：单企业全维风险盘点（含当前 vs 历史双轨分层）
python3 enterprise-risk-skill/scripts/collect_data.py \
  --enterprise "恒大地产集团有限公司" \
  --max-pages 6 \
  --output-dir enterprise-risk-skill/output/risk_evergrande \
  --build

# 模式 B：当前存续 vs 历史已结双轨深度核查（--mode dual）
python3 enterprise-risk-skill/scripts/collect_data.py \
  --mode dual --enterprise "北京碧水源科技股份有限公司" \
  --max-pages 6 \
  --output-dir enterprise-risk-skill/output/risk_dual_bishuiyuan \
  --build

# 模式 C：多交易对手信用与准入建议对比（--compare）
python3 enterprise-risk-skill/scripts/collect_data.py \
  --compare "宁德时代新能源科技股份有限公司,惠州亿纬锂能股份有限公司,孚能科技（赣州）股份有限公司" \
  --output-dir enterprise-risk-skill/output/risk_compare_newenergy \
  --build

# 模式 D：集团四级股权穿透与核心子公司风险传导（--mode contagion）
python3 enterprise-risk-skill/scripts/collect_data.py \
  --mode contagion --enterprise "北京碧水源科技股份有限公司" \
  --probe-top 8 \
  --output-dir enterprise-risk-skill/output/risk_contagion_group \
  --build
```

单企业全维盘点和双轨核查的明细默认每页 50 条，每类最多查询 6 页。可用 `--page-size` 调小页长，实际采集条数和未覆盖范围随报告记录。对比和集团传导排查按各自的单企业采集上限执行。

单企业全维盘点可设置 `HANDAAS_STRATIFIED_PAGES=1`，在开庭公告、法院公告、限高历史明细达到 100 页、预算至少 3 页且每个位置分段至少 3 页时，按来源排序分段抽取。首段保留首屏，其余分段各取中间位置的一页。时效计数和时间线沿用起始连续样本，年度对比排除启用抽样的司法维度，来源独立披露的总量照常保留。双轨核查、企业对比和集团排查按原顺序采集。

### 3. 独立重编译与交付检查

```bash
python3 enterprise-risk-skill/scripts/build_deliverables.py \
  --input enterprise-risk-skill/output/risk_dual_bishuiyuan/data.json \
  --output-dir enterprise-risk-skill/output/risk_dual_bishuiyuan

python3 enterprise-risk-skill/scripts/verify_gate.py \
  enterprise-risk-skill/output/risk_dual_bishuiyuan
```

## 交付物清单

所有模式均仅交付 **可编辑 Word 专报（`.docx`）与结构化 `data.json`**（含 `risk_dual_track`、`data_insights` 与 `quality_report`）。Word 专报统一采用独立 A4 报告封面（首页隐藏页眉页脚，采用场景插图）、中文字体使用微软雅黑，语言设为 `zh-CN`、顶部「数据洞察」、2x Retina 嵌入图表及文末两个附录（`附录一：口径与边界` + `附录二：指标口径与专业术语注释`），并经 `verify_gate.py` 执行交付质量校验。

| 模式 | 可编辑 Word 专报（含 2x Retina 嵌入图表） | 结构化数据 |
| --- | --- | --- |
| 默认全维 | `企业经营风险核查专报_<主体>.docx` | `data.json` |
| `--mode dual` | `企业当前与历史风险双轨核查专报_<主体>.docx` | `data.json` |
| `--compare` | `交易对手信用与风险准入对比专报_<主体>.docx` | `data.json` |
| `--mode contagion` | `集团股权穿透与风险传导专报_<主体>.docx` | `data.json` |

### 快速查看示例交付物

全部业务场景示例成品已整理在 [examples/README.md](examples/README.md)，点击下方链接可直接快速查看：

| 示例场景 | 模式 | 快速查看 |
| --- | --- | --- |
| 宁德时代 vs 亿纬锂能 vs 孚能科技 · 交易对手信用与风险准入对比分析 | `compare` | [Word](examples/risk_compare_newenergy/交易对手信用与风险准入对比专报_宁德时代_vs_亿纬锂能_vs_孚能科技.docx) · [JSON](examples/risk_compare_newenergy/data.json) · [说明](examples/risk_compare_newenergy/README.md) |
| 北京碧水源科技股份有限公司 · 集团股权穿透与风险传导排查报告 | `contagion` | [Word](examples/risk_contagion_group/集团股权穿透与风险传导专报_北京碧水源科技股份有限公司.docx) · [JSON](examples/risk_contagion_group/data.json) · [说明](examples/risk_contagion_group/README.md) |
| 北京碧水源科技股份有限公司 · 企业当前与历史风险双轨核查报告 | `dual` | [Word](examples/risk_dual_bishuiyuan/企业当前与历史风险双轨核查专报_北京碧水源科技股份有限公司.docx) · [JSON](examples/risk_dual_bishuiyuan/data.json) · [说明](examples/risk_dual_bishuiyuan/README.md) |
| 恒大地产集团有限公司 企业风险分析报告 | `enterprise` | [Word](examples/risk_evergrande/企业经营风险核查专报_恒大地产集团有限公司.docx) · [JSON](examples/risk_evergrande/data.json) · [说明](examples/risk_evergrande/README.md) |

## 目录结构与延伸阅读

```text
enterprise-risk-skill/
├── README.md                      # 安装、配置与使用指南
├── PRODUCT_README.md              # 面向业务用户的产品介绍与场景说明
├── SKILL.md                       # 智能体使用契约、场景路由与写作规范
├── requirements.txt               # 本 Skill 独立运行依赖
├── agents/openai.yaml             # 智能体元数据定义
├── assets/config.example.json     # 脱敏示例配置
├── examples/                      # 业务场景示例交付物与说明（见 examples/README.md）
├── references/
│   ├── deliverable-spec.md        # 交付物规范与数据口径
│   └── mcp-tools-reference.md     # MCP 工具参考 — enterprise-risk-mcp-server
└── scripts/
    ├── collect_data.py            # 数据采集、清洗、建模与 data.json 生成
    ├── build_deliverables.py      # 按场景清单离线编译交付物
    ├── verify_gate.py             # 交付物结构、图文、零截断与防泄露门禁
    ├── install_charts.py          # 离线 ECharts 校验与安装
    ├── mcp_client.py              # 专属单域 MCP 客户端
    ├── validate_config.py         # 环境与配置自检
    └── mcp_server_wrapper.py      # 本地 STDIO 服务安全启动器
```

- [使用流程、意图路由与执行契约（SKILL.md）](SKILL.md)
- [产品介绍与业务场景说明（PRODUCT_README.md）](PRODUCT_README.md)
- [业务场景示例交付物总览（examples/README.md）](examples/README.md)
- [`enterprise-risk-skill` 交付物规范与数据口径](references/deliverable-spec.md)
- [MCP 工具参考 — enterprise-risk-mcp-server](references/mcp-tools-reference.md)
