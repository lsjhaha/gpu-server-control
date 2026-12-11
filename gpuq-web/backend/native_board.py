"""Serve TensorBoard's packaged WSGI UI and plugins inside the GPUQ origin."""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Lock
import time

from flask import abort, current_app, request
from werkzeug.wrappers import Response


def group_key(project, protocol):
    return hashlib.sha256(json.dumps([project, protocol], ensure_ascii=False).encode()).hexdigest()[:32]


def run_dir(run):
    key = group_key(run.plan["project"], run.plan.get("protocol", "default"))
    return Path(current_app.config["TENSORBOARD_ROOT"]) / key / f"run-{run.id}"


def stage_dir(run, stage):
    label = re.sub(r"[^\w .+-]", "_", run.plan["experiment"])[:48].strip(". ") or "experiment"
    name = stage.name
    if run.plan.get("snapshot"):
        coordinates = " · ".join(str(stage.params[k]) for k in run.plan["matrix"])
        name = re.sub(r"[^\w .+·-]", "_", coordinates)[:52].strip(". ") or name
    return run_dir(run) / label / f"{stage.variant}-{name}"


def legacy_events(destination, result):
    """Expose previously persisted scalar-only GPUQ results to the native UI."""
    from tensorboard.compat.proto import event_pb2, summary_pb2
    from tensorboard.summary.writer.event_file_writer import EventFileWriter
    series = dict(result.get("series", {}))
    for tag, value in result.get("metrics", {}).items():
        series.setdefault(tag, [[0, value]])
    if not series:
        return
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / "events.out.tfevents.gpuq"
    if target.exists():
        return
    with TemporaryDirectory() as tmp:
        writer = EventFileWriter(tmp)
        try:
            for tag, points in series.items():
                for step, value in points:
                    summary = summary_pb2.Summary(value=[summary_pb2.Summary.Value(tag=tag, simple_value=value)])
                    writer.add_event(event_pb2.Event(step=int(step), wall_time=time.time(), summary=summary))
        finally:
            writer.close()
        # Atomic even when the state directory is on another filesystem.
        from tempfile import NamedTemporaryFile
        import shutil
        with NamedTemporaryFile(dir=destination, delete=False) as pending:
            with next(Path(tmp).glob("events.*")).open("rb") as source:
                shutil.copyfileobj(source, pending)
        os.replace(pending.name, target)


class Board:
    def __init__(self, logdir, prefix, refresh=None):
        from tensorboard import program
        tb = program.TensorBoard()
        tb.configure(argv=["tensorboard", "--logdir", str(logdir), "--path_prefix", prefix,
                           "--reload_interval", "0", "--reload_task", "blocking", "--load_fast", "false"])
        self.tb = tb
        self.aliases = {}
        self.reset_reader()
        self.refresh = refresh
        self.last_scan = 0
        self.lock = Lock()

    def reset_reader(self):
        from tensorboard.backend.application import TensorBoardWSGIApp
        from tensorboard.backend.event_processing.data_ingester import LocalDataIngester
        tb = self.tb
        self.ingester = LocalDataIngester(tb.flags)
        self.app = TensorBoardWSGIApp(tb.flags, tb.plugin_loaders, self.ingester.data_provider,
                                      tb.assets_zip_provider, self.ingester.deprecated_multiplexer)

    def serve(self):
        with self.lock:
            if time.monotonic() - self.last_scan >= 4:
                if self.refresh:
                    aliases = self.refresh()
                    # TensorBoard tails open event files. A replaced snapshot can reuse
                    # the same visible name while pointing to a different file or inode.
                    if any(aliases.get(name) != target for name,target in self.aliases.items()):
                        self.reset_reader()
                    self.aliases = aliases
                self.ingester.start()
                self.last_scan = time.monotonic()
        return Response.from_app(self.app, request.environ.copy())


