# GPUQ — a job queue for shared GPU servers

**English** · [简体中文](README.zh-CN.md) · [Download v0.3.0](https://github.com/lsjhaha/gpuq/releases/tag/v0.3.0)

Give a job a GPU count and a list of hosts it can run on. GPUQ watches those hosts and starts the job when one has the cards it needs. The web interface shows who is using each GPU, which training runs still need evaluation, and how their results compare in TensorBoard.

| Edition | Download | Guide |
| --- | --- | --- |
| **GPUQ Web** (Linux / WSL2) | [Web archive with prebuilt frontend](https://github.com/lsjhaha/gpuq/releases/download/v0.3.0/gpuq-web-v0.3.0.tar.gz) | [Local setup](gpuq-web/README.md#local-setup) · [Connect SSH servers](gpuq-web/README.md#connect-your-servers) |
| **GPU Server Control** (Windows desktop) | [Portable EXE](https://github.com/lsjhaha/gpuq/releases/download/v0.3.0/GPU_Server_Control.exe) | [Server setup, queues and environment migration](docs/windows.md) |

## GPUs and the job queue

![Three hosts in the fleet view, with two processes sharing GPU 0 on atlas-01](gpuq-web/docs/images/fleet-en.png)

Open a GPU to see the PID and memory use of each process. On GPU 0 of `atlas-01`, the green chip links to a GPUQ job. The gray chip belongs to another user sharing the card.

![Queue diagnostics for an eight-GPU job with three free cards on its only eligible host](gpuq-web/docs/images/queue-en.png)

Why is `train-8gpu` still queued? It needs eight GPUs together and allows only `atlas-01`, which has three free. If the job can run elsewhere, list those hosts in its manifest. The scheduler checks each eligible host for a fit.

## Training and evaluation

![A matrix with a row for each seed and a selected evaluation cell showing its checkpoint input](gpuq-web/docs/images/matrix-en.png)

Each row is one seed. Open an evaluation cell to see which training checkpoint it reads. Matrices can also use datasets, methods or the setting names from your project. Mark an evaluation as manual to leave it for later. It appears in the evaluation audit when its inputs are ready. [Manifest preview and evaluation examples](gpuq-web/README.md#experiment-manifests)

## TensorBoard

![Training loss and held-out RMSE for three learning rates, with consistent colors across both TensorBoard charts](gpuq-web/docs/images/curves-en.png)

Training loss is on the left. On the right, each point is the held-out RMSE measured from a saved checkpoint. Both plots use training steps on the horizontal axis. At step 59 the run with learning rate 0.14 reaches 0.0082 RMSE, compared with 0.3577 at 0.04. The included CPU example reproduces these curves. [Reproduce the comparison](gpuq-web/README.md#tensorboard)

## Environments and CLI

- To move a Conda environment, choose its source host, target host and name. Enter modules to import on the target as a final check. [Migration screen](gpuq-web/README.md#conda-environments)
- Use `gpuq-web plan` to preview a manifest and `gpuq-web progress` to check a run from the terminal. Agents can discover the experiment conventions and commands from a running instance. [CLI and agents](gpuq-web/README.md#cli-and-agents)

## License

GPUQ Web uses the [MIT license](gpuq-web/LICENSE). The [desktop guide](docs/windows.md#license) covers the license status of the original Windows app and queue runner.
