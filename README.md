# HYSONIX FlightScope

## 2.3 使用说明

## 从已有日志得到测试报告

1. 点击「打开日志」，选择 ULog（.ulg）或 FlightScope 三列 CSV（timestamp_us、key、value）。无需重新播放完整日志或点击「开始测试」。后者会建立独立测试项目。
2. 在「测试 → 测试资料」补填人员、地点、机号、目的、结论等。程序优先读取启动 UTC 时间和日志起点，或根据 GPS 时间估计。无法确定的时间留空。GPS 取首个合格定位，无可靠经纬度时留空。
3. 在时间图左键拖到关注时刻，按 F8 或点击「＋事件」。在「测试 → 事件列表与编辑」双击说明修改，选择人工事件可删除，勾选决定是否推荐上首页，点保存生效。自动事件可以补充说明，原始日志不会被改写。
4. 单击事件列表的时间、使用底部事件下拉框或点击图上方事件菱形可定位。图上同时至多突出 40 条，密集区请放大或使用完整事件列表。可通过「分析 → 图上显示事件标记」开关。
5. 全段导出直接选「文件 → 导出测试记录 XLSX」。只分析一段时先点 A/B，拖动两条线，再选择「当前选区」。也可在「分析 → 分析范围」输入秒数。检测到架次时还可按架次分别导出。没有双游标时请核对导出框显示的起止秒数。
6. Excel 首页按一张 A4 纵向排版，选中事件按时间最多展示六条。事件明细和异常记录按横向 A4 续页打印，附架次、字段统计、参数、状态历史及测试资料。离线另附飞行统计。只需要事件时用「文件 → 导出事件 CSV」，支持全段和当前选区。

离线批注和测试资料按文件内容摘要保存在本机 HYSONIX/FlightScope2/reviews 下。Windows 默认根目录为 %LOCALAPPDATA%，WSL 默认为 ~/.config，设置 FLIGHTSCOPE_HOME 可指定统一目录。同一文件改名或移动后仍可恢复，文件内容改变会建立新记录。将程序发送给别人时不含本机的个人批注。跨机器使用时可单独带上相应 JSON。

## 曲线与同步

| 操作 | 功能 |
|---|---|
| 左键点击或按住拖动绘图区 | 定位时间，松开固定。仅移动鼠标不改变读数 |
| 图例单击 / 双击 | 隐藏或恢复 / 仅看这一条，再双击还原 |
| 图例右键 | 改名、颜色、线宽、移除 |
| 中键按住拖动 / 双击 | 平移 / 恢复自动范围 |
| 滚轮 / Ctrl + 滚轮 / Shift + 滚轮 | 双轴 / 仅横轴 / 仅纵轴缩放 |
| 取消「同步」 | 当前图单独观察，重新勾选后加入同步组 |
| A/B → 统计 | 读取两端值、差值、间隔、有效样本数、频率、最小、最大、均值、标准差、RMS 和峰峰值，可导出 CSV |
| 图表右键 | 图表设置、同步、双游标、统计及当前游标处标记事件 |
| Esc / 返回实时 | 解除锁定 / 恢复滚动。实时时追上最新数据，离线时继续回放 |

时间图默认同步横轴和游标，Y 轴保持独立。手动指定的 Y 范围优先于自动范围。A/B 统计按当前勾选字段及图表显示单位计算。端点用该时刻之前的最近有效样本，过期、缺失或无效时显示横线，统计跳过无效值。模板还保存坐标范围、样式、同步、频率和隐藏订阅策略。

FFT、PSD 使用当前勾选字段中的前 8 项，时频和瀑布使用首项。FFT / PSD 有独立图例和频率游标，左键拖动读出对应频点和幅值。移除频谱曲线不会删除原时间曲线，右键频谱可恢复。时频色图、瀑布和三维场景不是普通时间曲线，保留各自的显示逻辑。

