import argparse
import re
import select
import subprocess
import sys
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from uuid import uuid4

from lesson.groups import list_groups
from press.sheets import read_sheet
from tests import PaperForms, Reply, choices
from workbench.runtime import connect_database, main as run_workbench

HOST = "127.0.0.1"
ROOT = Path(__file__).resolve().parent
SESSION = "weekend"
SAMPLE_GROUPS = (("左栏", "P1\nP2"), ("中栏", "P3"), ("右栏", "P4"))


class Client:
    def __init__(self, port):
        self.port = port

    def _send(self, method, path, body=None, content_type=None):
        headers = {} if content_type is None else {"Content-Type": content_type}
        with closing(HTTPConnection(HOST, self.port, timeout=5)) as connection:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return Reply(response.status, dict(response.getheaders()), response.read())

    def request(self, path, fields=None):
        if fields is None:
            return self._send("GET", path)
        return self._send("POST", path, urlencode(fields).encode("ascii"), "application/x-www-form-urlencoded")

    def upload(self, path, packet):
        boundary = uuid4().hex
        prefix = (
            f"--{boundary}\r\n"
            "Content-Disposition: form-data; name=\"packet\"; filename=\"packet.bin\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("ascii")
        suffix = f"\r\n--{boundary}--\r\n".encode("ascii")
        return self._send("POST", path, prefix + packet + suffix, f"multipart/form-data; boundary={boundary}")


class Lab:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.children = {}

    def db_path(self, role):
        if role not in ("teacher", "a", "b"):
            raise ValueError(f"Unknown lab role: {role}")
        return self.directory / f"{role}.sqlite3"

    def start(self, role, *options):
        if role in self.children:
            raise ValueError(f"Already running: {role}")
        command = [sys.executable, "-B", "-m", "workbench.runtime", "serve",
                   "--db", str(self.db_path(role)), "--port", "0"]
        if role != "teacher":
            command.append("--empty")
        child = subprocess.Popen([*command, *options], cwd=ROOT, stdout=subprocess.PIPE, text=True)
        self.children[role] = child
        try:
            if not select.select([child.stdout], [], [], 8)[0]:
                raise RuntimeError(f"Startup timed out: {role}")
            line = child.stdout.readline().strip()
            address = re.fullmatch(r"http://127\.0\.0\.1:([0-9]+)/", line)
            if address is None:
                raise RuntimeError(f"Cannot start {role}: {line!r}")
            client = Client(int(address[1]))
            if client.request("/").status != 200:
                raise RuntimeError(f"Cannot open homepage: {role}")
            return client
        except BaseException:
            self.stop(role)
            raise

    def stop(self, role):
        child = self.children.pop(role)
        try:
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=4)
        finally:
            child.stdout.close()

    def seed_sheet(self, teacher):
        for title, references in SAMPLE_GROUPS:
            reply = teacher.request("/groups", {"session": SESSION, "title": title, "references": references})
            assert reply.status == 303, reply
        with closing(connect_database(self.db_path("teacher"))) as db:
            ids = {group.title: group.id for group in list_groups(db, SESSION)}
        groups = tuple(ids[title] for title, _ in SAMPLE_GROUPS)
        query = urlencode([("session", SESSION), *(("group", group) for group in groups)])
        preview = teacher.request("/preview?" + query)
        assert preview.status == 200, preview
        chosen = tuple((group, "1") for group in groups)
        action = next(form for form in PaperForms(preview.html).actions if choices(form) == chosen)
        reply = teacher.request("/sign", action)
        assert reply.status == 303, reply
        return reply.location


@contextmanager
def open_lab():
    with TemporaryDirectory(prefix="contrast-review-") as directory:
        lab = Lab(directory)
        try:
            yield lab
        finally:
            for role in tuple(reversed(lab.children)):
                lab.stop(role)


def smoke():
    with open_lab() as lab:
        teacher = lab.start("teacher")
        desks = (lab.start("a"), lab.start("b"))
        path = lab.seed_sheet(teacher)
        page = teacher.request(path)
        assert page.status == 200, page
        with closing(connect_database(lab.db_path("teacher"))) as db:
            sheet = read_sheet(db, int(path.rsplit("/", 1)[-1]))
        grouped = [[(photo.position, photo.reference) for photo in group.photos] for group in sheet.groups]
        assert grouped == [[(1, "P1"), (2, "P2")], [(3, "P3")], [(4, "P4")]], grouped
        for position in range(1, 5):
            image = teacher.request(f"{path}/photo/{position}")
            assert image.status == 200 and image.body.startswith(b"\x89PNG\r\n\x1a\n"), position
        lab.stop("teacher")
        for desk in desks:
            assert desk.request("/").status == 200
            assert desk.request(path).status == 404
        teacher = lab.start("teacher")
        reopened = teacher.request(path)
        assert reopened.status == 200 and reopened.body == page.body, reopened
        print(f"{path}: {grouped}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="四格签页样例与本机工作台入口")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--host", choices=[HOST], required=True)
    serve.add_argument("--port", type=int, required=True)
    commands.add_parser("smoke")
    args = parser.parse_args(argv)
    if args.command == "serve":
        run_workbench(["serve", "--port", str(args.port)])
    else:
        smoke()


if __name__ == "__main__":
    main()
