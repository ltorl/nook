import os
import subprocess
import tarfile
import time
import zipfile

import pytest

from nook import files, sorting
from nook.icons import icon_for


def entry(path):
    return files.Entry(path.name, path, path.is_dir(), path.is_symlink())


def test_folders_come_first_and_hidden_files_can_be_left_out(tmp_path):
    for name in ("b.txt", "A.txt", ".hidden"):
        (tmp_path / name).touch()
    (tmp_path / "zoo").mkdir()
    assert [e.name for e in files.list_dir(tmp_path)] == ["zoo", ".hidden", "A.txt", "b.txt"]
    assert [e.name for e in files.list_dir(tmp_path, False)] == ["zoo", "A.txt", "b.txt"]


def test_rename_never_overwrites(tmp_path):
    (tmp_path / "a").write_text("a")
    (tmp_path / "b").write_text("b")
    for bad in ("b", "", "  ", "x/y", ".."):
        with pytest.raises(ValueError):
            files.rename(entry(tmp_path / "a"), bad)
    assert (tmp_path / "b").read_text() == "b"


def test_rename_can_change_only_the_case(tmp_path):
    (tmp_path / "docs").mkdir()
    files.rename(entry(tmp_path / "docs"), "Docs")
    assert os.listdir(tmp_path) == ["Docs"]


@pytest.mark.parametrize(
    "data",
    [b"", b"one\ntwo", b"a\r\nb\r\n", b"caf\xe9\n", b"\xef\xbb\xbfhi\n", "naïve ✓\n".encode()],
)
def test_saving_unchanged_text_keeps_every_byte(tmp_path, data):
    path = tmp_path / "f.txt"
    path.write_bytes(data)
    file = files.read_text(path)
    assert not file.read_only
    files.write_text(file, file.text)
    assert path.read_bytes() == data


def test_what_is_not_editable(tmp_path):
    path = tmp_path / "f"
    path.write_bytes(b"\x89PNG\0\0")
    assert files.read_text(path) is None
    path.write_bytes(b"a\r\nb\nc")
    assert files.read_text(path).read_only
    path.write_bytes(b"line\n" * 500_000)
    big = files.read_text(path)
    assert big.read_only and len(big.text) <= files.TRUNCATED_READ
    os.mkfifo(tmp_path / "pipe")
    assert files.read_text(tmp_path / "pipe") is None  # and doesn't hang


def test_failed_encoding_leaves_the_file_alone(tmp_path):
    path = tmp_path / "latin.txt"
    path.write_bytes(b"caf\xe9")
    with pytest.raises(UnicodeEncodeError):
        files.write_text(files.read_text(path), "✓")
    assert path.read_bytes() == b"caf\xe9"


def test_archive_and_folder_facts(tmp_path):
    source = tmp_path / "dir"
    source.mkdir()
    (source / "f.txt").write_text("x" * 5000)
    with zipfile.ZipFile(tmp_path / "a.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(source / "f.txt", "f.txt")
    with tarfile.open(tmp_path / "a.tar.gz", "w:gz") as archive:
        archive.add(source, "dir")
    never = lambda: False
    facts = dict(files.slow_metadata(entry(tmp_path / "a.zip"), never))
    assert facts["Contents"] == "0 folders, 1 file" and facts["Unpacked"] == "5.0 KB"
    facts = dict(files.slow_metadata(entry(tmp_path / "a.tar.gz"), never))
    assert facts["Contents"] == "1 folder, 1 file"
    assert files.slow_metadata(entry(source), never) == [("Total size", "5.0 KB in 1 file")]
    assert dict(files.metadata(entry(source)))["Contains"] == "0 folders, 1 file"
    (tmp_path / "bad.zip").write_text("nope")
    assert files.slow_metadata(entry(tmp_path / "bad.zip"), never) == []


def test_control_characters_never_reach_the_terminal():
    assert files.printable("a\x1b[31m\x7f\tb") == "a␛[31m\ufffd\tb"


def test_icons_follow_superfile():
    assert icon_for("main.go", False, False) == ("\ue627", "#6ed8e5")
    assert icon_for("go.mod", False, False)[0] == "\U000f03d7"
    assert icon_for(".gitignore", False, False)[0] == "\ue702"
    assert icon_for("LICENSE", False, False)[0] == "\uf43d"
    assert icon_for(".git", True, False) == ("\ue5fb", "#f14e32")
    assert icon_for("src", True, False)[0] == "\uf07b"
    assert icon_for("anything", True, True)[0] == "\uf482"


def test_date_added_is_when_it_arrived_not_when_it_changed(tmp_path):
    before = time.time()
    path = tmp_path / "f"
    path.touch()
    os.utime(path, (0, 0))
    assert sorting.added_time(path) == pytest.approx(before, abs=5)


def test_one_missing_file_does_not_spoil_the_opened_times(monkeypatch):
    def mdls(command, **_):
        paths = command[4:]
        good = "\0".join("2026-01-02 03:04:05 +0000" for _ in paths)
        output = "/gone: could not find /gone." if "/gone" in paths else good
        return subprocess.CompletedProcess(command, 0, output)

    monkeypatch.setattr(subprocess, "run", mdls)
    times = sorting.opened_times(["/a", "/b", "/gone", "/c"])
    assert times["/gone"] is None and times["/a"] == times["/b"] == times["/c"] > 0


def test_trash_reports_the_reason_and_never_deletes(tmp_path, monkeypatch):
    path = tmp_path / "f"
    path.touch()
    message = 'x trash[1:2] # Error, Error Domain=A Code=-5 "No permission." UserInfo={}'
    answers = [(5, message, "No permission."), (0, "", "the system refused")]
    for code, stderr, expected in answers:
        result = subprocess.CompletedProcess([], code, "", stderr)
        monkeypatch.setattr(subprocess, "run", lambda *_, result=result, **__: result)
        assert files.move_to_trash(path) == expected
        assert path.exists()