实时暂停和回看只暂停显示，后台照常接收和记录。默认隐藏曲线仍保持订阅。可勾选「分析 → 隐藏曲线时停止订阅」。同一字段若还有可见图、频谱、三维、飞行状态、报警或测试任务需要，连接仍会订阅。取消订阅期间不能补回未收到的样本。超过缓存的历史请从日志或已保存项目打开。

## 如何判读离线报告

- 事件按日志里的解锁、着陆、模式、故障、定位、重置等状态变化提取，另读取 ULog 日志消息及可解析的内嵌事件。不同来源可能记录同一现象。缺失字典或无法解析的事件保留 ID，日志中的自由文本按原文显示。
- 空中时长按 landed 为假的记录区间与导出范围求交。最高高度优先使用有效起飞参考，缺少时按首个离地前或首个有效本地 Z 近似，无法关联的重置段不纳入该近似。最大速度由有效 NED 三轴速度合成。水平轨迹长度按相邻有效位置累加，跳过重置、超过 1 s 的断点和已知地面段，受噪声和采样频率影响。
- 指标需要相应话题、有效标志与时间对齐信息。缺项不按 0 处理。状态历史为抽样，参数来自日志初始快照，字段统计按原始单位计算。事件发生与恢复之间若没有记录，不能保证重建完整。
- 实时事件仍按已收到的字段及上位机规则生成。未修改板端协议。地面站自身提示及未传输的飞控消息无法从实时链路补出。

## 手动运行及打包

WSL 的源码目录为 /home/suifeng/HYSONIX_FlightScope。已有虚拟环境时在 VS Code 终端执行

```bash
cd /home/suifeng/HYSONIX_FlightScope
.venv/bin/python src/main.py
```

在 WSL 使用宿主 Windows Python 打包

```bash
cd /home/suifeng/HYSONIX_FlightScope
bash scripts/build-windows.sh
```

Windows 独立源码副本在项目根目录使用 PowerShell

```powershell
py -3.10 scripts/windows.py setup
.\.venv\Scripts\python.exe src\main.py
py -3.10 scripts/windows.py build
```

打包输出位于 dist 下的新时间戳目录。FlightScope_Single.exe 可以独立发送，FlightScope_Portable 需要整个目录。


只读遥测上位机。支持实时曲线、三维视图、模拟飞行、ULog / CSV 回放、频谱和录制。网线和 WiFi 使用同一个连接界面。本仓库仅含电脑端程序。

## 在 VS Code 中运行

使用 Python 3.10 至 3.12 的 64 位版本。安装 VS Code 的 Python 和 Python Debugger 扩展。WSL 用户在 Ubuntu 终端进入项目根目录后执行 `code .`，确认左下角显示 WSL。Windows 本地打开时请使用单独检出的工程，避免混用两套虚拟环境。

1. 新检出的工程先运行 VS Code 的「终端 → 运行任务 → 初始化 Python 环境」。已有可用 .venv 可以跳过。Linux 需要 Python venv 和可用的图形环境。
2. 在「运行和调试」中选「FlightScope · 模拟 / 实时」，按 F5。也可运行任务「运行 FlightScope」。显示异常时选「FlightScope · 软件渲染」。程序默认是模拟数据，不会自动连接飞控。
3. 要测试本地实时链路，另开一个终端从根目录用虚拟环境运行 `tests/mock_board.py`，再在上位机连接 127.0.0.1 端口 14660。真实连接需可访问的 FS1 服务，选择正确的本机网卡，使用板端地址。WSL 和 Windows 的网络地址可能不同。
4. 先选中图表，再勾选或拖入左侧变量。「＋ 图表」新建空图。双击字段设置订阅频率，FPS 默认只改变显示。右上角可选模板。用户配置和录制默认保存在 Windows 的 %LOCALAPPDATA% 或 Linux 的 ~/.config 下的 HYSONIX/FlightScope2。
5. 安装运行环境
```
bash scripts/setup.sh
```
6. 手动运行上位机为：`.venv/bin/python src/main.py`
7. 软件渲染运行：`FS_SOFTWARE=1 .venv/bin/python src/main.py`
8. 打包exe文件：`bash scripts/build-windows.sh`
### 终端命令

