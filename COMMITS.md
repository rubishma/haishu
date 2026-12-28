# 海枢开发提交对照

[版本概览](CHANGELOG.md) · [GitHub 提交历史](https://github.com/rubishma/haishu/commits/main/) · [返回海枢](README.md)

按原开发顺序列出 92 条记录。下表的日期、作者和提交说明来自本地 Git。最后一条只新增第四轮复测计划。公开展示页的维护提交另见主分支。

保留了原始作者标识 Haishu Local、提交时间、消息、顺序、文件名和 11 个标签。公开副本将记录中的本机目录替换成占位符，并相应重算三份证据清单。前六个开发阶段的提交编号保持不变，后续编号受文件内容或父提交变化影响。报告和旧命令中出现的本地编号请按此表转换，检出版本可直接用标签。

| 序号 | 日期 | 原编号 | 公开提交 | 原提交说明 |
| ---: | --- | --- | --- | --- |
| 1 | 2026-12-26 | `efabaeb` | [`efabaeb`](https://github.com/rubishma/haishu/commit/efabaeb695d6f6152016c470496afac2ca9a2ef2) | 保存海枢原始落地规划与交互算例基线 |
| 2 | 2026-12-26 | `9cc03f1` | [`9cc03f1`](https://github.com/rubishma/haishu/commit/9cc03f16408f1c4e1904016b90fb28d10d5e2eea) | 记录仅本地版本管理、完工后统一上传与按需使用子代理的制作要求 |
| 3 | 2026-12-26 | `1383eb3` | [`1383eb3`](https://github.com/rubishma/haishu/commit/1383eb3c3c6bfa47ee29db444e7756c904ae6a35) | 第一阶段：固定 H1001 模拟单据、九项预期与六道留出反例 |
| 4 | 2026-12-26 | `d19c084` | [`d19c084`](https://github.com/rubishma/haishu/commit/d19c084b7923085790c0e13b4f8e4373b57b111c) | 建立履约及抵扣关系模型，验证跨期余额与核销约束 |
| 5 | 2026-12-26 | `172841d` | [`172841d`](https://github.com/rubishma/haishu/commit/172841d482a5de2146e106f1356d38602a35c091) | 交付五页交互原型、需求文档、Excel 复算与本地测试源文件 |
| 6 | 2026-12-26 | `73ff9c5` | [`73ff9c5`](https://github.com/rubishma/haishu/commit/73ff9c57659f6a68d7c63239b21409fb4c3315f2) | 记录第一阶段验证范围、制作约定与未完成的人工复核 |
| 7 | 2026-12-26 | `8c877bd` | [`8c877bd`](https://github.com/rubishma/haishu/commit/8c877bd6bef3e5c7227c26d61c8fc333e7dcd9a2) | 冻结第二阶段九个金额截面和重传、补发冲突、追踪号验收条件 |
| 8 | 2026-12-27 | `d120d40` | [`d120d40`](https://github.com/rubishma/haishu/commit/d120d40838266e263827984716ec27593c4161a8) | 补充基于临时 CSV 的命令行黑盒验收及跨日换价测试 |
| 9 | 2026-12-27 | `4770f93` | [`4770f93`](https://github.com/rubishma/haishu/commit/4770f932739f95328571829694770689e3f49183) | 实现 CSV 预检、包裹计费、时点核销及冲回 |
| 10 | 2026-12-27 | `5afc465` | [`5afc465`](https://github.com/rubishma/haishu/commit/5afc46557cb130ff7bf8a814d36f63cdeadfb142) | 接通命令行、批次归档、账单重传识别和逐项核查报告 |
| 11 | 2026-12-27 | `3204b1e` | [`3204b1e`](https://github.com/rubishma/haishu/commit/3204b1e9eb975859e53acf5c00d1698cf9ace4e0) | 修正未来贷项污染、补发日期倒挂和同包缺证核销，隔离运行输出 |
| 12 | 2026-12-27 | `ea61987` | [`ea61987`](https://github.com/rubishma/haishu/commit/ea619870d3e5aa2d9a5b94180a5fc8cfac26eb2d) | 提供九步离线演练和双目录复现检查，优化桌面与手机核查单 |
| 13 | 2026-12-27 | `11a7fa5` | [`11a7fa5`](https://github.com/rubishma/haishu/commit/11a7fa5328e92d21d8b242d392380db4f7eb2763) | 归档第二阶段合成回放、43 项测试和失败修复证据，更新总计划与制作规范 |
| 14 | 2026-12-27 | `da7c05e` | [`da7c05e`](https://github.com/rubishma/haishu/commit/da7c05e0b336a4c6a6d35e18f7f35708f1be742e) | 定义第三阶段多文件、幂等、并发核销与冲回验收 |
| 15 | 2026-12-27 | `34458b2` | [`34458b2`](https://github.com/rubishma/haishu/commit/34458b2c71e6a425fdff0827e22ec1101a9d519d) | 复用第二阶段试算并建立 PostgreSQL 批次、资金及审计约束 |
| 16 | 2026-12-27 | `39dbac4` | [`39dbac4`](https://github.com/rubishma/haishu/commit/39dbac4096d80aefc61f6fc877498b0a0376a91e) | 接通本机服务和分权工作流，锁定核销余额并保护历史凭据与修订 |
| 17 | 2026-12-27 | `24e2ef1` | [`24e2ef1`](https://github.com/rubishma/haishu/commit/24e2ef1d95764bd77c9229acd5c362858a1b7e51) | 修复冲回权限触发器的 SQL 函数定界并验证空库初始化 |
| 18 | 2026-12-27 | `dcd05e2` | [`dcd05e2`](https://github.com/rubishma/haishu/commit/dcd05e2c40025367664a5dba018df139d48dceba) | 交付分角色操作台、凭据追溯、历史对照和隔离库端到端验收 |
| 19 | 2026-12-27 | `e532564` | [`e532564`](https://github.com/rubishma/haishu/commit/e5325648127aedae316c15f5843eb2c55c3aa881) | 归档第三阶段双环境验收与操作手册，更新总计划 v1.3 和制作规范 |
| 20 | 2026-12-27 | `a5bb3c0` | [`a5bb3c0`](https://github.com/rubishma/haishu/commit/a5bb3c02a185d362c0857992258c40c1438cf2d5) | 记录第四阶段本机恢复基准与中断续做边界 |
| 21 | 2026-12-27 | `e66a05e` | [`e66a05e`](https://github.com/rubishma/haishu/commit/e66a05ea46ea75dd7cedaddc64d2232b171c28ff) | 增加 v4 数据迁移、分店凭证约束、持久任务租约与发布事务检查点 |
| 22 | 2026-12-27 | `84d33eb` | [`84d33eb`](https://github.com/rubishma/haishu/commit/84d33eba229e245113b6ada9e635a6562ebf39c4) | 接入后台执行进程、任务回查与导出，增加六个进程中断演练点及离线安装 |
| 23 | 2026-12-27 | `0c33078` | [`0c33078`](https://github.com/rubishma/haishu/commit/0c330781acf34abe9ce13c28e7ee7521488f4fd1) | 实现一致性快照、独立空库原子还原与金额、原件和审计核对 |
| 24 | 2026-12-27 | `81696f6` | [`81696f6`](https://github.com/rubishma/haishu/commit/81696f61b6793f2cc9f4346ae4a905163341a398) | 加入分店运行监控、任务回查与主管重试，实测跨店隔离和双向差异 |
| 25 | 2026-12-27 | `e6f45e8` | [`e6f45e8`](https://github.com/rubishma/haishu/commit/e6f45e82da774b3ffe4d6787d97f89f079ceaa0e) | 加入旧结构迁移与回退演练，串联全流程并逐步保存原始日志 |
| 26 | 2026-12-27 | `9f3d265` | [`9f3d265`](https://github.com/rubishma/haishu/commit/9f3d26599214136bacb93d7abfb1131e9d87a079) | 检查 HTTP、数据库与执行进程状态，限制孤立进程并支持隔离端口复验 |
| 27 | 2026-12-27 | `97cb8e3` | [`97cb8e3`](https://github.com/rubishma/haishu/commit/97cb8e315ad0ead23d6dacc94739fd0213b282b8) | 归档第四阶段六点中断、跨店及独立恢复证据，更新计划 v1.4 和运维规范 |
| 28 | 2026-12-27 | `6bd60b9` | [`6bd60b9`](https://github.com/rubishma/haishu/commit/6bd60b925f91b3056a04d3b90c48b1c955c9408a) | 记录第五阶段隔离演练基准和中断续做方法 |
| 29 | 2026-12-27 | `9e53df5` | [`9e53df5`](https://github.com/rubishma/haishu/commit/9e53df53d77ffccc5d3d59d9c4914b3980b23cc7) | 独立冻结30个六类合成争议与预期，先于实现和首次评测 |
| 30 | 2026-12-27 | `95be72b` | [`95be72b`](https://github.com/rubishma/haishu/commit/95be72ba18cc1661e8405a51d524fbc2d321cd79) | 隔离第五阶段实例，加入独立事务的模拟表、回查与备份兼容 |
| 31 | 2026-12-27 | `44a122d` | [`44a122d`](https://github.com/rubishma/haishu/commit/44a122d00cdc7cffa161994405f59a911f8d104d) | 接通只读依据草稿、模板降级与工单页模拟交互，保存独立HTTP验收 |
| 32 | 2026-12-27 | `7906784` | [`7906784`](https://github.com/rubishma/haishu/commit/7906784ec1b1024c375815365cbfa60e545dfafb) | 冻结本地双路径评测器，按题落盘并防止覆盖首次输出 |
| 33 | 2026-12-27 | `403d6b9` | [`403d6b9`](https://github.com/rubishma/haishu/commit/403d6b908e397632883784dfaaa24949db4427dd) | 验证故障降级、并发回查与原行定位，串联 v3 到 v4 再到 v5 的隔离复验 |
| 34 | 2026-12-27 | `d1758bc` | [`d1758bc`](https://github.com/rubishma/haishu/commit/d1758bc7c7fe6b7bbccebde87094b82653631e86) | 提供可重复的双工单演示、离线匿名复核与浏览器回查验收 |
| 35 | 2026-12-27 | `a307c7e` | [`a307c7e`](https://github.com/rubishma/haishu/commit/a307c7ec3f198fae9f114980451451ce3f5483f2) | 归档第五阶段本机模拟验收、首次评测与恢复证据，更新计划 v1.5 和接入边界 |
| 36 | 2026-12-27 | `cba8688` | [`cba8688`](https://github.com/rubishma/haishu/commit/cba86885e1de10c681e3b45b62822356dfcf6952) | 冻结第六阶段性能口径与 v5 本地恢复点 |
| 37 | 2026-12-27 | `11c154c` | [`11c154c`](https://github.com/rubishma/haishu/commit/11c154ce1c1d782e0f140855494d11c354af4911) | 固化一万行受控账单生成、五轮冷启和十用户并发基准 |
| 38 | 2026-12-27 | `d68e495` | [`d68e495`](https://github.com/rubishma/haishu/commit/d68e4954a78fb69ad0860845c417567e4e110ea6) | 复核历史模拟账期与反向重放，记录故障讲解及演示路径 |
| 39 | 2026-12-27 | `f5158d1` | [`f5158d1`](https://github.com/rubishma/haishu/commit/f5158d114644b7a42ed6f0062a181fb01ef63b95) | 保存未优化版本 5 轮完整性能基线与查询探针 |
| 40 | 2026-12-27 | `f91a810` | [`f91a810`](https://github.com/rubishma/haishu/commit/f91a8106a74aeffa24a913360d925f8b1f5089ad) | 工单按店铺投影候选凭证，缩短锁内读取并直接编码完整预检 JSON |
| 41 | 2026-12-27 | `4022b4d` | [`4022b4d`](https://github.com/rubishma/haishu/commit/4022b4d67f18934366d710ef57e3a1b5b53df338) | 核对固定准入边界并按请求复算时延与冲突率 |
| 42 | 2026-12-27 | `6e1c7ea` | [`6e1c7ea`](https://github.com/rubishma/haishu/commit/6e1c7eac540e59a57b1314533b83b3943f936782) | 封存同输入优化复测、争抢响应与五轮指标 |
| 43 | 2026-12-27 | `fa00c19` | [`fa00c19`](https://github.com/rubishma/haishu/commit/fa00c1931b6aa301fa668095b6e46077fd3bd569) | 隔离第六阶段演示实例，工单原行引用按页定位并保留旧版启动保护 |
| 44 | 2026-12-27 | `0e42649` | [`0e42649`](https://github.com/rubishma/haishu/commit/0e42649399f11e0e066717ec98709c6819af3835) | 交付离线性能看板、万行追溯 Edge 复验与登录后合成案例演示录像 |
| 45 | 2026-12-27 | `7713160` | [`7713160`](https://github.com/rubishma/haishu/commit/77131604e234212209e6acbf80d49dd8d4350c75) | 逐行复核两套合成原账与工单，归档隔离安装后的 41 步回归结果 |
| 46 | 2026-12-27 | `2fd709e` | [`2fd709e`](https://github.com/rubishma/haishu/commit/2fd709e7c9283441fa40b995514556dfe945accf) | 按原目标记录失败、优化收益与变慢项，核验演示副本还原 |
| 47 | 2026-12-27 | `caf9d3a` | [`caf9d3a`](https://github.com/rubishma/haishu/commit/caf9d3a94623a4bd9b40f4efd3030bb634866ec6) | 更新第六阶段启动、同机部署、复测、恢复和续做入口 |
| 48 | 2026-12-27 | `d85a5c9` | [`d85a5c9`](https://github.com/rubishma/haishu/commit/d85a5c95fe668c950a4e41bb752bb41ea3c4f749) | 更新总计划 v1.6 与制作规范，区分性能复测、容量边界和授权事项 |
| 49 | 2026-12-27 | `708616a` | [`93815ee`](https://github.com/rubishma/haishu/commit/93815eeb49505e1b81662917474d83b12c617436) | 交接六阶段终验基线、独立复验顺序和证据索引，保持 v6.0 交付不变 |
| 50 | 2026-12-27 | `3794455` | [`8094076`](https://github.com/rubishma/haishu/commit/8094076fd02c7a2e09cfc0e2c74848a997b084be) | 冻结独立终验的业务反例、对账与性能判据 |
| 51 | 2026-12-27 | `4fdfa55` | [`3d85574`](https://github.com/rubishma/haishu/commit/3d85574f1ef5b83269419888e3f5903e71cde19a) | 统一贷项凭证隔离和金额解析，防止 CLI 误结清及预检异常 |
| 52 | 2026-12-27 | `334fa4c` | [`9882a9c`](https://github.com/rubishma/haishu/commit/9882a9cd22ae509038590e9c3b1146d0da3950b5) | 核对已审批包裹及价卡原件，允许失效预览在重传后安全重建 |
| 53 | 2026-12-27 | `4ece150` | [`0ef0fa5`](https://github.com/rubishma/haishu/commit/0ef0fa54c3c73b9510533dc4e90a66ae7bd90edd) | 按包裹和生效区间定位价卡，回查中断的模拟同步时验证历史版本 |
| 54 | 2026-12-27 | `41eb8eb` | [`f23115c`](https://github.com/rubishma/haishu/commit/f23115c17647fda1d45bab133cd5e63305f90978) | 独立校验集成退出码、备份内逐笔金额与性能样本分母 |
| 55 | 2026-12-27 | `2871bba` | [`4f8ac9d`](https://github.com/rubishma/haishu/commit/4f8ac9dbdb0587245aac47167d951b29ae95ca8c) | 记录独立终验逐项结论、六类缺陷、四组性能和复验入口 |
| 56 | 2026-12-27 | `eb94865` | [`8094ca1`](https://github.com/rubishma/haishu/commit/8094ca1e721d0cb883aa97e7c6f523d00d6007ca) | 冻结第二步合成容量、历史性能与恢复复测口径 |
| 57 | 2026-12-28 | `56e98a1` | [`93bd8fb`](https://github.com/rubishma/haishu/commit/93bd8fbd05de1b14d8c9ddaea4ee27e6017fea7b) | 增加磁盘索引大单核算、独立合成对照和宽表变更用例 |
| 58 | 2026-12-28 | `f0ee13c` | [`05350a5`](https://github.com/rubishma/haishu/commit/05350a55bedf9de9a922d29388c2ed169c617126) | 持久化分片续传、原子发布与恢复，缓存工作台摘要和已核验重传 |
| 59 | 2026-12-28 | `42b5203` | [`12cc4e2`](https://github.com/rubishma/haishu/commit/12cc4e25651b5c9d4a3f03660118ac65e11e7ba7) | 按规模记录真实上传、重启、回滚、原件与工单复算，补充恢复和浏览器探针 |
| 60 | 2026-12-28 | `940a579` | [`8a5b009`](https://github.com/rubishma/haishu/commit/8a5b0098a4cc8d86b0e64f740712deb942a9fd15) | 重传命中时仅保存已完成任务回执，避免再次写入整份账单 |
| 61 | 2026-12-28 | `2d9645c` | [`8f2e646`](https://github.com/rubishma/haishu/commit/8f2e646f33a36d0bade4dbea522868468346b599) | 分页展示大单工单，覆盖真实浏览器断传、重选补片和发布 |
| 62 | 2026-12-28 | `694c878` | [`2c4e7e9`](https://github.com/rubishma/haishu/commit/2c4e7e9ef663dc701f3d00a57963cf4ad62a34c6) | 增加百万行还原后 Edge 工单溯源计时探针 |
| 63 | 2026-12-28 | `5f83bfe` | [`2702585`](https://github.com/rubishma/haishu/commit/2702585c78dca07ce42393eb826bed348ca0798b) | 重复单据只入队引用，保留租约、授权复核及暂时故障重试 |
| 64 | 2026-12-28 | `1905bed` | [`3f98f8e`](https://github.com/rubishma/haishu/commit/3f98f8e0fb27b84d70ee480308317bc402e76949) | 大单工单只传当前包裹证据，保留整单原件和价卡引用 |
| 65 | 2026-12-28 | `5014529` | [`0b6caea`](https://github.com/rubishma/haishu/commit/0b6caea277eacdeda9bf7b659ef5acca61340c5e) | 记录第二步实测、失败与回退路径，交付可离线核验看板和原始指标 |
| 66 | 2026-12-28 | `d66e8ff` | [`6913f6c`](https://github.com/rubishma/haishu/commit/6913f6c6b07c41ff67e35774abffe895e4c87a18) | 冻结第一轮金额、隔离、密集异常及尾延迟的判定矩阵 |
| 67 | 2026-12-28 | `7623926` | [`a91fe41`](https://github.com/rubishma/haishu/commit/a91fe4111d2ba6bf0009de6a5dec18f4a4447426) | 记录独立跨店竞态、分级密集工单及网页整数边界测试 |
| 68 | 2026-12-28 | `ab94caf` | [`7716a54`](https://github.com/rubishma/haishu/commit/7716a54ca454744222106f78557618a3d095f66f) | 修正同值贷项去重、网页美分上限和原件缺片导出，拦截旧规则预览 |
| 69 | 2026-12-28 | `7eeb2e8` | [`56da900`](https://github.com/rubishma/haishu/commit/56da90045ab1243fc017760517505d1a0510102c) | 限定四个只读连接并逐次鉴权，按工单复用最近一批不可变大单证据 |
| 70 | 2026-12-28 | `912826a` | [`edd3f1c`](https://github.com/rubishma/haishu/commit/edd3f1c7cb2d331d84e7654fc2a01562ede84118) | 仅在新版只读详情使用摘要，保留旧库迁移与财务写入的原件核验 |
| 71 | 2026-12-28 | `7ed7e6f` | [`e436045`](https://github.com/rubishma/haishu/commit/e4360457d6bbedf8ee146cc0eaff9e34b3eeab29) | 保存首测与修复版逐请求、分级负载、故障重启、百万恢复原始记录及离线复算 |
| 72 | 2026-12-28 | `f6c5a52` | [`38f30a1`](https://github.com/rubishma/haishu/commit/38f30a1c87d55cad070a59548980940f78690bbc) | 交付首轮反例与回归报告，独立保留密集冷启动超时和 72 份归档文件 |
| 73 | 2026-12-28 | `e140f8b` | [`484fd43`](https://github.com/rubishma/haishu/commit/484fd435f3e401ed340664c03b8715401723a0f5) | 冻结第二轮工单游标、证据一致性和冷启动复验口径 |
| 74 | 2026-12-28 | `52c71de` | [`20f7d3c`](https://github.com/rubishma/haishu/commit/20f7d3c50d98031c75d6d574ccf9a0f561cdcd80) | 以独立 SQL 全字段和原批快照校验分页与包裹归属 |
| 75 | 2026-12-28 | `539ec20` | [`ab251c6`](https://github.com/rubishma/haishu/commit/ab251c64553f0950506826122b99ce76c6117701) | 限制当前店有效工单键集查询，返回全店计数与稳定游标 |
| 76 | 2026-12-28 | `36ef732` | [`7b1e541`](https://github.com/rubishma/haishu/commit/7b1e541234535d523d4017531a1883da8218de40) | 随批次事务派生可重建的单包证据，替换整批内存快照 |
| 77 | 2026-12-28 | `79c9b10` | [`51a905a`](https://github.com/rubishma/haishu/commit/51a905a0b6d5ab35573b14736a974fbf2056d037) | 工单台服务端翻页与筛选，保留返回位置并增加浏览器遍历断言 |
| 78 | 2026-12-28 | `f44166d` | [`82721dd`](https://github.com/rubishma/haishu/commit/82721dda780758a197ca1e4717393a3e0c8b63d0) | 覆盖密集列表与拆单回滚，修复窄屏认领筛选控件断行 |
| 79 | 2026-12-28 | `f932a7e` | [`11a2ae0`](https://github.com/rubishma/haishu/commit/11a2ae0b475c50dea9d5019cc34b5306891ce105) | 补充首轮同口径复算和第二轮新目录复验步骤 |
| 80 | 2026-12-28 | `d3c7250` | [`43810f1`](https://github.com/rubishma/haishu/commit/43810f147595f382999e781a7871df221b604b34) | 归档第二轮全店遍历、冷启动对照、恢复、浏览器与账本实测 |
| 81 | 2026-12-28 | `972bfa7` | [`40191d6`](https://github.com/rubishma/haishu/commit/40191d6d2dda27a32c17d06467f3eebe9995437c) | 冻结第三轮隔离启动、升级回切和账本恢复断言 |
| 82 | 2026-12-28 | `5ad27d0` | [`e423a8e`](https://github.com/rubishma/haishu/commit/e423a8e2585a83efe85ddc83494f08ed7c084a4e) | 定义专用实例实机停机、掉库、账号缺失和普通操作员体验反例 |
| 83 | 2026-12-28 | `862b032` | [`d6fbd56`](https://github.com/rubishma/haishu/commit/d6fbd561c52979815ddfb42cf21402573b3df0b6) | 补充启动器和安装器异常配置隔离测试 |
| 84 | 2026-12-28 | `6e5dcad` | [`cac2cd0`](https://github.com/rubishma/haishu/commit/cac2cd0a51f691d89117e309c95d87ff007fd91d) | 核实实例身份、端口、依赖和现有凭据，区分进程存活与服务就绪 |
| 85 | 2026-12-28 | `9c62ff0` | [`1c5aa3d`](https://github.com/rubishma/haishu/commit/1c5aa3d06068c1e8f9288fbbff3d72f69b633d24) | 登录页使用当前实例路径，列表重试成功撤销相应断线提示 |
| 86 | 2026-12-28 | `6f1d85d` | [`1d01392`](https://github.com/rubishma/haishu/commit/1d013925ad9859f90a9f2090ef77fdaf0a995760) | 就绪探针使用现有业务权限，失败时回收本次新进程，增加跨版回切断言 |
| 87 | 2026-12-28 | `99781a5` | [`c301f41`](https://github.com/rubishma/haishu/commit/c301f41e9ec113891c86ee61da068d26e3aef41b) | 从未安装归档实测端口占用、损坏配置与缺运行环境 |
| 88 | 2026-12-28 | `3d0c048` | [`06be05b`](https://github.com/rubishma/haishu/commit/06be05ba591d4d4cfa8ef4b7eab033fefbcca829) | 按真实审计列表核对双向恢复，新增全批与单工单串行采样 |
| 89 | 2026-12-28 | `ddd431d` | [`6cb257f`](https://github.com/rubishma/haishu/commit/6cb257f1cd45e4d7a8bce311c69e2455089681b1) | 启动前核对已有模拟凭据与实例一致，拒绝错误副本改写登录说明 |
| 90 | 2026-12-28 | `7150bf5` | [`221f9b7`](https://github.com/rubishma/haishu/commit/221f9b741508fe9a8e2c52baf478826f64279d5a) | 留存独立部署故障、跨版回切、财务与分页证据及离线复算入口 |
| 91 | 2026-12-28 | `40fdc88` | [`455a517`](https://github.com/rubishma/haishu/commit/455a51725008a509e345b0864797e9d8d97a77a6) | 汇总第三轮本机升级回退实测、故障恢复手册与未验证边界 |
| 92 | 2026-12-28 | `b942f43` | [`341e4f2`](https://github.com/rubishma/haishu/commit/341e4f250a90c0a9873d859ee66c4d229e9fd5f9) | 冻结第四轮双路径核对口径与归档恢复位置 |
