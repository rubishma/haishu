# 海枢版本记录

[在线查看演进过程](https://rubishma.github.io/haishu/history.html) · [逐条查看 92 次提交](COMMITS.md) · [全部标签](https://github.com/rubishma/haishu/tags) · [发行包](https://github.com/rubishma/haishu/releases)

**当前交付版为 [quality-r3-local](https://github.com/rubishma/haishu/tree/quality-r3-local)**，本机合成数据。第四轮仅有[复测计划](outputs/专项质量_第四轮/复测约定.md)，没有新版本或完成结论。

下表按开发时间排列。日期来自本地提交，标签指向各阶段当时的文件。第六阶段的误结清在独立终验时发现并修复。查历史时请同时看后续结果。

| 日期（2026 年） | 阶段与源码 | 变化和验证结果 | 记录 |
| --- | --- | --- | --- |
| 12-26 | [v1.0 · 原型与对账底稿](https://github.com/rubishma/haishu/tree/phase1-v1.0) | 将订单拆到包裹和收费行。用 Excel 复算出 20 美元账单里多收的 6 美元，留存需求、数据模型和模拟单据。 | [报告](outputs/第一阶段_v1.0_20261226/05_阶段验收.md) |
| 12-27 | [v2.0 · 命令行核算](https://github.com/rubishma/haishu/tree/phase2-v2.0) | 按日期读取 CSV，区分确认、抵扣和撤销。修复未来的抵扣提前计入旧账的问题，加入重复导入检查。 | [报告](outputs/第二阶段_v2.0_20261227/阶段验收.md) |
| 12-27 | [v3.0 · 多人处理同一工单](https://github.com/rubishma/haishu/tree/phase3-v3.0) | 增加 FastAPI 工作台与 PostgreSQL 账本。区分认领、审批和财务核销，测试两名操作员同时核销同一笔余额。 | [报告](outputs/第三阶段_v3.0_20261227/阶段验收.md) |
| 12-27 | [v4.0 · 中断恢复](https://github.com/rubishma/haishu/tree/phase4-v4.0) | 在六个位置模拟进程中断，检查重启后任务能否继续执行，并把备份还原到独立空库。 | [报告](outputs/第四阶段_v4.0_20261227/阶段验收.md) |
| 12-27 | [v5.0 · 表格同步与工单草稿](https://github.com/rubishma/haishu/tree/phase5-v5.0-local) | 模拟表格写入成功但响应丢失，先查询原行再决定是否重试。飞书与拟稿均为本机模拟。 | [报告](outputs/第五阶段_v5.0_20261227/阶段验收.md) |
| 12-27 | [v6.0 · 万行账单性能对照](https://github.com/rubishma/haishu/tree/phase6-v6.0-local) | 每轮一万行、十人同时查工单，共五轮。一秒内正确返回的请求由 12/50 增至 50/50。后续终验发现本版存在误结清问题，建议使用第三轮修复版。 | [报告](outputs/第六阶段_v6.0_20261227/阶段验收.md) |
| 12-27 | [S0 · 独立终验修复](https://github.com/rubishma/haishu/tree/s0-acceptance-2871bba) | 复现两笔抵扣共用同一结算凭证时的误结清。修复后转人工复核，并补测审批依据变更、重传和原行引用。 | [报告](outputs/独立终验_20261227/独立终验报告.md) |
| 12-28 | [S0 · 大账单与断点续传](https://github.com/rubishma/haishu/tree/s0-hardening-local) | 为六张完整数据表增加分片上传。在百万行合成账单中，多收和少收各 8,000 美元，净差额为零。按包裹核对找到 16,000 张异常工单。 | [报告](outputs/生产化强化_S0/强化报告.md) |
| 12-28 | [专项一 · 金额与原件校验](https://github.com/rubishma/haishu/tree/quality-r1-local) | 按整数美分比较同一金额的不同写法，补上原件缺片检查。密集工单的证据查询仍有 8/100 次没有在一秒内正确返回。 | [报告](outputs/专项质量_第一轮/首轮报告.md) |
| 12-28 | [专项二 · 工单分页](https://github.com/rubishma/haishu/tree/quality-r2-local) | 默认先取 50 张工单。服务重启后，20 个会话同时查询不同包裹，一秒内正确返回的请求从 12 个增至 20 个。代价是导入更慢，存储占用增加。 | [报告](outputs/专项质量_第二轮/第二轮报告.md) |
| 12-28 | [专项三 · 部署检查与升级回退](https://github.com/rubishma/haishu/tree/quality-r3-local) | 区分进程存活与服务可用。停库后就绪检查返回 503。升级后再切回旧程序，仍能读到新认领的工单。逐页核对 36,000 张模拟工单，共 180 页，没有重复或遗漏。 | [报告](outputs/专项质量_第三轮/第三轮报告.md) |

## 复查原始材料

- [第一阶段需求文档](outputs/第一阶段_v1.0_20261226/02_产品需求.docx) · [Excel 对账底稿](outputs/第一阶段_v1.0_20261226/04_模拟对账底稿.xlsx) · [数据模型](outputs/第一阶段_v1.0_20261226/03_数据模型.md)
- [第六阶段演示录像](outputs/第六阶段_v6.0_20261227/海枢演示.webm) · [独立终验反例](outputs/独立终验_20261227/预期.md) · [第三轮部署与恢复手册](outputs/专项质量_第三轮/部署与恢复手册.md)
- [总计划](项目计划.md) · [制作规范](制作规范.md) · [六阶段交接记录](最终交接.md) · [复验脚本](qa/)

## 在本地复核三轮记录

在项目根目录执行以下命令。它们检查历史记录与摘要，不会启动数据库或重新发起压力测试。

```sh
python -X utf8 -B qa/quality_recheck.py outputs/专项质量_第一轮/evidence
python -X utf8 -B qa/quality_round2.py
python -X utf8 -B qa/ops_recheck.py
```

测试环境为 Windows 本机。未验证真实客户账单、外部支付、异机部署或长期生产负载。公开包不含登录信息、运行库、数据库、私人学习资料与本机工作目录。
