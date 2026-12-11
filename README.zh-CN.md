# GPUQ

[English](README.md) · **简体中文**

GPUQ 用来在多台 Linux GPU 服务器上调度实验。提交时选好允许使用的主机，在浏览器里跟踪训练和评测，再到 TensorBoard 比较结果。Windows 用户也可以使用仓库里的 GPU Server Control 桌面客户端。

![GPUQ Web 列出三台模拟服务器的空闲卡位、显存和进程](gpuq-web/docs/images/fleet-zh.png)

| 使用场景 | 从这里开始 |
| --- | --- |
| **GPUQ 网页版** · Linux 或 WSL2 | [启动三台模拟服务器的沙箱](gpuq-web/README.zh-CN.md#先跑通沙箱) |
| **Windows 桌面版** | [从源码启动](#快速开始)，或[构建便携版 EXE](#便携版-exe) |

## GPUQ Web 网页版

提交作业时，写明允许的主机、所需卡数和实验命令。GPUQ 会在一台符合条件的主机上分配卡位，记录每个阶段在哪儿运行。实验矩阵里可以查训练和评测的进度，点开 TensorBoard 就能比较各组指标。

![三组学习率的训练损失和评测 RMSE 在 TensorBoard 中并排展示](gpuq-web/docs/images/curves-zh.png)

图里每条线对应一种学习率。这组沙箱实验中，`lr=0.14` 的曲线下降最快，到 step 59，评测 RMSE 降至 0.0082。

[跟一组训练和评测](gpuq-web/README.zh-CN.md#跟一组实验从训练看到评测) · [看 TensorBoard 曲线](gpuq-web/README.zh-CN.md#在-tensorboard-里比较学习率) · [接入自己的服务器](gpuq-web/README.zh-CN.md#接入自己的服务器)

## Windows 桌面版

GPU Server Control 桌面版有三个标签页。**GPU 监控**显示各台机器的利用率和显存。**Conda 环境迁移**通过共享目录打包、恢复环境。**任务队列**用来安装队列程序、提交作业和查看日志。

[GPU 监控截图](assets/cn1.png) · [Conda 迁移截图](assets/cn2.png) · [队列截图](assets/cn3.png)

## 运行要求

在 Windows 上运行源码需要：

- Python 3.10+
- Tkinter
- `paramiko`

安装依赖：

```powershell
pip install -r requirements.txt
```

远端 Linux 服务器需要：

- `bash`
- `tar`
- `base64`
- NVIDIA 驱动和 `nvidia-smi`
- 可用的 conda/miniconda 安装
- 如果使用任务队列 daemon，需要 `screen`

## 快速开始

先创建服务器配置：

```powershell
copy servers.example.json servers.json
notepad servers.json
```

运行源码：

```powershell
python gpu_server_tool.py
```

或者使用启动脚本：

```powershell
run_gpu_server_tool.bat
```

## 便携版 EXE

构建独立可执行文件：

```powershell
build_exe.bat
```

输出路径：

```text
dist/GPU_Server_Control.exe
```

运行时请把 `servers.json` 放在 exe 同目录。

## 服务器配置

`servers.json` 是一个服务器数组，例如：

```json
[
  {
    "alias": "gpu-01",
    "hostname": "192.168.1.101",
    "user": "your_user"
  },
  {
    "alias": "gpu-02",
    "hostname": "example.host.name",
    "user": "root",
    "port": 32761
  },
  {
    "alias": "gpu-03",
    "hostname": "192.168.1.103",
    "user": "your_user",
    "password": "optional_password"
  }
]
```

字段说明：

- `alias`：唯一显示名
- `hostname`：IP 或域名
- `user`：SSH 用户名
- `port`：可选，默认 `22`
- `password`：可选，留空表示使用密钥登录

默认 SSH 密钥路径：

```text
%USERPROFILE%\.ssh\id_ed25519
```

## Conda 环境迁移

程序执行流程如下：

```text
1. SSH 到源服务器
2. 检查源环境目录
3. 确保 conda-pack 可用
4. 把环境打包到共享目录
5. SSH 到目标服务器
6. 如有需要，处理源/目标共享路径不同的问题
7. 解压到目标 conda 的 envs 目录
8. 执行 conda-unpack
```

如果同一块共享存储在不同服务器上的挂载路径不同，这个工具也支持分别填写源路径和目标路径。

## 任务队列

`Queue Runner` 页面封装了内置的 `queue_runner/gpuq` 调度脚本。

典型流程：

```text
1. 选择服务器
2. 设置一个远端可写的 gpuq 目录
3. 点击 Install/Sync
4. 在界面中添加任务
5. 启动 daemon
6. 刷新状态或查看日志
```

队列程序会把状态文件写入远端 `gpuq` 目录。如果共享存储只读，可以用自己的目录，例如 `/home/<user>/.gpuq-runner`。

## 常见问题

### `servers.json format error`

JSON 最后一项后面不能多写逗号。

### `Cannot find conda executable`

请填写 Conda 的安装根目录，也就是包含 `bin/` 的那一级目录。

例如：

```text
/data/user/miniconda3
```

### `Archive is not visible on target server`

常见原因有：

- 源服务器和目标服务器并不共享同一块存储
- 两台服务器上的挂载路径不同
- 目标用户没有权限读取压缩包

### Queue Runner 出现权限错误

说明配置的远端 `gpuq` 目录对当前用户不可写。

建议改用：

```text
/home/<user>/.gpuq-runner
```

## 开发

语法检查：

```powershell
python -m py_compile gpu_server_tool.py
```

构建 exe：

```powershell
build_exe.bat
```

## License

新增的 GPUQ Web 采用 [MIT 许可证](gpuq-web/LICENSE)。原 Windows 桌面版和队列工具尚未声明许可证。