WSL 环境执行

~~~bash
bash scripts/setup.sh
.venv/bin/python src/main.py
.venv/bin/python tests/verify.py
~~~

Windows 本地执行

~~~powershell
python scripts/windows.py setup
.venv\Scripts\python.exe src\main.py
.venv\Scripts\python.exe tests\verify.py
~~~

## 生成 Windows EXE

在 VS Code 中按 Ctrl+Shift+B 或选择「打包 Windows EXE」。首次构建需要联网安装 Windows 依赖。WSL 通过 Windows 互操作调用 Windows Python，要求本机有 Windows Python 3.10 至 3.12 x64。也可从 WSL 执行 `bash scripts/build-windows.sh`，或在 Windows 本地执行 `python scripts/windows.py build`。若需指定 Windows 解释器，把 WIN_PYTHON 设置成它的 WSL 路径。纯 Linux 环境请将源码复制到 Windows 后构建。

脚本会在 Windows 的 %LOCALAPPDATA%/HYSONIX/FlightScopeBuilder 下创建单独的构建环境和每次构建的快照。两种 EXE 通过离屏自检后写到本项目 dist/时间戳/。可将 FlightScope_Single.exe 单独发送，或分发完整的 FlightScope_Portable 文件夹。发布前请在目标机上再检查显示和网络。

## 项目结构

| 路径 | 内容 |
|---|---|
| src/main.py | 程序入口 |
| src/connections.py、src/link.py | 连接配置、TCP 和 UDP 链路 |
| src/data.py、src/panels.py、src/scene.py | 数据、曲线和三维 |
| assets、templates | 模型和曲线模板 |
| tests | 本地模拟、界面验证、只读负载测试 |
| scripts、FlightScope.spec | 环境初始化和 Windows 打包 |
| .vscode | 启动、调试和构建任务 |

.gitignore 已排除虚拟环境、缓存、构建产物、测试截图和飞行数据。请使用自己的 Git 仓库地址。
# FlightScope

# FlightScope 2.1 使用说明

## 网线和 WiFi 共用同一套服务

先在板端确认当前运行的 PX4 已包含新版 flight_scope。仅在开发机重新编译不会更新板卡。观测接口只读，部署和重启请在地面停桨、未解锁时进行。本次未刷板。

```bash
export PATH="/opt/px4/rk3576/current/bin:$PATH"
cd /var/lib/px4
px4-flight_scope status
px4-param show 'FS_*'
```

- state=1 表示模块已启动。state=0 时先检查启动参数和配置文件，确认允许的网段后可执行 `px4-flight_scope start`。临时只允许一台电脑可用 `px4-flight_scope start 192.168.144.1 14660`。已运行时更改设置需在地面停止模块后重新启动或重启 PX4。
- 在连接设置中选择本机通向板卡的网卡。例如电脑 192.168.144.1，板卡 192.168.144.211，端口 14660。填入实际板卡地址。多台电脑要有不同 IPv4。TCP 建立目录、订阅、心跳和参数连接。默认用 UDP 向各电脑的临时端口发样本。能握手但没数据时先试纯 TCP。WSL 若使用 NAT，板端看到的源地址可能是宿主机地址，按实际地址授权。
- 既有启动脚本已调用 flight_scope autostart。默认允许 192.168.144.0/24。配置文件存在时不再自动补该网段。之前仅写 allow 的文件继续按单 IP 限制。IP 过滤不能提供加密或用户认证，仅限可信的隔离网络。能连接的电脑可读取遥测和非敏感参数，请勿转发到公网。
- 左侧数据源按飞控目录展示话题与实例。没有发布、未订阅、过期或高度有效位不足时可能显示横杠。新增实例后重连刷新目录。状态窗口按读数时刻取值，掉线时留在最后一次数据，注意连接提示。

## 板端参数

在地面站搜索 FS_。参数在模块启动时读取，旧版 flight_scope.conf 中的同类设置优先，避免两处同时配置。旧固件若没有此组参数，需要先更新固件。上位机不写参数。

