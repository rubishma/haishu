# 海枢 · 从样例账单复核一笔运费

要看费用怎么算，运行下面的命令行演示即可。所有单据均为合成数据，金额为美元。演示离线运行，无需登录、联网、安装依赖或启动数据库服务。

## 1. 打开九步回放

下载仓库并完整解压，在包含 `demo.py` 的目录中打开 PowerShell。使用 Python 3.9 或更高版本，本次复验使用 Windows x64 和 Python 3.9.10。

```powershell
python -X utf8 -B demo.py
```

打开命令返回的 `runs/<本次目录>/index.html`。Windows 用户也可双击 [演示核算.cmd](演示核算.cmd)，自动生成并打开回放。每次运行新建一个目录。

**先看第 5 行，再看第 6、7 行。** 订单 H1001 的三件商品分两包出库。每包基础费 6 美元，P02 另有偏远费 2 美元，整单应计 14 美元。[账单](outputs/第一阶段_v1.0_20261226/复现/单据/invoice.csv)却列出两笔 P02 基础费，整单收了 20 美元。排除补发后，服务商确认多收 6 美元。此时还要对照[抵扣记录](outputs/第一阶段_v1.0_20261226/复现/单据/credits.csv)，确认财务实际核销了多少。

| 回放行 | 截至日 | 发生的事 | 已抵扣 | 待抵扣 |
| --- | --- | --- | ---: | ---: |
| 5 | 2026-12-07 | 财务核实第一笔 SET4 | 4 | 2 |
| 6 | 2026-12-18 | 核实第二笔 SET2，结清 | 6 | 0 |
| 7 | 2026-12-19 | 撤销 SET2，重新跟进 | 4 | 2 |

第 1 至 7 行是同一账单在不同时点的结果，不能相加。第 8、9 行是独立分支，分别演示补发证据充分和缺少适用价卡两种情况。详见[合成单据说明](outputs/第一阶段_v1.0_20261226/复现/单据/模拟合同与凭据.md)。

## 2. 验证重复导入

在仓库根目录执行以下命令，然后原样再运行一次。

```powershell
$sample = '.\outputs\第一阶段_v1.0_20261226\复现\单据'
python -X utf8 -B -m haishu reconcile --source $sample --as-of 2026-12-07 --out .\runs\check
```

首次使用空的 `runs/check` 时，输出的 `replay` 为 `false`。重跑变为 `true`。按两次的 `run_dir` 打开各自的 `batch.json`，`new_charge_count` 从 4 变为 0。两次结果都显示部分抵扣，`confirmed_cents`、`applied_cents`、`outstanding_cents` 分别为 600、400、200，单位为美分。

- 在 `report.html` 查看核查单，在 `charges.csv` 回查收费原行与包裹。
- 在 `findings.csv` 核对差额，在 `balances.csv` 核对余额。缺证或输入问题见 `rejected.csv`。
- 退出码 0 表示完成运算，仍可能有业务疑点。退出码 2 表示参数或单据校验阻断。退出码 3 表示运行异常。

## 3. 复跑离线检查

在未改动样例及基准文件的副本执行。前两条命令分别运行 46 项和 39 项测试。第三条另外验证九步回放、输入保持不变和重复运算一致性。

```powershell
python -X utf8 -B -m unittest discover -s tests
python -X utf8 -B -m unittest qa.test_quality_money qa.test_staging qa.test_large_engine qa.ops_boot
python -X utf8 -B tools/accept_phase2.py
```

另有 6 项分片下载、导出及大表证据测试，需在已具备 [Web 依赖](requirements-web.txt) 的 Python 环境中执行，不连接真实数据库。

```powershell
python -X utf8 -B -m unittest qa.test_quality_large
```

2026-12-28 在公开源码副本复验，上述 91 项离线测试与九步回放均通过。启停测试使用模拟进程。此次也核对了 Web 模块导入，未在公开副本重跑完整服务或压力测试。

## 4. 查看 Web 实现

| 想核对的功能 | 源码入口 |
| --- | --- |
| 输入检查、包裹计价、财务归属 | [读取](haishu/ingest.py) · [计价](haishu/pricing.py) · [核销](haishu/finance.py) |
| Web 上传、审核与工单流转 | [页面](haishu/web/static/index.html) · [接口](haishu/web/app.py) · [业务规则](haishu/web/service.py) |
| 大表处理和故障恢复 | [分片导入](haishu/web/large.py) · [磁盘核算](haishu/web/large_engine.py) · [备份校验](haishu/web/backup.py) |

**Web 工作台仅在原 Windows 电脑的可信运行环境验证过。** 工作台依赖 FastAPI、PostgreSQL 及特定的本机目录结构。只有依赖清单无法直接启动。普通访客可用前面的命令行演示核对金额。

已有原机受信环境时，在新解压目录使用 [离线安装脚本](tools/install_local.py) 复制运行环境。它需要源项目中完整的 `work/phase3` 和相同的依赖清单。保留旧实例，选用全新的实例名和空闲端口。以下为独立实例示例，先将占位符替换为本机可信源目录。

```powershell
python -X utf8 -B tools/install_local.py "<可信源项目根目录>"
python -X utf8 -B local_web.py start --instance review01 --port 8892 --pg-port 48492
.\work\phase3\venv\Scripts\python.exe -B tools/ops4.py review01
```

打开程序返回的本机地址及对应的登录说明。仅用模拟账号和样例单据。演示完毕后，使用相同实例名和端口停止。

```powershell
python -X utf8 -B local_web.py stop --instance review01 --port 8892 --pg-port 48492
```

不要混用默认启动器和上述自定义实例。工作台仅监听本机，飞书与 AI 拟稿均为模拟。未接入真实企业、支付或收款系统。

## 5. 公开版本范围

主分支合入了 [92 条开发记录](COMMITS.md)、[11 个阶段标签](CHANGELOG.md)、项目计划、需求底稿、程序、测试、验收报告和脱敏后的实测材料。第三轮发布标签为 `quality-r3-local`。历史报告中的本机路径已替换为占位符，旧编号可查提交对照表。运行环境、数据库、账号文件和私人学习材料未收录。

建议只使用随附样例。切勿公开 `runs/`、`work/`、本地登录说明、原始单据快照或备份。项目仅用于演练，不代表生产部署、真实回款或节省成本。
