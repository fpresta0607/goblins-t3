"""Once through a real SSH server, which this test starts for itself and only for this user.

It needs the programs of OpenSSH. SSHD can name the server when it lies in no usual place.
"""

import getpass
import json
import os
import shlex
import shutil
import socket
import subprocess
import unittest

from shared_world import World

SSHD = os.environ.get("SSHD") or shutil.which("sshd", path=f"{os.environ.get('PATH', '')}:/usr/sbin:/usr/local/sbin")


def is_open(port):
    with socket.socket() as one:
        return one.connect_ex(("127.0.0.1", port)) == 0


def free_port():
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        return one.getsockname()[1]


@unittest.skipIf(os.name == "nt" or not (SSHD and shutil.which("ssh-keygen")), "there is no SSH server here")
class SshServerTest(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.addCleanup(self.world.close)
        self.world.far_user.mkdir(parents=True)
        self.folder = self.world.folder / "ssh"
        self.folder.mkdir(mode=0o700)
        for name in ("host", "own", "other"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.folder / name)], check=True)
        # The home folder there is an empty one of this test.
        there = f'HOME={self.world.far_user}; export HOME; cd; exec sh -c \\"$SSH_ORIGINAL_COMMAND\\"'
        self.write("allowed", f'command="{there}" {self.read("own.pub")}')
        self.port, *self.asked = (free_port() for _ in range(3))
        self.write("server", f"Port {self.port}\nListenAddress 127.0.0.1\nHostKey {self.folder / 'host'}\n"
                             f"AuthorizedKeysFile {self.folder / 'allowed'}\nPidFile none\nUsePAM no\nStrictModes no\n"
                             "PasswordAuthentication no\nKbdInteractiveAuthentication no\n")
        self.write("known", f"[127.0.0.1]:{self.port} {self.read('host.pub')}")
        self.write_entry("own")
        with open(self.folder / "log", "wb") as log:
            server = subprocess.Popen([SSHD, "-D", "-e", "-f", str(self.folder / "server")], stderr=log)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        self.world.wait_for(lambda: is_open(self.port), seconds=10)
        self.world.constants["line.find_ssh"] = [shutil.which("ssh"), "-F", str(self.folder / "entry")]
        self.world.add_project("harbor")

    def read(self, name):
        return (self.folder / name).read_text(encoding="utf-8")

    def write(self, name, text):
        (self.folder / name).write_text(text, encoding="utf-8")

    def write_entry(self, key):
        """It asks for two ports, which must stay closed."""
        here, there = self.asked
        self.write("entry", f"Host laptop\n HostName 127.0.0.1\n Port {self.port}\n User {getpass.getuser()}\n"
                            f" IdentityFile {self.folder / key}\n IdentitiesOnly yes\n IdentityAgent none\n"
                            f" UserKnownHostsFile {self.folder / 'known'}\n"
                            f" LocalForward {here} localhost:22\n RemoteForward {there} localhost:22\n")

    def test_a_chat_there_works_through_it_and_no_port_opens(self):
        shown = self.world.step("link", "--machine", "laptop", "--ssh", "laptop", "--project", "harbor").stdout
        line, = (line for line in shown.splitlines() if line.endswith(" page --project harbor"))

        def read_there():
            return json.loads(subprocess.run(shlex.split(line.replace(" page ", " read ")), capture_output=True,
                                             encoding="utf-8", check=False,
                                             env=self.world.variables(HOME=str(self.world.far_user))).stdout)

        self.world.start()
        self.assertEqual("read", read_there()["state"])
        self.assertEqual([False, False], [is_open(port) for port in self.asked])
        self.world.kill()
        self.world.step("link", "--machine", "laptop", "--off")
        self.assertEqual([], list(self.world.far_user.iterdir()))

    def test_a_refused_sign_in_is_named_with_what_ssh_says(self):
        self.write_entry("other")
        result = self.world.step("link", "--machine", "laptop", "--ssh", "laptop", "--project", "harbor", is_checked=False)
        self.assertIn("laptop is not linked:", result.stderr)
        self.assertIn("Permission denied (publickey)", result.stderr)


if __name__ == "__main__":
    unittest.main()
