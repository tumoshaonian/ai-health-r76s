# 家庭健康板端 API 接口文档 2.1

路径继续使用 `/v1`。本版兼容原家庭接口，新增 8 项无屏/续期接口。正式 OpenAPI 为 `configs/board_openapi.json`，调试版为 `configs/board_lab_openapi.json`。

首次登录需要用户操作；以后 APP/TV 自动在到期前调用续期接口并原子保存新凭据，无需反复输入配对码。30 天访问期、180 天滚动续期窗口不等于永久 Token。

当前板端玉成 SDK 适配器容量为 1；逐设备状态接口已提供，多表并发仍受 SDK 限制。Wi-Fi 需要系统/设备所有者级能力，普通 APK 可明确返回不可用。

[跳转新增接口与设备字段](#headless-additions)


版本：2.1.0　｜　更新时间：2026-11-05　｜　49 项板端 HTTP 接口 + 1 项 lab 接口 + 事件 WebSocket。

## 一、公共约定

### 1. 地址与请求头

| 项目 | 值 |
| --- | --- |
| 板端地址 | `https://{board_host}:18100` |
| lab 地址 | `http://127.0.0.1:18101` |
| 路径前缀 | `/v1`，不随文档版本改为 /v2 |
| 数据格式 | UTF-8 JSON |
| 请求头 | `Content-Type: application/json` |
| 认证头 | `Authorization: Bearer {token}`；是否需要见各接口 |
| 时间格式 | ISO8601；日期字段为 YYYY-MM-DD |
| 字段兼容 | 返回字段可能因状态省略；null 与 0 不同，额外字段应兼容 |
| 示例约定 | JSON 均为结构示例，ID、Token 和配对码均非真实可用值；为便于阅读，部分响应示例省略可选字段，完整定义见返回参数表 |

### 2. 统一响应

| 字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `status` | string | 请求结果：ok 成功，error 失败 |
| `request_id` | string | 本次请求追踪 ID |
| `data` | object | 成功时的业务数据；各接口返回表展开此对象 |
| `error` | object | 失败时的错误信息对象；成功时不返回 |
| `error.code` | string | 供前端判断的业务错误代码 |

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {}
}
```

```json
{
  "status": "error",
  "request_id": "request_example",
  "error": {
    "code": "AUTH_REQUIRED"
  }
}
```

### 3. 接口目录

| 序号 | 功能 | 方法 | 路径 |
| --- | --- | --- | --- |
| 1 | [检查接口服务存活（不代表 SDK 已连接）](#api-1) | GET | `/v1/health` |
| 2 | [契约版本、数据库版本和指标目录](#api-2) | GET | `/v1/version` |
| 3 | [当前家庭及管理员数量](#api-3) | GET | `/v1/family` |
| 4 | [当前账号、对应成员和实时权限](#api-4) | GET | `/v1/me` |
| 5 | [管理员查询家庭登录账号](#api-5) | GET | `/v1/accounts` |
| 6 | [管理员修改账号角色，至少保留一名管理员](#api-6) | PATCH | `/v1/accounts/{account_id}/role` |
| 7 | [管理员签发一次性家庭配对码，默认普通成员](#api-7) | POST | `/v1/pairings` |
| 8 | [兑换配对码获取 Token；配对码两分钟、一次有效](#api-8) | POST | `/v1/pairings/claim` |
| 9 | [退出登录并撤销当前 Token](#api-9) | DELETE | `/v1/sessions/current` |
| 10 | [查询当前家庭全部有效成员](#api-10) | GET | `/v1/members` |
| 11 | [管理员添加完整家庭成员档案](#api-11) | POST | `/v1/members` |
| 12 | [获取成员完整档案](#api-12) | GET | `/v1/members/{member_id}` |
| 13 | [管理员局部更新档案，未传字段不覆盖](#api-13) | PATCH | `/v1/members/{member_id}` |
| 14 | [移出有效成员列表、停止采集和账号访问，保留历史记录](#api-14) | DELETE | `/v1/members/{member_id}` |
| 15 | [管理员设置/取消成员管理员角色，人数不限](#api-15) | PATCH | `/v1/members/{member_id}/role` |
| 16 | [查询成员病史条目（与档案摘要同源）](#api-16) | GET | `/v1/members/{member_id}/medical-history` |
| 17 | [管理员添加用户录入病史](#api-17) | POST | `/v1/members/{member_id}/medical-history` |
| 18 | [管理员修改病史条目](#api-18) | PATCH | `/v1/members/{member_id}/medical-history/{entry_id}` |
| 19 | [管理员删除病史条目](#api-19) | DELETE | `/v1/members/{member_id}/medical-history/{entry_id}` |
| 20 | [查询完整已确认健康数据和 SDK 扩展字段](#api-20) | GET | `/v1/members/{member_id}/measurements` |
| 21 | [请求板端调用玉成 SDK 刷新手表数据](#api-21) | POST | `/v1/members/{member_id}/refresh` |
| 22 | [查询 SDK 刷新结果及已保存/待确认数量](#api-22) | GET | `/v1/refreshes/{refresh_id}` |
| 23 | [板端使用原 Dart 规则生成并保存统一报告与建议](#api-23) | POST | `/v1/members/{member_id}/reports` |
| 24 | [查询报告历史或某类型最新报告](#api-24) | GET | `/v1/members/{member_id}/reports` |
| 25 | [读取固定报告快照，查询不重新分析](#api-25) | GET | `/v1/reports/{report_id}` |
| 26 | [查询报告规则产生的家庭预警和历史处理状态](#api-26) | GET | `/v1/alerts` |
| 27 | [标记预警已读/忽略，记录处理账号并同步各端](#api-27) | POST | `/v1/alerts/{alert_id}/action` |
| 28 | [查询成员已确认阈值，默认未配置](#api-28) | GET | `/v1/members/{member_id}/thresholds` |
| 29 | [管理员确认修改阈值；不接受未知单位指标](#api-29) | PATCH | `/v1/members/{member_id}/thresholds` |
| 30 | [管理员确认恢复未配置默认状态](#api-30) | POST | `/v1/members/{member_id}/thresholds/reset` |
| 31 | [管理员查询设备、成员绑定及采集授权](#api-31) | GET | `/v1/devices` |
| 32 | [查询真实终端状态、SDK 连接及设备列表](#api-32) | GET | `/v1/devices/status` |
| 33 | [管理员重命名设备，SDK 重发现不会覆盖名称](#api-33) | PATCH | `/v1/devices/{device_id}` |
| 34 | [管理员将手表绑定到家庭成员](#api-34) | POST | `/v1/devices/{device_id}/binding` |
| 35 | [管理员解绑，停止新增授权保存，保留历史](#api-35) | DELETE | `/v1/devices/{device_id}/binding` |
| 36 | [管理员明确授权/撤销新读数持续保存](#api-36) | POST | `/v1/devices/{device_id}/capture-authorization` |
| 37 | [管理员发起真实 SDK 扫描/连接/断开/同步](#api-37) | POST | `/v1/device-commands` |
| 38 | [查询设备命令执行结果（进程内最近 100 条）](#api-38) | GET | `/v1/device-commands/{command_id}` |
| 39 | [管理员查询尚未确认的 SDK 记录](#api-39) | GET | `/v1/pending-measurements` |
| 40 | [管理员明确确认记录归属并入库](#api-40) | POST | `/v1/pending-measurements/{pending_id}/confirm` |
| 41 | [游标补查变化事件，支持同路径 WSS 升级](#api-41) | GET | `/v1/events` |
| 42 | [仅 lab：提交明确标记的模拟读数，仍需确认](#api-42) | POST | `/v1/lab/samples` |

## 二、HTTP 接口

### 基础

<a id="api-1"></a>
### 1. 检查接口服务存活（不代表 SDK 已连接）

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/health` |
| 访问权限 | 无需认证 |
| 功能说明 | 检查接口服务存活（不代表 SDK 已连接） |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| — | — | — | — | 无请求参数 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.status` | string | 接口服务状态，ok_engineering 表示当前接口可响应 |
| `data.product_complete` | boolean | 是否完成正式产品验收，当前为 false |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "status": "ok_engineering",
    "product_complete": false
  }
}
```

<a id="api-2"></a>
### 2. 契约版本、数据库版本和指标目录

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/version` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 契约版本、数据库版本和指标目录 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| — | — | — | — | 无请求参数 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.contract_version` | string | HTTP 接口契约版本，当前为 2.1.0 |
| `data.database_schema_version` | integer | 数据库结构版本，当前为 2 |
| `data.terminal_id` | string | 板端终端唯一标识 |
| `data.product_complete` | boolean | 是否完成正式产品验收，当前为 false |
| `data.lab_mode` | boolean | 是否运行 lab 模拟器变体 |
| `data.measurement_metrics` | array<string> | 板端支持返回的标准指标代码目录 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "contract_version": "2.1.0",
    "database_schema_version": 2,
    "terminal_id": "terminal_example",
    "product_complete": false,
    "lab_mode": false,
    "measurement_metrics": [
      "heart_rate",
      "blood_oxygen",
      "steps"
    ]
  }
}
```

### 家庭

<a id="api-3"></a>
### 3. 当前家庭及管理员数量

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/family` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 当前家庭及管理员数量 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| — | — | — | — | 无请求参数 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.terminal_id` | string | 板端终端唯一标识 |
| `data.member_count` | integer | 当前未归档的家庭成员数 |
| `data.administrator_count` | integer | 当前有效管理员数量 |
| `data.ordinary_member_can_view` | string | 普通成员读取范围，whole_family 表示全家 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "family_id": "terminal_example",
    "terminal_id": "terminal_example",
    "member_count": 1,
    "administrator_count": 1,
    "ordinary_member_can_view": "whole_family"
  }
}
```

<a id="api-4"></a>
### 4. 当前账号、对应成员和实时权限

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/me` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 当前账号、对应成员和实时权限 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| — | — | — | — | 无请求参数 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.account_id` | string | 登录账号 ID，与健康档案 ID 区分 |
| `data.member_id` | string &#124; null | 健康档案所属的家庭成员 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.active` | boolean | 账号是否仍有效 |
| `data.permissions` | object | 当前账号权限集合 |
| `data.permissions.read_family_health` | boolean | 是否允许查看全家健康数据 |
| `data.permissions.manage_family` | boolean | 是否允许管理家庭档案及权限 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "account_id": "account_example",
    "member_id": "member_example",
    "family_id": "terminal_example",
    "role": "member",
    "active": true,
    "permissions": {
      "read_family_health": true,
      "manage_family": false
    }
  }
}
```

<a id="api-5"></a>
### 5. 管理员查询家庭登录账号

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/accounts` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员查询家庭登录账号 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| — | — | — | — | 无请求参数 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.items` | array<Identity> | 本页业务记录数组，空数组表示没有记录 |
| `data.items[].account_id` | string | 登录账号 ID，与健康档案 ID 区分 |
| `data.items[].member_id` | string &#124; null | 健康档案所属的家庭成员 ID |
| `data.items[].family_id` | string | 当前终端管理的家庭 ID |
| `data.items[].role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.items[].active` | boolean | 账号是否仍有效 |
| `data.items[].permissions` | object | 当前账号权限集合 |
| `data.items[].permissions.read_family_health` | boolean | 是否允许查看全家健康数据 |
| `data.items[].permissions.manage_family` | boolean | 是否允许管理家庭档案及权限 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "items": [
      {
        "account_id": "account_example",
        "member_id": "member_example",
        "family_id": "terminal_example",
        "role": "member",
        "active": true,
        "permissions": {
          "read_family_health": true,
          "manage_family": false
        }
      }
    ]
  }
}
```

