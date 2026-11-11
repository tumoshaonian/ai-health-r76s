# 板端接口重构实施清单

确认日期：2026-11-01。唯一工程 `android_app`，APP/TV 本轮不改业务代码。本文取代此前按看板分别设计健康汇总的建议；历史文档和验收包不覆盖。

## 已确认的业务

1. 一块家庭终端管理一个家庭，返回稳定 family_id。家庭健康档案与登录账号区分；无手机账号的成员也能有健康档案。所有家庭账号可查看全家健康数据，仅管理员可改档案、病史和权限；管理员不限人数，至少保留一个有效管理员。设备管理、阈值、采集授权及入库确认也限定管理员。
2. 成员档案支持姓名、关系、性别、年龄、生日、病史及 TV 的可选身高/体重/血型/联系方式。局部更新不覆盖其他字段。移除成员停止后续采集和访问账号，保留已保存历史，不做清库迁移。成员 ID 由板端生成。
3. GET measurements 提供完整已确认数据，按指标、时间范围和游标分页；不硬编码手机/电视卡片。保留 SDK 健康记录扩展字段、区间时间、来源和单位。未映射字段和无标准单位数据不捏造换算。
4. POST member refresh → 板端实际 SDK 历史读取 → 归属/确认授权 → 本地加密存储 → 查询。GET refresh 查询读取状态，accepted 不等于成功；断连、超时、部分失败及待确认均显式返回。相同成员/设备并发刷新合并。GET 历史本身不触发 SDK。lab 明确返回无蓝牙，不伪造刷新成功。
5. POST member reports 是唯一报告生成入口；读取成员档案、病史、已确认记录和指定时间范围，复用原 Dart 引擎。报告及建议同源并保存为不可变快照。GET member reports 列表/类型和时间筛选/最新，GET report 详情。没有数据、引擎未就绪或失败不返回假报告。旧 analysis/心率 trends/summary HTTP 路由已移除，板端管理页也调用统一报告流程。现有规则没有使用年龄、性别或病史作为判断因子，报告明确标识这个限制，不增加虚构评分。
6. 预警从原分析的真实规则触发结果产生，保存、去重、查询、已读/忽略留痕并推送事件。数据缺失不当作生理异常，不创建示例分数、疾病概率或诊断。
7. 配对码两分钟、一次性。可信板端管理界面可明确设置管理员并发出邀请；普通邀请默认普通家庭账号。远端仅管理员可发邀请；指定已有成员时只绑定身份，角色按兑换当时的档案决定，不借邀请提权。未指定成员则创建独立账号。签发人降级或归档使其待兑换邀请失效。会话绑定账号，权限每次从数据库读取，降权立即生效；客户端 claim 不能自报管理员。保留旧会话并迁移身份。
8. 保留 HTTPS/WSS、设备命令、绑定、授权、待确认、健康/版本检查；补设备命名和真实终端状态。阈值按成员保存，修改需确认，默认未配置，恢复默认不伪造医学阈值。

## 活动接口

- 家庭/身份：GET /v1/family，GET /v1/me，GET /v1/accounts（管理员）；PATCH /v1/accounts/{id}/role；配对与退出原路径。
- 档案：GET/POST /v1/members，GET/PATCH/DELETE /v1/members/{id}；PATCH /v1/members/{id}/role；GET/POST /v1/members/{id}/medical-history；PATCH/DELETE /v1/members/{id}/medical-history/{entry_id}。
- 健康数据：GET /v1/members/{id}/measurements?metric&from&to&limit&cursor；POST /v1/members/{id}/refresh；GET /v1/refreshes/{refresh_id}。
- 报告：POST/GET /v1/members/{id}/reports；GET /v1/reports/{report_id}。支持 basic/weekly/special/comparison/monthly 类型；类型是同一原规则的不同统计窗口/用途，不承诺新模型能力。
- 预警：GET /v1/alerts?member_id&status&level&limit&cursor；POST /v1/alerts/{id}/action，action=read/ignore。处理状态家庭共享，记录处理账号。
- 设置：GET/PATCH /v1/members/{id}/thresholds；POST 同路径 /reset；PATCH /v1/devices/{id} 命名。原设备查询、命令/命令结果、绑定/解绑、采集授权和待确认路径保留。
- lab /v1/lab/samples 仅调试构建。普通账号也可触发读取和报告生成，但不能更改健康档案、确认归属或授予管理员。

响应沿用 status/request_id/data/error 包装。新契约 2.0.0，成员返回 member_id 并提供 id 兼容客户端模型。客户端对接阶段统一拆包装/映射字段；本轮不创建第二套后端，不重画页面。

## 非本轮事项

手机/TV 真正对接、云端/外网访问、SMS 登录、OCR runtime、支付解锁、模型替换、跨端提醒与联系人同步不计入本轮完成项。未知硬件指标不能冒充支持。无 R76S/手表时只能给出工程和模拟器验收，不能标记真机通过。

## 验收顺序

- [x] 真实 SQLite：旧库迁移、档案、病史、多管理员/即时降权、普通成员全家只读、归档保留历史。
- [x] SDK 数据适配工程：字段保留、区间数据、未知字段、历史分页、刷新并发/失败/待确认状态。真实手表支持仍待验收。
- [x] 报告：原引擎输入、范围、不可变存档、列表/详情、错误不造报告；预警去重/处理。
- [x] 全量 core 60、Flutter 24、Android 模拟器 6 项通过；board/lab APK 构建和签名/ABI；原五个 ASR 资产不变。
- [x] 模拟器升级保留原 4 位成员/58 条数据，主程序 HTTP 53 项及原生 HTTPS/WSS 通过；lab 不宣称实际 BLE 通过。
- [x] 更新正式/调试 OpenAPI、Apifox 使用说明和交付证据，详见 FAMILY_API_HANDOFF.md。
- [ ] R76S 与实物手表连接、支持类型、回调单位、后台保活、重启/重连和长稳验收（缺硬件）。
