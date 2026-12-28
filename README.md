# 海枢 · 跨境电商运费核查

**[打开交互演示 ↗](https://rubishma.github.io/haishu/)**　·　[版本历程](https://rubishma.github.io/haishu/history.html)　·　[核查记录](evidence/)　·　[本地运行](RUNBOOK.md)　·　[刘霏的作品集](https://github.com/rubishma)

一张 20 美元的物流账单，按合同只应支付 14 美元。海枢把收费行对应到具体包裹，找出多收的 6 美元，再跟踪服务商承认的差额是否真的抵完。

**版本与下载**　[11 个版本的变更记录](CHANGELOG.md) · [92 次开发提交](COMMITS.md) · [最新公开交付包](https://github.com/rubishma/haishu/releases/tag/quality-r3-local)

### 账单 INV11 的核查结果

| 包裹与费项 | 账单金额 | 按合同应付 | 核查结论 |
| --- | ---: | ---: | --- |
| P01 基础费 | $6 | $6 | 正常 |
| **P02 基础费** | **$12** | **$6** | 同一包裹收了两次。排除补发后，确认多收 $6 |
| P02 偏远附加费 | $2 | $2 | 有区域凭证，正常 |

**抵扣记录**　财务先抵扣 4 美元，再抵扣 2 美元。第二笔结算单更正后，系统撤销对应记录，保留第一笔，重新提示运营跟进剩余的 **2 美元**。

[查看原始账单](outputs/第一阶段_v1.0_20261226/复现/单据/invoice.csv) · [逐行核算](evidence/findings.csv) · [回放抵扣和撤销](https://rubishma.github.io/haishu/#replay)

[![本机工作台实测，包裹 P02 第一笔抵扣后，已抵 4 美元，待抵 2 美元](evidence/detail.png)](https://rubishma.github.io/haishu/)

### 本机测试记录

- **重复导入**　用 Python 对同一账单连续核查两次，首次新增 4 条收费，第二次新增 0 条。金额以整数美分核算。[计价](haishu/pricing.py) · [财务处理](haishu/finance.py)
- **数据库故障**　模拟数据库停机，Web 进程仍在，FastAPI 就绪接口和工单查询均返回 503。数据库恢复后原会话可继续查询。[接口实现](haishu/web/app.py) · [演练摘录](evidence/checks.json)
- **恢复核验**　将备份还原至新的 PostgreSQL 空库，核对 13 张表、8 份原件的摘要，工单版本、撤销记录与余额一致。[备份逻辑](haishu/web/backup.py) · [恢复对比](evidence/restore.json)
- **分页核验**　在另一次本机演练中，逐页核对 36,000 张模拟工单，共 180 页，未发现重复或遗漏。[查询逻辑](haishu/web/reads.py) · [核验结果](evidence/checks.json)

### 开发记录

海枢最早用 [Excel 底稿](outputs/第一阶段_v1.0_20261226/04_模拟对账底稿.xlsx)核算运费，后来加入多人审批、撤销和备份恢复。[第六阶段录像](outputs/第六阶段_v6.0_20261227/海枢演示.webm)记录了当时的工作台。之后的[扩展终验](outputs/独立终验_20261227/独立终验报告.md)发现两笔抵扣共用一张凭证时可能误结清。修复记录和未解决的问题都保留在[版本记录](CHANGELOG.md)中。

### 本地运行

下载并解压源码，在仓库根目录用 Python 3.9 或更高版本运行下方命令，打开输出的 HTML 文件。命令行版只用标准库。

```sh
python -X utf8 -B demo.py
```

[运行手册](RUNBOOK.md)包含九步回放、91 项离线测试与 Web 环境说明。无需安装即可浏览的线上页面是静态交互回放，完整工作台只在本机受信环境验证过。

本项目由刘霏借助 AI 完成，使用合成数据进行本机演练。没有接入真实店铺、支付或飞书服务，示例金额不代表实际回款。
