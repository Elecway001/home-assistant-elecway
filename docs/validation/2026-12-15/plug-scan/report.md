# Plug 网段扫描与 mDNS 验证

- 增加 Elecway plug (scan network) 入口：CIDR 或单 IP -> 只读 HTTP 检测 -> 选择插座 -> 无 mDNS 序列号时填写序列号 -> 确认添加。保留 EwayPlug-*._http._tcp.local. 自动发现匹配。
- 每台 HTTP 探测总超时 2 秒、并发 64，CIDR 复用 1024 主机上限。结果按 IP 保留，避免固定 MAC 合并多台插座；配置仍以产品序列号唯一标识，过滤已配置地址。
- HA 2026.12.2、Python 3.14、仓库锁定 pytest-homeassistant 2026.11.0：101 passed、2 xfailed、20 个快照通过，20.20 秒。新增扫描选择/添加、非法网段、空结果、相同 MAC 多 IP、超时与并发限制、已配置过滤测试，10.100.201.150 实机只读扫描添加通过。之前两项 CT 缺陷仍为 strict xfail。
- 本机 WLAN 10.100.200.103 实际收到 EwayPlug-SP9DD24F5D160._http._tcp.local.，server EwayPlug-SP9DD24F5D160.local.，地址 10.100.201.150，端口 80，TXT gen=2。现有匹配规则能够识别它，不是名称匹配失败。
- HA 主机 enp5s0=172.16.129.181/23，路由 10.100.201.150 经 172.16.129.254，HA 容器使用 host 网络。独立 8 秒 mDNS 浏览实测没有找到插座广播；当前电脑能收到不代表 HA 网段也能收到。要让 HA 通过 mDNS 自动发现，需要同一局域网或网关 mDNS 转发；本次未修改网关。
- HTTP 网段扫描不依赖广播。它不能从写死的 HTTP MAC/ID 恢复产品序列号；若未通过 mDNS 获取身份，则要求用户填写真实序列号，不以 IP 或固定 MAC 冒充。旧固件继电器控制的 mDNS 地址核对仍保留，未绕过。
- 部署版本 1.2.0；代码测试完成后仅调整 manifest 版本元数据。未操作真实插座继电器。

部署后 HA 配置检查退出码 0、重启成功、HTTP 200、26 个集成文件散列一致。旧版保存在 /opt/homeassistant/elecway-scan-previous-20261215-032142，备份包为 /opt/homeassistant/backups/elecway-scan-before-20261215-032142.tar.gz。临时测试容器/venv 已清理；尚未提交或推送本次插座及扫描代码。
