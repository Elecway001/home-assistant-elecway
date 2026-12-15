# BL0942 插座适配验证

实现基于 HA 集成提交 fd7a9f5。固件参照 C:/Code/Switch/PLUG/PLUG/Net_SW_C3_Model-V16_19_led_bl0942_export/Net_SW_C3_Model-V16_19_led，未修改插座固件源码。

## 接入

- 本地 WLAN 10.100.200.103 实际搜索到 `EwayPlug-SP9DD24F5D160._http._tcp.local.`，解析为 10.100.201.150、HTTP 80、序列号 SP9DD24F5D160。
- GET Shelly.GetDeviceInfo 返回 SPSW-004PE16EU 和固定占位 MAC F008D1D8B8B8，不能用这个 MAC 区分多台插座。集成使用 plug_<序列号> 作为配置/设备/实体标识；手动添加也必须提供序列号。
- mDNS 搜索与储能、CT 并发，插座出现在同一设备列表；后台自动发现需确认。发现过程还检查实际 Switch.GetStatus 的 output、voltage、current、apower，避免把 CT 的 SPSW 型号误认成插座。
- 每个插座创建 1 个 outlet 开关、8 个数值传感器：电压、电流、功率、功率因数、频率、正向电量、反向电量、温度。固件电量已为 kWh，不按原生 Shelly 的 Wh 再除以 1000。缺失/可选字段保持 unknown；固件会在功率因数为零时省略 pf。
- Switch.Set?id=0&on=true/false 执行命令；串行化命令，检查 was_on 应答，再刷新真实状态，失败不乐观更新。旧占位 MAC 固件在发命令前还必须解析其确切序列号的 mDNS 服务，核对当前地址和端口；无法核对则拒绝发命令。有独立 MAC 的设备在命令前核对 MAC。
- 不使用 aggregate Shelly.GetStatus 的占位继电器、能量和诊断信息；未增加固件升级、恢复出厂、配网或保护阈值设置。

## 测试

- 隔离容器，HA 2026.12.2 源码，Python 3.14.10，pytest-homeassistant 采用仓库锁定的 2026.11.0。通过 PYTHONPATH=/usr/src/homeassistant 明确选择当前镜像 HA 源码，日志记录版本。
- 完整结果：92 passed、2 xfailed，20 个快照通过，17.06 秒。
- 插座模拟 HTTP 测试覆盖开/关查询参数和真实状态刷新、命令失败、MAC/旧 mDNS 地址不匹配阻止命令、相同占位 MAC 的多设备隔离、离线恢复、可选字段恢复、mDNS 名称/解析、添加列表及自动确认。
- 插座实机 10.100.201.150 仅做只读 RPC、重复状态读取、手动添加和自动发现确认流程（注入已知真实服务信息，然后实际 HTTP 验证）、9 个实体数值与协调器快照核对、卸载。实际读到继电器开启、电压约 229 V、频率约 49.92 Hz、温度约 27.9°C；上电状态可能变化，不作为固定测试值。
- 真实插座未发送 Switch.Set、Toggle、ResetCounters 或配置写命令；未验证实际带负载切换效果。继电器控制仅在模拟 HTTP 设备上执行测试。
- 原有储能测试、两类 CT 实机测试都运行。两个 strict xfail 仍是此前 CT 的身份缓存与诊断实体补注册缺陷，并非本次新问题，也不计为通过。

## 复现与部署状态

安装 requirements-test.txt 后运行 python -m pytest -q tests -ra。ELECWAY_LIVE_PLUG=1 开启只读插座实机测试；默认主机 10.100.201.150、序列号 SP9DD24F5D160，可分别用 ELECWAY_LIVE_PLUG_HOST 和 ELECWAY_LIVE_PLUG_SERIAL 覆盖。其他实机模块沿用 ELECWAY_LIVE_CT=1 和 ELECWAY_LIVE_SINGLE_CT=1。

临时容器/venv 已清理，正式 homeassistant 保持运行。适配代码未部署到正式 HA，尚未提交或推送 GitLab。
