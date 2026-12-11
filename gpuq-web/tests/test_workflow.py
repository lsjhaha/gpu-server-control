import io
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from app import create_app
from models import Job, db
from sandbox import seed
from workflow import Stage, PlacementEvent


class WorkflowIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path=Path(self.tmp.name)
        for target in ("sandbox.FILES","sandbox.DATA_DIR"):
            patched=patch(target,path)
            patched.start();self.addCleanup(patched.stop)
        self.app,_,self.scheduler=create_app({"SQLALCHEMY_DATABASE_URI":"sqlite:///"+str(path/"isolated.db"),"TESTING":True,"TENSORBOARD_ROOT":str(path/"native")})
        with self.app.app_context():seed()
        self.client=self.app.test_client()
        self.inventory=self.app.extensions["resource_inventory"]
        self.inventory.refresh_all()
        self.headers={"Idempotency-Key":"workflow-test"}
        self.plan=self.client.get("/api/v2/example").json

    def test_canonical_ledger_preserves_external_evidence(self):
        data=dict(project="audit",experiment="sheet",protocol="report",snapshot={"source":"report","as_of":"2026-01-01"},
                  matrix={"aoi":["A"],"method":["one","two","three","four"]},cells=[
                      {"at":["A","one"],"state":"completed"},{"at":["A","two"],"state":"observed","message":"N/A (excluded)"},
                      {"at":["A","three"],"state":"pending"}])
        run=self.client.post("/api/v2/import",json=data,headers=self.headers).json
        sheet=run["grid"]["sheets"][0]
        self.assertEqual((sheet["complete_cells"],sheet["applicable"],sheet["excluded"]),(1,3,1))
        self.assertEqual([s["execution_state"] for s in run["stages"]],["completed","not_applicable","awaiting_run"])
        self.assertEqual(run["stages"][1]["state"],"observed")
        progress=self.client.get(f"/api/v2/runs/{run['id']}/progress").json
        self.assertEqual((progress["completed"],progress["applicable"],progress["unreported"]),(1,3,1))
        data["snapshot"]["receipts"]=[{"at":["A","three"],"job_name":"mismatched","job_id":1}]
        self.assertEqual(self.client.post("/api/v2/import",json=data,headers=self.headers).status_code,422)

    def test_audit_keeps_training_folder_and_checkpoint_together(self):
        from ledger_status import evaluation_audit
        lineage={"axis":"setting","task_axis":"task","settings":{"s":{"label":"setting","saved":{"base":[1,2],"other":[2]},
              "observations":{"accuracy":[{"config":"base","step":2,"score":0}]}}}}
        plan={"matrix":{"task":["accuracy"]},"snapshot":{"lineage":lineage,"evaluation_policy":{"checkpoints":[1,2]}}}
        items=evaluation_audit(plan,[])["items"]
        self.assertEqual([(r["config"],r["step"],r["status"]) for r in items],
                         [("base",1,"missing_score"),("base",2,"scored"),("other",1,"missing_checkpoint"),("other",2,"missing_score")])

    def test_display_retains_failed_probe_without_releasing_card(self):
        from datetime import datetime
        inv = self.inventory
        name = "atlas-01"
        sid = next(k for k,v in inv._cache_by_id.items() if v["server"]==name)
        good = inv.get_server(name)
        count = len(good["gpus"])
        self.assertGreater(count, 0)
        failed = {**good, "collected_at":datetime.utcnow().isoformat(), "gpus":[],"status":"offline"}
        original = inv._poll_one
        with patch.object(inv, "_poll_one", side_effect=lambda k: failed if k==sid else original(k)):
            inv.refresh_all(force_offline=True)
            row = next(s for s in self.client.get("/api/dashboard").json["servers"] if s["server"]["name"]==name)
            self.assertEqual(len(row["gpus"]),count)
            self.assertTrue(row["historical"])
            self.assertEqual(inv.get_server(name)["gpus"],[])
            inv.refresh_all(force_offline=True)
            row = next(s for s in self.client.get("/api/dashboard").json["servers"] if s["server"]["name"]==name)
            self.assertEqual(row["server"]["status"],"offline")
            self.assertEqual(len(row["gpus"]),count)
        inv.refresh_all(force_offline=True)
        self.assertFalse(next(s for s in inv.dashboard_samples() if s["server"]==name)["historical"])

    def test_slow_probe_does_not_block_other_hosts_or_increment_its_streak(self):
        from threading import Event
        inv = self.inventory
        slow, fast = list(inv._cache_by_id)[:2]
        release = Event()
        original = inv._poll_one
        def poll(k):
            if k==slow: release.wait(12)
            return original(k)
        before = inv._cache_by_id[slow]["collected_at"]
        try:
            with patch.object(inv, "_poll_one", side_effect=poll):
                inv.refresh_all(background=True)
                first = inv._cache_by_id[fast]["collected_at"]
                streak = dict(inv._gpu_idle_streaks)
                inv.refresh_all(background=True)
                self.assertGreater(inv._cache_by_id[fast]["collected_at"], first)
                self.assertEqual(inv._cache_by_id[slow]["collected_at"], before)
                for key,value in streak.items():
                    if key[0]==inv._cache_by_id[slow]["server"]:
                        self.assertEqual(inv._gpu_idle_streaks[key],value)
        finally:
            release.set()
            inv.refresh_all(force_offline=True)

    def test_project_identity_and_checkpoint_edges(self):
        self.plan["identity"]={"setting":"branch-s{seed}","config":"configs/s{seed}.yaml"}
        response=self.client.post("/api/v2/runs",json=self.plan,headers=self.headers)
        self.assertEqual(response.status_code,201,response.json)
        self.run_ticks()
        result=self.client.get("/api/v2/runs/"+str(response.json["id"])).json
        for stage in result["stages"]:
            seed=stage["params"]["seed"]
            self.assertEqual(stage["identity"],{"setting":f"branch-s{seed}","config":f"configs/s{seed}.yaml"})
            if stage["name"]=="evaluate":
                source=stage["attempts"][-1]["inputs"]["model"]
                train=next(s for s in result["stages"] if s["name"]=="train" and s["params"]==stage["params"])
                self.assertEqual(source["path"],train["artifacts"]["checkpoint"]["path"])
                self.assertEqual(source["job_id"],train["job_id"])
        self.plan["identity"]["setting"]="{undefined}"
        self.assertEqual(self.client.post("/api/v2/plans/preview",json=self.plan).status_code,422)

    def test_live_publications_and_compact_polling(self):
        base = dict(project="P",protocol="Q",experiment="sweep",matrix={"setting":["A"],"task":["m"]},
                    cells=[{"at":["A","m"],"state":"completed","metrics":{"time":0}}],
                    progress_by_column={"m":{"tag":"time","unit":"ms"}})
        def publish(key,stamp,source):
            response=self.client.post("/api/v2/import",json=dict(base,snapshot={"source":source,"as_of":stamp}),
                                      headers={"Idempotency-Key":key})
            self.assertEqual(response.status_code,200,response.json)
            return response.json
        old=publish("one","2026-01-01T00:00:00Z","src")
        base["matrix"]["setting"].append("B")
        new=publish("two","2026-01-02T00:00:00Z","src")
        late=publish("late","2026-01-01T12:00:00Z","src")
        separate=publish("other","2026-01-03T00:00:00Z","another")
        index=self.client.get("/api/v2/ledger?project=P&protocol=Q").json
        self.assertEqual({r["id"] for r in index if r["current"]},{new["id"],separate["id"]})
        self.assertNotEqual(new["id"],late["id"])
        route=f"/api/v2/runs/{old['id']}/progress"
        pinned=self.client.get(route)
        self.assertEqual(pinned.json["id"],old["id"])
        latest=self.client.get(route+"?follow=1",headers={"If-None-Match":pinned.headers["ETag"]})
        self.assertEqual(latest.json["id"],new["id"])
        self.assertEqual(latest.json["states"],{"completed":1})
        self.assertEqual(self.client.get(route+"?follow=1",headers={"If-None-Match":latest.headers["ETag"]}).status_code,304)
        base["cells"]=[]
        planned=publish("planned","2026-01-04T00:00:00Z","planned-source")
        self.assertEqual(planned["stages"],[])
        self.assertEqual(planned["grid"]["sheets"][0]["rows"][0]["cells"],[None])
        self.assertEqual(new["stages"][0]["progress"],{"current":0,"unit":"ms","total":None})
        self.assertEqual(len(new["grid"]["sheets"][0]["rows"]),2)
        self.assertEqual(self.client.get("/api/v2/runs?project=P&protocol=Q&view=ledger&native=1").json,[])

    def test_live_tensorboard_replaces_previous_snapshot_events(self):
        from native_board import group_key
        data=dict(project="sensor",protocol="p",experiment="demo",matrix={"arm":["x"]})
        def publish(tag, stamp):
            response=self.client.post("/api/v2/import",json={**data,"snapshot":{"source":"source","as_of":stamp},
                "cells":[{"at":["x"],"state":"completed","metrics":{tag:1}}]},headers={"Idempotency-Key":tag})
            self.assertEqual(response.status_code,200)
        route="/tensorboard/"+group_key("sensor","p")+"/data/plugin/scalars/tags"
        publish("before","2026-01-01T00:00:00Z")
        self.assertIn("before",self.client.get(route).get_data(as_text=True))
        publish("after","2026-01-02T00:00:00Z")
        time.sleep(4.1)
        tags=self.client.get(route).get_data(as_text=True)
        self.assertIn("after",tags)
        self.assertNotIn("before",tags)

    def test_agent_scalar_update_and_conditional_progress(self):
        plan=self.plan
        plan["matrix"]={"seed":[1]}
        r=self.client.post("/api/v2/runs",json=plan,headers=self.headers).json
        with self.app.app_context():
            from workflow import reconcile
            reconcile()
        route=f"/api/v2/runs/{r['id']}"
        stage=next(s for s in self.client.get(route).json["stages"] if s["name"]=="train")
        initial=self.client.get(route+"/progress")
        for step,val in [(10,3.0),(1,5.0),(10,2.5)]:
            payload={"job_id":stage["job_id"],"series":{"train/loss":[[step,val]]}}
            response=self.client.post(f"/api/v2/stages/{stage['id']}/metrics",json=payload)
            self.assertEqual(response.status_code,200,response.json)
        for suffix in ("","?view=ledger"):
            train=next(s for s in self.client.get(route+suffix).json["stages"] if s["name"]=="train")
            self.assertEqual(train["results"]["metrics"]["train/loss"],2.5)
            self.assertEqual(train["progress"]["current"],10)
            if not suffix:self.assertEqual(train["results"]["series"]["train/loss"],[[1,5.0],[10,2.5]])
        changed=self.client.get(route+"/progress",headers={"If-None-Match":initial.headers["ETag"]})
        self.assertEqual(changed.status_code,200)
        self.assertEqual(self.client.get(route+"/progress",headers={"If-None-Match":changed.headers["ETag"]}).status_code,304)

    def test_agent_preview_and_submission_agree_on_invalid_inputs(self):
        import copy
        for changes in [{"when":"manul"},{"resources":{"gpus":0}},{"needs":"train"}]:
            plan=copy.deepcopy(self.plan)
            plan["stages"]["evaluate"].update(changes)
            for route in ("plans/preview","runs"):
                self.assertEqual(self.client.post("/api/v2/"+route,json=plan,headers=self.headers).status_code,422)
        for field,value in [("adopt",[{"stage":"train","variant":0,"server":"unknown","output_dir":"/workspace/x"}]),
                            ("conda_policy","typo")]:
            for route in ("plans/preview","runs"):
                self.assertEqual(self.client.post("/api/v2/"+route,json={**self.plan,field:value},headers=self.headers).status_code,422)
        original=self.plan | {"matrix":{"seed":[1],"branch":["a"]}}
        def send(data):
            return self.client.post("/api/v2/runs",data=json.dumps(data),content_type="application/json",headers=self.headers)
        self.assertEqual(send(original).status_code,201)
        self.assertEqual(send(original|{"matrix":{"branch":["a"],"seed":[1]}}).status_code,409)

    def test_invalid_schedule_does_not_enqueue_or_modify(self):
        job=dict(name="timer",cwd="/workspace",command="true",placement_mode="auto",gpu_count=1)
        for bad in ["tomorrow","+Xm",{"hours":1}]:
            self.assertEqual(self.client.post("/api/jobs",json={**job,"scheduled_after":bad}).status_code,400)
        result=self.client.post("/api/jobs",json={**job,"scheduled_after":"+1h"}).json
        path=f"/api/jobs/{result['id']}"
        self.assertEqual(self.client.patch(path,json={"name":"changed","scheduled_after":"typo"}).status_code,400)
        self.assertEqual(self.client.get(path).json["name"],"timer")

    def test_agent_discovery_contract(self):
        paths=self.client.get("/api/v2/openapi.json").json["paths"]
        operations=[op["operationId"] for methods in paths.values() for op in methods.values()]
        self.assertEqual(len(set(operations)),len(operations))
        for path,methods in paths.items():
            for op in methods.values():
                for field in op.get("parameters",[]):
                    if field["in"]=="path":
                        self.assertIn("{"+field["name"]+"}",path)
        self.assertEqual(paths["/api/v2/submissions/by-key"]["get"]["parameters"][0]["in"],"query")
        self.assertIn("304",paths["/api/v2/runs/{key}/progress"]["get"]["responses"])
        self.assertIn("multipart/form-data",paths["/api/v2/tensorboard"]["post"]["requestBody"]["content"])

    def test_existing_environment_requires_requested_imports(self):
        from conda_manager import CondaMigrationManager
        from models import Server
        manager=CondaMigrationManager(self.app)
        self.addCleanup(manager.stop)
        with self.app.app_context():
            server=Server.query.first()
            job=Job(name="imports",server_name=server.name,cwd="/workspace",command="true",conda_env="research",
                    conda_fingerprint="required",conda_source_server=server.name,verify_imports="vision")
            db.session.add(job)
            details={"fingerprint":"required","path":"/envs/research"}
            def inspect(host, name, **options):
                if options.get("verify_imports"):raise RuntimeError("missing required import vision")
                return details
            with patch.object(manager,"inspect_env",side_effect=inspect):
                self.assertEqual(manager.ensure_for_job(job,server)[0],False)
                self.assertIn("vision",manager.ensure_for_job(job,server)[1])
            with patch.object(manager,"inspect_env",return_value=details) as probe:
                self.assertTrue(manager.ensure_for_job(job,server)[0])
                probe.assert_any_call(server,"/envs/research",verify_imports="vision")

    def test_queue_explains_free_cards_split_across_hosts(self):
        hosts = []
        for name, free in (("spread-a",{0,1,3}),("spread-b",{1,3})):
            hosts.append({"server":name,"status":"online","gpus":[
                {"gpu_index":i,"name":"A40","mem_total":40960,"schedulable":i in free} for i in range(4)]})
        with self.app.app_context(), patch.object(self.inventory,"snapshot",return_value=hosts):
            job=Job(name="four",server_name="",cwd="/workspace",command="true",placement_mode="auto",
                    gpu_count=4,require_contiguous=True)
            db.session.add(job)
            db.session.commit()
            self.assertIsNone(self.scheduler._find_placement(job))
            message=self.scheduler.explain_job(job)["message"]
            self.assertIn("5 matching GPU(s) free",message)
            self.assertIn("at most 3 on one host",message)
            self.assertIn("largest contiguous group: 2",message)

    def run_ticks(self):
        for _ in range(7):
            self.inventory.refresh_all()
            self.scheduler._tick()
            time.sleep(.22)

    def test_scoped_execution_manual_eval_idempotency_and_restart(self):
        plan=self.plan
        plan["matrix"]={"seed":[1,2]}
        plan["stages"]["train"]["allowed_servers"]=["cedar-02"]
        plan["stages"]["evaluate"].update(allowed_servers=["atlas-01"],when="manual")
        preview=self.client.post("/api/v2/plans/preview",json=plan)
        self.assertEqual(preview.json["stages"]["train"]["allowed"],["cedar-02"])
        saved=self.client.post("/api/v2/runs",json=plan,headers=self.headers)
        self.assertEqual(saved.status_code,201,saved.json)
        key=saved.json["id"]
        self.assertEqual(self.client.post("/api/v2/runs",json=plan,headers=self.headers).json["id"],key)
        self.run_ticks()
        stages=self.client.get(f"/api/v2/runs/{key}").json["stages"]
        trains=[s for s in stages if s["name"]=="train"]
        self.assertTrue(all(s["state"]=="completed" and s["server"]=="cedar-02" for s in trains),trains)
        self.assertEqual(len(trains[0]["results"]["series"]["train/loss"]),60)
        # New app instance over the same database preserves dependencies and artifacts.
        self.app,_,self.scheduler=create_app({"SQLALCHEMY_DATABASE_URI":self.app.config["SQLALCHEMY_DATABASE_URI"]})
        self.client=self.app.test_client();self.inventory=self.app.extensions["resource_inventory"]
        self.assertEqual(len(self.client.post(f"/api/v2/runs/{key}/evaluate").json["released"]),2)
        self.assertFalse(self.client.post(f"/api/v2/runs/{key}/evaluate").json["released"])
        self.run_ticks()
        stages=self.client.get(f"/api/v2/runs/{key}").json["stages"]
        self.assertTrue(all(s["state"]=="completed" and len(s["attempts"])==1 for s in stages),stages)
        evals=[s for s in stages if s["name"]=="evaluate"]
        self.assertTrue(all(s["server"]=="atlas-01" and s["results"]["metrics"]["eval/RMSE"]<0.15 for s in evals))
        for stage in evals:
            points = stage["results"]["series"]["eval/RMSE"]
            self.assertEqual([step for step, _ in points], [*range(0, 60, 5), 59])
            self.assertGreater(points[0][1], points[-1][1])
            self.assertEqual(points[-1][1], stage["results"]["metrics"]["eval/RMSE"])
        j=evals[0]["job_id"]
        self.assertTrue(self.client.get(f"/api/jobs/{j}").json["cpu_only"])
        self.assertTrue(self.client.get(f"/api/v2/jobs/{j}/explain").json["history"])

    def test_matrix_snapshot_never_schedules_or_resumes(self):
        data={"project":"archive","experiment":"snapshot","protocol":"test","snapshot":{"source":"table","as_of":"2026-12-10"},
              "matrix":{"method":["a","b"]},"progress":{"tag":"value","unit":"step"},
              "cells":[{"at":["a"],"state":"queued"},{"at":["b"],"state":"completed","metrics":{"value":0}}]}
        result=self.client.post("/api/v2/import",json=data,headers=self.headers)
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json["grid"]["sheets"][0]["complete_cells"],1)
        self.assertEqual(result.json["stages"][1]["progress"]["current"],0)
        self.run_ticks()
        stages=self.client.get("/api/v2/runs/"+str(result.json["id"])).json["stages"]
        self.assertEqual([s["state"] for s in stages],["queued","completed"])
        self.assertTrue(all(s["job_id"] is None for s in stages))
        self.assertEqual(self.client.post("/api/v2/import",json=data,headers=self.headers).json["id"],result.json["id"])
        dup=data|{"cells":[data["cells"][0]]*2}
        self.assertEqual(self.client.post("/api/v2/import",json=dup,headers=self.headers).status_code,422)

    def test_agent_guide_discovery(self):
        discovery = self.client.get("/.well-known/gpuq.json").json
        caps = self.client.get(discovery["capabilities"]).json
        self.assertEqual(caps["agent_guide"], discovery["agent_guide"])
        guide = self.client.get(caps["agent_guide"])
        self.assertEqual(guide.mimetype, "text/markdown")
        self.assertIn("TENSORBOARD_LOG_DIR", guide.get_data(as_text=True))
        self.assertIn("progress_view", guide.get_data(as_text=True))

    def test_import_contract_and_ownership(self):
        caps=self.client.get("/api/v2/capabilities").json
        self.assertEqual(self.client.get(caps["openapi"]).json["openapi"],"3.1.0")
        imported={"project":"p","experiment":"old","protocol":"v1","metrics":{"score":0},"series":{"loss":[[1,.5],[2,.3]]}}
        ok=self.client.post("/api/v2/import",json=imported,headers=self.headers)
        self.assertEqual(ok.json["stages"][0]["results"]["metrics"]["score"],0)
        self.assertEqual(self.client.get("/api/v2/submissions/by-key/workflow-test").json["id"],ok.json["id"])
        self.assertEqual(self.client.post("/api/v2/import",json=imported|{"protocol":"v2"},headers=self.headers).status_code,409)
        card=next(s for s in self.client.get("/api/dashboard").json["servers"] if s["server"]["name"]=="atlas-01")["gpus"][0]
        self.assertTrue(card["processes"][0]["job_id"])
        self.assertIsNone(card["processes"][1]["job_id"])
        self.assertEqual(card["processes"][1]["display_user"],"guest")
        for route in ["/api/jobs","/api/servers","/api/tags","/api/settings","/api/conda/list?server=atlas-01","/api/gpus/available","/api/scheduler/mode"]:
            self.assertEqual(self.client.get(route).status_code,200,route)

    def test_invalid_plan_and_failed_stage_retry_only(self):
        for scope in ([],["unknown"]):
            plan=self.plan|{"scope":{"allowed_servers":scope}}
            self.assertEqual(self.client.post("/api/v2/runs",json=plan,headers=self.headers).status_code,422)
        self.plan["matrix"]={}
        self.plan["stages"]["train"]["command"]="unsupported"
        key=self.client.post("/api/v2/runs",json=self.plan,headers=self.headers).json["id"]
        self.run_ticks()
        rows=self.client.get(f"/api/v2/runs/{key}").json["stages"]
        train=next(s for s in rows if s["name"]=="train")
        self.assertEqual(train["state"],"failed")
        self.assertIsNone(next(s for s in rows if s["name"]=="evaluate")["job_id"])
        for _ in range(2):
            self.client.post(f"/api/v2/stages/{train['id']}/retry")
        self.run_ticks()
        with self.app.app_context():
            s=db.session.get(Stage,train["id"])
            self.assertEqual(len(s.attempts),2)
            self.assertNotEqual(s.job_id,train["job_id"])

    def test_tensorboard_event_file(self):
        from tensorboard.compat.proto import event_pb2,summary_pb2
        from tensorboard.summary.writer.event_file_writer import EventFileWriter
        with tempfile.TemporaryDirectory() as temp:
            writer=EventFileWriter(temp)
            for i,v in enumerate([.5,.125]):
                writer.add_event(event_pb2.Event(step=i,summary=summary_pb2.Summary(value=[summary_pb2.Summary.Value(tag="loss",simple_value=v)])))
            writer.close()
            raw=next(Path(temp).glob("events.*")).read_bytes()
        response=self.client.post("/api/v2/tensorboard",data={"file":(io.BytesIO(raw),"events.out.tfevents.test"),
             "project":"p","experiment":"from-tb","protocol":"p1"},headers=self.headers)
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(response.json["stages"][0]["results"]["series"]["loss"],[[0,.5],[1,.125]])

    def test_native_board_keeps_non_scalar_plugins_and_scopes(self):
        from tensorboard.compat.proto import event_pb2, summary_pb2, histogram_pb2
        from tensorboard.summary.writer.event_file_writer import EventFileWriter
        import base64
        pixel = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+X2ZkAAAAASUVORK5CYII=")
        values = [
            summary_pb2.Summary.Value(tag="samples", image=summary_pb2.Summary.Image(
                encoded_image_string=pixel, height=1, width=1, colorspace=1)),
            summary_pb2.Summary.Value(tag="weights", histo=histogram_pb2.HistogramProto(
                min=0,max=1,num=2,sum=1,sum_squares=1,bucket_limit=[0,1],bucket=[1,1]))]
        with tempfile.TemporaryDirectory() as tmp:
            writer=EventFileWriter(tmp)
            writer.add_event(event_pb2.Event(step=1,summary=summary_pb2.Summary(value=values)))
            writer.close()
            raw=next(Path(tmp).glob("events.*")).read_bytes()
        response=self.client.post("/api/v2/tensorboard",data={"file":(io.BytesIO(raw),"events.out.tfevents.test"),
             "project":"images","experiment":"native","protocol":"v1"},headers=self.headers)
        self.assertEqual(response.status_code,200,response.json)
        groups=self.client.get("/api/v2/groups").json
        group=next(g["tensorboard"] for g in groups if g["project"]=="images")
        self.assertEqual(self.client.get(group).status_code,200)
        run=group+"run-"+str(response.json["id"])+"/"
        plugins=self.client.get(run+"data/plugins_listing").json
        self.assertTrue(plugins["images"]["enabled"] and plugins["histograms"]["enabled"])
        self.assertEqual(next(Path(self.app.config["TENSORBOARD_ROOT"]).rglob("events.out.tfevents.import")).read_bytes(),raw)
        self.assertEqual(self.client.get(run+"data/runs").json,["native"])
        other=next(g["tensorboard"] for g in groups if g["project"]!="images")
        self.assertEqual(self.client.get(other+"run-"+str(response.json["id"])+"/").status_code,404)

    def test_standard_events_follow_appends_over_sftp(self):
        from contextlib import contextmanager
        from types import SimpleNamespace
        from tensorboard.compat.proto import event_pb2, summary_pb2
        from tensorboard.summary.writer.event_file_writer import EventFileWriter
        from tb_results import AttemptReader
        from ssh_manager import SSHManager

        source = Path(self.tmp.name)/"remote"/"worker"
        cache = Path(self.tmp.name)/"local"
        writer = EventFileWriter(str(source))
        self.addCleanup(writer.close)
        class SFTP:
            def get_channel(self): return SimpleNamespace(settimeout=lambda _: None)
            def lstat(self, path): return Path(path).lstat()
            def listdir_attr(self,path):
                return [SimpleNamespace(filename=f.name,st_mode=f.lstat().st_mode,st_size=f.lstat().st_size) for f in Path(path).iterdir()]
            def open(self,path,mode): return open(path,mode)
        @contextmanager
        def connection():
            yield SFTP()
        manager=SSHManager()
        reader=AttemptReader(cache)
        with patch.object(manager,"_get_client",return_value=SimpleNamespace(open_sftp=connection)):
            for step in (1,2):
                writer.add_event(event_pb2.Event(step=step,summary=summary_pb2.Summary(value=[
                    summary_pb2.Summary.Value(tag="lr",simple_value=step)])))
                writer.flush()
                result = reader.scan(manager,None,str(source.parent))
                self.assertEqual(len(result["series"]["worker/lr"]),step)
                self.assertEqual(result["metrics"]["worker/lr"],step)
            self.assertEqual(next(source.glob("events.*")).read_bytes(),next(cache.rglob("events.*")).read_bytes())

    def test_adopt_artifacts_and_only_fill_missing_evaluation(self):
        self.plan["matrix"]={"seed":[1]}
        self.plan["adopt"]=[{"variant":0,"stage":"train","server":"cedar-02","output_dir":"/workspace/archive/lr-0.09"}]
        self.plan["stages"]["evaluate"]["when"]="manual"
        response=self.client.post("/api/v2/runs",json=self.plan,headers=self.headers)
        self.assertEqual(response.status_code,201,response.json)
        stage=next(s for s in response.json["stages"] if s["name"]=="train")
        self.assertIsNone(stage["job_id"])
        self.assertEqual(stage["state"],"completed")
        self.assertEqual(len(stage["results"]["series"]["train/loss"]),60)

    def test_recover_unknown_launch_and_reject_repeated_start(self):
        self.plan["matrix"]={}
        self.plan["stages"]={"train":{"command":"gpuq-demo-train 3 {output_dir}","outputs":{"metrics":"train.json"},"result":"metrics"}}
        saved=self.client.post("/api/v2/runs",json=self.plan,headers=self.headers).json
        with patch("scheduler.ssh_manager.launch_screen_job",side_effect=TimeoutError("lost SSH reply")):
            self.run_ticks()
        stage=self.client.get("/api/v2/runs/"+str(saved["id"])).json["stages"][0]
        job=self.client.get(f"/api/jobs/{stage['job_id']}").json
        self.assertEqual(job["preparation_status"],"launching")
        self.assertEqual(self.client.post(f"/api/jobs/{job['id']}/start",json={}).status_code,409)
        self.assertEqual(len(stage["attempts"]),1)
        self.assertEqual(self.client.post(f"/api/jobs/{job['id']}/stop").status_code,200)

    def test_pool_preserves_whole_host_and_limits_reservation(self):
        from types import SimpleNamespace
        import datetime as dt
        from pool_policy import protect,rank
        now=dt.datetime.utcnow(); since=now-dt.timedelta(hours=1)
        def job(i,scope,count):
            return SimpleNamespace(id=i,placement_mode="auto",allowed_servers=json.dumps(scope),excluded_servers="",gpu_count=count,
              scheduled_after=None,launch_hold_s=0,cpu_only=False,created_at=since,priority=0,queue="p",preparation_status="ready",
              gpu_type="A100",min_gpu_memory_mb=0,require_contiguous=False)
        flex=job(1,["a","b"],1); gang=job(2,["a"],4)
        self.assertEqual(rank([flex,gang],{},now)[0],gang)
        hosts=[{"server":"a","status":"online","gpus":[{"name":"A100","gpu_index":i,"schedulable":i==1,"mem_total":81920} for i in range(4)]}]
        owners,res=protect([gang],hosts,now,{},lambda *_:True)
        self.assertEqual(owners,{"a":2})
        self.assertFalse(protect([gang],hosts,now+dt.timedelta(seconds=305),res,lambda *_:True)[0])

    def test_stale_process_session_is_not_owned(self):
        from gpu_attribution import attach_gpuq_attribution
        with self.app.app_context():
            job=Job.query.filter_by(screen_session="sandbox-resident").one()
            gpu={"gpu_index":0,"processes":[{"pid":9,"job_id":job.id,"session":"old-session"},{"pid":10,"job_id":job.id,"session":job.screen_session}]}
            attach_gpuq_attribution("atlas-01",[gpu])
            self.assertIsNone(gpu["processes"][0]["job_id"])
            self.assertEqual(gpu["processes"][1]["job_id"],job.id)

    def test_unauthorized_ssh_endpoint_denied_before_network(self):
        from types import SimpleNamespace
        from ssh_manager import SSHManager
        with patch.dict("os.environ",{"GPUQ_V2_SSH_HOSTS":"test-only:22"}),patch("paramiko.SSHClient") as connect:
            with self.assertRaisesRegex(RuntimeError,"outside"):
                SSHManager()._get_client(SimpleNamespace(host="production",port=22,jump_host=""))
            connect.assert_not_called()

    def test_v1_http_contract_preserved(self):
        baseline=json.loads(Path(__file__).with_name("v1-routes.json").read_text())
        implemented={method+" "+r.rule for r in self.app.url_map.iter_rules() for method in r.methods}
        self.assertFalse(set(baseline)-implemented)
