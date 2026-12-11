"""Offline transport with deterministic telemetry and a tiny CPU regression workload.

Only built-in demo commands run. Shell, SSH, notifications and production state are
unavailable in this mode. Session and artifact records survive restarts.
"""
import datetime as dt
import hashlib
import json
import math
import random
import shlex
import time
from pathlib import Path
from config import DATA_DIR

FLEET = {"atlas-01":("A100",81920,8), "cedar-01":("A40",46068,8), "cedar-02":("A40",46068,4)}
FILES = DATA_DIR / "objects"
FILES.mkdir(exist_ok=True)


def object_file(key):
    return FILES / hashlib.sha256(key.encode()).hexdigest()


def train(seed, rate=0.1):
    rng=random.Random(seed)
    points=[(x,2*x+0.4+rng.gauss(0,0.04)) for x in [rng.uniform(-1,1) for _ in range(96)]]
    w,b=rng.uniform(-1,0),0
    curve=[]
    checkpoints=[]
    for step in range(60):
        residual=[w*x+b-y for x,y in points]
        w-=rate*2*sum(v*x for v,(x,_) in zip(residual,points))/len(points)
        b-=rate*2*sum(residual)/len(points)
        loss = sum((w*x+b-y)**2 for x,y in points)/len(points)
        curve.append([step, loss])
        if step % 5 == 0 or step == 59:
            checkpoints.append([step, w, b])
    return {"weights":[w,b],"checkpoints":checkpoints,"metrics":{"loss":curve[-1][1]},"series":{"train/loss":curve}}


def evaluate(model):
    points = model.get("series", {}).get("train/loss", [])
    last_step = points[-1][0] if points else 0
    checkpoints = model.get("checkpoints") or [[last_step, *model["weights"]]]
    scores = []
    for step, w, b in checkpoints:
        errors = [w*x + b - (2*x + .4) for x in (i/40 for i in range(-40, 41))]
        scores.append([step, math.sqrt(sum(e*e for e in errors)/len(errors))])
    return {"metrics":{"eval/RMSE":scores[-1][1]}, "series":{"eval/RMSE":scores}}


def write_events(directory, result):
    from tensorboard.compat.proto import event_pb2, summary_pb2
    from tensorboard.summary.writer.event_file_writer import EventFileWriter
    writer = EventFileWriter(str(object_file(directory)))
    try:
        series = result["series"] or {k: [[0, v]] for k, v in result["metrics"].items()}
        for tag, points in series.items():
            for step, value in points:
                summary = summary_pb2.Summary(value=[summary_pb2.Summary.Value(tag=tag, simple_value=value)])
                writer.add_event(event_pb2.Event(step=step, wall_time=time.time(), summary=summary))
    finally:
        writer.close()


class SandboxTransport:
    def __init__(self):
        self._clients={}

    def invalidate(self,name):
        self._clients.pop(name,None)

    def test_connection(self,server):
        return (server.name in FLEET,"模拟执行器 · 本地夹具")

    def get_gpu_metrics_with_processes(self,server):
        from models import Job
        if server.name not in FLEET:
            raise RuntimeError("Sandbox has no telemetry for this host")
        model,total,count=FLEET[server.name]
        running=Job.query.filter_by(server_name=server.name,status="running").all()
        gpus=[]
        for i in range(count):
            procs=[{"pid":42000+j.id,"user":"research","used_memory":12288,"job_id":j.id,"session":j.screen_session,"cmd":j.command,"etime":"00:02"}
                   for j in running if i in j.gpu_list()]
            if server.name=="atlas-01" and i in (0,2,3,4) or server.name=="cedar-01" and i in (1,2):
                procs.append({"pid":18320+i,"user":"guest","used_memory":6572,"cmd":"python fit_baseline.py","job_id":None})
            gpus.append({"gpu_index":i,"name":"NVIDIA "+model,"mem_total":total,"mem_used":sum(p["used_memory"] for p in procs),
                         "util":(64+i*3 if procs else 0),"processes":procs})
        return gpus

    get_gpu_metrics=get_gpu_metrics_with_processes

    def execute(self,server,command,timeout=30):
        if server.name not in FLEET:
            return 1,"","unknown sandbox server"
        if command.startswith("test -d "):
            return (0,"","") if shlex.split(command)[2].startswith("/workspace") else (1,"","workspace missing")
        if command.startswith("head -c ") or command.startswith(("test -f ","test -r ")):
            f=object_file(shlex.split(command)[-1])
            return (0,f.read_text(),"") if f.is_file() else (1,"","missing output")
        if " env list " in command:
            return 0,"base /opt/conda\nvision /opt/conda/envs/vision",""
        if "package_count" in command:
            return 0,json.dumps({"fingerprint":"sandbox-vision","python":"3.10","package_count":1}),""
        if "echo found" in command:
            return 0,"found",""
        return 1,"","该操作需要 SSH 测试机；隔离沙箱未执行远端命令"

    def tensorboard_directory(self, server, path, cache):
        import shutil
        source = object_file(path)
        if source.is_dir():
            for item in source.rglob("events.out.tfevents.*"):
                dest = cache / item.relative_to(source)
                if not dest.exists() or item.stat().st_size != dest.stat().st_size:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(item, dest)
        return cache, False

    def launch_screen_job(self,server,session_name,script_content,log_path):
        from models import Job,db
        job=db.session.get(Job,int(session_name.split("-")[1]))
        argv=shlex.split(job.command.split(" && ")[-1])
        rc=0
        try:
            cmd,arg,out=argv
            if cmd=="gpuq-demo-train":
                data=train(int(arg)); name="train.json"
            elif cmd=="gpuq-demo-evaluate":
                data=evaluate(json.loads(object_file(arg).read_text())); name="eval.json"
            else:
                raise ValueError("sandbox supports gpuq-demo-train and gpuq-demo-evaluate")
            write_events(out+"/tensorboard", data)
            object_file(out+"/"+name).write_text(json.dumps(data))
            log=f"GPUQ_EVENT {json.dumps({'stage':cmd,'current':1,'total':1})}"
        except (ValueError,OSError,KeyError) as exc:
            rc,log=1,"Sandbox command failed: "+str(exc)
        object_file(log_path).write_text(f"{log}\n[gpuq-web] exit_code: {rc}\n")
        object_file(session_name).write_text(str(time.time()+0.2))
        return True

    def screen_exists(self,server,session_name):
        if session_name=="sandbox-resident":
            return True
        f=object_file(session_name)
        return f.exists() and float(f.read_text())>time.time()

    def kill_screen(self,server,session_name):
        object_file(session_name).unlink(missing_ok=True)
        return True

    def read_remote_file(self,server,path,tail=0):
        f=object_file(path)
        return f.read_text() if f.exists() else ""


