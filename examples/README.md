# enterprise-risk-skill：业务场景示例交付物

本目录与 [README.md](../README.md)、[PRODUCT_README.md](../PRODUCT_README.md) 中的业务场景一一对应，提供可直接打开查阅的最新完整交付物组合。

| 场景标题 | 模式 | 示例对象 | 快速查看交付物 |
| --- | --- | --- | --- |
| [宁德时代 vs 亿纬锂能 vs 孚能科技 · 交易对手信用与风险准入对比分析](risk_compare_newenergy/README.md) | `compare` | 宁德时代 vs 亿纬锂能 vs 孚能科技 | [Word](risk_compare_newenergy/交易对手信用与风险准入对比专报_宁德时代_vs_亿纬锂能_vs_孚能科技.docx) · [JSON](risk_compare_newenergy/data.json) |
| [北京碧水源科技股份有限公司 · 集团股权穿透与风险传导排查报告](risk_contagion_group/README.md) | `contagion` | 北京碧水源科技股份有限公司 | [Word](risk_contagion_group/集团股权穿透与风险传导专报_北京碧水源科技股份有限公司.docx) · [JSON](risk_contagion_group/data.json) |
| [北京碧水源科技股份有限公司 · 企业当前与历史风险双轨核查报告](risk_dual_bishuiyuan/README.md) | `dual` | 北京碧水源科技股份有限公司 | [Word](risk_dual_bishuiyuan/企业当前与历史风险双轨核查专报_北京碧水源科技股份有限公司.docx) · [JSON](risk_dual_bishuiyuan/data.json) |
| [恒大地产集团有限公司 企业风险分析报告](risk_evergrande/README.md) | `enterprise` | 恒大地产集团有限公司 | [Word](risk_evergrande/企业经营风险核查专报_恒大地产集团有限公司.docx) · [JSON](risk_evergrande/data.json) |

## 说明与归档

- 场景元数据清单：[scenarios.json](scenarios.json)
- 以上示例均由实测数据按当前规范离线复编而成；各项指标口径、样本边界及局限详见各场景子目录 `README.md` 与报告文末「口径与边界」。
- 早期历史验收批次（2026-10-27）原始记录保留在本地 `test-records/live-replaced-20261027/`（仅本地审计留档，不随远端仓库发布）。
- 若场景包含 HTML 交互看板/报告，支持在浏览器中直接打开、离线交互筛选以及通过打印功能导出 PDF。