<a id="api-6"></a>
### 6. 管理员修改账号角色，至少保留一名管理员

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `PATCH` |
| 请求路径 | `/v1/accounts/{account_id}/role` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员修改账号角色，至少保留一名管理员 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `account_id` | Path | string | 是 | 登录账号 ID，与健康档案 ID 区分 | — |
| `role` | Body | string | 是 | 账号或档案角色：admin 管理员，member 普通成员 | 可选：["admin", "member"] |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "role": "member"
}
```

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.account_id` | string | 登录账号 ID，与健康档案 ID 区分 |
| `data.member_id` | string &#124; null | 健康档案所属的家庭成员 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.active` | boolean | 账号是否仍有效 |
| `data.permissions` | object | 当前账号权限集合 |
| `data.permissions.read_family_health` | boolean | 是否允许查看全家健康数据 |
| `data.permissions.manage_family` | boolean | 是否允许管理家庭档案及权限 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "account_id": "account_example",
    "member_id": "member_example",
    "family_id": "terminal_example",
    "role": "member",
    "active": true,
    "permissions": {
      "read_family_health": true,
      "manage_family": false
    }
  }
}
```

### 认证

<a id="api-7"></a>
### 7. 管理员签发一次性家庭配对码，默认普通成员

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/pairings` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 配对码两分钟、一次有效，新码替换旧码。指定 member_id 时使用该档案兑换当时的角色；不指定时创建独立账号。签发管理员被降级/归档后，待兑换码失效。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `role` | Body | string | 否 | 账号或档案角色：admin 管理员，member 普通成员 | 可选：["member", "admin"]；默认："member" |
| `member_id` | Body | string | 否 | 健康档案所属的家庭成员 ID | — |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "member_id": "member_example"
}
```

**返回参数（HTTP 201）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.code` | string | 机器可读的错误或触发原因代码 |
| `data.expires_at` | string | 配对码到期时间，ISO8601 |
| `data.terminal_id` | string | 板端终端唯一标识 |
| `data.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.member_id` | string &#124; null | 健康档案所属的家庭成员 ID |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "code": "12345678",
    "expires_at": "2026-11-02T08:00:00Z",
    "terminal_id": "terminal_example",
    "role": "member",
    "member_id": "member_example"
  }
}
```

<a id="api-8"></a>
### 8. 兑换配对码获取 Token；配对码两分钟、一次有效

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/pairings/claim` |
| 访问权限 | 无需认证 |
| 功能说明 | code 为八位数字字符串，保留前导零。返回的 Token 有效期 30 天。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `code` | Body | string | 是 | 板端显示的八位配对码，作为字符串传入并保留前导零 | 正则："^[0-9]{8}$" |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "code": "12345678"
}
```

**返回参数（HTTP 201）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.token` | string | 兑换配对码后得到的访问令牌，放入 Authorization 请求头 |
| `data.expires_at` | string | 访问令牌到期时间，签发后 30 天 |
| `data.refresh_token` | string | 当前客户端专用的续期凭据，安全保存 |
| `data.refresh_expires_at` | string | 续期凭据到期时间，成功轮换后滚动 180 天 |
| `data.terminal_id` | string | 板端终端唯一标识 |
| `data.identity` | Identity | 兑换配对码后得到的账号身份与当前权限 |
| `data.identity.account_id` | string | 登录账号 ID，与健康档案 ID 区分 |
| `data.identity.member_id` | string &#124; null | 健康档案所属的家庭成员 ID |
| `data.identity.family_id` | string | 当前终端管理的家庭 ID |
| `data.identity.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.identity.active` | boolean | 账号是否仍有效 |
| `data.identity.permissions` | object | 当前账号权限集合 |
| `data.identity.permissions.read_family_health` | boolean | 是否允许查看全家健康数据 |
| `data.identity.permissions.manage_family` | boolean | 是否允许管理家庭档案及权限 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "token": "example_token_not_valid",
    "expires_at": "2026-12-05T08:00:00Z",
    "refresh_token": "example_refresh_not_valid",
    "refresh_expires_at": "2027-05-04T08:00:00Z",
    "terminal_id": "terminal_example",
    "identity": {
      "account_id": "account_example",
      "member_id": "member_example",
      "family_id": "terminal_example",
      "role": "member",
      "active": true,
      "permissions": {
        "read_family_health": true,
        "manage_family": false
      }
    }
  }
}
```

<a id="api-9"></a>
### 9. 退出登录并撤销当前 Token

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `DELETE` |
| 请求路径 | `/v1/sessions/current` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 退出登录并撤销当前 Token |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| — | — | — | — | 无请求参数 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data` | object | 空业务结果，固定为 {} |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {}
}
```

### 成员

<a id="api-10"></a>
### 10. 查询当前家庭全部有效成员

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/members` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 查询当前家庭全部有效成员 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| — | — | — | — | 无请求参数 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.items` | array<Member> | 本页业务记录数组，空数组表示没有记录 |
| `data.items[].name` | string | 家庭成员姓名 |
| `data.items[].relation` | string &#124; null | 该成员在家庭中的关系，例如父亲、母亲 |
| `data.items[].gender` | string &#124; null | 成员性别，当前为字符串 |
| `data.items[].age` | integer &#124; null | 成员年龄，单位为周岁 |
| `data.items[].birth_date` | string &#124; null | 成员出生日期，格式 YYYY-MM-DD |
| `data.items[].medical_history` | string &#124; null | 该成员所有病史条目生成的文字摘要 |
| `data.items[].height_cm` | number &#124; null | 身高，单位厘米 |
| `data.items[].weight_kg` | number &#124; null | 体重，单位千克 |
| `data.items[].blood_type` | string &#124; null | 血型 |
| `data.items[].phone` | string &#124; null | 联系电话 |
| `data.items[].wechat` | string &#124; null | 微信联系方式 |
| `data.items[].email` | string &#124; null | 电子邮箱 |
| `data.items[].id` | string | 成员 ID 的兼容别名，与 member_id 相同 |
| `data.items[].member_id` | string | 健康档案所属的家庭成员 ID |
| `data.items[].family_id` | string | 当前终端管理的家庭 ID |
| `data.items[].role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.items[].has_device` | boolean | 是否存在当前绑定的手表 |
| `data.items[].updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "items": [
      {
        "member_id": "member_example",
        "id": "member_example",
        "family_id": "terminal_example",
        "name": "示例成员",
        "relation": "父亲",
        "gender": "男",
        "age": 65,
        "medical_history": null,
        "role": "member",
        "has_device": false
      }
    ]
  }
}
```

<a id="api-11"></a>
### 11. 管理员添加完整家庭成员档案

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/members` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员添加完整家庭成员档案 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `name` | Body | string | 是 | 家庭成员姓名 | 最短字符数：1；最长字符数：64 |
| `relation` | Body | string &#124; null | 否 | 该成员在家庭中的关系，例如父亲、母亲 | 最长字符数：256；可传 null |
| `gender` | Body | string &#124; null | 否 | 成员性别，当前为字符串 | 最长字符数：256；可传 null |
| `age` | Body | integer &#124; null | 否 | 成员年龄，单位为周岁 | 最小：0；最大：130；可传 null |
| `birth_date` | Body | string &#124; null | 否 | 成员出生日期，格式 YYYY-MM-DD | 格式："date"；可传 null |
| `medical_history` | Body | string &#124; null | 否 | 成员病史文字摘要；报告中为生成时的病史条目快照 | 最长字符数：8000；可传 null |
| `height_cm` | Body | number &#124; null | 否 | 身高，单位厘米 | 最小：0；最大：300；可传 null |
| `weight_kg` | Body | number &#124; null | 否 | 体重，单位千克 | 最小：0；最大：1000；可传 null |
| `blood_type` | Body | string &#124; null | 否 | 血型 | 可传 null |
| `phone` | Body | string &#124; null | 否 | 联系电话 | 可传 null |
| `wechat` | Body | string &#124; null | 否 | 微信联系方式 | 可传 null |
| `email` | Body | string &#124; null | 否 | 电子邮箱 | 可传 null |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "name": "示例成员",
  "relation": "父亲",
  "gender": "男",
  "age": 65,
  "medical_history": "用户录入的病史摘要"
}
```

**返回参数（HTTP 201）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.name` | string | 家庭成员姓名 |
| `data.relation` | string &#124; null | 该成员在家庭中的关系，例如父亲、母亲 |
| `data.gender` | string &#124; null | 成员性别，当前为字符串 |
| `data.age` | integer &#124; null | 成员年龄，单位为周岁 |
| `data.birth_date` | string &#124; null | 成员出生日期，格式 YYYY-MM-DD |
| `data.medical_history` | string &#124; null | 该成员所有病史条目生成的文字摘要 |
| `data.height_cm` | number &#124; null | 身高，单位厘米 |
| `data.weight_kg` | number &#124; null | 体重，单位千克 |
| `data.blood_type` | string &#124; null | 血型 |
| `data.phone` | string &#124; null | 联系电话 |
| `data.wechat` | string &#124; null | 微信联系方式 |
| `data.email` | string &#124; null | 电子邮箱 |
| `data.id` | string | 成员 ID 的兼容别名，与 member_id 相同 |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.has_device` | boolean | 是否存在当前绑定的手表 |
| `data.updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "member_id": "member_example",
    "id": "member_example",
    "family_id": "terminal_example",
    "name": "示例成员",
    "relation": "父亲",
    "gender": "男",
    "age": 65,
    "medical_history": null,
    "role": "member",
    "has_device": false
  }
}
```

<a id="api-12"></a>
### 12. 获取成员完整档案

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/members/{member_id}` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 获取成员完整档案 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.name` | string | 家庭成员姓名 |
| `data.relation` | string &#124; null | 该成员在家庭中的关系，例如父亲、母亲 |
| `data.gender` | string &#124; null | 成员性别，当前为字符串 |
| `data.age` | integer &#124; null | 成员年龄，单位为周岁 |
| `data.birth_date` | string &#124; null | 成员出生日期，格式 YYYY-MM-DD |
| `data.medical_history` | string &#124; null | 该成员所有病史条目生成的文字摘要 |
| `data.height_cm` | number &#124; null | 身高，单位厘米 |
| `data.weight_kg` | number &#124; null | 体重，单位千克 |
| `data.blood_type` | string &#124; null | 血型 |
| `data.phone` | string &#124; null | 联系电话 |
| `data.wechat` | string &#124; null | 微信联系方式 |
| `data.email` | string &#124; null | 电子邮箱 |
| `data.id` | string | 成员 ID 的兼容别名，与 member_id 相同 |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.has_device` | boolean | 是否存在当前绑定的手表 |
| `data.updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "member_id": "member_example",
    "id": "member_example",
    "family_id": "terminal_example",
    "name": "示例成员",
    "relation": "父亲",
    "gender": "男",
    "age": 65,
    "medical_history": null,
    "role": "member",
    "has_device": false
  }
}
```

<a id="api-13"></a>
### 13. 管理员局部更新档案，未传字段不覆盖

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `PATCH` |
| 请求路径 | `/v1/members/{member_id}` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 仅更新请求中存在的字段；可选字段可为 null。已有非空 birth_date 时，age 按生日计算。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `name` | Body | string | 否 | 家庭成员姓名 | 最短字符数：1；最长字符数：64 |
| `relation` | Body | string &#124; null | 否 | 该成员在家庭中的关系，例如父亲、母亲 | 最长字符数：256；可传 null |
| `gender` | Body | string &#124; null | 否 | 成员性别，当前为字符串 | 最长字符数：256；可传 null |
| `age` | Body | integer &#124; null | 否 | 成员年龄，单位为周岁 | 最小：0；最大：130；可传 null |
| `birth_date` | Body | string &#124; null | 否 | 成员出生日期，格式 YYYY-MM-DD | 格式："date"；可传 null |
| `medical_history` | Body | string &#124; null | 否 | 成员病史文字摘要；报告中为生成时的病史条目快照 | 最长字符数：8000；可传 null |
| `height_cm` | Body | number &#124; null | 否 | 身高，单位厘米 | 最小：0；最大：300；可传 null |
| `weight_kg` | Body | number &#124; null | 否 | 体重，单位千克 | 最小：0；最大：1000；可传 null |
| `blood_type` | Body | string &#124; null | 否 | 血型 | 可传 null |
| `phone` | Body | string &#124; null | 否 | 联系电话 | 可传 null |
| `wechat` | Body | string &#124; null | 否 | 微信联系方式 | 可传 null |
| `email` | Body | string &#124; null | 否 | 电子邮箱 | 可传 null |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "name": "修改后的姓名",
  "age": 66
}
```

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.name` | string | 家庭成员姓名 |
| `data.relation` | string &#124; null | 该成员在家庭中的关系，例如父亲、母亲 |
| `data.gender` | string &#124; null | 成员性别，当前为字符串 |
| `data.age` | integer &#124; null | 成员年龄，单位为周岁 |
| `data.birth_date` | string &#124; null | 成员出生日期，格式 YYYY-MM-DD |
| `data.medical_history` | string &#124; null | 该成员所有病史条目生成的文字摘要 |
| `data.height_cm` | number &#124; null | 身高，单位厘米 |
| `data.weight_kg` | number &#124; null | 体重，单位千克 |
| `data.blood_type` | string &#124; null | 血型 |
| `data.phone` | string &#124; null | 联系电话 |
| `data.wechat` | string &#124; null | 微信联系方式 |
| `data.email` | string &#124; null | 电子邮箱 |
| `data.id` | string | 成员 ID 的兼容别名，与 member_id 相同 |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.has_device` | boolean | 是否存在当前绑定的手表 |
| `data.updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "member_id": "member_example",
    "id": "member_example",
    "family_id": "terminal_example",
    "name": "示例成员",
    "relation": "父亲",
    "gender": "男",
    "age": 65,
    "medical_history": null,
    "role": "member",
    "has_device": false
  }
}
```

<a id="api-14"></a>
### 14. 移出有效成员列表、停止采集和账号访问，保留历史记录

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `DELETE` |
| 请求路径 | `/v1/members/{member_id}` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 归档成员、停止其绑定/采集授权并禁用关联账号；保留底层历史数据，归档后的常规查询不可用。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data` | object | 空业务结果，固定为 {} |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {}
}
```

<a id="api-15"></a>
### 15. 管理员设置/取消成员管理员角色，人数不限

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `PATCH` |
| 请求路径 | `/v1/members/{member_id}/role` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员设置/取消成员管理员角色，人数不限 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `role` | Body | string | 是 | 账号或档案角色：admin 管理员，member 普通成员 | 可选：["admin", "member"] |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "role": "admin"
}
```

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.name` | string | 家庭成员姓名 |
| `data.relation` | string &#124; null | 该成员在家庭中的关系，例如父亲、母亲 |
| `data.gender` | string &#124; null | 成员性别，当前为字符串 |
| `data.age` | integer &#124; null | 成员年龄，单位为周岁 |
| `data.birth_date` | string &#124; null | 成员出生日期，格式 YYYY-MM-DD |
| `data.medical_history` | string &#124; null | 该成员所有病史条目生成的文字摘要 |
| `data.height_cm` | number &#124; null | 身高，单位厘米 |
| `data.weight_kg` | number &#124; null | 体重，单位千克 |
| `data.blood_type` | string &#124; null | 血型 |
| `data.phone` | string &#124; null | 联系电话 |
| `data.wechat` | string &#124; null | 微信联系方式 |
| `data.email` | string &#124; null | 电子邮箱 |
| `data.id` | string | 成员 ID 的兼容别名，与 member_id 相同 |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.has_device` | boolean | 是否存在当前绑定的手表 |
| `data.updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "member_id": "member_example",
    "id": "member_example",
    "family_id": "terminal_example",
    "name": "示例成员",
    "relation": "父亲",
    "gender": "男",
    "age": 65,
    "medical_history": null,
    "role": "member",
    "has_device": false
  }
}
```

<a id="api-16"></a>
### 16. 查询成员病史条目（与档案摘要同源）

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/members/{member_id}/medical-history` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 查询成员病史条目（与档案摘要同源） |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.items` | array<HistoryEntry> | 本页业务记录数组，空数组表示没有记录 |
| `data.items[].id` | string | 病史条目唯一 ID |
| `data.items[].member_id` | string | 健康档案所属的家庭成员 ID |
| `data.items[].name` | string | 用户填写的病史名称 |
| `data.items[].category` | string &#124; null | 用户录入的病史分类字符串 |
| `data.items[].diagnosed_at` | string &#124; null | 用户录入的确诊日期，格式 YYYY-MM-DD |
| `data.items[].note` | string &#124; null | 用户填写的病史备注 |
| `data.items[].source` | string | 病史来源，user_entered 为手动条目，user_entered_summary 为摘要条目 |
| `data.items[].summary_text` | string | 用户填写的病史摘要原文，仅摘要条目可能包含 |
| `data.items[].updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "items": [
      {
        "id": "history_example",
        "member_id": "member_example",
        "name": "用户录入的病史",
        "category": null,
        "diagnosed_at": null,
        "note": null,
        "source": "user_entered",
        "summary_text": "example",
        "updated_at": "2026-11-02T08:00:00Z"
      }
    ]
  }
}
```

<a id="api-17"></a>
### 17. 管理员添加用户录入病史

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/members/{member_id}/medical-history` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员添加用户录入病史 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `name` | Body | string | 是 | 用户填写的病史名称 | 最长字符数：256 |
| `category` | Body | string &#124; null | 否 | 用户录入的病史分类字符串 | 最长字符数：256；可传 null |
| `diagnosed_at` | Body | string &#124; null | 否 | 用户录入的确诊日期，格式 YYYY-MM-DD | 格式："date"；可传 null |
| `note` | Body | string &#124; null | 否 | 用户填写的病史备注 | 最长字符数：4000；可传 null |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "name": "用户录入的病史",
  "category": "chronic",
  "diagnosed_at": "2020-01-01",
  "note": "用户填写的备注"
}
```

**返回参数（HTTP 201）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.id` | string | 病史条目唯一 ID |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.name` | string | 用户填写的病史名称 |
| `data.category` | string &#124; null | 用户录入的病史分类字符串 |
| `data.diagnosed_at` | string &#124; null | 用户录入的确诊日期，格式 YYYY-MM-DD |
| `data.note` | string &#124; null | 用户填写的病史备注 |
| `data.source` | string | 病史来源，user_entered 为手动条目，user_entered_summary 为摘要条目 |
| `data.summary_text` | string | 用户填写的病史摘要原文，仅摘要条目可能包含 |
| `data.updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "id": "history_example",
    "member_id": "member_example",
    "name": "用户录入的病史",
    "category": null,
    "diagnosed_at": null,
    "note": null,
    "source": "user_entered",
    "summary_text": "example",
    "updated_at": "2026-11-02T08:00:00Z"
  }
}
```

