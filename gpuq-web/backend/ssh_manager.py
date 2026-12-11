"""SSH connection manager for multi-server GPU operations."""

import base64
import os
import re
import shlex
import posixpath
import stat
from contextlib import ExitStack, suppress
import threading
import time
from typing import Any

import paramiko


class SSHManager:
    """Thread-safe SSH connection pool for multiple servers."""

    def __init__(self):
        self._connect_locks: dict[str, threading.Lock] = {}
        self._clients: dict[str, paramiko.SSHClient] = {}
        self._lock = threading.Lock()

    def _get_client(self, server) -> paramiko.SSHClient:
        allowed={s.strip() for s in os.getenv("GPUQ_V2_SSH_HOSTS","").split(",") if s.strip()}
        endpoints={f"{server.host}:{server.port or 22}"}
        if server.jump_host:
            endpoints.add(f"{server.jump_host}:{server.jump_port or 22}")
        if not endpoints.issubset(allowed):
            raise RuntimeError("SSH endpoint outside GPUQ_V2_SSH_HOSTS")
        key = server.name
        with self._lock:
            lock = self._connect_locks.setdefault(key, threading.Lock())
        with lock:
            with self._lock:
                client = self._clients.get(key)
            if client and self._is_alive(client):
                return client
            if client is not None:
                with self._lock:
                    self._clients.pop(key, None)
                self._close_client(client)
            client = self._create_client(server)
            with self._lock:
                self._clients[key] = client
            return client

    def _create_client(self, server) -> paramiko.SSHClient:
        with ExitStack() as cleanup:
            sock = None
            if getattr(server, "jump_host", ""):
                jump = paramiko.SSHClient()
                cleanup.callback(jump.close)
                jump.load_system_host_keys()
                jump_kwargs = {
                    "hostname": server.jump_host,
                    "port": server.jump_port or 22,
                    "username": server.jump_username or server.username,
                    "timeout": 10,
                }
                if server.jump_auth_type == "password" and server.jump_password_enc:
                    jump_kwargs["password"] = base64.b64decode(server.jump_password_enc).decode()
                else:
                    jump_kwargs["look_for_keys"] = True
                jump.connect(**jump_kwargs)
                transport = jump.get_transport()
                if transport is None:
                    raise RuntimeError(f"Jump host transport unavailable for {server.name}")
                sock = transport.open_channel("direct-tcpip", (server.host, server.port or 22), ("127.0.0.1", 0), timeout=10)
                cleanup.callback(sock.close)

            client = paramiko.SSHClient()
            cleanup.callback(client.close)
            client.load_system_host_keys()
            kwargs = {
                "hostname": server.host,
                "port": server.port or 22,
                "username": server.username,
                "timeout": 10,
            }
            if sock is not None:
                kwargs["sock"] = sock
            if server.auth_type == "password" and server.password_enc:
                kwargs["password"] = base64.b64decode(server.password_enc).decode()
            else:
                kwargs["look_for_keys"] = True
            client.connect(**kwargs)
            if sock is not None:
                client._gpuq_jump_client = jump
            cleanup.pop_all()
        return client

    @staticmethod
    def _is_alive(client: paramiko.SSHClient) -> bool:
        transport = client.get_transport()
        return transport is not None and transport.is_active()

    @staticmethod
    def _close_client(client):
        with suppress(Exception):
            client.close()
        jump = getattr(client, "_gpuq_jump_client", None)
        if jump is not None:
            with suppress(Exception):
                jump.close()

    def invalidate(self, name, expected=None):
        with self._lock:
            lock = self._connect_locks.setdefault(name, threading.Lock())
        with lock:
            with self._lock:
                client = self._clients.get(name)
                if client is None or (expected is not None and expected is not client):
                    return
                del self._clients[name]
            self._close_client(client)

    def execute(self, server, command: str, timeout: int = 30) -> tuple[int, str, str]:
        # Only retry opening a session. After exec_command the remote side may
        # have started the operation even when its acknowledgement was lost.
        for attempt in range(2):
            client = self._get_client(server)
            transport = client.get_transport()
            try:
                if transport is None:
                    raise EOFError("SSH transport closed")
                channel = transport.open_session(timeout=timeout)
                break
            except (paramiko.SSHException, EOFError, OSError):
                if not self._is_alive(client):
                    self.invalidate(server.name, expected=client)
                if attempt:
                    raise
        try:
            channel.settimeout(timeout)
            channel.exec_command(command)
            channel.shutdown_write()
            return self._read_command(channel, timeout)
        finally:
            try:
                channel.close()
            finally:
                if not self._is_alive(client):
                    self.invalidate(server.name, expected=client)

    @staticmethod
    def _read_command(channel, timeout):
        # SSH flow control applies to both streams. Waiting for the exit status
        # before reading can stall a process whose output exceeds the window.
        stdout, stderr = bytearray(), bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            received = False
            if channel.recv_ready():
                stdout.extend(channel.recv(65536))
                received = True
            if channel.recv_stderr_ready():
                stderr.extend(channel.recv_stderr(65536))
                received = True
            if (channel.eof_received or channel.closed) and channel.exit_status_ready():
                if not channel.recv_ready() and not channel.recv_stderr_ready():
                    return (channel.recv_exit_status(), stdout.decode(errors="replace"),
                            stderr.decode(errors="replace"))
            if not received:
                time.sleep(0.025)
        raise TimeoutError(f"SSH command timed out after {timeout}s")

    def tensorboard_directory(self, server, path, cache):
        """Mirror append-only event files for one attempt. Never follow symlinks."""
        reset = False
        seen = set()
        with self._get_client(server).open_sftp() as sftp:
            sftp.get_channel().settimeout(15)
            def visit(remote, local):
                nonlocal reset
                for item in sftp.listdir_attr(remote):
                    name = item.filename
                    if name in (".", "..") or "/" in name:
                        continue
                    source, target = posixpath.join(remote, name), local / name
                    if stat.S_ISDIR(item.st_mode):
                        visit(source, target)
                    elif stat.S_ISREG(item.st_mode) and name.startswith("events.out.tfevents."):
                        seen.add(target)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        offset = target.stat().st_size if target.exists() else 0
                        if item.st_size < offset:
                            target.unlink()
                            offset, reset = 0, True
                        if item.st_size == offset:
                            continue
                        with sftp.open(source, "rb") as src, target.open("ab") as dst:
                            src.seek(offset)
                            remaining = item.st_size - offset
                            while remaining:
                                chunk = src.read(min(remaining, 256 * 1024))
                                if not chunk:
                                    raise OSError("TensorBoard event file changed during transfer")
                                dst.write(chunk)
                                remaining -= len(chunk)
            try:
                mode = sftp.lstat(path).st_mode
            except FileNotFoundError:
                mode = 0
            if stat.S_ISDIR(mode):
                visit(path, cache)
        for old in cache.rglob("events.out.tfevents.*"):
            if old.is_file() and old not in seen:
                old.unlink()
                reset = True
        return cache, reset

    def test_connection(self, server) -> tuple[bool, str]:
        """Test SSH connection to server."""
        try:
            code, out, err = self.execute(server, "echo ok", timeout=10)
            if code == 0 and "ok" in out:
                return True, "Connection successful"
            return False, err or out
        except Exception as e:
            return False, str(e)

    def get_gpu_metrics(self, server) -> list[dict[str, Any]]:
        """Get GPU metrics via nvidia-smi."""
        cmd = "nvidia-smi --query-gpu=index,name,utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits"
        code, out, err = self.execute(server, cmd, timeout=15)
        if code != 0:
            raise RuntimeError(f"nvidia-smi failed on {server.name}: {err}")
        metrics = []
        for line in out.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) != 5:
                continue
            metrics.append({
                "gpu_index": int(parts[0]),
                "name": parts[1],
                "util": int(parts[2]),
                "mem_used": int(parts[3]),
                "mem_total": int(parts[4]),
            })
        return metrics

    def get_gpu_processes(self, server) -> dict[int, list[dict[str, Any]]]:
        """Get real GPU processes and best-effort gpuq job attribution.

        nvidia-smi reports the real compute PIDs on each GPU, while gpuq job
        IDs usually appear higher in the process tree through the screen
        session name or wrapper script path. We join both views here so the UI
        can show "what is actually on this card" without requiring training
        code changes.
        """
        cmd = r"""
set +e
echo __GPU_UUIDS__
nvidia-smi --query-gpu=index,uuid --format=csv,noheader,nounits 2>/dev/null
echo __GPU_PROCS__
nvidia-smi --query-compute-apps=gpu_uuid,pid,process_name,used_memory --format=csv,noheader,nounits 2>/dev/null
echo __PS__
ps -eo pid=,ppid=,user=,etime=,args= -ww 2>/dev/null
"""
        code, out, err = self.execute(server, cmd, timeout=20)
        if code != 0 and not out:
            raise RuntimeError(f"GPU process query failed on {server.name}: {err}")

        section = None
        uuid_to_index: dict[str, int] = {}
        raw_procs: list[dict[str, Any]] = []
        ps_map: dict[int, dict[str, Any]] = {}

        for raw_line in out.splitlines():
            line = raw_line.rstrip()
            if line == "__GPU_UUIDS__":
                section = "uuid"
                continue
            if line == "__GPU_PROCS__":
                section = "procs"
                continue
            if line == "__PS__":
                section = "ps"
                continue
            if not line.strip():
                continue

            if section == "uuid":
                parts = [p.strip() for p in line.split(",", 1)]
                if len(parts) == 2 and parts[0].isdigit():
                    uuid_to_index[parts[1]] = int(parts[0])
            elif section == "procs":
                parts = [p.strip() for p in line.split(",", 3)]
                if len(parts) == 4 and parts[1].isdigit():
                    mem_raw = parts[3].replace("MiB", "").strip()
                    raw_procs.append({
                        "gpu_uuid": parts[0],
                        "pid": int(parts[1]),
                        "process_name": parts[2],
                        "used_memory": int(mem_raw) if mem_raw.isdigit() else None,
                    })
            elif section == "ps":
                parts = line.strip().split(None, 4)
                if len(parts) >= 5 and parts[0].isdigit() and parts[1].isdigit():
                    ps_map[int(parts[0])] = {
                        "pid": int(parts[0]),
                        "ppid": int(parts[1]),
                        "user": parts[2],
                        "etime": parts[3],
                        "cmd": parts[4],
                    }

        by_gpu: dict[int, list[dict[str, Any]]] = {}
        for proc in raw_procs:
            gpu_index = uuid_to_index.get(proc["gpu_uuid"])
            if gpu_index is None:
                continue
            pid = proc["pid"]
            ps_info = ps_map.get(pid, {})
            seen = set()
            cursor = pid
            job_id = None
            session = ""
            for _ in range(16):
                if cursor in seen or cursor not in ps_map:
                    break
                seen.add(cursor)
                item = ps_map[cursor]
                cmd_text = item.get("cmd", "")
                # Trust a named screen ancestor or the executed wrapper path.
                # Dataset paths and ordinary command arguments may contain job names.
                screen = re.match(r"^(?:\S*/)?screen\s+-dmS\s+(\S+)", cmd_text, re.I)
                wrapper = re.match(r"^(?:\S*/)?(?:ba)?sh\s+/tmp/gpuq-job-(\S+)\.sh(?:\s|$)", cmd_text)
                ancestor = screen or wrapper
                if ancestor and job_id is None:
                    candidate = ancestor.group(1)
                    match = re.fullmatch(r"gpuqv2-(\d+)-[0-9a-f]{12}|gpuq-(\d+)-[^\s/]+", candidate)
                    if match:
                        job_id = int(match.group(1) or match.group(2))
                        session = candidate
                cursor = item.get("ppid", 0)

            cmd_text = ps_info.get("cmd") or proc.get("process_name") or ""
            if len(cmd_text) > 180:
                cmd_text = cmd_text[:177] + "..."
            by_gpu.setdefault(gpu_index, []).append({
                "pid": pid,
                "ppid": ps_info.get("ppid"),
                "user": ps_info.get("user", ""),
                "etime": ps_info.get("etime", ""),
                "cmd": cmd_text,
                "process_name": proc.get("process_name", ""),
                "used_memory": proc.get("used_memory"),
                "job_id": job_id,
                "session": session,
            })

        return by_gpu

    def get_gpu_metrics_with_processes(self, server) -> list[dict[str, Any]]:
        """Get GPU metrics with attached process lists."""
        metrics = self.get_gpu_metrics(server)
        try:
            process_map = self.get_gpu_processes(server)
        except Exception as e:
            process_map = {}
            for metric in metrics:
                metric["process_error"] = str(e)
        for metric in metrics:
            metric["processes"] = process_map.get(metric["gpu_index"], [])
        return metrics

    def get_screen_sessions(self, server) -> list[str]:
        """List screen sessions on remote server."""
        code, out, err = self.execute(server, "LC_ALL=C screen -ls", timeout=10)
        if code != 0 and not (code == 1 and "No Sockets found" in out + err):
            raise RuntimeError(f"Unable to list remote screen sessions (exit {code})")
        sessions = []
        for line in out.splitlines():
            m = re.search(r"\s+\d+\.([^\s]+)\s+\(", line)
            if m:
                sessions.append(m.group(1))
        return sessions

    def screen_exists(self, server, session_name: str) -> bool:
        return session_name in self.get_screen_sessions(server)

    def launch_screen_job(self, server, session_name: str, script_content: str, log_path: str) -> bool:
        """Launch a job in a detached screen session on remote server."""
        # Prepare the durable log before screen opens its redirection.  A
        # failed preparation must fail the launch explicitly; silently
        # falling back to /tmp would recreate the reboot/data-loss bug.
        log_dir = log_path.rsplit("/", 1)[0] if "/" in log_path else "."
        prep_code, _, prep_err = self.execute(
            server,
            f"mkdir -p -- {shlex.quote(log_dir)} && touch -- {shlex.quote(log_path)}",
            timeout=15,
        )
        if prep_code != 0:
            print(f"[launch_screen_job] durable log preparation failed: {prep_err!r}", flush=True)
            return False

        # Write script to remote
        script_remote = f"/tmp/gpuq-job-{session_name}.sh"
        with self._get_client(server).open_sftp() as sftp:
            with sftp.file(script_remote, "w") as f:
                f.write(script_content)
        self.execute(server, f"chmod +x {script_remote}", timeout=5)

        # Launch in screen. The screen process daemonizes itself (-dmS),
        # so it survives SSH channel close. Redirect stdin/stdout/stderr
        # to prevent the SSH channel from hanging on screen output.
        command_line=f"{shlex.quote(script_remote)} >> {shlex.quote(log_path)} 2>&1"
        # A transport reconnect may repeat an SSH command whose reply was lost.
        marker=shlex.quote(log_path + ".launch")
        cmd=(f"if mkdir -- {marker} 2>/dev/null; then screen -dmS {shlex.quote(session_name)} "
             f"bash -c {shlex.quote(command_line)} </dev/null >/dev/null 2>&1; fi")
        code, _, err = self.execute(server, cmd, timeout=10)
        print(f"[launch_screen_job] screen cmd exit={code} err={err!r}", flush=True)

        # Check if screen session started or if the command already completed.
        # Fast-finishing commands exit before screen check, so we also
        # accept "log file has gpuq-web output" as success.
        time.sleep(1.5)
        if self.screen_exists(server, session_name):
            return True
        try:
            log_content = self.read_remote_file(server, log_path, tail=10)
            if "[gpuq-web]" in log_content:
                return True
        except Exception:
            pass
        time.sleep(1)
        if self.screen_exists(server, session_name):
            return True
        try:
            log_content = self.read_remote_file(server, log_path, tail=10)
            if "[gpuq-web]" in log_content:
                return True
        except Exception:
            pass
        return False

    def kill_screen(self, server, session_name: str):
        self.execute(server, f"screen -S {session_name} -X quit", timeout=10)

    def read_remote_file(self, server, path: str, tail: int = 0) -> str:
        """Read file content from remote server."""
        cmd = f"tail -n {int(tail)} -- {shlex.quote(path)}" if tail > 0 else f"cat -- {shlex.quote(path)}"
        code, out, err = self.execute(server, cmd, timeout=15)
        if code != 0:
            return f"[Error reading {path}: {err}]"
        return out

    def close_all(self):
        with self._lock:
            for client in self._clients.values():
                self._close_client(client)
            self._clients.clear()


from config import MODE
if MODE == "sandbox":
    from sandbox import SandboxTransport
    ssh_manager = SandboxTransport()
else:
    ssh_manager = SSHManager()
