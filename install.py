"""Install or update Local Handoff MCP in the selected local runtime."""
import argparse
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

from handoff import checked_path, HandoffError
from verify_package import verify
from process_lock import exclusive_lock
from windows_runtime import windows_python_command


NAME = "local_handoff"
RUNTIME_FILES = ("handoff.py", "process_lock.py", "windows_runtime.py", "VERSION", "clients.py", "dashboard.py", "dashboard.css", "dashboard.js", "managed_cli.py", "MANUAL.md")
RULE_START = "<!-- local-handoff-mcp:begin -->"
RULE_END = "<!-- local-handoff-mcp:end -->"
RULE = """<!-- local-handoff-mcp:begin -->
## Local Handoff MCP / ローカルの作業引き継ぎ

For multi-step work in a registered folder, use handoff_status with its absolute path before editing. If the target is unclear, compare handoff_recent with the current request. Use handoff_checkpoint before editing, after milestones, when a job ID appears and before leaving. At completion, call handoff_transition with complete.
登録済みフォルダーで複数工程を進めるときは、編集前に絶対パスで handoff_status を確認します。対象が曖昧なら handoff_recent を現在の依頼と照合します。編集前、工程の区切り、ジョブID発行時、中断前には handoff_checkpoint を使い、完了時には handoff_transition の complete を使います。

If the other host owns editing, wait for it to stop. Use offer and resume for a planned handoff. Use recover with current permission only after checking that the previous host stopped and verifying the job state. Check current files and authorization. Keep secrets and conversation transcripts out of the record.
相手が編集中なら終了を待ちます。通常の交代は offer と resume を使います。recover は現在の許可があり、前任の停止とジョブの状態を確認できたときに使います。記録を現物と現在の許可に照らし、秘密値や会話全文は保存しません。
<!-- local-handoff-mcp:end -->"""


def version_tuple(version):
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("Invalid version.")
    return tuple(map(int, version.split(".")))


def read_optional(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def append(original, new):
    sep = "\n" if original.endswith("\n") else "\n\n"
    return (original + sep if original else "") + new.rstrip("\n") + "\n"


def registration_command(launcher):
    if os.name == "nt":
        return windows_python_command(launcher) + ["--host"]
    distro = os.environ["WSL_DISTRO_NAME"]
    win = Path("/mnt/c/Windows/System32/wsl.exe")
    command = r"C:\Windows\System32\wsl.exe" if win.is_file() else "wsl.exe"
    return [command, "-d", distro, "--exec", "/usr/bin/python3", "-B", str(launcher), "--host"]


def client_changes(home, launcher):
    command, *prefix = registration_command(launcher)
    changes = {}
    for host, path in (("codex", home / ".codex" / "config.toml"),
                       ("antigravity", home / ".gemini" / "config" / "mcp_config.json")):
        before = read_optional(path)
        args = prefix + [host, "serve"]
        expected = {"command": command, "args": args}
        original = (before or b"").decode("utf-8-sig")
        if host == "codex":
            existing = tomllib.loads(original).get("mcp_servers", {}).get(NAME)
            if existing is None:
                entry = f"[mcp_servers.{NAME}]\ncommand = {json.dumps(command)}\nargs = {json.dumps(args, ensure_ascii=False)}"
                changes[path] = (before, append(original, entry).encode("utf-8"))
        else:
            document = json.loads(original or "{}")
            servers = document.setdefault("mcpServers", {})
            existing = servers.get(NAME)
            if existing is None:
                servers[NAME] = expected
                changes[path] = (before, json_bytes(document))
        if existing is not None and any(existing.get(key) != value for key, value in expected.items()):
            raise ValueError(f"{path} has a different {NAME} registration. Review it before migrating.")
    for path in (home / ".codex" / "AGENTS.md", home / ".gemini" / "GEMINI.md"):
        before = read_optional(path)
        original = (before or b"").decode("utf-8-sig")
        if RULE_START not in original and RULE_END not in original:
            changes[path] = (before, append(original, RULE).encode("utf-8"))
        else:
            start, end = original.find(RULE_START), original.find(RULE_END)
            if start < 0 or end < start or original.count(RULE_START) != 1 or original.count(RULE_END) != 1:
                raise ValueError(f"{path} has an incomplete or duplicated instruction block.")
    return changes


def apply_changes(changes):
    written = []
    try:
        for path, (before, after) in changes.items():
            if read_optional(path) != before:
                raise ValueError(f"{path} changed during installation. Close both clients and retry.")
            if before != after:
                atomic_write(path, after)
                written.append((path, before, after))
    except (OSError, ValueError):
        for path, before, after in reversed(written):
            if read_optional(path) == after:
                if before is None:
                    path.unlink()
                else:
                    atomic_write(path, before)
        raise


def install(source, root, home, workspaces):
    version = (source / "VERSION").read_text("ascii").strip()
    candidate = version_tuple(version)
    if (source / "SHA256SUMS.json").is_file():
        verify(source)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / "install.lock").open("a+b") as lock, exclusive_lock(lock):
        settings, current, launcher = (root / item for item in ("settings.json", "current.json", "launch.py"))
        active = read_optional(current)
        if active and version_tuple(json.loads(active)["version"]) > candidate:
            raise ValueError("Downgrades are blocked. Use the current or a newer release.")
        old_settings = read_optional(settings)
        data = json.loads(old_settings) if old_settings else {
            "state": str(root / "state.sqlite3"),
            "git": shutil.which("git") or ("git.exe" if os.name == "nt" else "/usr/bin/git"),
            "roots": [],
        }
        win_git = Path("/mnt/c/Program Files/Git/cmd/git.exe")
        if os.name != "nt" and not old_settings and win_git.is_file():
            data["windows_git"] = str(win_git)
        if not data["roots"] and not workspaces:
            entry = input("Absolute path of the first project folder / 最初の作業フォルダーの絶対パス: ").strip().strip('"')
            workspaces = [entry] if entry else []
        previous = {item["path"] for item in data["roots"]}
        for item in dict.fromkeys(str(checked_path(value)) for value in workspaces):
            if item not in previous:
                data["roots"].append({"path": item, "partition": 0})
        if not data["roots"]:
            raise ValueError("Register a project folder with --workspace.")

        changes = client_changes(home, launcher)
        release = root / "versions" / ("v" + version)
        for name in RUNTIME_FILES:
            path = release / name
            code = (source / name).read_bytes()
            before = read_optional(path)
            if before is not None and before != code:
                raise ValueError(f"Version {version} already exists with different files.")
            changes[path] = (before, code)
        changes[launcher] = (read_optional(launcher), (source / launcher.name).read_bytes())
        if not old_settings or workspaces:
            changes[settings] = (old_settings, json_bytes(data))
        changes[current] = (active, json_bytes({"version": version}))
        apply_changes(changes)
    print(f"Local Handoff MCP v{version}: {root}")
    print("Reopen both clients to load this version. / 両方のクライアントを開き直してください。")


