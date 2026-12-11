---
name: gpuq-experiments
description: Author, submit, or monitor GPUQ training and evaluation experiments. Apply while writing the experiment code, including sweeps, checkpoints, progress matrices, and TensorBoard results.
---

# GPUQ experiments

On a new instance, use `gpuq-web quickstart` or discover the example and quickstart via `/.well-known/gpuq.json`. Use `submit` for a single command and `plan` then `run` for a training/evaluation workflow. The web form and CLI preview use the same manifest. Check matrix cells, allowed hosts and checkpoint inputs in the preview.

When preparing training or evaluation for GPUQ, instrument the code as part of the task. Use the project's standard TensorBoard writer or its framework's TensorBoard logger. For a v2 workflow stage, point it at the injected `TENSORBOARD_LOG_DIR`. Each stage attempt gets its own directory. Record actual training and evaluation metrics with their natural step; flush during long runs and close on exit. Reuse existing instrumentation and preserve the project's standalone log-directory default outside GPUQ. For distributed training use the writer on the reporting rank. Check that the training environment contains the writer dependency.

For example, inside a PyTorch stage:

```python
with SummaryWriter(log_dir=os.environ["TENSORBOARD_LOG_DIR"]) as writer:
    # Inside the training loop, after the optimizer step:
    writer.add_scalar("train/loss", loss.item(), global_step)
```

In evaluation, record computed metrics the same way, e.g. `writer.add_scalar("eval/accuracy", accuracy, checkpoint_step)`. Use the project's real metric names and units. Existing scripts that only write stdout need instrumentation or a configured framework logger to produce event files.

Build the manifest from the experiment design:

- Put independently varied parameters in `matrix`. For a dataset × method sweep use those dimensions as `progress_view.row` and `progress_view.column`. Additional dimensions (e.g. seed) become selectable slices. For a single run, omit the matrix. Model training and evaluation as separate stages with declared artifact dependencies. Use `when: manual` when evaluation should wait for a later request.
- Bind the stage's progress to a meaningful existing scalar. For training steps, `"progress":{"tag":"train/loss","read":"step","unit":"step"}` uses the event's global step. For completed samples, epochs or percentage, read the measured scalar value and declare its unit. Percent values use 0–100. Supply `total` or `total_tag` only for a known denominator. If there is no meaningful counter, keep the status-only cell. Never invent zero measurements or mark a branch complete from a counter.
- Inspect `gpuq-web capabilities` and `gpuq-web example` on the intended instance. For a Conda environment specify `environment` and `conda_source_server`. For required imports supply `verify_imports` as a comma-separated string such as `torch,transformers`. Use the requested allowed hosts, preview with `gpuq-web plan FILE`, then submit with `gpuq-web run FILE --key KEY` and inspect `gpuq-web result ID`. Check the reported stage state, metric tag and matrix readout when results arrive. The checkout CLI is `gpuq-web/scripts/gpuq-web`, and HTTP clients can enter at `/.well-known/gpuq.json`. Check the instance mode before submission. The production instance reports `ssh`; `sandbox` uses simulated hosts. For an experiment with an active external dispatcher, keep it as the sole producer for its cells and reconcile existing submission receipts by job ID.

## Project names and checkpoint lineage

Read the project's run registry, resolved configs and launch commands first. Copy its experiment, arm, dataset and stage names into the manifest. Set `identity.setting` to the project run name or a matrix template such as `"{arm} · seed {seed}"`. Set `identity.config` to the actual config path when one exists. Use the source's task and metric names for TensorBoard tags. Preview with `plan` and compare `example_identity` with the project. GPUQ receipt IDs are for API lookups.