<a id="api-18"></a>
### 18. 管理员修改病史条目

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `PATCH` |
| 请求路径 | `/v1/members/{member_id}/medical-history/{entry_id}` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员修改病史条目 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `entry_id` | Path | string | 是 | 病史条目 ID，取自病史列表的 id | — |
| `name` | Body | string | 否 | 用户填写的病史名称 | 最长字符数：256 |
| `category` | Body | string &#124; null | 否 | 用户录入的病史分类字符串 | 最长字符数：256；可传 null |
| `diagnosed_at` | Body | string &#124; null | 否 | 用户录入的确诊日期，格式 YYYY-MM-DD | 格式："date"；可传 null |
| `note` | Body | string &#124; null | 否 | 用户填写的病史备注 | 最长字符数：4000；可传 null |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "note": "修改后的备注"
}
```

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.id` | string | 病史条目唯一 ID |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.name` | string | 用户填写的病史名称 |
| `data.category` | string &#124; null | 用户录入的病史分类字符串 |
| `data.diagnosed_at` | string &#124; null | 用户录入的确诊日期，格式 YYYY-MM-DD |
| `data.note` | string &#124; null | 用户填写的病史备注 |
| `data.source` | string | 病史来源，user_entered 为手动条目，user_entered_summary 为摘要条目 |
| `data.summary_text` | string | 用户填写的病史摘要原文，仅摘要条目可能包含 |
| `data.updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "id": "history_example",
    "member_id": "member_example",
    "name": "用户录入的病史",
    "category": null,
    "diagnosed_at": null,
    "note": null,
    "source": "user_entered",
    "summary_text": "example",
    "updated_at": "2026-11-02T08:00:00Z"
  }
}
```

<a id="api-19"></a>
### 19. 管理员删除病史条目

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `DELETE` |
| 请求路径 | `/v1/members/{member_id}/medical-history/{entry_id}` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员删除病史条目 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `entry_id` | Path | string | 是 | 病史条目 ID，取自病史列表的 id | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data` | object | 空业务结果，固定为 {} |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {}
}
```

### 健康数据

<a id="api-20"></a>
### 20. 查询完整已确认健康数据和 SDK 扩展字段

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/members/{member_id}/measurements` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 查询已确认的本地健康记录。from/to 包含边界；首次不传 cursor，后续原样传 next_cursor。SDK 扩展保存在 sdk_payload/sdk_payloads，未映射记录 value=null。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `limit` | Query | integer | 否 | 本次返回条数上限 | 默认：100；最小：1；最大：200 |
| `cursor` | Query | string | 否 | 上次响应的 next_cursor；第一次查询不传 | — |
| `metric` | Query | string | 否 | 健康指标代码，见指标字典 | 可选：["heart_rate", "steps", "distance", "calories", "deep_sleep_seconds", "light_sleep_seconds", "rem_sleep_seconds", "systolic_blood_pressure", "diastolic_blood_pressure", "blood_oxygen", "respiration_rate", "hrv", "blood_glucose_vendor", "temperature_integer", "temperature_fraction", "sdk_record"] |
| `from` | Query | string | 否 | 时间范围起点，ISO8601，包含该时刻 | 格式："date-time" |
| `to` | Query | string | 否 | 时间范围终点，ISO8601，包含该时刻 | 格式："date-time" |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.items` | array<Measurement> | 本页业务记录数组，空数组表示没有记录 |
| `data.items[].record_id` | string | 健康测量记录 ID；事件对象中为发生变化的资源 ID |
| `data.items[].member_id` | string | 健康档案所属的家庭成员 ID |
| `data.items[].device_id` | string | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.items[].metric` | string | 健康指标代码，见指标字典 |
| `data.items[].value` | number &#124; null | 指标数值；未映射的原始记录为 null |
| `data.items[].unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.items[].measured_at` | string | 测量时间，需结合 time_source 判断是否来自手表 |
| `data.items[].received_at` | string | 板端接收并保存该记录的时间 |
| `data.items[].period_start` | string | 区间类记录开始时间，仅开始与结束不同的记录返回 |
| `data.items[].source` | string | 数据来源：yucheng_sdk 实际 SDK，lab_test_input 模拟输入 |
| `data.items[].simulated` | boolean | 是否为模拟数据或模拟采集器 |
| `data.items[].confirmed` | boolean | 是否明确确认；在授权接口中表示授予或撤销授权 |
| `data.items[].record_kind` | string | 记录类型：measurement 标准指标，sdk_record 未映射原始记录 |
| `data.items[].source_kind` | string | 产生此记录的 SDK 回调类型 |
| `data.items[].sdk_payload` | object | 该记录最近一次保留的 SDK 原始扩展对象 |
| `data.items[].sdk_payload.<vendor_field>` | 任意 JSON 类型 | 厂家原始字段；其名称、类型和含义由对应手表 SDK 决定 |
| `data.items[].sdk_payloads` | object | 按 SDK 回调类型保存的完整扩展对象集合 |
| `data.items[].sdk_payloads.<callback>` | object | 动态 SDK 回调类型键，例如 heart；内部保留厂家原始字段 |
| `data.items[].time_source` | string | 时间来源，device 为设备时间，received_at 为接收时间 |
| `data.items[].source_record_id` | string | SDK 或模拟来源的原始记录标识，用于去重 |
| `data.items[].quality` | string | 数据质量：valid 可用标准值，timestamp_unverified 时间未核实，unmapped_sdk_record 未映射 |
| `data.items[].version` | integer | 对象版本号，具体用于记录版本或阈值并发控制 |
| `data.items[].ownership_source` | string | 归属依据：binding_at_measurement_time 测量时绑定，user_confirmed_assignment 用户确认归属 |
| `data.next_cursor` | string &#124; null | 下一页游标；null 表示已经到末页 |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.data_source` | string | 查询数据来源，local_confirmed_history 表示板端已确认的本地历史记录 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "items": [
      {
        "record_id": "record_example",
        "member_id": "member_example",
        "device_id": "AA:BB:CC:DD:EE:FF",
        "metric": "heart_rate",
        "value": 72,
        "unit": "bpm",
        "measured_at": "2026-11-02T08:00:00Z",
        "source": "yucheng_sdk",
        "simulated": false,
        "confirmed": true,
        "quality": "valid"
      }
    ],
    "next_cursor": null,
    "member_id": "member_example",
    "family_id": "terminal_example",
    "data_source": "local_confirmed_history"
  }
}
```

<a id="api-21"></a>
### 21. 请求板端调用玉成 SDK 刷新手表数据

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/members/{member_id}/refresh` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 触发板端 SDK 异步读取。202 不代表入库完成；相同成员/设备进行中的刷新合并。无设备或多设备未指定时返回 409。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `device_id` | Body | string | 否 | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 | — |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{}
```

**返回参数（HTTP 202）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.refresh_id` | string | 一次 SDK 刷新任务的 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.device_id` | string | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.command_id` | string | 底层设备命令 ID |
| `data.status` | string | 刷新状态：accepted 已受理、running 读取中、requires_confirmation 待确认、succeeded 完成、failed 失败 |
| `data.created_at` | string | 创建时间，ISO8601 |
| `data.finished_at` | string | 任务最终结束时间，未结束时可不返回 |
| `data.saved_count` | integer | 任务启动后该成员指定设备已保存记录数的增量，重复读取去重后可为 0 |
| `data.pending_count` | integer | 该设备当前仍待确认的记录数 |
| `data.error_code` | string &#124; null | 任务失败原因代码；查询本身成功不代表任务成功 |
| `data.failed_history_types` | array<string> | 读取失败的 SDK 历史数据类型数组 |
| `data.source` | string | 任务来源，board_sdk 表示板端 SDK |
| `data.read_finished_at` | string | SDK 已读完的时间，不代表待确认数据已经入库 |
| `data.baseline_count` | integer | 刷新任务开始时该成员指定设备已保存记录总数；趋势触发项中为历史基线样本数 |
| `data.confirmation_sources` | array<object> | 此次刷新记录的待确认来源引用，仅进入待确认状态后可能返回 |
| `data.confirmation_sources[].pending_id` | string | 待确认数据的 ID |
| `data.confirmation_sources[].metric` | string | 健康指标代码，见指标字典 |
| `data.confirmation_sources[].source_record_id` | string | SDK 或模拟来源的原始记录标识，用于去重 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "refresh_id": "refresh_example",
    "member_id": "member_example",
    "device_id": "AA:BB:CC:DD:EE:FF",
    "command_id": "command_example",
    "status": "accepted",
    "saved_count": 0,
    "pending_count": 0,
    "source": "board_sdk"
  }
}
```

<a id="api-22"></a>
### 22. 查询 SDK 刷新结果及已保存/待确认数量

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/refreshes/{refresh_id}` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | status 为 accepted/running/requires_confirmation/succeeded/failed。read_finished_at 为读取完成时间，finished_at 为最终完成时间。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `refresh_id` | Path | string | 是 | 一次 SDK 刷新任务的 ID | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.refresh_id` | string | 一次 SDK 刷新任务的 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.device_id` | string | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.command_id` | string | 底层设备命令 ID |
| `data.status` | string | 刷新状态：accepted 已受理、running 读取中、requires_confirmation 待确认、succeeded 完成、failed 失败 |
| `data.created_at` | string | 创建时间，ISO8601 |
| `data.finished_at` | string | 任务最终结束时间，未结束时可不返回 |
| `data.saved_count` | integer | 任务启动后该成员指定设备已保存记录数的增量，重复读取去重后可为 0 |
| `data.pending_count` | integer | 该设备当前仍待确认的记录数 |
| `data.error_code` | string &#124; null | 任务失败原因代码；查询本身成功不代表任务成功 |
| `data.failed_history_types` | array<string> | 读取失败的 SDK 历史数据类型数组 |
| `data.source` | string | 任务来源，board_sdk 表示板端 SDK |
| `data.read_finished_at` | string | SDK 已读完的时间，不代表待确认数据已经入库 |
| `data.baseline_count` | integer | 刷新任务开始时该成员指定设备已保存记录总数；趋势触发项中为历史基线样本数 |
| `data.confirmation_sources` | array<object> | 此次刷新记录的待确认来源引用，仅进入待确认状态后可能返回 |
| `data.confirmation_sources[].pending_id` | string | 待确认数据的 ID |
| `data.confirmation_sources[].metric` | string | 健康指标代码，见指标字典 |
| `data.confirmation_sources[].source_record_id` | string | SDK 或模拟来源的原始记录标识，用于去重 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "refresh_id": "refresh_example",
    "member_id": "member_example",
    "device_id": "AA:BB:CC:DD:EE:FF",
    "command_id": "command_example",
    "status": "accepted",
    "saved_count": 0,
    "pending_count": 0,
    "source": "board_sdk"
  }
}
```

### 报告

<a id="api-23"></a>
### 23. 板端使用原 Dart 规则生成并保存统一报告与建议

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/members/{member_id}/reports` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 生成并保存报告与建议，成功返回 201。默认 type=weekly；monthly 默认最近 30 天，其他类型默认最近 7 天。from/to 为输入记录时间范围，最多 366 天、10000 条已确认记录。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `type` | Body | string | 否 | 报告类别：basic 基础、weekly 周期、special 专项标记、comparison 对比标记、monthly 月度；共用当前规则 | 可选：["basic", "weekly", "special", "comparison", "monthly"]；默认："weekly" |
| `from` | Body | string | 否 | 时间范围起点，ISO8601，包含该时刻 | 格式："date-time" |
| `to` | Body | string | 否 | 时间范围终点，ISO8601，包含该时刻 | 格式："date-time" |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "type": "weekly"
}
```

