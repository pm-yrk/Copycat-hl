"""Install the challenger priority change in the Oracle shadow worker only."""
import ast
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

ROOT = Path.home() / "copycat"
SHADOW = ROOT / "oracle-shadow"
LAUNCHER = SHADOW / "bin/copycat_shadow_profit_resilience_v1.py"
SERVICE = "copycat-shadow-profit.service"
TIMER = "copycat-shadow-profit.timer"
OLD = "ORDER BY observed_at_utc ASC, net_pnl DESC, address ASC"
NEW = """ORDER BY CASE WHEN active_days>=15 AND observed_weeks>=5
                     AND profitable_weeks>=4 AND profitable_week_ratio>=0.65
                     THEN 0 ELSE 1 END,
                    observed_at_utc ASC, net_pnl DESC, address ASC"""


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def worker_path(launcher):
    assignments = {}
    for node in ast.parse(launcher.read_text()).body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = node.value

    def path_expr(node, seen):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name) and node.id not in seen:
            if node.id == "__file__":
                return str(launcher)
            if node.id in assignments:
                return path_expr(assignments[node.id], seen | {node.id})
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return Path(path_expr(node.left, seen)) / path_expr(node.right, seen)
        if isinstance(node, ast.Attribute) and node.attr in ("parent", "parents"):
            return getattr(Path(path_expr(node.value, seen)), node.attr)
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            index = node.slice.value
            if type(index) is int:
                return path_expr(node.value, seen)[index]
        if isinstance(node, ast.Call) and not node.keywords:
            if isinstance(node.func, ast.Name) and node.func.id == "Path" and len(node.args) == 1:
                return Path(path_expr(node.args[0], seen))
            if isinstance(node.func, ast.Attribute) and not node.args:
                if (isinstance(node.func.value, ast.Name) and node.func.value.id == "Path"
                        and node.func.attr == "home"):
                    return Path.home()
                if node.func.attr == "resolve":
                    return Path(path_expr(node.func.value, seen)).resolve()
        raise ValueError("Unsupported launcher path expression")

    path = Path(path_expr(assignments["FORK"], {"FORK"})).resolve(strict=True)
    if SHADOW.resolve() not in path.parents or path.suffix != ".py":
        raise ValueError(f"Launcher fork is outside the shadow workspace: {path}")
    if "ORIGINAL" in assignments:
        original = Path(path_expr(assignments["ORIGINAL"], {"ORIGINAL"})).resolve(strict=True)
        if path.samefile(original):
            raise ValueError("Launcher fork and original refer to the same file")
    return path


def patch_source(source, name):
    tree = ast.parse(source, filename=name)
    selectors = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name == "choose_candidate"]
    if len(selectors) != 1:
        raise ValueError("Expected one candidate selector")
    before = ast.get_source_segment(source, selectors[0])
    if before.count(NEW) == 1 and source.count(NEW) == 1:
        return source
    if before.count(OLD) != 1 or source.count(OLD) != 1:
        raise ValueError("Expected one original query in the candidate selector")
    updated = source.replace(OLD, NEW, 1)
    compile(updated, name, "exec")
    if patch_source(updated, name) != updated:
        raise ValueError("Patched selector did not match the expected query")
    return updated


def replace_worker(path, source):
    metadata = path.stat()
    if metadata.st_uid != os.getuid():
        raise ValueError("Current user does not own the shadow worker")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(source)
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), stat.S_IMODE(metadata.st_mode))
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def main():
    entry = run("systemctl", "show", SERVICE, "-p", "ExecStart", "--value",
                capture_output=True, text=True).stdout
    if str(LAUNCHER) not in entry:
        raise ValueError("Expected Oracle shadow launcher is not the service entry point")
    if run("systemctl", "show", TIMER, "-p", "Unit", "--value",
           capture_output=True, text=True).stdout.strip() != SERVICE:
        raise ValueError("Unexpected shadow timer target")
    run("systemctl", "is-active", "--quiet", TIMER)
    worker = worker_path(LAUNCHER)
    before = worker.read_bytes()
    source = before.decode("utf-8")
    after = patch_source(source, str(worker)).encode("utf-8")
    if before == after:
        print(f"Priority patch already installed: {worker}", flush=True)
        return

    run("sudo", "-n", "systemctl", "stop", TIMER)
    try:
        state = run("systemctl", "show", SERVICE, "-p", "ActiveState", "--value",
                    capture_output=True, text=True).stdout.strip()
        if state != "inactive":
            raise ValueError(f"Shadow worker must be idle before patching (state: {state})")
        if worker_path(LAUNCHER) != worker or worker.read_bytes() != before:
            raise ValueError("Shadow worker changed during preflight")
        with tempfile.NamedTemporaryFile(prefix=worker.name + ".before-priority-",
                                         dir=worker.parent, delete=False) as backup:
            backup_path = Path(backup.name)
            backup.write(before)
        shutil.copystat(worker, backup_path)
        print(f"Backup: {backup_path}", flush=True)
        replace_worker(worker, after)
        try:
            run("sudo", "-n", "systemctl", "start", SERVICE)
            outcome = run("systemctl", "show", SERVICE, "-p", "Result", "--value",
                          capture_output=True, text=True).stdout.strip()
            if outcome != "success":
                raise RuntimeError(f"Shadow worker result: {outcome}")
        except BaseException:
            replace_worker(worker, before)
            print("Original shadow worker restored.", flush=True)
            raise
        print(f"Shadow priority patch installed and service completed: {worker}", flush=True)
    finally:
        run("sudo", "-n", "systemctl", "start", TIMER)
        run("systemctl", "list-timers", "--all", "--no-pager", TIMER)


if __name__ == "__main__":
    main()
