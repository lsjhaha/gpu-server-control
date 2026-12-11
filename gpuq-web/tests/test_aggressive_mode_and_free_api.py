"""Unit tests for scheduler modes (normal/aggressive), direct lease handoff,
offline-server backoff, and the agent-facing /api/gpus/available endpoint & CLI."""

import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
for p in (str(BACKEND_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from flask import Flask
from models import Job, JobStatus, ResourceLease, Server, db
import api.settings as settings_api
from api.gpu import gpus_bp
from resources import ResourceInventory
from scheduler import MultiServerScheduler, admission_policy_from_settings
import gpuq_cli


def _make_test_app():
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["RESOURCE_POLL_INTERVAL"] = 15
    app.config["RESOURCE_STALE_AFTER"] = 45
    app.config["SCHEDULER_POLL_INTERVAL"] = 15
    app.config["SCHEDULER_IDLE_UTIL_THRESHOLD"] = 5
    app.config["SCHEDULER_IDLE_MEM_THRESHOLD_MB"] = 2000
    app.config["SCHEDULER_IDLE_STREAK_REQUIRED"] = 3
    db.init_app(app)
    app.register_blueprint(settings_api.bp)
    app.register_blueprint(settings_api.mode_bp)
    app.register_blueprint(gpus_bp)
    with app.app_context():
        db.create_all()
    return app


def _make_gpu(index: int, name: str = "NVIDIA A40", mem_used: int = 10, mem_total: int = 46068, util: int = 0, processes=None):
    return {
        "gpu_index": index,
        "name": name,
        "mem_used": mem_used,
        "mem_total": mem_total,
        "util": util,
        "processes": processes or [],
    }


class TestSchedulerModesAndFreeApi(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_settings_file = settings_api.SETTINGS_FILE
        settings_api.SETTINGS_FILE = Path(self._tmp.name) / "settings.json"
        self.app = _make_test_app()
        self.inventory = ResourceInventory(self.app)
        self.scheduler = MultiServerScheduler(self.app, socketio=None, inventory=self.inventory, conda_manager=None)
        self.inventory.set_on_available(self.scheduler.wake)
        self.app.extensions["resource_inventory"] = self.inventory
        self.app.extensions["scheduler"] = self.scheduler
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
        settings_api.SETTINGS_FILE = self._orig_settings_file
        self._tmp.cleanup()

    def _add_server(self, name: str, host: str = "127.0.0.1", schedule_enabled: bool = True) -> Server:
        with self.app.app_context():
            s = Server(name=name, host=host, username="u", schedule_enabled=schedule_enabled)
            db.session.add(s)
            db.session.commit()
            return db.session.get(Server, s.id)

    def test_scheduler_mode_api_switch_and_validation(self):
        resp = self.client.get("/api/scheduler/mode")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["mode"], "normal")
        self.assertEqual(data["effective_policy"]["resource_poll_interval_s"], 15)
        self.assertFalse(data["effective_policy"]["direct_lease_handoff"])

        resp = self.client.put("/api/scheduler/mode", json={"mode": "aggressive"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["mode"], "aggressive")
        self.assertEqual(data["effective_policy"]["resource_poll_interval_s"], 3)
        self.assertEqual(data["effective_policy"]["admission_idle_streak_required"], 2)
        self.assertTrue(data["effective_policy"]["direct_lease_handoff"])

        # Persists via /api/settings too
        resp = self.client.put("/api/settings", json={"scheduler_mode": "normal"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["scheduler_mode"], "normal")

        # Invalid mode returns 400
        bad = self.client.put("/api/scheduler/mode", json={"mode": "turbo"})
        self.assertEqual(bad.status_code, 400)
        missing = self.client.put("/api/scheduler/mode", json={})
        self.assertEqual(missing.status_code, 400)

    def test_inventory_offline_backoff_and_wakeup(self):
        s_online = self._add_server("gpu-a", "192.0.2.10")
        s_offline = self._add_server("gpu-b", "192.0.2.20")
        poll_counts = {s_online.id: 0, s_offline.id: 0}
        woke = []
        self.inventory.set_on_available(lambda: woke.append(1))

        def fake_poll_one(sid: int):
            poll_counts[sid] += 1
            if sid == s_online.id:
                return {
                    "server": "gpu-a",
                    "host": "192.0.2.10",
                    "schedule_enabled": True,
                    "labels": "",
                    "collected_at": dt.datetime.utcnow().isoformat(),
                    "status": "online",
                    "gpus": [_make_gpu(0)],
                    "error": "",
                }
            return {
                "server": "gpu-b",
                "host": "192.0.2.20",
                "schedule_enabled": True,
                "labels": "",
                "collected_at": dt.datetime.utcnow().isoformat(),
                "status": "offline",
                "gpus": [],
                "error": "Connection refused",
            }

        with patch.object(self.inventory, "_poll_one", side_effect=fake_poll_one):
            self.inventory.refresh_all()
            self.assertEqual(poll_counts[s_online.id], 1)
            self.assertEqual(poll_counts[s_offline.id], 1)
            self.assertGreaterEqual(len(woke), 1)

            # Second immediate refresh skips offline host due to 60s backoff
            self.inventory.refresh_all()
            self.assertEqual(poll_counts[s_online.id], 2)
            self.assertEqual(poll_counts[s_offline.id], 1)

            # Simulate backoff expiry
            self.inventory._offline_last_poll[s_offline.id] -= 65.0
            self.inventory.refresh_all()
            self.assertEqual(poll_counts[s_online.id], 3)
            self.assertEqual(poll_counts[s_offline.id], 2)

    def test_available_gpus_endpoint_and_filters(self):
        s1 = self._add_server("gpu-a", "192.0.2.10")
        s2 = self._add_server("gpu-b", "192.0.2.20")
        s3 = self._add_server("off1", "192.0.2.21")
        with self.app.app_context():
            j = Job(name="running-job", server_name="gpu-a", command="sleep 1", cwd="/tmp", status=JobStatus.RUNNING)
            db.session.add(j)
            db.session.commit()
            # Reserve GPU 0 on gpu-a
            db.session.add(ResourceLease(job_id=j.id, server_name="gpu-a", gpu_index=0))
            db.session.commit()

        def fake_poll_one(sid: int):
            now_iso = dt.datetime.utcnow().isoformat()
            if sid == s1.id:
                return {
                    "server": "gpu-a", "host": "192.0.2.10", "schedule_enabled": True, "labels": "",
                    "collected_at": now_iso, "status": "online", "error": "",
                    "gpus": [
                        _make_gpu(0, "NVIDIA A40", mem_used=10, mem_total=46068),  # reserved by lease
                        _make_gpu(1, "NVIDIA A40", mem_used=10, mem_total=46068),  # FREE
                        _make_gpu(2, "NVIDIA A40", mem_used=20000, mem_total=46068, util=80, processes=[{"pid": 123}]),  # busy_external
                    ],
                }
            if sid == s2.id:
                return {
                    "server": "gpu-b", "host": "192.0.2.20", "schedule_enabled": True, "labels": "",
                    "collected_at": now_iso, "status": "online", "error": "",
                    "gpus": [_make_gpu(0, "NVIDIA A100-SXM4-80GB", mem_used=10, mem_total=81920)],  # FREE
                }
            return {
                "server": "off1", "host": "192.0.2.21", "schedule_enabled": True, "labels": "",
                "collected_at": now_iso, "status": "offline", "error": "timeout", "gpus": [],
            }

        with patch.object(self.inventory, "_poll_one", side_effect=fake_poll_one):
            self.inventory.refresh_all()

        # Unfiltered: only gpu-a:1 and gpu-b:0
        resp = self.client.get("/api/gpus/available")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body["total_available_gpus"], 2)
        pairs = {(g["server"], g["gpu_index"]) for g in body["gpus"]}
        self.assertEqual(pairs, {("gpu-a", 1), ("gpu-b", 0)})
        self.assertEqual(body["by_type"]["NVIDIA A40"], 1)
        self.assertEqual(body["by_type"]["NVIDIA A100-SXM4-80GB"], 1)

        # Filter by gpu_type=A40
        resp = self.client.get("/api/gpus/available?gpu_type=A40")
        body = resp.get_json()
        self.assertEqual(body["total_available_gpus"], 1)
        self.assertEqual(body["gpus"][0]["server"], "gpu-a")
        self.assertEqual(body["gpus"][0]["gpu_index"], 1)

        # Filter by min_memory_mb=60000
        resp = self.client.get("/api/gpus/available?min_memory_mb=60000")
        body = resp.get_json()
        self.assertEqual(body["total_available_gpus"], 1)
        self.assertEqual(body["gpus"][0]["server"], "gpu-b")

        # Filter by server=off1 -> 0 available
        resp = self.client.get("/api/gpus/available?server=off1")
        body = resp.get_json()
        self.assertEqual(body["total_available_gpus"], 0)
        self.assertEqual(len(body["servers"]), 1)
        self.assertEqual(body["servers"][0]["status"], "offline")

    def test_direct_lease_handoff_in_aggressive_mode(self):
        self._add_server("gpu-a", "192.0.2.10")
        self.client.put("/api/scheduler/mode", json={"mode": "aggressive"})

        with self.app.app_context():
            server = Server.query.filter_by(name="gpu-a").first()
            job_a = Job(
                name="job-a", server_name="gpu-a", assigned_server="gpu-a",
                assigned_gpus="1,2", gpus="1,2", command="echo a", cwd="/tmp",
                status=JobStatus.COMPLETED,
            )
            job_b = Job(
                name="job-b", server_name="", placement_mode="auto", gpu_count=2, priority=10,
                allowed_servers=json.dumps(["gpu-a"]), command="echo b", cwd="/tmp",
                status=JobStatus.QUEUED,
            )
            db.session.add_all([job_a, job_b])
            db.session.commit()
            db.session.add_all([
                ResourceLease(job_id=job_a.id, server_name="gpu-a", gpu_index=1),
                ResourceLease(job_id=job_a.id, server_name="gpu-a", gpu_index=2),
            ])
            db.session.commit()
            job_a_id, job_b_id = job_a.id, job_b.id

            live_metrics = [_make_gpu(1), _make_gpu(2)]

            def fake_launch(srv, candidate, remote_cwd):
                candidate.status = JobStatus.RUNNING
                db.session.commit()

            policy = admission_policy_from_settings(self.app)
            with patch("scheduler.ssh_manager.get_gpu_metrics_with_processes", return_value=live_metrics), \
                 patch.object(self.scheduler, "_workspace_available", return_value=(True, "")), \
                 patch.object(self.scheduler, "_launch_job", side_effect=fake_launch):
                self.scheduler._direct_lease_handoff(server, job_a, [1, 2], policy)

            # Job B should now own leases on gpu-a:[1,2] and be RUNNING immediately
            db.session.expire_all()
            b_after = db.session.get(Job, job_b_id)
            self.assertEqual(b_after.status, JobStatus.RUNNING)
            self.assertEqual(b_after.assigned_server, "gpu-a")
            self.assertEqual(b_after.assigned_gpus, "1,2")
            leases = ResourceLease.query.filter_by(server_name="gpu-a").all()
            self.assertEqual({(l.job_id, l.gpu_index) for l in leases}, {(job_b_id, 1), (job_b_id, 2)})
            self.assertEqual(ResourceLease.query.filter_by(job_id=job_a_id).count(), 0)

    def test_direct_lease_handoff_skips_external_process_gpu(self):
        self._add_server("gpu-a", "192.0.2.10")
        self.client.put("/api/scheduler/mode", json={"mode": "aggressive"})

        with self.app.app_context():
            server = Server.query.filter_by(name="gpu-a").first()
            job_a = Job(
                name="job-a", server_name="gpu-a", assigned_server="gpu-a",
                assigned_gpus="1,2", gpus="1,2", command="echo a", cwd="/tmp",
                status=JobStatus.COMPLETED,
            )
            job_b = Job(
                name="job-b-2gpu", server_name="", placement_mode="auto", gpu_count=2, priority=10,
                allowed_servers=json.dumps(["gpu-a"]), command="echo b", cwd="/tmp",
                status=JobStatus.QUEUED,
            )
            db.session.add_all([job_a, job_b])
            db.session.commit()
            db.session.add_all([
                ResourceLease(job_id=job_a.id, server_name="gpu-a", gpu_index=1),
                ResourceLease(job_id=job_a.id, server_name="gpu-a", gpu_index=2),
            ])
            db.session.commit()
            job_b_id = job_b.id

            # External process already jumped onto GPU 1!
            live_metrics = [
                _make_gpu(1, mem_used=15000, util=50, processes=[{"pid": 9999}]),
                _make_gpu(2),
            ]
            policy = admission_policy_from_settings(self.app)
            with patch("scheduler.ssh_manager.get_gpu_metrics_with_processes", return_value=live_metrics), \
                 patch.object(self.scheduler, "_workspace_available", return_value=(True, "")), \
                 patch.object(self.scheduler, "_launch_job") as mock_launch:
                self.scheduler._direct_lease_handoff(server, job_a, [1, 2], policy)
                mock_launch.assert_not_called()

            db.session.expire_all()
            self.assertEqual(db.session.get(Job, job_b_id).status, JobStatus.QUEUED)
            # Finished job A leases are still released
            self.assertEqual(ResourceLease.query.count(), 0)

    def test_normal_mode_does_not_trigger_direct_handoff(self):
        self._add_server("gpu-a", "192.0.2.10")
        self.client.put("/api/scheduler/mode", json={"mode": "normal"})

        with self.app.app_context():
            server = Server.query.filter_by(name="gpu-a").first()
            job_a = Job(
                name="job-a", server_name="gpu-a", assigned_server="gpu-a",
                assigned_gpus="1", gpus="1", command="echo a", cwd="/tmp",
                status=JobStatus.RUNNING, screen_session="gpuq-job-a",
                log_path="/tmp/job-a.log",
            )
            db.session.add(job_a)
            db.session.commit()
            db.session.add(ResourceLease(job_id=job_a.id, server_name="gpu-a", gpu_index=1))
            db.session.commit()

            with patch("scheduler.ssh_manager.screen_exists", return_value=False), \
                 patch("scheduler.ssh_manager.read_remote_file", return_value="[gpuq-web] exit_code: 0\n"), \
                 patch.object(self.scheduler, "_direct_lease_handoff") as mock_handoff, \
                 patch.object(self.scheduler, "_notify"):
                self.scheduler._check_running_job(server, job_a)
                mock_handoff.assert_not_called()
            self.assertEqual(ResourceLease.query.count(), 0)

    def test_aggressive_mode_check_running_job_triggers_direct_handoff(self):
        self._add_server("gpu-a", "192.0.2.10")
        self.client.put("/api/scheduler/mode", json={"mode": "aggressive"})

        with self.app.app_context():
            server = Server.query.filter_by(name="gpu-a").first()
            job_a = Job(
                name="job-a", server_name="gpu-a", assigned_server="gpu-a",
                assigned_gpus="1", gpus="1", command="echo a", cwd="/tmp",
                status=JobStatus.RUNNING, screen_session="gpuq-job-a",
                log_path="/tmp/job-a.log",
            )
            db.session.add(job_a)
            db.session.commit()
            db.session.add(ResourceLease(job_id=job_a.id, server_name="gpu-a", gpu_index=1))
            db.session.commit()

            with patch("scheduler.ssh_manager.screen_exists", return_value=False), \
                 patch("scheduler.ssh_manager.read_remote_file", return_value="[gpuq-web] exit_code: 0\n"), \
                 patch.object(self.scheduler, "_direct_lease_handoff") as mock_handoff, \
                 patch.object(self.scheduler, "_notify"):
                self.scheduler._check_running_job(server, job_a)
                mock_handoff.assert_called_once()

    def test_scheduler_tick_skips_running_job_checks_on_offline_servers(self):
        s_on = self._add_server("gpu-a", "192.0.2.10")
        s_off = self._add_server("gpu-off", "192.0.2.20")
        with self.app.app_context():
            j_on = Job(name="on-job", server_name="gpu-a", command="sleep 1", cwd="/tmp", status=JobStatus.RUNNING, screen_session="s1")
            j_off = Job(name="off-job", server_name="gpu-off", command="sleep 1", cwd="/tmp", status=JobStatus.RUNNING, screen_session="s2")
            db.session.add_all([j_on, j_off])
            db.session.commit()

        def fake_poll_one(sid: int):
            now_iso = dt.datetime.utcnow().isoformat()
            if sid == s_on.id:
                return {"server": "gpu-a", "host": "192.0.2.10", "schedule_enabled": True, "labels": "", "collected_at": now_iso, "status": "online", "gpus": [], "error": ""}
            return {"server": "gpu-off", "host": "192.0.2.20", "schedule_enabled": True, "labels": "", "collected_at": now_iso, "status": "offline", "gpus": [], "error": "down"}

        with patch.object(self.inventory, "_poll_one", side_effect=fake_poll_one):
            self.inventory.refresh_all()

        checked = []
        with patch.object(self.scheduler, "_check_running_job", side_effect=lambda srv, job: checked.append(srv.name)):
            self.scheduler._tick()
        self.assertEqual(checked, ["gpu-a"])

    def test_cli_free_and_mode_commands(self):
        fake_free = {
            "scheduler_mode": "aggressive",
            "total_available_gpus": 1,
            "by_type": {"NVIDIA A40": 1},
            "gpus": [{
                "server": "gpu-a", "gpu_index": 3, "name": "NVIDIA A40",
                "available_memory_mb": 46050, "mem_total_mb": 46068, "util": 0, "idle_streak": 4,
            }],
        }
        fake_mode = {
            "mode": "aggressive",
            "effective_policy": {
                "resource_poll_interval_s": 3,
                "scheduler_poll_interval_s": 3,
                "admission_idle_streak_required": 2,
                "direct_lease_handoff": True,
                "offline_backoff_s": 60,
            },
        }
        mock_client = MagicMock()
        mock_client.get.side_effect = lambda path, params=None: fake_free if path == "/api/gpus/available" else fake_mode
        mock_client.put.return_value = fake_mode

        with patch.object(gpuq_cli, "Client", return_value=mock_client):
            buf = io.StringIO()
            with patch.object(sys, "argv", ["gpuq-web", "free", "--gpu-type", "A40"]), redirect_stdout(buf):
                gpuq_cli.main()
            out = buf.getvalue()
            self.assertIn("mode=aggressive total_available=1", out)
            self.assertIn("gpu-a:3 NVIDIA A40", out)

            buf2 = io.StringIO()
            with patch.object(sys, "argv", ["gpuq-web", "mode", "aggressive"]), redirect_stdout(buf2):
                gpuq_cli.main()
            self.assertIn("mode=aggressive poll=3s", buf2.getvalue())
            mock_client.put.assert_called_once_with("/api/scheduler/mode", {"mode": "aggressive"})


if __name__ == "__main__":
    unittest.main()