**返回参数（HTTP 201）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.report_id` | string | 已保存的健康报告 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.type` | string | 报告类别：basic 基础、weekly 周期、special 专项标记、comparison 对比标记、monthly 月度；共用当前规则 |
| `data.status` | string | 报告生成状态，保存成功为 complete |
| `data.generated_at` | string | 报告或分析生成时间，ISO8601 |
| `data.generated_by` | string | 触发报告生成的账号或可信本地操作标识 |
| `data.from` | string | 本报告输入测量记录的范围起点，ISO8601 |
| `data.to` | string | 本报告输入测量记录的范围终点，ISO8601 |
| `data.snapshot_sha256` | string | 报告输入快照的 SHA-256 摘要 |
| `data.profile` | Member | 报告生成时的成员档案快照 |
| `data.profile.name` | string | 家庭成员姓名 |
| `data.profile.relation` | string &#124; null | 该成员在家庭中的关系，例如父亲、母亲 |
| `data.profile.gender` | string &#124; null | 成员性别，当前为字符串 |
| `data.profile.age` | integer &#124; null | 成员年龄，单位为周岁 |
| `data.profile.birth_date` | string &#124; null | 成员出生日期，格式 YYYY-MM-DD |
| `data.profile.medical_history` | string &#124; null | 该成员所有病史条目生成的文字摘要 |
| `data.profile.height_cm` | number &#124; null | 身高，单位厘米 |
| `data.profile.weight_kg` | number &#124; null | 体重，单位千克 |
| `data.profile.blood_type` | string &#124; null | 血型 |
| `data.profile.phone` | string &#124; null | 联系电话 |
| `data.profile.wechat` | string &#124; null | 微信联系方式 |
| `data.profile.email` | string &#124; null | 电子邮箱 |
| `data.profile.id` | string | 成员 ID 的兼容别名，与 member_id 相同 |
| `data.profile.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.profile.family_id` | string | 当前终端管理的家庭 ID |
| `data.profile.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.profile.has_device` | boolean | 是否存在当前绑定的手表 |
| `data.profile.updated_at` | string | 最后更新时间，ISO8601 |
| `data.medical_history` | array<HistoryEntry> | 报告生成时保存的病史条目快照数组 |
| `data.medical_history[].id` | string | 病史条目唯一 ID |
| `data.medical_history[].member_id` | string | 健康档案所属的家庭成员 ID |
| `data.medical_history[].name` | string | 用户填写的病史名称 |
| `data.medical_history[].category` | string &#124; null | 用户录入的病史分类字符串 |
| `data.medical_history[].diagnosed_at` | string &#124; null | 用户录入的确诊日期，格式 YYYY-MM-DD |
| `data.medical_history[].note` | string &#124; null | 用户填写的病史备注 |
| `data.medical_history[].source` | string | 病史来源，user_entered 为手动条目，user_entered_summary 为摘要条目 |
| `data.medical_history[].summary_text` | string | 用户填写的病史摘要原文，仅摘要条目可能包含 |
| `data.medical_history[].updated_at` | string | 最后更新时间，ISO8601 |
| `data.thresholds` | Thresholds | 报告生成时使用的阈值快照 |
| `data.thresholds.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.thresholds.version` | integer | 对象版本号，具体用于记录版本或阈值并发控制 |
| `data.thresholds.metrics` | object | 按指标代码保存的阈值集合 |
| `data.thresholds.metrics.<metric>` | object | 动态指标键，例如 heart_rate；值为该指标的上下限配置 |
| `data.thresholds.metrics.<metric>.min` | number | 该指标参考下限 |
| `data.thresholds.metrics.<metric>.max` | number | 该指标参考上限 |
| `data.thresholds.metrics.<metric>.unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.thresholds.updated_by` | string | 最后修改阈值的账号 ID |
| `data.thresholds.updated_at` | string | 最后更新时间，ISO8601 |
| `data.analysis` | object | 板端原健康规则引擎的分析结果 |
| `data.analysis.scope` | string | 分析适用范围，NON_DIAGNOSTIC_HEALTH_MANAGEMENT 表示非诊断健康管理 |
| `data.analysis.rule_version` | string | 实际使用的健康规则版本 |
| `data.analysis.approval_status` | string | 规则自身记录的审核状态标识 |
| `data.analysis.product_release_allowed` | boolean | 规则配置是否允许产品发布，不表示健康是否正常 |
| `data.analysis.disease_probability` | number &#124; null | 疾病概率；当前不提供，返回 null |
| `data.analysis.diagnosis` | string &#124; null | 疾病诊断结果；当前不提供，返回 null |
| `data.analysis.attention_level` | string | 综合关注级别，见状态字典 |
| `data.analysis.measurements` | array<object> | 本报告中实际参与规则分析的指标结果数组 |
| `data.analysis.measurements[].metric` | string | 健康指标代码，见指标字典 |
| `data.analysis.measurements[].value` | number | 指标数值；未映射的原始记录为 null |
| `data.analysis.measurements[].unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.analysis.measurements[].measured_at` | string | 测量时间，需结合 time_source 判断是否来自手表 |
| `data.analysis.measurements[].reference_low` | number &#124; null | 分析时使用的参考下限，未配置时为 null |
| `data.analysis.measurements[].reference_high` | number &#124; null | 分析时使用的参考上限，未配置时为 null |
| `data.analysis.measurements[].reference_source` | string &#124; null | 参考范围来源，family_confirmed_configuration 表示家庭已确认配置 |
| `data.analysis.measurements[].triggers` | array<object> | 该指标触发的关注规则数组，允许为空 |
| `data.analysis.measurements[].triggers[].code` | string | 机器可读的错误或触发原因代码 |
| `data.analysis.measurements[].triggers[].level` | string | 关注等级或筛选条件，见状态字典 |
| `data.analysis.measurements[].triggers[].age_days` | number | 该测量距离分析时刻的天数，仅过期输入触发项可能返回 |
| `data.analysis.measurements[].triggers[].relative_change` | number | 当前值相对个人历史基线的变化比例，例如 0.1 表示上升 10% |
| `data.analysis.measurements[].triggers[].baseline_count` | integer | 刷新任务开始时该成员指定设备已保存记录总数；趋势触发项中为历史基线样本数 |
| `data.analysis.measurements[].warnings` | array<string> | 输入或参考范围提示代码数组 |
| `data.analysis.measurements[].no_rule_triggered_is_not_proof_of_health` | boolean | 没有规则触发也不等于已证明健康 |
| `data.analysis.disclaimer` | string | 分析结果的健康管理免责声明 |
| `data.analysis.simulated_input` | boolean | 输入中是否包含任意模拟记录 |
| `data.analysis.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.analysis.generated_at` | string | 报告或分析生成时间，ISO8601 |
| `data.analysis.analysis_status` | string | 分析执行状态，通常为 evaluated |
| `data.analysis.unsupported_metrics` | array<string> | 当前引擎未参与分析的指标代码数组 |
| `data.suggestions` | array<object> | 同一分析结果产生的建议数组，允许为空 |
| `data.suggestions[].metric` | string | 健康指标代码，见指标字典 |
| `data.suggestions[].text` | string | 面向用户展示的建议文字 |
| `data.suggestions[].basis` | array<object> | 该条建议对应的规则触发依据数组 |
| `data.suggestions[].basis[].code` | string | 机器可读的错误或触发原因代码 |
| `data.suggestions[].basis[].level` | string | 关注等级或筛选条件，见状态字典 |
| `data.suggestions[].basis[].age_days` | number | 该测量距离分析时刻的天数，仅过期输入触发项可能返回 |
| `data.suggestions[].basis[].relative_change` | number | 当前值相对个人历史基线的变化比例，例如 0.1 表示上升 10% |
| `data.suggestions[].basis[].baseline_count` | integer | 刷新任务开始时该成员指定设备已保存记录总数；趋势触发项中为历史基线样本数 |
| `data.data_quality` | object | 本次报告输入及分析覆盖情况 |
| `data.data_quality.record_count` | integer | 参与该次报告输入快照的已确认记录数 |
| `data.data_quality.profile_context_used` | boolean | 是否把年龄、性别等档案信息作为分析因子，当前为 false |
| `data.data_quality.medical_history_used` | boolean | 是否把病史作为分析因子，当前为 false |
| `data.data_quality.all_inputs_confirmed` | boolean | 本报告输入是否均为已确认记录 |
| `data.data_quality.simulated_input` | boolean | 输入中是否包含任意模拟记录 |
| `data.record_ids` | array<string> | 本报告输入中引用的健康记录 ID 数组 |
| `data.overall_score` | number &#124; null | 综合健康分数；当前没有评分能力，固定返回 null |
| `data.limitations` | array<string> | 当前分析能力限制的中文说明数组 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "report_id": "report_example",
    "member_id": "member_example",
    "family_id": "terminal_example",
    "type": "weekly",
    "status": "complete",
    "generated_at": "2026-11-02T08:00:00Z",
    "analysis": {
      "rule_version": "example_rule_version",
      "attention_level": "NO_RULE_TRIGGERED",
      "analysis_status": "evaluated",
      "measurements": [],
      "unsupported_metrics": [],
      "disclaimer": "本结果仅用于健康管理提示，不用于疾病诊断。"
    },
    "suggestions": [],
    "data_quality": {
      "record_count": 1,
      "profile_context_used": false,
      "medical_history_used": false,
      "all_inputs_confirmed": true,
      "simulated_input": false
    },
    "overall_score": null
  }
}
```

<a id="api-24"></a>
### 24. 查询报告历史或某类型最新报告

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/members/{member_id}/reports` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 按报告生成时间 from/to 筛选。实际默认 limit=20；latest=true 时返回至多 1 条。查询不重新分析。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `limit` | Query | integer | 否 | 本次返回条数上限 | 默认：20；最小：1；最大：200 |
| `cursor` | Query | string | 否 | 上次响应的 next_cursor；第一次查询不传 | — |
| `type` | Query | string | 否 | 报告类别：basic 基础、weekly 周期、special 专项标记、comparison 对比标记、monthly 月度；共用当前规则 | 可选：["basic", "weekly", "special", "comparison", "monthly"] |
| `latest` | Query | boolean | 否 | 是否只返回最新一份报告，true 时最多一条 | 默认：false |
| `from` | Query | string | 否 | 报告生成时间的起点，包含边界 | 格式："date-time" |
| `to` | Query | string | 否 | 报告生成时间的终点，包含边界 | 格式："date-time" |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.items` | array<Report> | 本页业务记录数组，空数组表示没有记录 |
| `data.items[].report_id` | string | 已保存的健康报告 ID |
| `data.items[].family_id` | string | 当前终端管理的家庭 ID |
| `data.items[].member_id` | string | 健康档案所属的家庭成员 ID |
| `data.items[].type` | string | 报告类别：basic 基础、weekly 周期、special 专项标记、comparison 对比标记、monthly 月度；共用当前规则 |
| `data.items[].status` | string | 报告生成状态，保存成功为 complete |
| `data.items[].generated_at` | string | 报告或分析生成时间，ISO8601 |
| `data.items[].generated_by` | string | 触发报告生成的账号或可信本地操作标识 |
| `data.items[].from` | string | 本报告输入测量记录的范围起点，ISO8601 |
| `data.items[].to` | string | 本报告输入测量记录的范围终点，ISO8601 |
| `data.items[].snapshot_sha256` | string | 报告输入快照的 SHA-256 摘要 |
| `data.items[].profile` | Member | 报告生成时的成员档案快照 |
| `data.items[].profile.name` | string | 家庭成员姓名 |
| `data.items[].profile.relation` | string &#124; null | 该成员在家庭中的关系，例如父亲、母亲 |
| `data.items[].profile.gender` | string &#124; null | 成员性别，当前为字符串 |
| `data.items[].profile.age` | integer &#124; null | 成员年龄，单位为周岁 |
| `data.items[].profile.birth_date` | string &#124; null | 成员出生日期，格式 YYYY-MM-DD |
| `data.items[].profile.medical_history` | string &#124; null | 该成员所有病史条目生成的文字摘要 |
| `data.items[].profile.height_cm` | number &#124; null | 身高，单位厘米 |
| `data.items[].profile.weight_kg` | number &#124; null | 体重，单位千克 |
| `data.items[].profile.blood_type` | string &#124; null | 血型 |
| `data.items[].profile.phone` | string &#124; null | 联系电话 |
| `data.items[].profile.wechat` | string &#124; null | 微信联系方式 |
| `data.items[].profile.email` | string &#124; null | 电子邮箱 |
| `data.items[].profile.id` | string | 成员 ID 的兼容别名，与 member_id 相同 |
| `data.items[].profile.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.items[].profile.family_id` | string | 当前终端管理的家庭 ID |
| `data.items[].profile.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.items[].profile.has_device` | boolean | 是否存在当前绑定的手表 |
| `data.items[].profile.updated_at` | string | 最后更新时间，ISO8601 |
| `data.items[].medical_history` | array<HistoryEntry> | 报告生成时保存的病史条目快照数组 |
| `data.items[].medical_history[].id` | string | 病史条目唯一 ID |
| `data.items[].medical_history[].member_id` | string | 健康档案所属的家庭成员 ID |
| `data.items[].medical_history[].name` | string | 用户填写的病史名称 |
| `data.items[].medical_history[].category` | string &#124; null | 用户录入的病史分类字符串 |
| `data.items[].medical_history[].diagnosed_at` | string &#124; null | 用户录入的确诊日期，格式 YYYY-MM-DD |
| `data.items[].medical_history[].note` | string &#124; null | 用户填写的病史备注 |
| `data.items[].medical_history[].source` | string | 病史来源，user_entered 为手动条目，user_entered_summary 为摘要条目 |
| `data.items[].medical_history[].summary_text` | string | 用户填写的病史摘要原文，仅摘要条目可能包含 |
| `data.items[].medical_history[].updated_at` | string | 最后更新时间，ISO8601 |
| `data.items[].thresholds` | Thresholds | 报告生成时使用的阈值快照 |
| `data.items[].thresholds.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.items[].thresholds.version` | integer | 对象版本号，具体用于记录版本或阈值并发控制 |
| `data.items[].thresholds.metrics` | object | 按指标代码保存的阈值集合 |
| `data.items[].thresholds.metrics.<metric>` | object | 动态指标键，例如 heart_rate；值为该指标的上下限配置 |
| `data.items[].thresholds.metrics.<metric>.min` | number | 该指标参考下限 |
| `data.items[].thresholds.metrics.<metric>.max` | number | 该指标参考上限 |
| `data.items[].thresholds.metrics.<metric>.unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.items[].thresholds.updated_by` | string | 最后修改阈值的账号 ID |
| `data.items[].thresholds.updated_at` | string | 最后更新时间，ISO8601 |
| `data.items[].analysis` | object | 板端原健康规则引擎的分析结果 |
| `data.items[].analysis.scope` | string | 分析适用范围，NON_DIAGNOSTIC_HEALTH_MANAGEMENT 表示非诊断健康管理 |
| `data.items[].analysis.rule_version` | string | 实际使用的健康规则版本 |
| `data.items[].analysis.approval_status` | string | 规则自身记录的审核状态标识 |
| `data.items[].analysis.product_release_allowed` | boolean | 规则配置是否允许产品发布，不表示健康是否正常 |
| `data.items[].analysis.disease_probability` | number &#124; null | 疾病概率；当前不提供，返回 null |
| `data.items[].analysis.diagnosis` | string &#124; null | 疾病诊断结果；当前不提供，返回 null |
| `data.items[].analysis.attention_level` | string | 综合关注级别，见状态字典 |
| `data.items[].analysis.measurements` | array<object> | 本报告中实际参与规则分析的指标结果数组 |
| `data.items[].analysis.measurements[].metric` | string | 健康指标代码，见指标字典 |
| `data.items[].analysis.measurements[].value` | number | 指标数值；未映射的原始记录为 null |
| `data.items[].analysis.measurements[].unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.items[].analysis.measurements[].measured_at` | string | 测量时间，需结合 time_source 判断是否来自手表 |
| `data.items[].analysis.measurements[].reference_low` | number &#124; null | 分析时使用的参考下限，未配置时为 null |
| `data.items[].analysis.measurements[].reference_high` | number &#124; null | 分析时使用的参考上限，未配置时为 null |
| `data.items[].analysis.measurements[].reference_source` | string &#124; null | 参考范围来源，family_confirmed_configuration 表示家庭已确认配置 |
| `data.items[].analysis.measurements[].triggers` | array<object> | 该指标触发的关注规则数组，允许为空 |
| `data.items[].analysis.measurements[].triggers[].code` | string | 机器可读的错误或触发原因代码 |
| `data.items[].analysis.measurements[].triggers[].level` | string | 关注等级或筛选条件，见状态字典 |
| `data.items[].analysis.measurements[].triggers[].age_days` | number | 该测量距离分析时刻的天数，仅过期输入触发项可能返回 |
| `data.items[].analysis.measurements[].triggers[].relative_change` | number | 当前值相对个人历史基线的变化比例，例如 0.1 表示上升 10% |
| `data.items[].analysis.measurements[].triggers[].baseline_count` | integer | 刷新任务开始时该成员指定设备已保存记录总数；趋势触发项中为历史基线样本数 |
| `data.items[].analysis.measurements[].warnings` | array<string> | 输入或参考范围提示代码数组 |
| `data.items[].analysis.measurements[].no_rule_triggered_is_not_proof_of_health` | boolean | 没有规则触发也不等于已证明健康 |
| `data.items[].analysis.disclaimer` | string | 分析结果的健康管理免责声明 |
| `data.items[].analysis.simulated_input` | boolean | 输入中是否包含任意模拟记录 |
| `data.items[].analysis.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.items[].analysis.generated_at` | string | 报告或分析生成时间，ISO8601 |
| `data.items[].analysis.analysis_status` | string | 分析执行状态，通常为 evaluated |
| `data.items[].analysis.unsupported_metrics` | array<string> | 当前引擎未参与分析的指标代码数组 |
| `data.items[].suggestions` | array<object> | 同一分析结果产生的建议数组，允许为空 |
| `data.items[].suggestions[].metric` | string | 健康指标代码，见指标字典 |
| `data.items[].suggestions[].text` | string | 面向用户展示的建议文字 |
| `data.items[].suggestions[].basis` | array<object> | 该条建议对应的规则触发依据数组 |
| `data.items[].suggestions[].basis[].code` | string | 机器可读的错误或触发原因代码 |
| `data.items[].suggestions[].basis[].level` | string | 关注等级或筛选条件，见状态字典 |
| `data.items[].suggestions[].basis[].age_days` | number | 该测量距离分析时刻的天数，仅过期输入触发项可能返回 |
| `data.items[].suggestions[].basis[].relative_change` | number | 当前值相对个人历史基线的变化比例，例如 0.1 表示上升 10% |
| `data.items[].suggestions[].basis[].baseline_count` | integer | 刷新任务开始时该成员指定设备已保存记录总数；趋势触发项中为历史基线样本数 |
| `data.items[].data_quality` | object | 本次报告输入及分析覆盖情况 |
| `data.items[].data_quality.record_count` | integer | 参与该次报告输入快照的已确认记录数 |
| `data.items[].data_quality.profile_context_used` | boolean | 是否把年龄、性别等档案信息作为分析因子，当前为 false |
| `data.items[].data_quality.medical_history_used` | boolean | 是否把病史作为分析因子，当前为 false |
| `data.items[].data_quality.all_inputs_confirmed` | boolean | 本报告输入是否均为已确认记录 |
| `data.items[].data_quality.simulated_input` | boolean | 输入中是否包含任意模拟记录 |
| `data.items[].record_ids` | array<string> | 本报告输入中引用的健康记录 ID 数组 |
| `data.items[].overall_score` | number &#124; null | 综合健康分数；当前没有评分能力，固定返回 null |
| `data.items[].limitations` | array<string> | 当前分析能力限制的中文说明数组 |
| `data.next_cursor` | string &#124; null | 下一页游标；null 表示已经到末页 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "items": [
      {
        "report_id": "report_example",
        "member_id": "member_example",
        "family_id": "terminal_example",
        "type": "weekly",
        "status": "complete",
        "generated_at": "2026-11-02T08:00:00Z",
        "analysis": {
          "rule_version": "example_rule_version",
          "attention_level": "NO_RULE_TRIGGERED",
          "analysis_status": "evaluated",
          "measurements": [],
          "unsupported_metrics": [],
          "disclaimer": "本结果仅用于健康管理提示，不用于疾病诊断。"
        },
        "suggestions": [],
        "data_quality": {
          "record_count": 1,
          "profile_context_used": false,
          "medical_history_used": false,
          "all_inputs_confirmed": true,
          "simulated_input": false
        },
        "overall_score": null
      }
    ],
    "next_cursor": null
  }
}
```

