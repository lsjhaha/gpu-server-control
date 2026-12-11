# GPUQ Web

GPUQ Web schedules training and evaluation across SSH-connected Linux GPU servers. A job can specify eligible hosts, GPU type, memory, and how many devices it needs on the same host. Experiment matrices link stages, checkpoints, evaluation scores, and native TensorBoard views. The interface includes Chinese labels and light and dark themes.

## Try the sandbox

Use Linux or WSL2, Python 3.10 or 3.11 with venv, Node.js 20 and npm. From the repository root:

```bash
cd gpuq-web
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
(cd web && npm ci && npm run build)
./start.sh
```

Open **http://127.0.0.1:5182**. The sandbox supplies simulated hosts, demo training commands and a small regression experiment. Open **实验与结果** to explore the matrix and **评测对账** to find missing evaluations. Ctrl+C stops the foreground service.

### Submit your first experiment

In another terminal, from the same directory:

```bash
./scripts/gpuq-web example > experiment.json
./scripts/gpuq-web plan experiment.json
./scripts/gpuq-web run experiment.json --key demo/learning-rate/v1
```

Use the returned run ID with `./scripts/gpuq-web progress RUN_ID` and `./scripts/gpuq-web audit RUN_ID`. To practice selective evaluation, set `stages.evaluate.when` to `manual` before submission. After training, release a ready evaluation with `./scripts/gpuq-web evaluate RUN_ID --stage STAGE_ID`. Standard TensorBoard writers should use `TENSORBOARD_LOG_DIR`.

Agents can discover the instance at `/.well-known/gpuq.json` or run `./scripts/gpuq-web quickstart`. Run `./scripts/install-agent` to link the CLI and the GPUQ experiment skill into your user directories. Include `~/.local/bin` in PATH. The CLI accepts `--api-url` before the command.

## Connect real servers

GPUQ Web is a single-operator service. The API acts with the operator's SSH privileges and has no application login. Keep it on the loopback interface. For remote viewing, forward its port through SSH. State is stored under `~/.local/state/gpuq-v2/{sandbox,ssh}`. Use a private directory on local disk for SQLite; set `GPUQ_V2_STATE` to change its parent.

1. Verify each server's SSH host key and register it in the operator's `~/.ssh/known_hosts`. Set up SSH key or agent authentication. If you enter SSH passwords in the UI, they are stored reversibly in the state database.
2. Start a separate instance from the activated Python environment. Replace the example hostname with your server and include each jump host in the allowlist when applicable.

   ```bash
   GPUQ_V2_MODE=ssh GPUQ_V2_PORT=5184 GPUQ_V2_SSH_HOSTS=gpu-a.example.org:22 ./start.sh
   ```

3. Open the new port, add the machine under **服务器**, and check its connection. The remote Linux host needs Bash, GNU screen and NVIDIA drivers with `nvidia-smi` for GPU jobs. Configure shared storage paths and Conda on hosts used for environment migration.
4. Point clients at this instance with `export GPUQ_V2_URL=http://127.0.0.1:5184`. Replace the sandbox example's commands, workspace, eligible hosts and checkpoint path with project values, then preview the plan. Use `gpuq-web queue` to inspect placement constraints.

## Tests

With dependencies installed and the Python environment active, run:

```bash
GPUQ_V2_MODE=sandbox GPUQ_V2_STATE="$(mktemp -d)" python -m unittest discover -s tests -v
```

## License

The GPUQ Web source in this directory is distributed under the [MIT license](LICENSE). Its dependencies retain their respective licenses.
