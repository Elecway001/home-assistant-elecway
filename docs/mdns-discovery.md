# Elecway mDNS 匹配规则

打开“添加 Elecway”时，并发搜索储能和 CT，找到的设备出现在同一列表。HA 的后台 Zeroconf 发现也按 manifest 规则生成确认流程；不会未经用户确认就添加设备。mDNS 需要网络允许多播，通常要求同一局域网或配置了 mDNS 转发。

| 设备 | 服务类型 | 服务名称前缀 | HTTP 端口 |
| --- | --- | --- | --- |
| 插座 | `_http._tcp.local.` | `EwayPlug-`（忽略大小写） | 广播的 HTTP 服务端口 |
| 储能 | `_http._tcp.local.` | `EwayEnergyStorage-` | 广播的服务端口 |
| CT | `_http._tcp.local.` | `EwayCT-`、`elecway-ct`、`elecway-3ct` | 广播的 HTTP 服务端口 |
| CT | `_etc._udp.local.` | `EwayCT-`、`elecway-ct`、`elecway-3ct` | 固定 HTTP 80，不能使用广播的 UDP 3333 |

CT 名称前缀匹配忽略大小写；完整名称还须以对应服务后缀结尾。名字中间重复了服务后缀仍可通过名称筛选，例如 `EwayCT-CT25090100001._http._tcp.local.._http._tcp.local.`。最终身份来自 HTTP 响应，不从实例名称推断序列号或 MAC。

## CT 二次验证和去重

1. 解析 mDNS 得到地址，并使用上表的 HTTP 端口调用 `Shelly.GetDeviceInfo`。
2. 必须返回非空 MAC，型号须以 `ELECWAY-3CT`、`ELECWAY-CT` 或 `SPSW-` 开头（忽略大小写）。
3. `ELECWAY-CT*` 和旧 `SPSW-*` 单路固件，还必须能读取有效的 `EM1.GetStatus?id=0` 与 `EM1Data.GetStatus?id=0`。仅有 SPSW 型号的普通开关不会因此被接纳。
4. 以 `ct_<MAC>` 作为配置唯一标识。已配置 CT 从添加列表中过滤；自动再发现同一 MAC 时更新地址/端口，不重复创建设备。
5. 用户选择 CT 或收到自动发现后，确认才完成添加。HTTP 无法连接或验证不通过的设备不会被当作有效 CT。

## 本地实测

2026-12-15，从本地 WLAN `10.100.200.103` 浏览 `_http._tcp.local.`、`_etc._udp.local.`，实际发现：

| IP | 广播名称 | 服务类型 | 广播端口 |
| --- | --- | --- | --- |
| `10.100.201.227` | `EwayCT-CT25101800061._etc._udp.local.` | `_etc._udp.local.` | UDP 3333 |
| `10.100.200.48` | `EwayCT-CT25090100001._http._tcp.local.` | `_http._tcp.local.` | HTTP 80 |
| `10.100.200.155` | `Elecway-3CT150-B54E4D800E0._http._tcp.local.` | `_http._tcp.local.` | HTTP 80 |

`10.100.201.227` 还返回旧型号 `SPSW-004PE16EU`，且两个 EM1 接口均可访问，符合当前完整匹配条件。本轮本地浏览未发现该 IP 的 `_http._tcp` 服务。以上验证了当前电脑能收到广播；不代表另一台 HA 主机一定能跨网络收到相同广播。

自动发现逻辑、端口选择、重复后缀、确认流程和去重有模拟测试；HTTP 接入有单路及三相实机测试。详细记录见 [适配验证报告](validation/2026-12-15/single-channel/report.md)。

## 插座身份与功能验证

插座的 `Shelly.GetDeviceInfo` 同样可能返回 SPSW-*，但必须通过 `Switch.GetStatus?id=0` 的实际布尔 output 和功率/电压/电流字段验证。CT 与插座按服务名称分类，不把 EwayPlug 名称当作 CT mDNS 服务。

这版 BL0942 固件将 MAC 固定为 F008D1D8B8B8，插座采用 plug_<产品序列号> 唯一标识。执行旧固件的继电器命令前，重新解析该序列号对应的 mDNS 服务并核对 HTTP 地址和端口；无法核对则拒绝控制。

本地实测 `EwayPlug-SP9DD24F5D160._http._tcp.local.` 对应 `10.100.201.150:80`。实际功率、温度、电量来自 Switch.GetStatus，不使用聚合状态中的占位值。

### 1.2.1 IP-only 补充

手动 IP 和网段扫描不再要求输入序列号。可自动取得 mDNS 序列号时仍采用它；否则采用独立 MAC 或按 IP/端口绑定的内部标识，避免共享固定 MAC 合并设备。原有 mDNS 身份的配置仍保留命令前核对，新地址绑定配置则在核对 HTTP 设备信息及实际插座状态后针对该地址执行命令。地址绑定不是物理身份验证，旧固件应保持地址稳定。