<a id="api-25"></a>
### 25. 读取固定报告快照，查询不重新分析

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/reports/{report_id}` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 返回生成时的固定报告快照。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `report_id` | Path | string | 是 | 已保存的健康报告 ID | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.report_id` | string | 已保存的健康报告 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.type` | string | 报告类别：basic 基础、weekly 周期、special 专项标记、comparison 对比标记、monthly 月度；共用当前规则 |
| `data.status` | string | 报告生成状态，保存成功为 complete |
| `data.generated_at` | string | 报告或分析生成时间，ISO8601 |
| `data.generated_by` | string | 触发报告生成的账号或可信本地操作标识 |
| `data.from` | string | 本报告输入测量记录的范围起点，ISO8601 |
| `data.to` | string | 本报告输入测量记录的范围终点，ISO8601 |
| `data.snapshot_sha256` | string | 报告输入快照的 SHA-256 摘要 |
| `data.profile` | Member | 报告生成时的成员档案快照 |
| `data.profile.name` | string | 家庭成员姓名 |
| `data.profile.relation` | string &#124; null | 该成员在家庭中的关系，例如父亲、母亲 |
| `data.profile.gender` | string &#124; null | 成员性别，当前为字符串 |
| `data.profile.age` | integer &#124; null | 成员年龄，单位为周岁 |
| `data.profile.birth_date` | string &#124; null | 成员出生日期，格式 YYYY-MM-DD |
| `data.profile.medical_history` | string &#124; null | 该成员所有病史条目生成的文字摘要 |
| `data.profile.height_cm` | number &#124; null | 身高，单位厘米 |
| `data.profile.weight_kg` | number &#124; null | 体重，单位千克 |
| `data.profile.blood_type` | string &#124; null | 血型 |
| `data.profile.phone` | string &#124; null | 联系电话 |
| `data.profile.wechat` | string &#124; null | 微信联系方式 |
| `data.profile.email` | string &#124; null | 电子邮箱 |
| `data.profile.id` | string | 成员 ID 的兼容别名，与 member_id 相同 |
| `data.profile.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.profile.family_id` | string | 当前终端管理的家庭 ID |
| `data.profile.role` | string | 账号或档案角色：admin 管理员，member 普通成员 |
| `data.profile.has_device` | boolean | 是否存在当前绑定的手表 |
| `data.profile.updated_at` | string | 最后更新时间，ISO8601 |
| `data.medical_history` | array<HistoryEntry> | 报告生成时保存的病史条目快照数组 |
| `data.medical_history[].id` | string | 病史条目唯一 ID |
| `data.medical_history[].member_id` | string | 健康档案所属的家庭成员 ID |
| `data.medical_history[].name` | string | 用户填写的病史名称 |
| `data.medical_history[].category` | string &#124; null | 用户录入的病史分类字符串 |
| `data.medical_history[].diagnosed_at` | string &#124; null | 用户录入的确诊日期，格式 YYYY-MM-DD |
| `data.medical_history[].note` | string &#124; null | 用户填写的病史备注 |
| `data.medical_history[].source` | string | 病史来源，user_entered 为手动条目，user_entered_summary 为摘要条目 |
| `data.medical_history[].summary_text` | string | 用户填写的病史摘要原文，仅摘要条目可能包含 |
| `data.medical_history[].updated_at` | string | 最后更新时间，ISO8601 |
| `data.thresholds` | Thresholds | 报告生成时使用的阈值快照 |
| `data.thresholds.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.thresholds.version` | integer | 对象版本号，具体用于记录版本或阈值并发控制 |
| `data.thresholds.metrics` | object | 按指标代码保存的阈值集合 |
| `data.thresholds.metrics.<metric>` | object | 动态指标键，例如 heart_rate；值为该指标的上下限配置 |
| `data.thresholds.metrics.<metric>.min` | number | 该指标参考下限 |
| `data.thresholds.metrics.<metric>.max` | number | 该指标参考上限 |
| `data.thresholds.metrics.<metric>.unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.thresholds.updated_by` | string | 最后修改阈值的账号 ID |
| `data.thresholds.updated_at` | string | 最后更新时间，ISO8601 |
| `data.analysis` | object | 板端原健康规则引擎的分析结果 |
| `data.analysis.scope` | string | 分析适用范围，NON_DIAGNOSTIC_HEALTH_MANAGEMENT 表示非诊断健康管理 |
| `data.analysis.rule_version` | string | 实际使用的健康规则版本 |
| `data.analysis.approval_status` | string | 规则自身记录的审核状态标识 |
| `data.analysis.product_release_allowed` | boolean | 规则配置是否允许产品发布，不表示健康是否正常 |
| `data.analysis.disease_probability` | number &#124; null | 疾病概率；当前不提供，返回 null |
| `data.analysis.diagnosis` | string &#124; null | 疾病诊断结果；当前不提供，返回 null |
| `data.analysis.attention_level` | string | 综合关注级别，见状态字典 |
| `data.analysis.measurements` | array<object> | 本报告中实际参与规则分析的指标结果数组 |
| `data.analysis.measurements[].metric` | string | 健康指标代码，见指标字典 |
| `data.analysis.measurements[].value` | number | 指标数值；未映射的原始记录为 null |
| `data.analysis.measurements[].unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.analysis.measurements[].measured_at` | string | 测量时间，需结合 time_source 判断是否来自手表 |
| `data.analysis.measurements[].reference_low` | number &#124; null | 分析时使用的参考下限，未配置时为 null |
| `data.analysis.measurements[].reference_high` | number &#124; null | 分析时使用的参考上限，未配置时为 null |
| `data.analysis.measurements[].reference_source` | string &#124; null | 参考范围来源，family_confirmed_configuration 表示家庭已确认配置 |
| `data.analysis.measurements[].triggers` | array<object> | 该指标触发的关注规则数组，允许为空 |
| `data.analysis.measurements[].triggers[].code` | string | 机器可读的错误或触发原因代码 |
| `data.analysis.measurements[].triggers[].level` | string | 关注等级或筛选条件，见状态字典 |
| `data.analysis.measurements[].triggers[].age_days` | number | 该测量距离分析时刻的天数，仅过期输入触发项可能返回 |
| `data.analysis.measurements[].triggers[].relative_change` | number | 当前值相对个人历史基线的变化比例，例如 0.1 表示上升 10% |
| `data.analysis.measurements[].triggers[].baseline_count` | integer | 刷新任务开始时该成员指定设备已保存记录总数；趋势触发项中为历史基线样本数 |
| `data.analysis.measurements[].warnings` | array<string> | 输入或参考范围提示代码数组 |
| `data.analysis.measurements[].no_rule_triggered_is_not_proof_of_health` | boolean | 没有规则触发也不等于已证明健康 |
| `data.analysis.disclaimer` | string | 分析结果的健康管理免责声明 |
| `data.analysis.simulated_input` | boolean | 输入中是否包含任意模拟记录 |
| `data.analysis.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.analysis.generated_at` | string | 报告或分析生成时间，ISO8601 |
| `data.analysis.analysis_status` | string | 分析执行状态，通常为 evaluated |
| `data.analysis.unsupported_metrics` | array<string> | 当前引擎未参与分析的指标代码数组 |
| `data.suggestions` | array<object> | 同一分析结果产生的建议数组，允许为空 |
| `data.suggestions[].metric` | string | 健康指标代码，见指标字典 |
| `data.suggestions[].text` | string | 面向用户展示的建议文字 |
| `data.suggestions[].basis` | array<object> | 该条建议对应的规则触发依据数组 |
| `data.suggestions[].basis[].code` | string | 机器可读的错误或触发原因代码 |
| `data.suggestions[].basis[].level` | string | 关注等级或筛选条件，见状态字典 |
| `data.suggestions[].basis[].age_days` | number | 该测量距离分析时刻的天数，仅过期输入触发项可能返回 |
| `data.suggestions[].basis[].relative_change` | number | 当前值相对个人历史基线的变化比例，例如 0.1 表示上升 10% |
| `data.suggestions[].basis[].baseline_count` | integer | 刷新任务开始时该成员指定设备已保存记录总数；趋势触发项中为历史基线样本数 |
| `data.data_quality` | object | 本次报告输入及分析覆盖情况 |
| `data.data_quality.record_count` | integer | 参与该次报告输入快照的已确认记录数 |
| `data.data_quality.profile_context_used` | boolean | 是否把年龄、性别等档案信息作为分析因子，当前为 false |
| `data.data_quality.medical_history_used` | boolean | 是否把病史作为分析因子，当前为 false |
| `data.data_quality.all_inputs_confirmed` | boolean | 本报告输入是否均为已确认记录 |
| `data.data_quality.simulated_input` | boolean | 输入中是否包含任意模拟记录 |
| `data.record_ids` | array<string> | 本报告输入中引用的健康记录 ID 数组 |
| `data.overall_score` | number &#124; null | 综合健康分数；当前没有评分能力，固定返回 null |
| `data.limitations` | array<string> | 当前分析能力限制的中文说明数组 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "report_id": "report_example",
    "member_id": "member_example",
    "family_id": "terminal_example",
    "type": "weekly",
    "status": "complete",
    "generated_at": "2026-11-02T08:00:00Z",
    "analysis": {
      "rule_version": "example_rule_version",
      "attention_level": "NO_RULE_TRIGGERED",
      "analysis_status": "evaluated",
      "measurements": [],
      "unsupported_metrics": [],
      "disclaimer": "本结果仅用于健康管理提示，不用于疾病诊断。"
    },
    "suggestions": [],
    "data_quality": {
      "record_count": 1,
      "profile_context_used": false,
      "medical_history_used": false,
      "all_inputs_confirmed": true,
      "simulated_input": false
    },
    "overall_score": null
  }
}
```

### 预警

<a id="api-26"></a>
### 26. 查询报告规则产生的家庭预警和历史处理状态

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/alerts` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | status=active 当前等价于 unread；预警在报告生成时产生。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `limit` | Query | integer | 否 | 本次返回条数上限 | 默认：100；最小：1；最大：200 |
| `cursor` | Query | string | 否 | 上次响应的 next_cursor；第一次查询不传 | — |
| `member_id` | Query | string | 否 | 健康档案所属的家庭成员 ID | — |
| `status` | Query | string | 否 | 预警状态筛选；all 全部，active/unread 未处理，read 已读，ignored 已忽略 | 可选：["all", "active", "unread", "read", "ignored"]；默认："all" |
| `level` | Query | string | 否 | 关注等级或筛选条件，见状态字典 | 可选：["ATTENTION", "OBSERVE"] |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.items` | array<Alert> | 本页业务记录数组，空数组表示没有记录 |
| `data.items[].alert_id` | string | 预警记录 ID |
| `data.items[].member_id` | string | 健康档案所属的家庭成员 ID |
| `data.items[].family_id` | string | 当前终端管理的家庭 ID |
| `data.items[].member_name` | string | 产生预警时的成员姓名快照 |
| `data.items[].metric` | string | 健康指标代码，见指标字典 |
| `data.items[].value` | number | 指标数值；未映射的原始记录为 null |
| `data.items[].unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.items[].measured_at` | string | 测量时间，需结合 time_source 判断是否来自手表 |
| `data.items[].level` | string | 关注等级或筛选条件，见状态字典 |
| `data.items[].status` | string | 预警处理状态：unread 未处理、read 已读、ignored 已忽略 |
| `data.items[].created_at` | string | 创建时间，ISO8601 |
| `data.items[].message` | string | 面向用户展示的预警提示文字 |
| `data.items[].report_id` | string | 已保存的健康报告 ID |
| `data.items[].trigger` | object | 产生该预警的单条规则触发依据 |
| `data.items[].trigger.code` | string | 机器可读的错误或触发原因代码 |
| `data.items[].trigger.level` | string | 关注等级或筛选条件，见状态字典 |
| `data.items[].trigger.age_days` | number | 该测量距离分析时刻的天数，仅过期输入触发项可能返回 |
| `data.items[].trigger.relative_change` | number | 当前值相对个人历史基线的变化比例，例如 0.1 表示上升 10% |
| `data.items[].trigger.baseline_count` | integer | 刷新任务开始时该成员指定设备已保存记录总数；趋势触发项中为历史基线样本数 |
| `data.items[].acted_by` | string | 最后处理该预警的账号 ID，未处理时可不返回 |
| `data.items[].acted_at` | string | 最后处理时间，未处理时可不返回 |
| `data.next_cursor` | string &#124; null | 下一页游标；null 表示已经到末页 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "items": [
      {
        "alert_id": "example",
        "member_id": "member_example",
        "family_id": "terminal_example",
        "member_name": "example",
        "metric": "heart_rate",
        "value": 72,
        "unit": "bpm",
        "measured_at": "2026-11-02T08:00:00Z",
        "level": "ATTENTION",
        "status": "unread",
        "created_at": "2026-11-02T08:00:00Z",
        "message": "示例预警提示",
        "report_id": "report_example",
        "trigger": {
          "code": "ABOVE_PROVIDED_REFERENCE",
          "level": "ATTENTION"
        },
        "acted_by": "example",
        "acted_at": "2026-11-02T08:00:00Z"
      }
    ],
    "next_cursor": null
  }
}
```

<a id="api-27"></a>
### 27. 标记预警已读/忽略，记录处理账号并同步各端

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/alerts/{alert_id}/action` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | read 标为已读，ignore 标为忽略；处理状态家庭共享，保留 acted_by/acted_at。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `alert_id` | Path | string | 是 | 预警记录 ID | — |
| `action` | Body | string | 是 | 处理动作，read 标为已读，ignore 标为忽略 | 可选：["read", "ignore"] |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "action": "read"
}
```

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.alert_id` | string | 预警记录 ID |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.member_name` | string | 产生预警时的成员姓名快照 |
| `data.metric` | string | 健康指标代码，见指标字典 |
| `data.value` | number | 指标数值；未映射的原始记录为 null |
| `data.unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.measured_at` | string | 测量时间，需结合 time_source 判断是否来自手表 |
| `data.level` | string | 关注等级或筛选条件，见状态字典 |
| `data.status` | string | 预警处理状态：unread 未处理、read 已读、ignored 已忽略 |
| `data.created_at` | string | 创建时间，ISO8601 |
| `data.message` | string | 面向用户展示的预警提示文字 |
| `data.report_id` | string | 已保存的健康报告 ID |
| `data.trigger` | object | 产生该预警的单条规则触发依据 |
| `data.trigger.code` | string | 机器可读的错误或触发原因代码 |
| `data.trigger.level` | string | 关注等级或筛选条件，见状态字典 |
| `data.trigger.age_days` | number | 该测量距离分析时刻的天数，仅过期输入触发项可能返回 |
| `data.trigger.relative_change` | number | 当前值相对个人历史基线的变化比例，例如 0.1 表示上升 10% |
| `data.trigger.baseline_count` | integer | 刷新任务开始时该成员指定设备已保存记录总数；趋势触发项中为历史基线样本数 |
| `data.acted_by` | string | 最后处理该预警的账号 ID，未处理时可不返回 |
| `data.acted_at` | string | 最后处理时间，未处理时可不返回 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "alert_id": "example",
    "member_id": "member_example",
    "family_id": "terminal_example",
    "member_name": "example",
    "metric": "heart_rate",
    "value": 72,
    "unit": "bpm",
    "measured_at": "2026-11-02T08:00:00Z",
    "level": "ATTENTION",
    "status": "unread",
    "created_at": "2026-11-02T08:00:00Z",
    "message": "示例预警提示",
    "report_id": "report_example",
    "trigger": {
      "code": "ABOVE_PROVIDED_REFERENCE",
      "level": "ATTENTION"
    },
    "acted_by": "example",
    "acted_at": "2026-11-02T08:00:00Z"
  }
}
```

### 设置