def existing_wsl_distro(home):
    codex = read_optional(home / ".codex" / "config.toml")
    antigravity = read_optional(home / ".gemini" / "config" / "mcp_config.json")
    entries = (
        ("codex", tomllib.loads((codex or b"").decode("utf-8-sig")).get("mcp_servers", {}).get(NAME)),
        ("antigravity", json.loads((antigravity or b"{}").decode("utf-8-sig")).get("mcpServers", {}).get(NAME)),
    )
    distros = set()
    for host, entry in entries:
        if entry is None:
            continue
        command, args = entry.get("command", ""), entry.get("args")
        if PureWindowsPath(command).name.casefold() != "wsl.exe":
            continue
        if (
            not isinstance(args, list)
            or len(args) != 9
            or args[0] != "-d"
            or args[2:5] != ["--exec", "/usr/bin/python3", "-B"]
            or not isinstance(args[1], str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", args[1])
            or not isinstance(args[5], str)
            or not re.fullmatch(r"/home/[^/]+/\.local/share/local-handoff-mcp/launch\.py", args[5])
            or args[6:] != ["--host", host, "serve"]
        ):
            raise ValueError("A custom WSL registration exists. Keep its current launcher and data.")
        distros.add(args[1])
    if len(distros) > 1:
        raise ValueError("The clients use different WSL installations.")
    return next(iter(distros), None)


def update_existing_wsl(source, home, distro, workspaces):
    def wsl_path(value):
        path = Path(value).resolve()
        if not re.fullmatch(r"[A-Za-z]:", path.drive):
            raise ValueError("Use a local Windows drive for installation files.")
        return "/mnt/" + path.drive[0].lower() + "/" + "/".join(path.parts[1:])

    system = Path(os.environ["SystemRoot"]) / "System32" / "wsl.exe"
    launch = [str(system), "-d", distro, "--exec", "/usr/bin/python3", "-B",
              wsl_path(source / "install.py"), "--windows-home", str(home)]
    for workspace in workspaces:
        launch.extend(["--workspace", workspace])
    return subprocess.run(launch, check=False).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows-home", required=True)
    parser.add_argument("--profile", help="Use a separate Windows profile directory for testing.")
    parser.add_argument("--workspace", action="append", default=[])
    parser.add_argument("--install-dir", type=Path)
    options = parser.parse_args()
    try:
        home = checked_path(options.profile or options.windows_home)
        source = Path(__file__).resolve().parent
        if os.name == "nt":
            default = Path(os.environ["LOCALAPPDATA"]) / "LocalHandoffMCP"
            legacy = existing_wsl_distro(home)
            if legacy:
                if (default / "current.json").exists():
                    raise ValueError("Both native and WSL installations exist. Check the client registrations.")
                if options.install_dir is not None:
                    raise ValueError("Use the existing WSL installation directory for this update.")
                return update_existing_wsl(source, home, legacy, options.workspace)
        else:
            default = Path.home() / ".local/share/local-handoff-mcp"
        root = (options.install_dir or default).expanduser().resolve()
        if os.name != "nt" and (root.is_relative_to("/mnt") or not os.environ.get("WSL_DISTRO_NAME")):
            raise ValueError("Use the Ubuntu WSL filesystem to store the installation and SQLite database.")
        if os.name == "nt" and not re.fullmatch(r"[A-Za-z]:", root.drive):
            raise ValueError("Use a local Windows drive to store the installation and SQLite database.")
        install(source, root, home, options.workspace)
        return 0
    except (OSError, ValueError, EOFError, KeyError, TypeError, AttributeError, HandoffError) as error:
        print(f"Local Handoff MCP: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