def install(app):
    from workflow import Run, Stage, db, ledger_index
    @lru_cache(maxsize=6)
    def get_board(group, run):
        from experiment_identity import stage_identity
        from result_lineage import named_series
        from sqlalchemy import func
        root = Path(app.config["TENSORBOARD_ROOT"])
        scope = group + ("/" + run if run else "")
        view = root / ".display" / group / (run or "all")
        view.mkdir(parents=True, exist_ok=True)
        if run.startswith("run-"):
            record = db.get_or_404(Run, int(run[4:]))
            if run_dir(record).parent.name != group:
                abort(404)
            filters = (Run.id==record.id,)
        else:
            project = Run.plan["project"].as_string()
            protocol = func.coalesce(Run.plan["protocol"].as_string(), "default")
            match = next(((p,v) for p,v in db.session.query(project,protocol).distinct()
                          if group_key(p,v)==group), None)
            if not match:
                abort(404)
            filters = (project==match[0], protocol==match[1])

        def refresh():
            # Resolve labels against current records on reload, including new live attempts.
            # Historical storage paths are preserved for collectors and replay.
            names = {}
            def link(label, target):
                base = re.sub(r"[/\\\x00-\x1f]", "／", label).strip(". ") or "experiment"
                while len(base.encode()) > 225:
                    base = base[:-1]
                alias = base
                duplicate = 1
                while alias in names:
                    duplicate += 1
                    alias = f"{base} · #{duplicate}"
                names[alias] = target
                path = view / alias
                if path.is_symlink() and path.readlink() == target:
                    return
                # Concurrent app workers may inspect the same view.
                from tempfile import TemporaryDirectory
                with TemporaryDirectory(dir=view.parent) as tmp:
                    pending = Path(tmp) / "link"
                    pending.symlink_to(target, target_is_directory=True)
                    os.replace(pending, path)

            query = Run.query.filter(*filters)
            if not run.startswith("run-"):
                ids = []
                for entry in ledger_index(*match):
                    family = entry["family"]
                    if (run and run != "live-" + family) or not entry["current"]:
                        continue
                    ids.append(entry["id"])
                if run and not ids:
                    abort(404)
                query = query.filter(Run.id.in_(ids))
            for rec in query.order_by(Run.id):
                plan = rec.plan
                snap = plan.get("snapshot") or {}
                lineage = snap.get("lineage")
                stages = Stage.query.filter_by(run_id=rec.id).order_by(Stage.id)
                if lineage:
                    source = root / ".by-setting" / group / f"run-{rec.id}"
                    for name, tags in named_series(lineage, plan["matrix"], ((s.params,s.results) for s in stages)).items():
                        if tags:
                            legacy_events(source / name, {"series":tags})
                            link(name, source / name)
                    continue
                for stage in stages:
                    directory = stage_dir(rec, stage)
                    if stage.results and (snap or stage.state == "completed") and not any(directory.rglob("events.out.tfevents.*")):
                        legacy_events(directory / "summary", stage.results)
                    if not directory.is_dir():
                        continue
                    label = stage_identity(plan, stage.params)["setting"]
                    if stage.name in plan.get("stages", {}) and not snap:
                        label += " · " + stage.name
                    if any(directory.glob("events.out.tfevents.*")):
                        link(label, directory)
                    for child in sorted(directory.iterdir()):
                        if not child.is_dir():
                            continue
                        retry = re.fullmatch(r"attempt-(\d+)", child.name)
                        suffix = (" · retry " + str(int(retry[1])-1)) if retry and int(retry[1]) > 1 else ""
                        link(label + suffix, child)
            for path in view.iterdir():
                if path.is_symlink() and path.name not in names:
                    path.unlink(missing_ok=True)
            return names

        return Board(view, "/tensorboard/" + scope, refresh)

    @app.route("/tensorboard/<group>/", defaults={"resource": ""}, methods=["GET","POST"])
    @app.route("/tensorboard/<group>/<path:resource>", methods=["GET","POST"])
    def tensorboard_ui(group, resource):
        if not re.fullmatch(r"[0-9a-f]{32}", group):
            abort(404)
        first = resource.split("/", 1)[0]
        run = first if re.fullmatch(r"(?:run-[1-9][0-9]*|live-[0-9a-f]{32})", first) else ""
        return get_board(group, run).serve()