def seed():
    from models import Server,Job,ResourceLease,db
    from workflow import Run,Stage
    if (DATA_DIR/"seeded").exists() or Run.query.first() or Server.query.first():
        return
    for name,(_,_,count) in FLEET.items():
        db.session.add(Server(name=name,host=name+".invalid",username="research",gpu_count=count,conda_path="/opt/conda/bin/conda"))
    resident=Job(name="vision-encoder-serve",command="python serve_encoder.py",cwd="/workspace",
                 server_name="atlas-01",assigned_server="atlas-01",requested_server="atlas-01",gpus="0,1",assigned_gpus="0,1",
                 status="running",screen_session="sandbox-resident",started_at=dt.datetime.utcnow(),log_path="/workspace/resident.log")
    db.session.add(resident);db.session.flush()
    for gpu in (0,1):
        db.session.add(ResourceLease(job_id=resident.id,server_name="atlas-01",gpu_index=gpu))
    object_file(resident.log_path).write_text("Encoder ready. Waiting for inference requests.\n")
    for idx,rate in enumerate((.04,.08,.14)):
        model=train(7,rate)
        plan={"project":"Vision Lab","experiment":f"lr-{rate}","identity":{"setting":"lr={lr} · seed={seed}"},"protocol":"regression-v1","stages":{"train":{}, "evaluate":{"needs":["train"]}},"scope":{}}
        run=Run(token=f"seed-{idx}",digest=str(idx),plan=plan)
        db.session.add(run);db.session.flush()
        db.session.add(Stage(run_id=run.id,variant=0,name="train",params={"lr":rate,"seed":7},state="completed",
                             results={"metrics":{"train/loss":model["metrics"]["loss"]},"series":model["series"]}))
        db.session.add(Stage(run_id=run.id,variant=0,name="evaluate",params={"lr":rate,"seed":7},state="completed",results=evaluate(model)))
    run=Run(token="seed-pending-eval",digest="manual",plan={
        "project":"Vision Lab","experiment":"lr-0.09-manual-eval","protocol":"regression-v1",
        "workspace":"/workspace","shared_workspace":True,"scope":{"allowed_servers":list(FLEET)},
        "stages":{"train":{"outputs":{"metrics":"train.json"}},"evaluate":{"command":"gpuq-demo-evaluate {inputs.model} {output_dir}",
        "when":"manual","needs":["train"],"inputs":{"model":"train.metrics"},"resources":{"gpu_count":0},
        "outputs":{"metrics":"eval.json"},"result":"metrics"}}})
    db.session.add(run);db.session.flush()
    path="/workspace/archive/lr-0.09/train.json"
    model=train(7,.09);object_file(path).write_text(json.dumps(model))
    write_events("/workspace/archive/lr-0.09/tensorboard", model)
    db.session.add(Stage(run_id=run.id,variant=0,name="train",params={"lr":.09,"seed":7},state="completed",
        artifacts={"metrics":{"server":"cedar-02","path":path}},results={"series":model["series"],"metrics":{"train/loss":model["metrics"]["loss"]}}))
    db.session.add(Stage(run_id=run.id,variant=0,name="evaluate",params={"lr":.09,"seed":7},state="manual"))
    db.session.add(Job(name="train-8gpu",cwd="/workspace",command="python train.py",server_name="",
                       placement_mode="auto",allowed_servers='["atlas-01"]',gpu_type="A100",gpu_count=8,conda_policy="none"))
    db.session.commit()
    (DATA_DIR/"seeded").touch()
