# GPUQ Web

**English** · [简体中文](README.zh-CN.md)

Queue a training run on a set of Linux servers and let GPUQ pick the host. The dashboard shows which GPUs meet the scheduling rules, which process owns each allocation, and where the job ran.

![GPUQ Overview showing available GPUs and the processes sharing GPU 0](docs/images/fleet-en.png)

On `atlas-01`, GPU 0 has two processes. The green chip links to the GPUQ job. The gray chip shows the other user's PID and memory use.

## Local setup

The sandbox includes three simulated servers and a regression example that trains on the CPU. On Linux or WSL2, install Python 3.10 or 3.11 with venv support. The release archive includes the built web interface.

```bash
curl -fLO https://github.com/lsjhaha/gpuq/releases/download/v0.3.0/gpuq-web-v0.3.0.tar.gz
tar -xzf gpuq-web-v0.3.0.tar.gz
cd gpuq-web-v0.3.0
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
./start.sh
```

For a Git checkout, start in the repository’s `gpuq-web/` directory. Set up the Python environment as above, then run `(cd web && npm ci && npm run build)` using Node.js 20 and npm before starting the server.

Open [localhost:5182](http://127.0.0.1:5182). The dashboard picks English or Simplified Chinese from your browser settings. The language selector beside the theme controls also switches the embedded TensorBoard. GPUQ remembers your choice on this browser.

GPUQ creates the sample runs on the first launch of a sandbox. To try a fresh set after upgrading, run

```bash
GPUQ_V2_STATE="$(mktemp -d)" GPUQ_V2_PORT=5183 ./start.sh
```

Open port 5183 and use the same port for the CLI commands below.

## Job queue

Expand **Queue diagnostics** in **Job queue**. Here `train-8gpu` is restricted to `atlas-01`. It asks for eight cards on one machine and three are available. A job can allow several hosts. GPUQ checks GPU type, count and availability on each. You can also read the reason from the terminal with `./scripts/gpuq-web queue`.

![Queue diagnostics with eligible host, available cards and the reason the job is waiting](docs/images/queue-en.png)

## Experiment manifests

In a second terminal, open the directory containing `start.sh` and run

```bash
export GPUQ_WEB_API_URL=http://127.0.0.1:5182
./scripts/gpuq-web example > experiment.json
./scripts/gpuq-web plan experiment.json
./scripts/gpuq-web run experiment.json --key demo/learning-rate/v1
```

The preview lists **two seeds and four stages**. Each seed trains a model and passes its checkpoint to `evaluate`. The submission returns a run `id`. Repeating the same submission with the same key returns the existing run.

In the web submission form, **Preview** also lists the eligible hosts for each stage. Here the `model` input to `evaluate` comes from `train.checkpoint`.

<img src="docs/images/plan-en.png" width="680" alt="Manifest preview with two seeds, four stages, eligible hosts and the evaluation model input">

## Progress matrix

Open **Experiments**, select **vision / toy-v1**, then **Progress matrix**. Each row is a seed. Select an evaluation cell to see which training output it reads. The number in a training cell comes from the step written with `train/loss`. A check mark appears when the stage completes.

![Two seeds in the learning-rate experiment with their train and evaluate stages and checkpoint input](docs/images/matrix-en.png)

## Evaluation audit

To hold evaluations for later, set `stages.evaluate.when` to `manual` before submitting under a new key. In **Evaluation audit**, select **Run evaluation** beside a ready stage. The CLI exposes the same operations. Replace the IDs below with the ones from your run and audit.

```bash
./scripts/gpuq-web progress RUN_ID
./scripts/gpuq-web audit RUN_ID
./scripts/gpuq-web evaluate RUN_ID --stage STAGE_ID
```

In this separate sandbox run, `lr-0.09-manual-eval` has finished training. The evaluation input `train.metrics` is ready. **Run evaluation** submits that stage. Select **Show all** to inspect the other checks.

![Evaluation audit showing a completed training stage, its ready input and the action for its outstanding evaluation](docs/images/audit-en.png)

## TensorBoard

Select **Vision Lab / regression-v1** in **Experiments** and open **TensorBoard**. The sandbox includes three completed runs at learning rates 0.04, 0.08 and 0.14, all using seed 7. Training logs loss over 60 updates. Evaluation loads the saved weights at 13 steps and measures RMSE on a separate grid of inputs.

![Native TensorBoard comparing training loss and evaluation RMSE over training steps for the demo learning rates](docs/images/curves-en.png)

Select **Expand view** and pin the `train/loss` and `eval/RMSE` cards to put them side by side on a wide screen. For the comparison shown here, filter runs with `^lr=`, set smoothing to zero, and choose `^(lr=[0-9.]+)` in the run color menu’s regex editor. This gives each learning rate the same color in both charts. The horizontal axis is the training step. Compare how quickly each curve falls, then hover at step 59 to read the final values.

At step 59 the raw RMSE is **0.3577** for learning rate 0.04, **0.0735** for 0.08 and **0.0082** for 0.14. The **Value** column shows the unsmoothed metric.

For your own project, use the standard TensorBoard writer in both training and evaluation. Write to `TENSORBOARD_LOG_DIR` and close the writer when the stage ends. Use your project's setting names, metric tags and checkpoint paths in the manifest.

## Connect your servers

GPUQ Web runs on loopback for one operator. The API uses that operator's SSH credentials and has no application login. Use an SSH tunnel to view a remote instance.

1. Verify the SSH host keys and add them to `~/.ssh/known_hosts`. Configure SSH keys or an SSH agent. Passwords entered in the UI are stored reversibly in the state database.
2. In the activated Python environment, start SSH mode on its own port. Replace these example hosts with yours. Include any jump hosts in the allowlist.

   ```bash
   GPUQ_V2_MODE=ssh GPUQ_V2_PORT=5184 \
     GPUQ_V2_SSH_HOSTS=gpu-a.example.org:22,gpu-b.example.org:22 ./start.sh
   ```

3. Open **Servers**, add a host and select **Test**. GPU jobs require Bash, GNU screen and `nvidia-smi` on the remote host. Environment migration also needs Conda and a shared archive directory.
4. Set `GPUQ_WEB_API_URL=http://127.0.0.1:5184` in the client shell. Set the manifest's workspace, eligible servers, commands and checkpoint outputs, then preview it with `plan`. Use `./scripts/gpuq-web queue` to inspect a waiting job.

Sandbox and SSH state live under `~/.local/state/gpuq-v2/{sandbox,ssh}`. Set `GPUQ_V2_STATE` to use another private directory on local disk.

## Conda environments

Open the migration page. This form is set up to copy the `vision` environment from `atlas-01` to `cedar-02` and import `torch` on the target. When you start the migration, GPUQ transfers an archive through shared storage, verifies its checksum and checks the restored environment. For jobs that request a Conda environment, specify its source host so the scheduler can match the environment fingerprint.

![Conda migration form with source and target hosts, the vision environment and a torch import check](docs/images/conda-en.png)

## CLI and agents

`./scripts/gpuq-web quickstart` describes the running instance. Agents can also read `/.well-known/gpuq.json`. Run `./scripts/install-agent` to install the CLI link and experiment skill for your user, then add `~/.local/bin` to `PATH`. For repeated checks, pass the last revision to `gpuq-web progress RUN_ID --since REV`. [Experiment skill](skills/gpuq-experiments/SKILL.md)

## Tests and license

Run the Python suite from the directory containing `start.sh` with the virtual environment active.

```bash
GPUQ_V2_MODE=sandbox GPUQ_V2_STATE="$(mktemp -d)" python -m unittest discover -s tests -v
```

GPUQ Web is released under the [MIT license](LICENSE).
