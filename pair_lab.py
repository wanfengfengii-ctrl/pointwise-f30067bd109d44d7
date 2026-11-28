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
            command.extend(("--empty", "--desk", role.upper()))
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
            if client.request("/").status not in (200, 303):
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
            root = desk.request("/")
            assert root.status == 303 and root.location == "/desk", root
            assert desk.request("/desk").status == 200
            assert desk.request(path).status == 404
        teacher = lab.start("teacher")
        reopened = teacher.request(path)
        assert reopened.status == 200 and reopened.body == page.body, reopened
        print(f"{path}: {grouped}")


def _links(html: str) -> dict[str, str]:
    return dict(re.findall(r'href="([^"]+)"[^>]*>([^<]*)', html))


def _download(client: Client, path: str) -> bytes:
    reply = client.request(path)
    assert reply.status == 200, (path, reply.status)
    return reply.body


def _grant_packet(teacher: Client, session: str, sheet: int, desk: str, grant_no: int) -> bytes:
    key = f"grant:{session}:{sheet}:{desk}:{grant_no}"
    return _download(teacher, "/contrast/download?" + urlencode({"key": key}))


def drill() -> None:
    """四格样例：先归还再拨、后收正文，全程乱序重投与冲突核验。"""
    with open_lab() as lab:
        teacher = lab.start("teacher")
        desk_a = lab.start("a")
        desk_b = lab.start("b")
        sheet_url = lab.seed_sheet(teacher)
        sheet = int(sheet_url.rsplit("/", 1)[-1])
        session = SESSION

        # 1. 启用对照讲评：总额 1 1 1 1，甲 1 1 0 1，乙 0 0 1 0。
        reply = teacher.request("/contrast/enable", {
            "session": session, "sheet": sheet,
            "total": "1 1 1 1", "a": "1 1 0 1", "b": "0 0 1 0",
        })
        assert reply.status == 303, reply
        page = teacher.request(f"/contrast?session={session}")
        assert page.status == 200 and "data-regrantable" in page.html, page
        grant_a = _grant_packet(teacher, session, sheet, "A", 1)
        grant_b_initial = _grant_packet(teacher, session, sheet, "B", 1)

        # 超总额初拨应 409 且原账保留。
        conflict = teacher.request("/contrast/enable", {
            "session": session, "sheet": sheet,
            "total": "1 1 1 1", "a": "1 1 1 1", "b": "1 0 0 0",
        })
        assert conflict.status == 409, conflict

        # 先只把甲件导入甲桌；甲件误交乙桌返回 409。
        assert desk_b.upload("/desk/import", grant_a).status == 409
        assert desk_a.upload("/desk/import", grant_a).status == 303
        # 原件重投幂等。
        assert desk_a.upload("/desk/import", grant_a).status == 303

        # 停止教师台，甲桌网页仍可录评：第 2、4 格对照评语。
        lab.stop("teacher")
        note_reply = desk_a.request("/desk/note", {
            "sheet": sheet, "request": "1", "left": "2", "right": "4",
            "body": "甲桌对照：两张的留白节奏",
        })
        assert note_reply.status == 303, note_reply
        # 同号改正文 → 409，且不新增评语。
        changed = desk_a.request("/desk/note", {
            "sheet": sheet, "request": "1", "left": "2", "right": "4",
            "body": "被改写的正文",
        })
        assert changed.status == 409, changed
        # 重投旧表单但换新办理号 → 额度不足 409（第 2、4 格已各用一份）。
        new_request = desk_a.request("/desk/note", {
            "sheet": sheet, "request": "2", "left": "2", "right": "4",
            "body": "甲桌对照：两张的留白节奏",
        })
        assert new_request.status == 409, new_request
        # 同号同参复领，返回原结果。
        replay = desk_a.request("/desk/note", {
            "sheet": sheet, "request": "1", "left": "2", "right": "4",
            "body": "甲桌对照：两张的留白节奏",
        })
        assert replay.status == 303 and replay.location == note_reply.location, replay
        note_a = _download(desk_a, "/desk/note?request=1")
        note_packet_a = _download(
            desk_a, "/desk/download?" + urlencode({"kind": "note", "request": 1}),
        )
        assert note_packet_a.startswith(b"{")

        # 甲桌结束初拨，归还件固定可复领。
        finish_reply = desk_a.request("/desk/finish", {"grant": "1"})
        assert finish_reply.status == 303, finish_reply
        finish_a = _download(desk_a, "/desk/download?" + urlencode({"kind": "finish", "grant": 1}))
        assert desk_a.request("/desk/finish", {"grant": "1"}).status == 303
        assert _download(
            desk_a, "/desk/download?" + urlencode({"kind": "finish", "grant": 1}),
        ) == finish_a
        # 结束后该拨余额不能再被首次提交消费。
        after_finish = desk_a.request("/desk/note", {
            "sheet": sheet, "request": "3", "left": "1", "right": "2", "body": "不应办成",
        })
        assert after_finish.status == 409, after_finish

        # 重开甲桌，按原号取回原评语。
        lab.stop("a")
        desk_a = lab.start("a")
        reopened_note = desk_a.request("/desk/note?request=1")
        assert reopened_note.status == 200 and "甲桌对照" in reopened_note.html, reopened_note

        # 2. 重开教师台，只送达甲的结束件（评语先压着）。
        teacher = lab.start("teacher")
        assert teacher.upload("/contrast/import", finish_a).status == 303
        # 结束件乱序重投不重复释放。
        assert teacher.upload("/contrast/import", finish_a).status == 303
        contrast_page = teacher.request(f"/contrast?session={session}").html
        assert "data-regrantable" in contrast_page
        # 第 4 格已被甲用掉一份，再拨第 4 格 → 409。
        bad_regrant = teacher.request("/contrast/regrant", {
            "session": session, "sheet": sheet, "amounts": "0 0 0 1",
        })
        assert bad_regrant.status == 409, bad_regrant
        # 拒绝的办理不占再拨机会：第 1 格再拨成功。
        good_regrant = teacher.request("/contrast/regrant", {
            "session": session, "sheet": sheet, "amounts": "1 0 0 0",
        })
        assert good_regrant.status == 303, good_regrant
        grant_b_regrant = _grant_packet(teacher, session, sheet, "B", 2)
        # 第二次再拨被拒（每拨只可再拨一次）。
        second_regrant = teacher.request("/contrast/regrant", {
            "session": session, "sheet": sheet, "amounts": "1 0 0 0",
        })
        assert second_regrant.status == 409, second_regrant

        # 乙先导入再拨件，再导入初拨件（乱序到达）。
        assert desk_b.upload("/desk/import", grant_b_regrant).status == 303
        assert desk_b.upload("/desk/import", grant_b_initial).status == 303

        # 3. 乙先尝试第 3、4 格：再拨件不含第 3 格、初拨不含第 4 格 → 409，第 3 格余量仍一份。
        impossible = desk_b.request("/desk/note", {
            "sheet": sheet, "request": "1", "left": "3", "right": "4", "body": "不应办成",
        })
        assert impossible.status == 409, impossible
        desk_page = desk_b.request("/desk").html
        assert re.search(r"data-desk-remaining[^>]*>1:1 2:0 3:1 4:0", desk_page), desk_page

        # 继而录第 1、3 格，恰好用掉再拨的第 1 格与初拨的第 3 格。
        b_note = desk_b.request("/desk/note", {
            "sheet": sheet, "request": "1", "left": "1", "right": "3",
            "body": "乙桌对照：前景与中景",
        })
        assert b_note.status == 303, b_note
        note_packet_b = _download(
            desk_b, "/desk/download?" + urlencode({"kind": "note", "request": 1}),
        )
        desk_page = desk_b.request("/desk").html
        assert re.search(r"data-desk-remaining[^>]*>1:0 2:0 3:0 4:0", desk_page), desk_page
        # 乙结束两拨。
        assert desk_b.request("/desk/finish", {"grant": "1"}).status == 303
        assert desk_b.request("/desk/finish", {"grant": "2"}).status == 303
        finish_b_initial = _download(
            desk_b, "/desk/download?" + urlencode({"kind": "finish", "grant": 1}),
        )
        finish_b_regrant = _download(
            desk_b, "/desk/download?" + urlencode({"kind": "finish", "grant": 2}),
        )

        # 可先交回乙初拨结束件，再交乙正文，再交乙再拨结束件。
        assert teacher.upload("/contrast/import", finish_b_initial).status == 303
        assert teacher.upload("/contrast/import", note_packet_b).status == 303
        assert teacher.upload("/contrast/import", finish_b_regrant).status == 303

        # 甲正文未到时收课：不产生册，能看到第 2、4 格各欠一份。
        blocked = teacher.request("/closeout", {"session": session})
        assert blocked.status == 409, blocked
        deficits = re.findall(r"data-deficit>第 ([0-9]+) 格仍欠 ([0-9]+) 份正文", blocked.html)
        assert deficits == [("2", "1"), ("4", "1")], deficits
        assert teacher.request("/book/1").status == 404

        # 4. 送甲正文，并重投已接纳的正文及归还原件。
        assert teacher.upload("/contrast/import", note_packet_a).status == 303
        assert teacher.upload("/contrast/import", note_packet_b).status == 303
        assert teacher.upload("/contrast/import", finish_a).status == 303
        # 同号改参的伪造件返回 409。
        tampered = note_packet_a.replace(
            "甲桌对照：两张的留白节奏".encode("utf-8"),
            "甲桌对照：被篡改".encode("utf-8"),
        )
        assert teacher.upload("/contrast/import", tampered).status in (400, 409)

        # 收课恰有两条对照评语，出处回到原页 2→P2、4→P4 与 1→P1、3→P3。
        closed = teacher.request("/closeout", {"session": session})
        assert closed.status == 303, closed
        book_url = closed.location
        book = teacher.request(book_url)
        assert book.status == 200
        entries = re.findall(
            r"data-contrast-note>([AB]) 桌办理号 ([0-9]+) · 签页 ([0-9]+) · "
            r"第 ([0-9]+) 格（原片 (P[0-9]+)）与第 ([0-9]+) 格（原片 (P[0-9]+)）",
            book.html,
        )
        assert entries == [
            ("A", "1", str(sheet), "2", "P2", "4", "P4"),
            ("B", "1", str(sheet), "1", "P1", "3", "P3"),
        ], entries

        # 重排活动照片后，固定页与册中的原片出处不变。
        with closing(connect_database(lab.db_path("teacher"))) as db:
            from lesson.groups import list_groups
            ids = {group.title: group.id for group in list_groups(db, session)}
        left_group = ids["左栏"]
        teacher.request("/order", {
            "session": session, "group": left_group, "order": "2 1",
        })
        assert teacher.request(sheet_url).status == 200
        reopened_book = teacher.request(book_url)
        assert reopened_book.status == 200
        assert entries == re.findall(
            r"data-contrast-note>([AB]) 桌办理号 ([0-9]+) · 签页 ([0-9]+) · "
            r"第 ([0-9]+) 格（原片 (P[0-9]+)）与第 ([0-9]+) 格（原片 (P[0-9]+)）",
            reopened_book.html,
        )

        # 重开教师台，按原号取回同一册。
        lab.stop("teacher")
        teacher = lab.start("teacher")
        again = teacher.request(book_url)
        assert again.status == 200 and again.body == reopened_book.body
        assert teacher.request("/closeout", {"session": session}).location == book_url

        print("DRILL 四格演练完成：")
        print(f"  签页 {sheet} 总额 1 1 1 1；甲初拨 1 1 0 1，乙初拨 0 0 1 0")
        print("  甲归还后可再拨量 第1格=1（第2、4格已用占额），再拨 1 0 0 0 给乙")
        print("  欠件差额：第2格1份、第4格1份（甲正文送达前）")
        print(f"  讲评册 {book_url.rsplit('/', 1)[-1]} 两条对照评语：2→P2、4→P4 与 1→P1、3→P3")


def main(argv=None):
    parser = argparse.ArgumentParser(description="四格签页样例与本机工作台入口")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--host", choices=[HOST], required=True)
    serve.add_argument("--port", type=int, required=True)
    commands.add_parser("smoke")
    commands.add_parser("drill")
    args = parser.parse_args(argv)
    if args.command == "serve":
        run_workbench(["serve", "--port", str(args.port)])
    elif args.command == "drill":
        drill()
    else:
        smoke()


if __name__ == "__main__":
    main()
