# GPUQ Web

[English](README.md) · **简体中文**

提交训练时，选好允许使用的服务器，GPUQ 会在其中寻找符合条件的卡位。打开调度总览，就能看到哪些卡可以接作业、每张卡上有哪些进程，以及任务最终分到了哪台机器。

![调度总览显示各台服务器的可用卡位，以及共享 GPU 0 的两个进程](docs/images/fleet-zh.png)

图中 `atlas-01` 的 0 号卡上有两个进程。绿色标签可以点进 GPUQ 作业。旁边的灰色标签显示另一位用户的 PID 和显存用量。

## 先跑通沙箱

沙箱模拟三台 GPU 服务器，在 CPU 上训练一个小型回归模型。Linux 或 WSL2 上需要 Python 3.10 或 3.11（含 venv）、Node.js 20 和 npm。克隆 GPUQ 后启动沙箱。

```bash
git clone https://github.com/lsjhaha/gpuq.git
cd gpuq/gpuq-web
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
(cd web && npm ci && npm run build)
./start.sh
```

打开 [localhost:5182](http://127.0.0.1:5182)。首次访问时，界面会根据浏览器语言选择中文或英文。主题按钮旁的语言菜单也控制内嵌 TensorBoard 的语言，下次打开仍沿用这次的选择。

样例数据在沙箱首次启动时生成。已经用过旧版沙箱的话，可另开一个带新版样例的实例。

```bash
GPUQ_V2_STATE="$(mktemp -d)" GPUQ_V2_PORT=5183 ./start.sh
```

浏览器打开 5183 端口，下面 CLI 命令里的端口也换成 5183。

## 跟一组实验，从训练看到评测

再开一个终端，进入同一个 `gpuq-web` 目录，运行

```bash
export GPUQ_WEB_API_URL=http://127.0.0.1:5182
./scripts/gpuq-web example > experiment.json
./scripts/gpuq-web plan experiment.json
./scripts/gpuq-web run experiment.json --key demo/learning-rate/v1
```

预演会列出 **2 个 seed、4 个阶段**。每个 seed 各训练一次，评测读取同一行训练产出的 checkpoint。提交后会收到本次运行的 `id`。用同一把 key 再次提交相同清单，可以取回原来的运行记录。

打开 **实验与结果**，在比较范围选 **vision / toy-v1**，查看 **实验矩阵**。每行对应一个 seed。点开评测格子，可以看到它读取的训练产物。训练格子的步数来自写入 `train/loss` 时的 step，阶段完成后会出现勾号。

![学习率实验的两个 seed，各自对应训练和评测；选中的评测格子展示 checkpoint 来源](docs/images/matrix-zh.png)

想先训练、过几天再补评测，可以在提交前把 `stages.evaluate.when` 改成 `manual`，换一个 key 提交。训练产物就绪后，到 **评测对账** 点 **补此评测**。也可以用 CLI 操作，将下面的运行编号和阶段编号换成提交回执、对账结果里的值。

```bash
./scripts/gpuq-web progress RUN_ID
./scripts/gpuq-web audit RUN_ID
./scripts/gpuq-web evaluate RUN_ID --stage STAGE_ID
```

## 在 TensorBoard 里比较学习率

在 **实验与结果** 中选择 **Vision Lab / regression-v1**，打开 **TensorBoard**。沙箱预置了三组已完成的对照实验，seed 都是 7，学习率分别为 0.04、0.08 和 0.14。训练记录 60 次参数更新的 loss。评测读取其中 13 个步骤保存的权重，在另一组输入点上计算 RMSE。

![TensorBoard 并排展示不同学习率的训练损失和评测 RMSE，横轴为训练步数](docs/images/curves-zh.png)

点 **展开视图**，分别固定 `train/loss` 和 `eval/RMSE` 两张图，宽屏下可以并排看。要复现图中的配色，在运行列表里用 `^lr=` 筛选，把平滑系数调到 0，再点运行列表旁的调色盘，用正则 `^(lr=[0-9.]+)` 按学习率分配颜色。同一种颜色在左右两张图里对应同一组实验。沿横轴看曲线下降的速度，再把鼠标移到 step 59，读取每组实验最后一次的损失和误差。

以最后一个 step 为例，学习率 0.04、0.08、0.14 对应的 RMSE 分别是 **0.3577、0.0735、0.0082**。看图下方的 **原始值** 一列，可以核对这些读数。

接入自己的项目时，训练和评测都用标准 TensorBoard writer，日志写到 `TENSORBOARD_LOG_DIR`，阶段结束时关闭 writer。清单里沿用工程自己的设置名、指标 tag 和 checkpoint 路径。

## 接入自己的服务器

GPUQ Web 供单人使用，监听本机回环地址。API 以当前用户的 SSH 身份操作服务器，没有独立的网页登录。远程访问可以通过 SSH 端口转发。

1. 核对服务器的 SSH 主机密钥，把它加入 `~/.ssh/known_hosts`。配置 SSH 私钥或 SSH agent。若在页面填写 SSH 密码，状态数据库会以可还原的形式保存密码。
2. 在已激活的 Python 环境中，另选端口启动 SSH 模式。将下例的主机换成自己的服务器，使用跳板机时也把跳板机加入名单。

   ```bash
   GPUQ_V2_MODE=ssh GPUQ_V2_PORT=5184 \
     GPUQ_V2_SSH_HOSTS=gpu-a.example.org:22,gpu-b.example.org:22 ./start.sh
   ```

3. 打开 **服务器**，添加主机后点 **测试**。运行 GPU 作业的远端主机需要 Bash、GNU screen 和 `nvidia-smi`。迁移环境还需要 Conda 和两端都能访问的归档目录。
4. 在客户端终端设置 `GPUQ_WEB_API_URL=http://127.0.0.1:5184`。填好清单的工作目录、允许主机、阶段命令和 checkpoint 输出，先用 `plan` 预演。作业排队时，可以用 `./scripts/gpuq-web queue` 查看等待原因。

沙箱与 SSH 实例的数据分别放在 `~/.local/state/gpuq-v2/{sandbox,ssh}` 下。需要换位置时，将 `GPUQ_V2_STATE` 指向本地磁盘上自己的私有目录。

## CLI 与 agent

`./scripts/gpuq-web quickstart` 可以读取当前实例的用法。Agent 也可以通过 `/.well-known/gpuq.json` 找到入口。运行 `./scripts/install-agent` 安装当前用户的 CLI 链接和实验 skill，再将 `~/.local/bin` 加入 `PATH`。频繁查询同一实验时，把上一次返回的版本号传给 `gpuq-web progress RUN_ID --since REV`。[实验编写规范](skills/gpuq-experiments/SKILL.md)

## 测试与许可证

激活虚拟环境，在 `gpuq-web/` 下运行 Python 测试。

```bash
GPUQ_V2_MODE=sandbox GPUQ_V2_STATE="$(mktemp -d)" python -m unittest discover -s tests -v
```

GPUQ Web 使用 [MIT 许可证](LICENSE)。
