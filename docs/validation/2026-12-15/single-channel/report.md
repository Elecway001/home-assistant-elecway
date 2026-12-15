# 单路 CT 适配及 mDNS 发现验证

实现基于 HA 集成提交 120eb53；固件接口对照 Net_CT_C3_Model_V1907 当前源码。

## 接入行为

- 三相 ELECWAY-3CT 系列保持 POST /rpc、result 响应对象及原有实体 ID。
- 单路 ELECWAY-CT* 和旧 SPSW-* 使用 GET /rpc/<method>，原始 JSON 响应。设备识别必须验证 EM1.GetStatus?id=0 和 EM1Data.GetStatus?id=0，避免仅凭 SPSW 前缀接受普通开关。
- 单路电压、电流、有符号有功功率、视在功率、功率因数、频率、正反向累计电量及可选实际温度映射为实体。电量已经是 kWh，不再换算。忽略单路固件 Shelly.GetStatus 中的占位系统/WiFi/开关字段。
- 添加 Elecway 时，储能与 CT 的 mDNS 查询并发进行，CT 出现在同一设备列表中；自动 zeroconf 通知也支持确认添加。保留手工 IP 和网段扫描。
- 匹配服务类型 _http._tcp.local. 和 _etc._udp.local.，名称前缀 EwayCT-、elecway-ct、elecway-3ct（忽略大小写）。用户提供的 EwayCT-CT25090100001._http._tcp.local.._http._tcp.local. 名称也有匹配测试；不从服务名推断 MAC。
- _http 使用广播的 HTTP 端口；_etc 的 UDP 3333 不可用于 HTTP，改用 HTTP 80。设备仍需通过 HTTP 型号/MAC 验证；已配置 MAC 隐藏或更新地址，不重复添加。

## 验证

- 默认隔离测试（HA 2026.11.0）：69 passed、2 skipped、2 xfailed，20 个快照通过。两个 skipped 是默认关闭的实机模块。
- HA 2026.12.2 源码及实机全套：76 passed、2 xfailed，20 个快照通过，20.56 秒。pytest-homeassistant 框架仍为仓库锁定的 2026.11.0；通过 PYTHONPATH=/usr/src/homeassistant 加载当前镜像 HA 2026.12.2，日志包含版本。
- 单路实机 10.100.201.227：SPSW-004PE16EU、MAC F09E9E929192；验证 GET 检测、连续读取、单 IP 发现、手动/扫描配置流程、实体数值映射和卸载。首次读取时功率/电压/电流为 0，固件上报 out_of_range:voltage；累计正向 2.43 kWh、反向 0.41 kWh，并返回真实温度。这只证明协议和数值映射，不代表独立计量精度验证。
- 原三相实机 10.100.200.155：原有 4 个实机测试仍通过。
- mDNS 测试使用模拟广播/解析，覆盖重复服务后缀、无关设备过滤、HTTP 与 UDP 端口选择、取消清理、列表显示、确认添加、重复过滤及地址更新。随后从本地 WLAN 10.100.200.103 实际发现目标 10.100.201.227 的 EwayCT-CT25101800061._etc._udp.local. 广播，UDP 3333、gen=2；HA 主机的多播可达性仍未确认，也未实际更改设备 IP。
- 2 项 strict xfail 仍是此前已知问题：成功轮询之间替换设备时身份缓存不失效；wifi 从 null 变为对象但顶层键不变时诊断实体不补注册。本次未将其当作通过。

## 复现

安装 requirements-test.txt 后，默认运行 python -m pytest -q tests -ra。设置 ELECWAY_LIVE_SINGLE_CT=1 启用单路实机测试；可通过 ELECWAY_LIVE_SINGLE_HOST 指定地址（默认 10.100.201.227）。ELECWAY_LIVE_CT=1 启用原三相实验室设备测试。

测试在 172.16.129.181 的临时隔离容器中执行，未安装到正在运行的 HA、未修改电表配置。测试结束后临时 venv 和容器已删除；正式 homeassistant 保持运行。本报告与适配源码、测试一起提交到 GitLab。