| 参数 | 默认值 | 作用 |
| --- | ---: | --- |
| FS_AUTO | 1 | 1 开机启动，0 仅手动启动 |
| FS_PORT | 14660 | TCP 和 UDP 发现端口 |
| FS_DISCOVERY | 1 | 允许授权地址探测 |
| FS_ACCESS | 1 | 0 禁用，1 指定网段，2 单 IP 名单 |
| FS_MAX_CLIENT | 4 | 同时连接数，1 至 32，非实测容量 |
| FS_MAX_FIELDS | 128 | 单客户端字段上限。另有每端 32 个话题实例的限制 |
| FS_MAX_RATE | 1000 | 单字段请求频率上限 Hz |
| FS_MAX_HZ | 50000 | 所有客户端合计样本数每秒 |
| FS_CL_MAX_HZ | 20000 | 每客户端合计样本数每秒 |
| FS_BW_LIMIT | 1500 | 全部采样流预算 kB/s，含估算封包开销 |
| FS_CL_BW | 500 | 单客户端采样流预算 kB/s |
| FS_TIMEOUT | 5 | 心跳超时秒数 |
| FS_CPU_MAX | 15 | 单核观测线程负载目标百分比，超出后逐步降低发送频率 |
| FS_POLICY | 2 | 0 超预算拒绝新请求并保留旧订阅，1 等比例，2 按 IP 权重缩放 |

在板端 /var/lib/px4/flight_scope.conf 中按需设置。示例中的网段和单 IP 列表分别用于模式 1 和 2。不同电脑未配置权重时默认均为 1。模式 2 的策略权重按客户端连接计算。同一 IP 建立多个连接时分别占名额，建议每台运行一个客户端。

```text
allow_network 192.168.144.0/24
allow 192.168.144.1
allow 192.168.144.2
priority 192.168.144.1 2
priority 192.168.144.2 1
```

旧版配置键 autostart、port、discovery、max_clients、max_hz 和 bytes_sec 仍可用，bytes_sec 单位为字节每秒。列表模式没有有效地址或文件解析出错时不启动。首次联调从单机、低频开始，逐台增加，记录板端 status、CPU、掉帧、RTT 和实测频率。客户端标称上限和实验室回环结果不能用作实飞容量承诺。

## 绘图和频率

1. 先点图表标题或绘图区，绿色标题代表当前窗口。勾选、取消勾选或拖入字段。「＋ 图表」创建空图，视图菜单可删当前图。图表设置可改别名、颜色、单位和隐藏曲线。高度字段也用普通图表，默认保持原始坐标和符号。
2. 左键拖动并松开固定游标，中键平移，Esc 清锁。暂停时接收与记录照常，点「返回实时」追上当前时刻。
3. 双击字段设频率。右击话题可批量覆盖，设 0 取消覆盖。字段优先于图表，图表优先于全局默认值。默认 100 Hz 和 30 FPS 独立，分析菜单可联动。实际频率受原始发布速度、预算和网络影响。多个使用者请求同一字段取最高频率，按时间戳校验高度有效位。取消所有图表、频谱、三维、状态、报警和自动测试后只留控制连接。清空当前图不影响其他窗口。
4. 在「分析 → 订阅详情与带宽」查看请求来源、已接受的字段、实测频率和余量。若拒绝新请求，原订阅仍有效。通过数学曲线 A-B 计算误差，分析选区查看 RMS、标准差、峰峰值与单阶跃估算。对照数据按数据文件起点和同名字段对齐，请自行确认两次测试工况一致。
5. 右上角模板可切换布局。模板菜单用于保存、重命名、删除和导入导出 JSON，拖入 JSON 可应用。内置模板另存为自定义副本。正常退出保存布局。状态面板可加入已勾选字段、取消勾选及拖动排序。

## 测试记录

