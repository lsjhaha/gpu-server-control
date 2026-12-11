# GPUQ · 共享 GPU 服务器的作业队列

[English](README.md) · **简体中文** · [下载 v0.3.0](https://github.com/lsjhaha/gpuq/releases/tag/v0.3.0)

提交作业时，填上需要几张卡、允许在哪些服务器运行。GPUQ 在这些机器里挑一台满足条件的启动作业。打开网页可以看卡上跑着谁的进程、哪些实验还欠评测，也可以点进 TensorBoard 比较不同设置的结果。

| 版本 | 下载 | 使用说明 |
| --- | --- | --- |
| **GPUQ Web**（Linux / WSL2） | [Web 压缩包，内含编译好的前端](https://github.com/lsjhaha/gpuq/releases/download/v0.3.0/gpuq-web-v0.3.0.tar.gz) | [本地试用](gpuq-web/README.zh-CN.md#本地安装) · [接入 SSH 服务器](gpuq-web/README.zh-CN.md#接入自己的服务器) |
| **GPU Server Control**（Windows 桌面版） | [便携版 EXE](https://github.com/lsjhaha/gpuq/releases/download/v0.3.0/GPU_Server_Control.exe) | [服务器配置、队列与环境迁移](docs/windows.zh-CN.md) |

## 卡位与排队

![集群卡位显示三台服务器；atlas-01 的 GPU 0 上有两个进程](gpuq-web/docs/images/fleet-zh.png)

点开一张卡，可以查到进程的 PID 和显存。图中 `atlas-01` 的 0 号卡上，绿色标签能点进 GPUQ 作业，旁边的灰色标签属于另一位用户。

![八卡作业的排队诊断显示，唯一允许的服务器目前有三张空卡](gpuq-web/docs/images/queue-zh.png)

`train-8gpu` 为什么还在等？这个作业要求同一台机器有 8 张卡，并且只允许用 `atlas-01`。它现在空着 3 张。提交可跨服务器排队的作业时，把能用的主机都列入清单，调度器会在这个范围内选机。

## 训练与评测

![实验矩阵显示两个 seed 的训练和评测阶段，格子详情列出了 checkpoint 来源](gpuq-web/docs/images/matrix-zh.png)

每行是一个 seed。点开评测格子，可以查到它读取了哪次训练的 checkpoint。格子也可以按数据集、方法或工程已有的设置名排列。需要把评测留到以后跑时，在清单里标记为手动，训练产物就绪后到「评测对账」补跑。[提交预演和补评测示例](gpuq-web/README.zh-CN.md#实验清单)

## TensorBoard

![TensorBoard 并排显示三个学习率的训练 loss 和评测 RMSE，两幅图中相同的颜色代表同一个学习率](gpuq-web/docs/images/curves-zh.png)

左边是训练损失，右边是读取各个 checkpoint 后算出的验证集 RMSE。两图横轴都是训练步数。到第 59 步，学习率 0.14 的 RMSE 为 0.0082，学习率 0.04 的为 0.3577。随包的 CPU 示例可以复现这组曲线。[复现示例](gpuq-web/README.zh-CN.md#tensorboard)

## 环境与命令行

- 两台服务器需要同一套 Conda 环境时，选择源端、目标端和环境名，还可以指定要在目标端试着导入的模块。[迁移界面](gpuq-web/README.zh-CN.md#conda-环境)
- 在终端用 `gpuq-web plan` 检查实验清单，用 `gpuq-web progress` 读取运行进度。Agent 可从运行实例发现实验编写规范和可用指令。[CLI 与 agent](gpuq-web/README.zh-CN.md#cli-与-agent)

## 许可证

GPUQ Web 采用 [MIT 许可证](gpuq-web/LICENSE)。原 Windows 桌面版和队列工具的许可状态见 [桌面版说明](docs/windows.zh-CN.md#许可证)。