<a id="api-28"></a>
### 28. 查询成员已确认阈值，默认未配置

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/members/{member_id}/thresholds` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 查询成员已确认阈值，默认未配置 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.version` | integer | 对象版本号，具体用于记录版本或阈值并发控制 |
| `data.metrics` | object | 按指标代码保存的阈值集合 |
| `data.metrics.<metric>` | object | 动态指标键，例如 heart_rate；值为该指标的上下限配置 |
| `data.metrics.<metric>.min` | number | 该指标参考下限 |
| `data.metrics.<metric>.max` | number | 该指标参考上限 |
| `data.metrics.<metric>.unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.updated_by` | string | 最后修改阈值的账号 ID |
| `data.updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "member_id": "member_example",
    "version": 1,
    "metrics": {},
    "updated_by": "example",
    "updated_at": "2026-11-02T08:00:00Z"
  }
}
```

<a id="api-29"></a>
### 29. 管理员确认修改阈值；不接受未知单位指标

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `PATCH` |
| 请求路径 | `/v1/members/{member_id}/thresholds` |
| 访问权限 | 家庭管理员 |
| 功能说明 | confirmed 必须为 true；metrics 按指标局部更新，每个非空指标至少传 min 或 max，min 必须小于 max。指标值为 null 时移除该指标配置；未知单位指标不可配置。version 可用于并发版本校验。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `confirmed` | Body | boolean | 是 | 是否明确确认；在授权接口中表示授予或撤销授权 | 可选：[true] |
| `version` | Body | integer | 否 | 对象版本号，具体用于记录版本或阈值并发控制 | — |
| `metrics` | Body | object | 是 | 按指标代码保存的阈值集合 | — |
| `metrics.<metric>` | Body | object &#124; null | 否 | 动态指标键，例如 heart_rate；值为该指标的上下限配置 | 可传 null |
| `metrics.<metric>.min` | Body | number | 条件选填 | 该指标参考下限 | 最小：0 |
| `metrics.<metric>.max` | Body | number | 条件选填 | 该指标参考上限 | 最小：0 |
| `metrics.<metric>.unit` | Body | string | 条件选填 | 指标单位；未核实单位为 vendor_defined | — |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "confirmed": true,
  "metrics": {
    "heart_rate": {
      "min": 50,
      "max": 100,
      "unit": "bpm"
    }
  }
}
```

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.version` | integer | 对象版本号，具体用于记录版本或阈值并发控制 |
| `data.metrics` | object | 按指标代码保存的阈值集合 |
| `data.metrics.<metric>` | object | 动态指标键，例如 heart_rate；值为该指标的上下限配置 |
| `data.metrics.<metric>.min` | number | 该指标参考下限 |
| `data.metrics.<metric>.max` | number | 该指标参考上限 |
| `data.metrics.<metric>.unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.updated_by` | string | 最后修改阈值的账号 ID |
| `data.updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "member_id": "member_example",
    "version": 1,
    "metrics": {},
    "updated_by": "example",
    "updated_at": "2026-11-02T08:00:00Z"
  }
}
```

<a id="api-30"></a>
### 30. 管理员确认恢复未配置默认状态

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/members/{member_id}/thresholds/reset` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 恢复为未配置阈值；不生成默认医学正常范围。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `member_id` | Path | string | 是 | 健康档案所属的家庭成员 ID | — |
| `confirmed` | Body | boolean | 是 | 是否明确确认；在授权接口中表示授予或撤销授权 | 可选：[true] |
| `version` | Body | integer | 否 | 对象版本号，具体用于记录版本或阈值并发控制 | — |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "confirmed": true
}
```

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.version` | integer | 对象版本号，具体用于记录版本或阈值并发控制 |
| `data.metrics` | object | 按指标代码保存的阈值集合 |
| `data.metrics.<metric>` | object | 动态指标键，例如 heart_rate；值为该指标的上下限配置 |
| `data.metrics.<metric>.min` | number | 该指标参考下限 |
| `data.metrics.<metric>.max` | number | 该指标参考上限 |
| `data.metrics.<metric>.unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.updated_by` | string | 最后修改阈值的账号 ID |
| `data.updated_at` | string | 最后更新时间，ISO8601 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "member_id": "member_example",
    "version": 1,
    "metrics": {},
    "updated_by": "example",
    "updated_at": "2026-11-02T08:00:00Z"
  }
}
```

### 设备

<a id="api-31"></a>
### 31. 管理员查询设备、成员绑定及采集授权

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/devices` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员查询设备、成员绑定及采集授权 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| — | — | — | — | 无请求参数 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.items` | array<Device> | 本页业务记录数组，空数组表示没有记录 |
| `data.items[].device_id` | string | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.items[].name` | string | 设备显示名称，优先使用管理员自定义名称 |
| `data.items[].sdk_name` | string | SDK 返回的设备原始名称 |
| `data.items[].type` | string | 设备类型，当前为 watch |
| `data.items[].simulated` | boolean | 是否为模拟数据或模拟采集器 |
| `data.items[].battery_level` | integer &#124; null | 手表电量百分比，未知时为 null |
| `data.items[].member_id` | string &#124; null | 健康档案所属的家庭成员 ID |
| `data.items[].capture_authorized` | boolean | 是否明确授权此设备的新读数持续保存 |
| `data.items[].custom_name` | boolean | 是否已由管理员设置自定义设备名 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "items": [
      {
        "device_id": "AA:BB:CC:DD:EE:FF",
        "name": "示例手表",
        "sdk_name": "example",
        "type": "watch",
        "simulated": false,
        "battery_level": null,
        "member_id": "member_example",
        "capture_authorized": false,
        "custom_name": false
      }
    ]
  }
}
```

<a id="api-32"></a>
### 32. 查询真实终端状态、SDK 连接及设备列表

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/devices/status` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | 查询真实终端状态、SDK 连接及设备列表 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| — | — | — | — | 无请求参数 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.family_id` | string | 当前终端管理的家庭 ID |
| `data.collector` | object | SDK 采集器状态，lab 仅返回其实际具备的字段 |
| `data.collector.sdk` | string | 当前采集器 SDK 名称及版本或 lab 标识 |
| `data.collector.state` | string | SDK 当前连接/初始化状态原始代码 |
| `data.collector.device_id` | string &#124; null | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.collector.desired_device_id` | string &#124; null | 采集器希望保持连接的设备 ID，可空 |
| `data.collector.last_error` | string &#124; null | 采集器最近一次错误代码，可空 |
| `data.collector.simulated` | boolean | 是否为模拟数据或模拟采集器 |
| `data.collector.simultaneous_connections` | integer | 采集器同时连接手表的数量上限，当前真实采集器为 1 |
| `data.collector.active_command_id` | string &#124; null | 当前正在执行的命令 ID，可空 |
| `data.collector.active_command_type` | string &#124; null | 当前正在执行的命令类型，可空 |
| `data.collector.last_sync_requested_at` | string &#124; null | 最近请求 SDK 同步的时间，可空 |
| `data.collector.history_types` | array<string> | 当前接入的 SDK 历史数据类型代码数组 |
| `data.collector.last_scan_device_ids` | array<string> | 最近一次扫描发现的设备 ID 数组 |
| `data.terminal` | object | 板端 Android 终端运行状态 |
| `data.terminal.service_running` | boolean | 接口服务是否正在运行 |
| `data.terminal.network_connected` | boolean | Android 当前是否报告网络已连接 |
| `data.terminal.ip` | string &#124; null | 板端当前选取的 IP 地址，未知时为 null |
| `data.terminal.storage_total_bytes` | integer | 存储空间总容量，单位字节 |
| `data.terminal.storage_used_bytes` | integer | 已使用存储容量，单位字节 |
| `data.terminal.database_size_bytes` | integer | 本地健康数据库文件大小，单位字节 |
| `data.terminal.database_ok` | boolean | 本地数据库检查是否正常 |
| `data.terminal.app_version` | string | 板端应用版本 |
| `data.terminal.android_version` | string | 板端 Android 系统版本 |
| `data.terminal.firmware_build` | string | Android 系统构建标识 |
| `data.terminal.lab_mode` | boolean | 是否运行 lab 模拟器变体 |
| `data.terminal.updated_at` | string | 最后更新时间，ISO8601 |
| `data.devices` | array<Device> | 已发现设备及当前绑定信息数组 |
| `data.devices[].device_id` | string | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.devices[].name` | string | 设备显示名称，优先使用管理员自定义名称 |
| `data.devices[].sdk_name` | string | SDK 返回的设备原始名称 |
| `data.devices[].type` | string | 设备类型，当前为 watch |
| `data.devices[].simulated` | boolean | 是否为模拟数据或模拟采集器 |
| `data.devices[].battery_level` | integer &#124; null | 手表电量百分比，未知时为 null |
| `data.devices[].member_id` | string &#124; null | 健康档案所属的家庭成员 ID |
| `data.devices[].capture_authorized` | boolean | 是否明确授权此设备的新读数持续保存 |
| `data.devices[].custom_name` | boolean | 是否已由管理员设置自定义设备名 |

collector 已补充 connections 和 connected_count；lab 无蓝牙，空数组不代表已连接手表。

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "family_id": "terminal_example",
    "collector": {
      "sdk": "yucheng-4.0.11",
      "state": "disconnected",
      "simulated": false
    },
    "terminal": {
      "service_running": false,
      "network_connected": false,
      "ip": null,
      "storage_total_bytes": 0,
      "storage_used_bytes": 0,
      "database_size_bytes": 0,
      "database_ok": false,
      "app_version": "example",
      "android_version": "example",
      "firmware_build": "example",
      "lab_mode": false,
      "updated_at": "2026-11-02T08:00:00Z"
    },
    "devices": [
      {
        "device_id": "AA:BB:CC:DD:EE:FF",
        "name": "示例手表",
        "sdk_name": "example",
        "type": "watch",
        "simulated": false,
        "battery_level": null,
        "member_id": "member_example",
        "capture_authorized": false,
        "custom_name": false
      }
    ]
  }
}
```

<a id="api-33"></a>
### 33. 管理员重命名设备，SDK 重发现不会覆盖名称

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `PATCH` |
| 请求路径 | `/v1/devices/{device_id}` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员重命名设备，SDK 重发现不会覆盖名称 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `device_id` | Path | string | 是 | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 | — |
| `name` | Body | string | 是 | 管理员设置的设备显示名称 | 最短字符数：1；最长字符数：64 |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "name": "示例家人的手表"
}
```

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.device_id` | string | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.name` | string | 设备显示名称，优先使用管理员自定义名称 |
| `data.sdk_name` | string | SDK 返回的设备原始名称 |
| `data.type` | string | 设备类型，当前为 watch |
| `data.simulated` | boolean | 是否为模拟数据或模拟采集器 |
| `data.battery_level` | integer &#124; null | 手表电量百分比，未知时为 null |
| `data.member_id` | string &#124; null | 健康档案所属的家庭成员 ID |
| `data.capture_authorized` | boolean | 是否明确授权此设备的新读数持续保存 |
| `data.custom_name` | boolean | 是否已由管理员设置自定义设备名 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "device_id": "AA:BB:CC:DD:EE:FF",
    "name": "示例手表",
    "sdk_name": "example",
    "type": "watch",
    "simulated": false,
    "battery_level": null,
    "member_id": "member_example",
    "capture_authorized": false,
    "custom_name": false
  }
}
```

<a id="api-34"></a>
### 34. 管理员将手表绑定到家庭成员

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/devices/{device_id}/binding` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员将手表绑定到家庭成员 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `device_id` | Path | string | 是 | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 | — |
| `member_id` | Body | string | 是 | 健康档案所属的家庭成员 ID | — |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "member_id": "member_example"
}
```

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data` | object | 空业务结果，固定为 {} |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {}
}
```

<a id="api-35"></a>
### 35. 管理员解绑，停止新增授权保存，保留历史

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `DELETE` |
| 请求路径 | `/v1/devices/{device_id}/binding` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员解绑，停止新增授权保存，保留历史 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `device_id` | Path | string | 是 | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data` | object | 空业务结果，固定为 {} |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {}
}
```

<a id="api-36"></a>
### 36. 管理员明确授权/撤销新读数持续保存

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/devices/{device_id}/capture-authorization` |
| 访问权限 | 家庭管理员 |
| 功能说明 | confirmed=true 授予新读数持续保存授权；false 撤销。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `device_id` | Path | string | 是 | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 | — |
| `confirmed` | Body | boolean | 是 | 是否明确确认；在授权接口中表示授予或撤销授权 | — |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "confirmed": true
}
```

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data` | object | 空业务结果，固定为 {} |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {}
}
```

<a id="api-37"></a>
### 37. 管理员发起真实 SDK 扫描/连接/断开/同步

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/device-commands` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员发起真实 SDK 扫描/连接/断开/同步 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `type` | Body | string | 是 | 命令类型：scan 扫描、connect 连接、disconnect 断开、sync 同步 | 可选：["scan", "connect", "disconnect", "sync"] |
| `device_id` | Body | string | 否 | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 | — |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "type": "scan"
}
```