- 选「测试 → 开始测试」可跨多次解锁、上锁。自动模式按照解锁与上锁划分任务，会保留低频解锁状态订阅。已解锁后才接入的记录只能从接入开始。实飞途中不建议切换到模拟或其他文件，这会结束当前任务。
- F8 或「＋事件」立即标记，稍后可在事件列表编辑、勾选首页重点，单击时间跳转。实时跟随用最新时间，暂停或锁定时使用当前观察时刻。解锁、起降、模式、GPS 定位变化、位置重置计数、保护、链路和报警按有数据的状态记录。Z 重置计数不代表 GPS 重置原因。采样间隔内的短事件可能漏掉，飞控日志仍为复核依据。
- 「测试资料」可填写人员、机号、重量等。起飞前有效 GPS 填写经纬度，未取得定位时留空。手填后保留。右击字段可设阈值报警。测试前后尝试读取参数，可补采。收到结束快照后再导出。旧设备、断线或立即关闭可能缺失快照。ULog 只有初始参数，不能据此认定参数未变。
- 测试项目在 Windows 的 %LOCALAPPDATA%\HYSONIX\FlightScope2\tests 或 Linux 的 ~/.config/HYSONIX/FlightScope2/tests。每个目录对应一次任务。samples.csv 是收到的样本，status.csv 为状态快照，task.json 含事件、参数和布局。项目截图保存为 PNG。自动保存约每秒一次。意外中断后打开该目录恢复已落盘部分。另一个「录制」按钮仅存 CSV。
- 「文件 → 导出测试记录 XLSX」可导出整个任务或每架次独立文件。打印时选择第一张工作表，设置为 A4 纵向一页。首页列出最多六条重点事件，附表保留事件明细、异常、架次、字段统计、任务参数和状态历史。坐标与人员资料可能敏感，分享前请核对。
- CSV 适合连续保存原始数据，XLSX 在后台按需生成。任务过长会增加回放内存和导出耗时。显示和导出不作为飞行控制输入。

## 手动运行及打包

WSL 源码目录为 /home/suifeng/HYSONIX_FlightScope。已有虚拟环境可直接执行第二条命令。新环境先用 bash scripts/setup.sh 初始化。

```bash
cd /home/suifeng/HYSONIX_FlightScope
.venv/bin/python src/main.py
bash scripts/build-windows.sh
```

Windows 独立源码目录下可以在 PowerShell 执行以下命令。打包需要本机 64 位 Windows Python 3.10 至 3.12 和构建依赖。运行已打包的 EXE 不需要安装 Python。

```powershell
py -3.10 scripts/windows.py setup
.\.venv\Scripts\python.exe src/main.py
py -3.10 scripts/windows.py build
```

dist 下的新时间戳目录里，FlightScope_Single.exe 可单独发送，FlightScope_Portable 需要发送完整目录，后者省去单文件版的启动解压。出现异常请保留 FlightScope2 下的 FlightScope-diagnostic.log。

# FlightScope 2.2 高度与观测修复

本次更新包含 FlightScope 上位机、PX4 高度管理、MAVLink 接收和观测模块，以及默认 PX4 SITL 的集成。飞控端修改需重新编译和部署后才在板卡生效。此次未连接或刷写实机。

## 快速运行仿真

在 WSL 的 ~/HYSONIX_UAV 下执行以下命令。内置 SIH 四旋翼模型可以在无 Gazebo 窗口时运行。

```bash
cd ~/HYSONIX_UAV
make px4_sitl_default sihsim_quadx
```

若当前 PX4 版本没有对应的快捷构建目标，也可使用已生成的程序启动。

```bash
cd ~/HYSONIX_UAV
cmake --build build/px4_sitl_default -j 8
cd build/px4_sitl_default
mkdir -p rootfs
PX4_SIM_MODEL=sihsim_quadx PX4_SIMULATOR=sihsim ./bin/px4 -w "$PWD/rootfs" "$PWD/etc"
```

在另一个 WSL 终端启动 FlightScope。

```bash
cd ~/HYSONIX_FlightScope
.venv/bin/python src/main.py
```

