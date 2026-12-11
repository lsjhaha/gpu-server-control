import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from ssh_manager import SSHManager


class SSHConnectionLifecycle(unittest.TestCase):
    def setUp(self):
        self.manager = SSHManager()
        self.server = SimpleNamespace(name="gpu",host="gpu",port=22,username="u",auth_type="key",
                                      jump_host="",jump_port=22,jump_auth_type="key",jump_username="u")
        allowed = patch.dict(os.environ, GPUQ_V2_SSH_HOSTS="gpu:22,jump:22")
        allowed.start()
        self.addCleanup(allowed.stop)

    def test_failed_connections_clean_up_each_acquired_resource(self):
        self.server.jump_host="jump"
        for step in ("jump","channel","destination"):
            with self.subTest(step=step):
                jump,client,channel=Mock(),Mock(),Mock()
                connect=jump.get_transport.return_value.open_channel
                connect.return_value=channel
                {"jump":jump.connect,"channel":connect,"destination":client.connect}[step].side_effect=OSError("offline")
                with patch("ssh_manager.paramiko.SSHClient", side_effect=[jump,client]):
                    with self.assertRaises(OSError):
                        self.manager._get_client(self.server)
                jump.close.assert_called_once()
                if step=="destination":
                    client.close.assert_called_once()
                    channel.close.assert_called_once()
                self.assertFalse(self.manager._clients)

    def test_command_failure_closes_only_its_channel_and_never_replays(self):
        client,channel=Mock(),Mock()
        self.manager._clients["gpu"]=client
        client.get_transport.return_value.open_session.return_value=channel
        channel.exec_command.side_effect=EOFError("ack lost")
        with self.assertRaises(EOFError):
            self.manager.execute(self.server,"do-work")
        channel.exec_command.assert_called_once()
        channel.close.assert_called_once()
        self.assertIs(self.manager._clients["gpu"],client)
        client.close.assert_not_called()

    def test_replacing_dead_transport_releases_jump_and_leaves_replacement_alive(self):
        old,new=Mock(),Mock()
        old.get_transport.return_value.is_active.return_value=False
        self.manager._clients["gpu"]=old
        with patch.object(self.manager,"_create_client",return_value=new):
            self.assertIs(self.manager._get_client(self.server),new)
        old.close.assert_called_once()
        old._gpuq_jump_client.close.assert_called_once()
        self.manager.invalidate("gpu",expected=old)
        self.assertIs(self.manager._clients["gpu"],new)
        new.close.assert_not_called()

    def test_exit_status_waits_for_output_on_both_streams(self):
        channel=Mock()
        out=[b"first",b" second"];err=[b"warning"]
        channel.recv_ready.side_effect=lambda:bool(out)
        channel.recv_stderr_ready.side_effect=lambda:bool(err)
        channel.recv.side_effect=lambda size:out.pop(0)
        channel.recv_stderr.side_effect=lambda size:err.pop(0)
        channel.exit_status_ready.side_effect=lambda:not (out or err)
        channel.recv_exit_status.return_value=3
        channel.eof_received=True
        self.assertEqual(self.manager._read_command(channel,1),(3,"first second","warning"))