**返回参数（HTTP 202）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.command_id` | string | 底层设备命令 ID |
| `data.type` | string | 设备命令类型：scan 扫描、connect 连接、disconnect 断开、sync 读取历史 |
| `data.device_id` | string &#124; null | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.status` | string | 命令状态：accepted 已受理、running 处理中、succeeded 成功、failed 失败 |
| `data.created_at` | string | 创建时间，ISO8601 |
| `data.finished_at` | string | 任务最终结束时间，未结束时可不返回 |
| `data.error_code` | string &#124; null | 任务失败原因代码；查询本身成功不代表任务成功 |
| `data.failed_history_types` | array<string> | 读取失败的 SDK 历史数据类型数组 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "command_id": "command_example",
    "type": "scan",
    "device_id": "AA:BB:CC:DD:EE:FF",
    "status": "accepted",
    "created_at": "2026-11-02T08:00:00Z",
    "finished_at": "2026-11-02T08:00:00Z",
    "error_code": null,
    "failed_history_types": [
      "example"
    ]
  }
}
```

<a id="api-38"></a>
### 38. 查询设备命令执行结果（进程内最近 100 条）

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/device-commands/{command_id}` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 查询设备命令执行结果（进程内最近 100 条） |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `command_id` | Path | string | 是 | 底层设备命令 ID | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.command_id` | string | 底层设备命令 ID |
| `data.type` | string | 设备命令类型：scan 扫描、connect 连接、disconnect 断开、sync 读取历史 |
| `data.device_id` | string &#124; null | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.status` | string | 命令状态：accepted 已受理、running 处理中、succeeded 成功、failed 失败 |
| `data.created_at` | string | 创建时间，ISO8601 |
| `data.finished_at` | string | 任务最终结束时间，未结束时可不返回 |
| `data.error_code` | string &#124; null | 任务失败原因代码；查询本身成功不代表任务成功 |
| `data.failed_history_types` | array<string> | 读取失败的 SDK 历史数据类型数组 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "command_id": "command_example",
    "type": "scan",
    "device_id": "AA:BB:CC:DD:EE:FF",
    "status": "accepted",
    "created_at": "2026-11-02T08:00:00Z",
    "finished_at": "2026-11-02T08:00:00Z",
    "error_code": null,
    "failed_history_types": [
      "example"
    ]
  }
}
```

### 采集确认

<a id="api-39"></a>
### 39. 管理员查询尚未确认的 SDK 记录

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/pending-measurements` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 管理员查询尚未确认的 SDK 记录 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| — | — | — | — | 无请求参数 | — |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.items` | array<PendingMeasurement> | 本页业务记录数组，空数组表示没有记录 |
| `data.items[].pending_id` | string | 待确认数据的 ID |
| `data.items[].device_id` | string | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.items[].metric` | string | 健康指标代码，见指标字典 |
| `data.items[].value` | number &#124; null | 指标数值；未映射的原始记录为 null |
| `data.items[].unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.items[].measured_at` | string | 测量时间，需结合 time_source 判断是否来自手表 |
| `data.items[].requires_confirmation` | boolean | 是否需要管理员确认后才能保存 |
| `data.items[].source` | string | 数据或任务来源，具体取值依对象类型说明 |
| `data.items[].simulated` | boolean | 是否为模拟数据或模拟采集器 |
| `data.items[].sdk_payload` | object | 该记录最近一次保留的 SDK 原始扩展对象 |
| `data.items[].sdk_payload.<vendor_field>` | 任意 JSON 类型 | 厂家原始字段；其名称、类型和含义由对应手表 SDK 决定 |
| `data.items[].sdk_payloads` | object | 按 SDK 回调类型保存的完整扩展对象集合 |
| `data.items[].sdk_payloads.<vendor_field>` | 任意 JSON 类型 | 厂家原始字段；其名称、类型和含义由对应手表 SDK 决定 |
| `data.items[].source_record_id` | string | SDK 或模拟来源的原始记录标识，用于去重 |
| `data.items[].time_source` | string | 时间来源，device 为设备时间，received_at 为接收时间 |
| `data.items[].source_kind` | string | 产生此记录的 SDK 回调类型 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "items": [
      {
        "pending_id": "pending_example",
        "device_id": "AA:BB:CC:DD:EE:FF",
        "metric": "heart_rate",
        "value": 72,
        "unit": "bpm",
        "measured_at": "2026-11-02T08:00:00Z",
        "requires_confirmation": false,
        "source": "yucheng_sdk",
        "simulated": false,
        "sdk_payload": {},
        "sdk_payloads": {},
        "source_record_id": "example-source-001",
        "time_source": "device",
        "source_kind": "heart"
      }
    ]
  }
}
```

<a id="api-40"></a>
### 40. 管理员明确确认记录归属并入库

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/pending-measurements/{pending_id}/confirm` |
| 访问权限 | 家庭管理员 |
| 功能说明 | confirmed 必须为 true。member_id 省略时按测量时绑定归属；无法确定归属时需要明确传入。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `pending_id` | Path | string | 是 | 待确认数据的 ID | — |
| `confirmed` | Body | boolean | 是 | 是否明确确认；在授权接口中表示授予或撤销授权 | 可选：[true] |
| `member_id` | Body | string | 否 | 健康档案所属的家庭成员 ID | — |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "confirmed": true,
  "member_id": "member_example"
}
```

**返回参数（HTTP 201）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.record_id` | string | 健康测量记录 ID；事件对象中为发生变化的资源 ID |
| `data.member_id` | string | 健康档案所属的家庭成员 ID |
| `data.device_id` | string | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.metric` | string | 健康指标代码，见指标字典 |
| `data.value` | number &#124; null | 指标数值；未映射的原始记录为 null |
| `data.unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.measured_at` | string | 测量时间，需结合 time_source 判断是否来自手表 |
| `data.received_at` | string | 板端接收并保存该记录的时间 |
| `data.period_start` | string | 区间类记录开始时间，仅开始与结束不同的记录返回 |
| `data.source` | string | 数据来源：yucheng_sdk 实际 SDK，lab_test_input 模拟输入 |
| `data.simulated` | boolean | 是否为模拟数据或模拟采集器 |
| `data.confirmed` | boolean | 是否明确确认；在授权接口中表示授予或撤销授权 |
| `data.record_kind` | string | 记录类型：measurement 标准指标，sdk_record 未映射原始记录 |
| `data.source_kind` | string | 产生此记录的 SDK 回调类型 |
| `data.sdk_payload` | object | 该记录最近一次保留的 SDK 原始扩展对象 |
| `data.sdk_payload.<vendor_field>` | 任意 JSON 类型 | 厂家原始字段；其名称、类型和含义由对应手表 SDK 决定 |
| `data.sdk_payloads` | object | 按 SDK 回调类型保存的完整扩展对象集合 |
| `data.sdk_payloads.<callback>` | object | 动态 SDK 回调类型键，例如 heart；内部保留厂家原始字段 |
| `data.time_source` | string | 时间来源，device 为设备时间，received_at 为接收时间 |
| `data.source_record_id` | string | SDK 或模拟来源的原始记录标识，用于去重 |
| `data.quality` | string | 数据质量：valid 可用标准值，timestamp_unverified 时间未核实，unmapped_sdk_record 未映射 |
| `data.version` | integer | 对象版本号，具体用于记录版本或阈值并发控制 |
| `data.ownership_source` | string | 归属依据：binding_at_measurement_time 测量时绑定，user_confirmed_assignment 用户确认归属 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "record_id": "record_example",
    "member_id": "member_example",
    "device_id": "AA:BB:CC:DD:EE:FF",
    "metric": "heart_rate",
    "value": 72,
    "unit": "bpm",
    "measured_at": "2026-11-02T08:00:00Z",
    "source": "yucheng_sdk",
    "simulated": false,
    "confirmed": true,
    "quality": "valid"
  }
}
```

### 事件

<a id="api-41"></a>
### 41. 游标补查变化事件，支持同路径 WSS 升级

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `GET` |
| 请求路径 | `/v1/events` |
| 访问权限 | 家庭成员或管理员 |
| 功能说明 | after 默认 0，每次最多 100 项；next_sequence 为本次最后序号或原 after。事件是资源变化引用。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `after` | Query | integer | 否 | 读取该事件序号之后的变化，默认 0 | 默认：0；最小：0 |

请求 Body：无。

**返回参数（HTTP 200）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.items` | array<Event> | 本页业务记录数组，空数组表示没有记录 |
| `data.items[].sequence` | integer | 单条事件的递增序号 |
| `data.items[].member_id` | string &#124; null | 健康档案所属的家庭成员 ID |
| `data.items[].type` | string | 资源变化事件类型，例如 report.created 或 alert.updated |
| `data.items[].record_id` | string | 变化资源的 ID，具体资源类型根据 type 判断 |
| `data.items[].created_at` | string | 创建时间，ISO8601 |
| `data.next_sequence` | integer | 本次最后事件序号，下一次作为 after 传入 |

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "items": [
      {
        "sequence": 1,
        "member_id": "member_example",
        "type": "report.created",
        "record_id": "report_example",
        "created_at": "2026-11-02T08:00:00Z"
      }
    ],
    "next_sequence": 1
  }
}
```

### 调试专用

<a id="api-42"></a>
### 42. 仅 lab：提交明确标记的模拟读数，仍需确认

| 项目 | 内容 |
| --- | --- |
| 请求方法 | `POST` |
| 请求路径 | `/v1/lab/samples` |
| 访问权限 | 家庭管理员 |
| 功能说明 | 仅 lab 变体提供，板端无此接口。measured_at 省略时使用当前时间；source_record_id 是用于去重的样本来源 ID。返回待确认项或已经保存的去重记录。 |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 约束 / 默认值 |
| --- | --- | --- | --- | --- | --- |
| `metric` | Body | string | 是 | 健康指标代码，见指标字典 | 可选：["heart_rate", "steps", "distance", "calories", "deep_sleep_seconds", "light_sleep_seconds", "rem_sleep_seconds", "systolic_blood_pressure", "diastolic_blood_pressure", "blood_oxygen", "respiration_rate", "hrv", "blood_glucose_vendor", "temperature_integer", "temperature_fraction"] |
| `value` | Body | number | 是 | 指标数值；未映射的原始记录为 null | — |
| `source_record_id` | Body | string | 是 | SDK 或模拟来源的原始记录标识，用于去重 | 正则："^[A-Za-z0-9._-]{1,100}$" |
| `measured_at` | Body | string | 否 | 测量时间，需结合 time_source 判断是否来自手表 | 格式："date-time" |

Body 不接受表格之外的额外字段；子字段以点号表示 JSON 层级，不是带点号的实际参数名。

**请求 Body 示例**

```json
{
  "metric": "heart_rate",
  "value": 72,
  "source_record_id": "example-source-001"
}
```

**返回参数（HTTP 202）**

以下字段在统一响应的 `data` 内，`[]` 表示数组元素。

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.pending_id` | string | 待确认数据的 ID |
| `data.device_id` | string | 手表设备 ID，真实 SDK 通常使用蓝牙 MAC 地址 |
| `data.metric` | string | 健康指标代码，见指标字典 |
| `data.value` | number &#124; null | 指标数值；未映射的原始记录为 null |
| `data.unit` | string | 指标单位；未核实单位为 vendor_defined |
| `data.measured_at` | string | 测量时间，需结合 time_source 判断是否来自手表 |
| `data.requires_confirmation` | boolean | 是否需要管理员确认后才能保存 |
| `data.source` | string | 数据或任务来源，具体取值依对象类型说明 |
| `data.simulated` | boolean | 是否为模拟数据或模拟采集器 |
| `data.sdk_payload` | object | 该记录最近一次保留的 SDK 原始扩展对象 |
| `data.sdk_payload.<vendor_field>` | 任意 JSON 类型 | 厂家原始字段；其名称、类型和含义由对应手表 SDK 决定 |
| `data.sdk_payloads` | object | 按 SDK 回调类型保存的完整扩展对象集合 |
| `data.sdk_payloads.<vendor_field>` | 任意 JSON 类型 | 厂家原始字段；其名称、类型和含义由对应手表 SDK 决定 |
| `data.source_record_id` | string | SDK 或模拟来源的原始记录标识，用于去重 |
| `data.time_source` | string | 时间来源，device 为设备时间，received_at 为接收时间 |
| `data.source_kind` | string | 产生此记录的 SDK 回调类型 |

当同源数据已经入库时，data 改为「健康记录」结构，参见健康数据查询接口返回表；不再返回 pending_id。

**成功响应示例**

```json
{
  "status": "ok",
  "request_id": "request_example",
  "data": {
    "pending_id": "pending_example",
    "device_id": "lab-watch",
    "metric": "heart_rate",
    "value": 72,
    "unit": "bpm",
    "measured_at": "2026-11-02T08:00:00Z",
    "requires_confirmation": true,
    "source": "lab_test_input",
    "simulated": true,
    "sdk_payload": {},
    "sdk_payloads": {},
    "source_record_id": "example-source-001",
    "time_source": "device",
    "source_kind": "heart"
  }
}
```

## 三、事件 WebSocket

| 项目 | 内容 |
| --- | --- |
| 功能 | 持续推送家庭资源变化事件 |
| 地址 | `wss://{board_host}:18100/v1/events?after={sequence}` |
| 握手方法 | GET + 标准 WebSocket Upgrade 请求头 |
| 认证 | `Authorization: Bearer {token}`，不支持 Token query |
| 权限 | 家庭成员或管理员 |
| 成功状态 | 101 Switching Protocols |
| 消息格式 | 文本帧，与 GET /v1/events 响应包装及字段相同 |
| 连接限制 | 整个终端最多 2 条事件连接 |
| 心跳 | 约 15 秒 Ping；客户端应正常回复 Pong |

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 中文含义 | 默认值 |
| --- | --- | --- | --- | --- | --- |
| `after` | Query | integer | 否 | 查询此事件序号之后的记录 | 0 |

**返回消息字段**

| 返回字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `status` | string | 本次事件查询结果，ok 表示成功 |
| `request_id` | string | 事件查询的追踪 ID |
| `data` | object | 本次事件页 |
| `data.items` | array<Event> | 本页业务记录数组，空数组表示没有记录 |
| `data.items[].sequence` | integer | 单条事件的递增序号 |
| `data.items[].member_id` | string &#124; null | 健康档案所属的家庭成员 ID |
| `data.items[].type` | string | 资源变化事件类型，例如 report.created 或 alert.updated |
| `data.items[].record_id` | string | 变化资源的 ID，具体资源类型根据 type 判断 |
| `data.items[].created_at` | string | 创建时间，ISO8601 |
| `data.next_sequence` | integer | 本次最后事件序号，下一次作为 after 传入 |

## 四、字段取值字典

### 1. 健康指标

| metric | 中文含义 | unit |
| --- | --- | --- |
| `heart_rate` | 心率 | bpm |
| `steps` | 步数 | count |
| `distance` | 距离 | vendor_defined |
| `calories` | 热量 | vendor_defined |
| `deep_sleep_seconds` | 深睡时长 | s |
| `light_sleep_seconds` | 浅睡时长 | s |
| `rem_sleep_seconds` | 快速眼动睡眠时长 | s |
| `systolic_blood_pressure` | 收缩压 | mmHg |
| `diastolic_blood_pressure` | 舒张压 | mmHg |
| `blood_oxygen` | 血氧饱和度 | % |
| `respiration_rate` | 呼吸频率 | breaths/min |
| `hrv` | 心率变异性厂家值 | vendor_defined |
| `blood_glucose_vendor` | 厂家血糖值 | vendor_defined |
| `temperature_integer` | 温度整数部分厂家值 | vendor_defined |
| `temperature_fraction` | 温度小数部分厂家值 | vendor_defined |
| `sdk_record` | 未映射的 SDK 原始记录，value=null | vendor_defined |

vendor_defined 表示尚未核实厂家单位，不应直接按标准单位换算。SDK 原始动态字段不属于固定协议；其内部名称与含义以该设备 SDK 回调为准。

### 2. 分析及预警状态

| 代码 | 中文含义 |
| --- | --- |
| INPUT_REVIEW_REQUIRED | 输入需要复核，例如记录过期 |
| ATTENTION | 存在需要关注的规则项 |
| OBSERVE | 存在建议持续观察的趋势项 |
| NO_RULE_TRIGGERED | 没有规则触发，不代表已证明健康 |
| unread | 预警未处理 |
| read | 预警已读 |
| ignored | 预警已忽略 |
| active（预警查询条件） | 当前等价于 unread |

### 3. 常见错误代码

| HTTP 状态 | error.code | 中文含义 |
| --- | --- | --- |
| 401 | AUTH_REQUIRED | 访问令牌缺失、无效、过期或被撤销 |
| 401 | PAIRING_INVALID | 配对码无效、已使用、过期或被新码替换 |
| 403 | ADMIN_REQUIRED | 当前操作要求家庭管理员权限 |
| 400 | CURSOR_INVALID | 分页游标格式不合法 |
| 400 | INPUT_INVALID / FIELD_NOT_ALLOWED | 参数值或字段名不合法 |
| 404 | ROUTE_NOT_FOUND | 不存在该方法和路径组合 |
| 409 | LAST_ADMIN_REQUIRED | 不能移除或降级最后一名管理员 |
| 409 | MEMBER_HAS_NO_DEVICE | 该成员未绑定手表 |
| 409 | DEVICE_SELECTION_REQUIRED | 有多台设备，需要明确指定 device_id |
| 409 | DEVICE_MEMBER_MISMATCH | 指定设备不属于该成员 |
| 409 | DEVICE_DISCONNECTED / DEVICE_NOT_CONNECTED | 设备未连接或与指定设备不符 |
| 409 | SDK_BUSY | SDK 已有命令执行中 |
| 409 | LAB_HAS_NO_BLUETOOTH | lab 变体没有真实蓝牙采集能力 |
| 409 | NO_CONFIRMED_DATA | 所选时间范围没有已确认报告输入 |
| 409 | CONFIGURATION_CHANGED | 阈值版本已变更 |
| 409 | SOURCE_OWNER_CONFLICT | 确认归属与已保存记录或测量时绑定冲突 |
| 422 | NO_SUPPORTED_MEASUREMENTS | 没有当前规则支持的分析指标 |
| 503 | SDK_NOT_READY / ANALYSIS_NOT_READY / SERVICE_UNAVAILABLE | 相关服务未就绪或执行失败 |
| 503 | EVENT_STREAM_LIMIT | 事件长连接超过终端上限 |

**任务 error_code**（查询任务返回 HTTP 200 时，也需读取任务 status）：

| error_code | 中文含义 |
| --- | --- |
| SDK_SYNC_PARTIAL_FAILURE | 部分 SDK 历史类型读取失败 |
| SDK_COMMAND_TIMEOUT | SDK 命令执行超时 |
| SYNC_INTERRUPTED | 服务重启或缓存丢失，无法继续追踪原读取命令 |
| CONFIRMATION_NOT_COMPLETED | 待确认数据已丢失或过期，未完成保存 |


