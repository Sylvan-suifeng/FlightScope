# HYSONIX FlightScope

只读遥测上位机。支持实时曲线、三维视图、模拟飞行、ULog / CSV 回放、频谱和录制。网线和 WiFi 使用同一个连接界面。本仓库仅含电脑端程序。

## 在 VS Code 中运行

使用 Python 3.10 至 3.12 的 64 位版本。安装 VS Code 的 Python 和 Python Debugger 扩展。WSL 用户在 Ubuntu 终端进入项目根目录后执行 `code .`，确认左下角显示 WSL。Windows 本地打开时请使用单独检出的工程，避免混用两套虚拟环境。

1. 新检出的工程先运行 VS Code 的「终端 → 运行任务 → 初始化 Python 环境」。已有可用 .venv 可以跳过。Linux 需要 Python venv 和可用的图形环境。
2. 在「运行和调试」中选「FlightScope · 模拟 / 实时」，按 F5。也可运行任务「运行 FlightScope」。显示异常时选「FlightScope · 软件渲染」。程序默认是模拟数据，不会自动连接飞控。
3. 要测试本地实时链路，另开一个终端从根目录用虚拟环境运行 `tests/mock_board.py`，再在上位机连接 127.0.0.1 端口 14660。真实连接需可访问的 FS1 服务，选择正确的本机网卡，使用板端地址。WSL 和 Windows 的网络地址可能不同。
4. 勾选左侧变量，点「＋ 图表」，或在已有图表添加。双击字段设置订阅频率，FPS 只改变显示。右上角可选模板。用户配置和录制默认保存在 Windows 的 %LOCALAPPDATA% 或 Linux 的 ~/.config 下的 HYSONIX/FlightScope2。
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