Within a workflow, declare the training checkpoint in `outputs`; evaluation declares `needs: ["train"]` and `inputs: {"model":"train.checkpoint"}` and reads `{inputs.model}`. Record evaluation scalars at the checkpoint's actual training step. Keep distinct seeds, forks and incompatible evaluation protocols separate. A continuation belongs on the same curve only when its resume record identifies the parent checkpoint. For a previously produced checkpoint add a top-level `adopt` list, e.g. `[{"variant":0,"stage":"train","server":"atlas-01","output_dir":"/workspace/archive/run-A"}]`. Use the real allowed host and a directory under the declared workspace. Preview checks the coordinates and host. Submission verifies the declared files or TensorBoard events.

For external reports, import the original project coordinates in `matrix` and true `[step,value]` points in each cell's `series`. When training and evaluation have different directories, resolve the checkpoint referenced by the evaluation record before assigning a setting. Preserve its original path, hash when available, config, evaluation file, protocol and split. Set `snapshot.lineage.axis` and `task_axis` to the corresponding matrix dimensions. In `lineage.settings`, key entries by the exact setting coordinate; use `label` for its project name, `configs` for source configuration records, `saved` for observed checkpoint steps, and `observations[task]` for the scored checkpoints. Distinguish saved and evaluated steps. Leave unknown provenance unclaimed.

For frequent checks use `gpuq-web progress RUN_ID`. Save the returned revision and pass `--since REV` on subsequent checks. Use `--follow` to track the latest publication of an external result source. Fetch `result RUN_ID` for full checkpoint evidence or curves. For additions to the same sweep, keep the project, protocol, experiment name and matrix axes stable and submit the new coordinates under a new idempotency key. GPUQ expands the live matrix from those submissions and keeps repeated coordinates visible as separate slices. External producers publish the complete current matrix with a stable source identifier, including planned coordinates and observed cells, whenever the registered source changes. Mixed-unit reports can set `progress_by_column` to a mapping from column labels to progress rules.


## Agent entry points

Use the same endpoint for the whole workflow. Both CLIs accept `--api-url URL` before the command, or `GPUQ_WEB_API_URL` (also `GPUQ_V2_URL`). Use the example as a template and replace its demo commands and paths before a real SSH submission. Read the live guide with `gpuq-web guide` or the bundled copy with `gpuq-web guide --local`.

- `gpuq-web groups` lists projects and protocols. `gpuq-web ledger --project PROJECT --protocol PROTOCOL` lists experiment identities, publications and current run IDs.
- `gpuq-web lookup KEY` recovers the submission receipt after a timeout. Resubmit the identical manifest with the same key if necessary.
- `gpuq-web explain JOB_ID` returns current placement candidates, wait reason and recent decisions. Use the stage's job ID here.
- `gpuq-web evaluate RUN_ID` releases ready manual stages. `gpuq-web retry-stage STAGE_ID` retries an eligible failed stage. Keep run, stage and job IDs distinct.
- Import JSON with `gpuq-web import FILE --key KEY`. To import an existing TensorBoard event, POST multipart form fields `project`, `experiment`, `protocol`, `file` to `/api/v2/tensorboard` with an `Idempotency-Key` header.
- HTTP-only clients start at `/.well-known/gpuq.json`. Capabilities links the fleet inventory, scheduler mode, job pool and Conda operations. Use `POST /api/jobs/{job_id}/pause`, `/resume`, `/cancel` or `/stop` for the corresponding job operation. Service control refers to the management process.


For evaluation coverage, fetch `gpuq-web audit RUN_ID`. Release a ready native evaluation with `gpuq-web evaluate RUN_ID --stage STAGE_ID`. External receipts identify work already owned by the producer. Snapshots can supply `owner` and `receipts` with each coordinate (`at`), original `job_id` and `job_name`. With checkpoint lineage, declare `snapshot.evaluation_policy` using task labels and `checkpoints` set to `latest_saved`, `all_saved` or a list of step numbers. The fallback latest-saved comparison is advisory. Read `execution_state` and `applicable` on stage records, and `complete_cells`, `applicable` and `excluded` per sheet. The original imported `state` remains accessible for source verification. Use `gpuq-web queue` for the oldest queued jobs and per-host placement constraints.