<a id="headless-additions"></a>
## 无屏与续期新增接口

成功使用统一 `status/request_id/data` 包装；错误使用 `status/request_id/error.code`。所有时间字段为 UTC ISO8601、带 Z，可带毫秒。

认领、恢复和续期需要请求头 `Idempotency-Key`：客户端生成并保存至少 128 位随机值，建议 UUID；响应丢失时用原凭据和原 key 在 120 秒内重试。Body 不含 terminal_id。

### N01. 无需登录查询初始化状态

`GET /v1/setup/status`

权限：无需 Token。



**请求参数**

| 参数 | 位置 | 类型 | 必填 | 中文含义 |
| --- | --- | --- | --- | --- |
| — | — | — | — | 无参数 |

**返回字段（HTTP 200，均位于 data 内）**

| 字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.terminal_id` | string | 盒子稳定设备 ID，切网后识别同一盒子 |
| `data.claimed` | boolean | 是否已被认领 |
| `data.api_version` | string | 接口版本，当前 2.1.0 |
| `data.setup_state` | string | 初始化状态；取值：initializing, ap_ready, joining, lan_ready, unavailable |
| `data.capabilities` | object | 当前网络能力与权限 |
| `data.capabilities.wifi_scan` | boolean | 当前是否有 Wi-Fi 扫描权限和入口 |
| `data.capabilities.wifi_configure` | boolean | 是否有系统/设备所有者级配网入口；实际连接结果以任务为准 |
| `data.capabilities.ap_sta_concurrent` | boolean / null | 热点/STA 并发验证结果，未知为 null |

### N02. 使用机身固定配对码登录为管理员

`POST /v1/setup/claim`

权限使用盒子的机身固定配对码。

首次登录建立盒子管理员，后续使用固定码登录会创建独立的管理员账号。相同 key 与 code 可在 120 秒内重取同次结果。请求无需传入 `terminal_id`。

**请求参数**

| 参数 | 位置 | 类型 | 必填 | 中文含义 |
| --- | --- | --- | --- | --- |
| `Idempotency-Key` | header | string | 是 | 客户端请求前生成并保存的至少 128 位随机值，建议 UUID；响应丢失原样重试，窗口 120 秒。 |
| `code` | Body | string | 是 | 机身初始绑定码，与两分钟临时邀请配对码用途不同 |

**返回字段（HTTP 201，均位于 data 内）**

| 字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.token` | string | 复制此字段原文到 Apifox Auth 的 Bearer Token 输入框；不要加 {{}}、引号或 Bearer 前缀。 |
| `data.terminal_id` | string | 盒子稳定设备 ID |
| `data.identity` | object | 账号身份与当前权限 |
| `data.identity.account_id` | string | 登录账号 ID |
| `data.identity.member_id` | string / null | 关联的健康档案 ID |
| `data.identity.family_id` | string | 家庭 ID |
| `data.identity.role` | string | 角色：admin 管理员，member 普通成员；取值：admin, member |
| `data.identity.active` | boolean | 账号是否有效 |
| `data.identity.permissions` | object | 权限集合 |
| `data.identity.permissions.read_family_health` | boolean | 是否可读全家健康数据 |
| `data.identity.permissions.manage_family` | boolean | 是否可管理家庭档案和权限 |
| `data.expires_at` | string | 访问 Token 到期时间，签发后 30 天 |
| `data.refresh_token` | string | 本客户端专用续期凭据；安全保存 |
| `data.refresh_expires_at` | string | 续期凭据到期时间，成功轮换后滚动 180 天 |
| `data.claimed` | boolean | 盒子已认领，固定为 true |

### N03. 管理员请求一次 Wi-Fi 扫描

`POST /v1/setup/wifi/scans`

权限：家庭管理员 Token。

扫描可能受权限或限流影响；60 秒内查询结果，不用旧缓存冒充新扫描。

**请求参数**

| 参数 | 位置 | 类型 | 必填 | 中文含义 |
| --- | --- | --- | --- | --- |
| — | — | — | — | Body 为空对象 {} |

**返回字段（HTTP 202，均位于 data 内）**

| 字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.scan_id` | string | 本次扫描任务 ID |
| `data.status` | string | 任务状态；取值：accepted, running, succeeded, failed |
| `data.created_at` | string | 创建时间 |
| `data.finished_at` | string | 结束时间，未结束时省略 |
| `data.error_code` | string | 失败原因，仅失败时返回 |
| `data.networks` | array | 本次新扫描结果，运行中或失败时可省略 |
| `data.networks[].ssid` | string | Wi-Fi 名称，隐藏网络可能为空 |
| `data.networks[].bssid` | string / null | 接入点 MAC 地址 |
| `data.networks[].security` | string | 认证方式；取值：open, wpa2_psk, wpa3_sae, wpa2_wpa3_transition, unsupported |
| `data.networks[].signal_dbm` | integer / null | 信号强度 dBm，通常为负数 |
| `data.networks[].connectable` | boolean | 认证方式可支持，不保证密码正确或硬件可用 |

### N04. 管理员查询本次 Wi-Fi 扫描

`GET /v1/setup/wifi/scans/{scan_id}`

权限：家庭管理员 Token。



**请求参数**

| 参数 | 位置 | 类型 | 必填 | 中文含义 |
| --- | --- | --- | --- | --- |
| `scan_id` | path | string | 是 | 本次任务 ID |

**返回字段（HTTP 200，均位于 data 内）**

| 字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.scan_id` | string | 本次扫描任务 ID |
| `data.status` | string | 任务状态；取值：accepted, running, succeeded, failed |
| `data.created_at` | string | 创建时间 |
| `data.finished_at` | string | 结束时间，未结束时省略 |
| `data.error_code` | string | 失败原因，仅失败时返回 |
| `data.networks` | array | 本次新扫描结果，运行中或失败时可省略 |
| `data.networks[].ssid` | string | Wi-Fi 名称，隐藏网络可能为空 |
| `data.networks[].bssid` | string / null | 接入点 MAC 地址 |
| `data.networks[].security` | string | 认证方式；取值：open, wpa2_psk, wpa3_sae, wpa2_wpa3_transition, unsupported |
| `data.networks[].signal_dbm` | integer / null | 信号强度 dBm，通常为负数 |
| `data.networks[].connectable` | boolean | 认证方式可支持，不保证密码正确或硬件可用 |

### N05. 管理员提交家庭 Wi-Fi 连接任务

`POST /v1/setup/wifi/connections`

权限：家庭管理员 Token。

先发响应再切网。保存 connection_id，回到家庭网按 terminal_id 重新发现后查询。同请求 ID 不同参数返回 409；不同任务并发返回 NETWORK_BUSY。

**请求参数**

| 参数 | 位置 | 类型 | 必填 | 中文含义 |
| --- | --- | --- | --- | --- |
| `client_request_id` | Body | string | 是 | 客户端生成并保存的请求 ID；同 ID 同参数重试不重复切网 |
| `ssid` | Body | string | 是 | 目标网络名称，UTF-8 最多 32 字节 |
| `security` | Body | string | 是 | 认证方式；取值：open, wpa2_psk, wpa3_sae, wpa2_wpa3_transition |
| `password` | Body | string | 否 | 非开放网络必填，UTF-8 编码后 8–63 字节；开放网络不填 |
| `hidden` | Body | boolean | 否 | 是否为隐藏网络 |
| `bssid` | Body | string | 否 | 可选指定无线接入点 |

**返回字段（HTTP 202，均位于 data 内）**

| 字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.connection_id` | string | 连接任务 ID，切网后继续查询同一任务 |
| `data.client_request_id` | string | 提交时的客户端请求 ID |
| `data.status` | string | 任务状态；取值：accepted, connecting, succeeded, failed |
| `data.target_ssid` | string | 本次目标网络名称 |
| `data.created_at` | string | 创建时间 |
| `data.finished_at` | string | 结束时间，未结束时省略 |
| `data.ap_may_disconnect` | boolean | 执行时热点可能断开，先保存凭据和任务 ID |
| `data.error_code` | string | 失败原因，仅失败时返回 |
| `data.address` | string | 成功加入局域网后取得的 IPv4，可能随后变化 |
| `data.service_port` | integer | HTTPS/WSS 端口，18100 |

### N06. 管理员查询 Wi-Fi 连接任务

`GET /v1/setup/wifi/connections/{connection_id}`

权限：家庭管理员 Token。

结果保存 24 小时。succeeded 表示盒子加入目标网络并取得地址，不代表外网可用或前端已重新发现。

**请求参数**

| 参数 | 位置 | 类型 | 必填 | 中文含义 |
| --- | --- | --- | --- | --- |
| `connection_id` | path | string | 是 | 本次任务 ID |

**返回字段（HTTP 200，均位于 data 内）**

| 字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.connection_id` | string | 连接任务 ID，切网后继续查询同一任务 |
| `data.client_request_id` | string | 提交时的客户端请求 ID |
| `data.status` | string | 任务状态；取值：accepted, connecting, succeeded, failed |
| `data.target_ssid` | string | 本次目标网络名称 |
| `data.created_at` | string | 创建时间 |
| `data.finished_at` | string | 结束时间，未结束时省略 |
| `data.ap_may_disconnect` | boolean | 执行时热点可能断开，先保存凭据和任务 ID |
| `data.error_code` | string | 失败原因，仅失败时返回 |
| `data.address` | string | 成功加入局域网后取得的 IPv4，可能随后变化 |
| `data.service_port` | integer | HTTPS/WSS 端口，18100 |

### N07. 自动续期并轮换客户端凭据

`POST /v1/sessions/refresh`

权限：有效续期凭据。

不需要未过期的访问 Token。自动调用并原子保存新凭据；退出登录撤销本客户端整条会话链。

**请求参数**

| 参数 | 位置 | 类型 | 必填 | 中文含义 |
| --- | --- | --- | --- | --- |
| `Idempotency-Key` | header | string | 是 | 客户端请求前生成并保存的至少 128 位随机值，建议 UUID；响应丢失原样重试，窗口 120 秒。 |
| `refresh_token` | Body | string | 是 | 当前客户端保存的续期凭据 |

**返回字段（HTTP 200，均位于 data 内）**

| 字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.token` | string | 复制此字段原文到 Apifox Auth 的 Bearer Token 输入框；不要加 {{}}、引号或 Bearer 前缀。 |
| `data.terminal_id` | string | 盒子稳定设备 ID |
| `data.identity` | object | 账号身份与当前权限 |
| `data.identity.account_id` | string | 登录账号 ID |
| `data.identity.member_id` | string / null | 关联的健康档案 ID |
| `data.identity.family_id` | string | 家庭 ID |
| `data.identity.role` | string | 角色：admin 管理员，member 普通成员；取值：admin, member |
| `data.identity.active` | boolean | 账号是否有效 |
| `data.identity.permissions` | object | 权限集合 |
| `data.identity.permissions.read_family_health` | boolean | 是否可读全家健康数据 |
| `data.identity.permissions.manage_family` | boolean | 是否可管理家庭档案和权限 |
| `data.expires_at` | string | 访问 Token 到期时间，签发后 30 天 |
| `data.refresh_token` | string | 本客户端专用续期凭据；安全保存 |
| `data.refresh_expires_at` | string | 续期凭据到期时间，成功轮换后滚动 180 天 |

### N08. 本机受控窗口内恢复管理员

`POST /v1/setup/recovery/claim`

权限：本机已打开的恢复窗口及机身 code。

需受控 USB 工具先开启本机 5 分钟一次性窗口。标签 code 单独无效。保留家庭健康数据，撤销所有旧会话。

**请求参数**

| 参数 | 位置 | 类型 | 必填 | 中文含义 |
| --- | --- | --- | --- | --- |
| `Idempotency-Key` | header | string | 是 | 客户端请求前生成并保存的至少 128 位随机值，建议 UUID；响应丢失原样重试，窗口 120 秒。 |
| `code` | Body | string | 是 | 机身初始绑定码，与两分钟临时邀请配对码用途不同 |

**返回字段（HTTP 201，均位于 data 内）**

| 字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.token` | string | 复制此字段原文到 Apifox Auth 的 Bearer Token 输入框；不要加 {{}}、引号或 Bearer 前缀。 |
| `data.terminal_id` | string | 盒子稳定设备 ID |
| `data.identity` | object | 账号身份与当前权限 |
| `data.identity.account_id` | string | 登录账号 ID |
| `data.identity.member_id` | string / null | 关联的健康档案 ID |
| `data.identity.family_id` | string | 家庭 ID |
| `data.identity.role` | string | 角色：admin 管理员，member 普通成员；取值：admin, member |
| `data.identity.active` | boolean | 账号是否有效 |
| `data.identity.permissions` | object | 权限集合 |
| `data.identity.permissions.read_family_health` | boolean | 是否可读全家健康数据 |
| `data.identity.permissions.manage_family` | boolean | 是否可管理家庭档案和权限 |
| `data.expires_at` | string | 访问 Token 到期时间，签发后 30 天 |
| `data.refresh_token` | string | 本客户端专用续期凭据；安全保存 |
| `data.refresh_expires_at` | string | 续期凭据到期时间，成功轮换后滚动 180 天 |
| `data.claimed` | boolean | 盒子已认领，固定为 true |

## 逐设备状态补充

`GET /v1/devices/status` 新增以下字段；原单表字段继续保留，多目标时原单值字段为 null。

| 字段 | 类型 | 中文含义 |
| --- | --- | --- |
| `data.collector.connected_count` | integer | 当前已连接设备数 |
| `data.collector.connections` | array | 逐设备状态数组 |
| `data.collector.connections[].device_id` | string | 手表设备 ID |
| `data.collector.connections[].member_id` | string / null | 绑定的成员 ID，未绑定为 null |
| `data.collector.connections[].state` | string | 该设备连接状态 |
| `data.collector.connections[].auto_connect` | boolean | 是否自动重连目标 |
| `data.collector.connections[].active_command_id` | string / null | 执行中的命令，无任务为 null |
| `data.collector.connections[].last_sync_at` | string / null | 最近成功同步时间，未知为 null |
| `data.collector.connections[].last_error` | string / null | 该设备最近错误，未知为 null |

`POST /v1/device-commands` 沿用 scan/connect/disconnect/sync。多人场景 sync/disconnect 必须传 device_id；有歧义返回 DEVICE_SELECTION_REQUIRED。当前适配器超过容量返回 CONNECTION_CAPACITY_REACHED。

扫描命令查询新增 devices 数组，包含 device_id、name、rssi、last_seen_at、bound_member_id；另返回 scan_completed_at。只表示该命令发现的设备，扫描结果 60 秒后返回 COMMAND_EXPIRED。

解绑/换绑停止目标设备的采集和自动重连，清理其未确认数据，保留已确认历史。已授权新读数自动入库；授权前历史和 pending 仍需确认。血糖/温度仍为 vendor_defined 原值，不能直接当作标准单位。

Wi-Fi 连接任务失败后尝试恢复旧网络或配置热点；连接结果保存 24 小时。Android 无法可靠备份的已有同名保存网络不覆盖其口令，返回 WIFI_SAVED_NETWORK_CONFLICT。开放网络无需 password，当前加密网络支持 8–63 字节口令，不支持企业认证。

退出 `DELETE /v1/sessions/current` 撤销本客户端整条访问/续期链。恢复管理员会撤销所有旧客户端会话；健康数据和家庭档案保留。

服务发现：DNS-SD 服务类型 `_family-health._tcp.`，端口从服务解析，当前 18100；TXT 只含 terminal_id、api_version，不广播 code、Token、密码或健康数据。首次发送秘密前按标签校验 TLS 指纹。