进入「连接设置」，选择「本地仿真 SITL」并应用，再点击「连接飞控」。实例 0 地址是 127.0.0.1，默认端口 14660。实例 N 使用 FS_PORT + N。Windows 版跨 WSL 连接优先测试纯 TCP。若 localhost 转发不可用，在同一 WSL 中运行上位机即可。此预设只选择网络地址，不会自动解锁或启动仿真。工具栏「模拟」使用内置示例数据。

仿真启动脚本检查可用模块并启动 height_manager 和 flight_scope。仿真服务只绑定回环地址，FS_AUTO=0 或 FS_ACCESS=0 时不自动启动。不会套用实机的 /var/lib/px4/flight_scope.conf。实例的 PX4 控制台中可执行以下命令检查。

```text
height_manager status
flight_scope status
listener height_reference_status 1
```

若手动启动仿真服务，用 flight_scope simstart 0，数字改为实例号。普通 start 命令沿用实机网络设置。SITL 的 hysonix 方言继承 development 消息，实机继续继承 common。默认 HY_EXT=0、HY_REF0 至 HY_REF5 为 0。普通仿真观测无需改这些参数。验证扩展板外控制须检查实际 MAVLink 实例，不能把飞行器实例号当成 MAVLink 链路号。

## 高度管理和板外控制

- PX4 原始 vehicle_local_position.z、全局海拔、EKF 以及原生板外坐标定义保持不变。HY_HOME_ACT=1 或 2 时，Home 本地参考在初始化及明确更新 Home 时确定，单次重置后平移 delta_z，避免每帧被固定海拔差覆盖。此时 home_rel 表示连续的本地相对 Z，和实时海拔差可能暂时不同。HY_HOME_ACT=0 仍按数值参考处理。
- 原点丢失时不根据最后一次 delta_z 猜测累计偏移。无法恢复的起飞点与工作点在空中作废，在上锁且确认地面稳定后重新采集。原先的自定义工作点不再可靠，需在地面重新设置。正常每架次重建原点时，刚着陆至积累 5 个稳定位置样本间可能显示空值。
- 参考失效时，只有正在控制、此前已接受同一参考和会话、当前本地状态有效且 HY_LOSS 允许保持时才会重建本地保持目标。保持时去掉垂向速度和加速度前馈，保留水平与偏航请求。外部指令完全中断时仍按 PX4 原有失联逻辑处理。超时数据、跨会话无效请求及无法重放的增量动作不能凭空生成目标。
- 进入 Offboard 但未解锁时，扩展目标保持在当前 Z。已解锁且处于 Offboard 后才允许推进高度斜坡。原生位置、纯速度、纯加速度控制未增加高度保护，手动定点不经过本模块。不能用此修复认定历史掉高原因已消除。
- 上位机「高度重置核验」模板查看各原点、相对值、累计平移、单次平移及重置计数。「高度目标与保护」模板里的离地目标仅对 height_mask=32 且 operation=0 的样本显示，已换算为向上正。原始 input_z 保留 NED 符号。显式起落架覆盖、固定地面和其他参考可能使用不同基准，净空对照曲线会留空。旧的自定义模板保持原设置，请重新选择内置模板查看新图。

## 观测与记录

共享话题缓存最新值，各连接独立记录消费代次。对队列型话题，单轮最多读取队列深度，发出最新状态，不能据此保证高频事件逐条不漏。没有订阅时不持续发送采样数据。网络限流与心跳使用单调时钟，数据保留飞控时间戳。

曲线、报警、统计和报表按相同微秒时间戳核验有效标志。零点编辑事件不参与目标统计。原始 CSV 保留收到的样本，Excel 增加剔除样本数。缺有效标志的旧记录可能显示空白，可核对原始 CSV。数据源清空、网络断开和传感器失效是不同情况，请同时检查状态、时间戳和实测 Hz。

## 手动构建上位机

```bash
cd ~/HYSONIX_FlightScope
.venv/bin/python tests/test_v22.py
bash scripts/build-windows.sh
```

Windows 从源码重新打包可在源码根目录运行 py -3.10 scripts/windows.py build。单文件版可直接分发，便携版需要完整解压。
