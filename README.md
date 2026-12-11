# GPUQ

**English** · [简体中文](README.zh-CN.md)

GPUQ schedules experiments across Linux GPU servers. Choose the hosts a job can use, follow training and evaluation in the browser, and compare results in TensorBoard. For Windows users, the repository also includes the GPU Server Control desktop client.

![GPUQ Web showing free cards, memory use and processes on three simulated servers](gpuq-web/docs/images/fleet-en.png)

| Choose an interface | Start here |
| --- | --- |
| **GPUQ Web** · Linux or WSL2 | [Run the three-server sandbox](gpuq-web/README.md#run-the-sandbox) |
| **Windows desktop** | [Run the desktop app from source](#quick-start) or [build a portable executable](#portable-windows-build) |

## GPUQ Web for Linux

Give GPUQ a list of eligible hosts, a GPU count and an experiment command. It finds the cards on one host and records where each stage ran. Open the progress matrix to follow training and evaluation, then compare their metrics in the embedded TensorBoard.

![TensorBoard showing training loss and evaluation RMSE for three learning rates](gpuq-web/docs/images/curves-en.png)

Each line is a learning rate. At step 59 the fastest-converging run in this sandbox example (`lr=0.14`) has a held-out RMSE of 0.0082.

[Follow a two-seed experiment](gpuq-web/README.md#follow-a-run-from-training-to-evaluation) · [See the TensorBoard curves](gpuq-web/README.md#compare-learning-rates-in-tensorboard) · [Connect your servers](gpuq-web/README.md#connect-your-servers)

## Windows desktop

GPU Server Control has three tabs. **GPU Monitor** shows utilization and memory on each host. **Conda Migration** packs and restores environments through shared storage. **Queue Runner** installs the bundled runner, submits jobs and displays their logs.

[GPU Monitor screenshot](assets/en1.png) · [Conda Migration screenshot](assets/en2.png) · [Queue Runner screenshot](assets/en3.png)

## Requirements

For running from source on Windows:

- Python 3.10+
- Tkinter
- `paramiko`

Install dependencies:

```powershell
pip install -r requirements.txt
```

For remote Linux servers:

- `bash`
- `tar`
- `base64`
- NVIDIA driver and `nvidia-smi`
- a working conda/miniconda installation for migration
- `screen` if you use Queue Runner daemon jobs

## Quick Start

Create your server config:

```powershell
copy servers.example.json servers.json
notepad servers.json
```

Run from source:

```powershell
python gpu_server_tool.py
```

Or use the launcher:

```powershell
run_gpu_server_tool.bat
```

## Portable Windows Build

Build a standalone executable:

```powershell
build_exe.bat
```

Output:

```text
dist/GPU_Server_Control.exe
```

Keep `servers.json` next to the executable.

## Server Configuration

`servers.json` is an array of server objects:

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

Fields:

- `alias`: unique display name
- `hostname`: IP or domain
- `user`: SSH username
- `port`: optional, default `22`
- `password`: optional, blank means key-based login

Default SSH key path:

```text
%USERPROFILE%\.ssh\id_ed25519
```

## Conda Migration

The app performs the following flow:

```text
1. SSH to the source server
2. Check the source env directory
3. Ensure conda-pack is available
4. Pack the env to a shared directory
5. SSH to the target server
6. Resolve shared-path differences if needed
7. Unpack into the target conda envs directory
8. Run conda-unpack
```

It supports cases where the same shared storage is mounted under different paths on different servers.

## Queue Runner

The `Queue Runner` tab wraps the bundled `queue_runner/gpuq` scheduler.

Typical workflow:

```text
1. Select a server
2. Choose a writable remote gpuq directory
3. Click Install/Sync
4. Add jobs from the GUI
5. Start the daemon
6. Refresh status or inspect logs
```

The runner writes its state under the remote `gpuq` directory. A per-user path such as `/home/<user>/.gpuq-runner` works on clusters with read-only shared storage.

## Troubleshooting

### `servers.json format error`

Do not leave a trailing comma after the last item in JSON.

### `Cannot find conda executable`

Enter the Conda installation root, the directory containing `bin/`.

Example:

```text
/data/user/miniconda3
```

### `Archive is not visible on target server`

Common causes:

- source and target do not actually share the same storage
- the mount path differs across servers
- the target user cannot read the archive

### Queue Runner fails with permission errors

The configured remote `gpuq` directory is not writable by the remote user.

Use a writable path such as:

```text
/home/<user>/.gpuq-runner
```

## Development

Syntax check:

```powershell
python -m py_compile gpu_server_tool.py
```

Build executable:

```powershell
build_exe.bat
```

## License

The new GPUQ Web component is [MIT licensed](gpuq-web/LICENSE). The original Windows desktop and queue runner have no declared license.
