"""The button on GitHub, read as a file, and its own scripts run with stand-ins for what they call: it can't be started before it is
on `main`, and a wrong line there costs a sealed question, money or a key."""

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOWS = Path(__file__).parents[1] / ".github" / "workflows"
KEYS = {"CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "AICREDITS_API_KEY"}


def read(name: str) -> dict[Any, Any]:
    workflow: dict[Any, Any] = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    return workflow


WORKFLOW = read("final-run.yml")
[JOB] = WORKFLOW["jobs"].values()
STEPS: list[dict[str, Any]] = JOB["steps"]
ASKING = [step for step in STEPS if "run_eval" in step.get("run", "") and step.get("id") != "save"]


def step(step_id: str) -> dict[str, Any]:
    [found] = [step for step in STEPS if step.get("id") == step_id]
    return found


def test_it_is_started_by_hand_only_on_main_one_at_a_time_and_never_again() -> None:
    # YAML takes `on` for true.
    assert [*WORKFLOW[True]] == ["workflow_dispatch"]
    assert WORKFLOW[True]["workflow_dispatch"]["inputs"]["questions"]["options"] == ["practice", "sealed"]
    assert JOB["if"] == "github.ref == 'refs/heads/main' && github.run_attempt == 1"
    assert WORKFLOW["concurrency"] == "final-run"


def test_it_may_only_read() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read", "actions": "read"}
    assert "permissions" not in JOB


def test_every_action_is_pinned_to_a_commit() -> None:
    actions = [step["uses"] for step in STEPS if "uses" in step]
    assert len(actions) == 5
    for action in actions:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), action


def test_only_the_two_steps_that_ask_get_the_keys() -> None:
    assert [step["run"].split()[-1] for step in ASKING] == ["ours", "prompt_only"]
    for asking in ASKING:
        assert {name for name, value in asking["env"].items() if "secrets." in value} == KEYS
        assert {value for value in asking["env"].values() if "secrets." in value} == {
            f"${{{{ secrets.{name} }}}}" for name in KEYS
        }
    assert (WORKFLOWS / "final-run.yml").read_text(encoding="utf-8").count("secrets") == 2 * len(KEYS)


def test_no_command_has_a_value_of_github_written_into_it() -> None:
    """A key or an input in the text of a command could become a part of the command."""
    for command in (step["run"] for step in STEPS if "run" in step):
        assert "${{" not in command


def test_each_version_is_stopped_before_the_state_is_saved() -> None:
    assert [step["timeout-minutes"] for step in ASKING] == [100, 40]
    # A limit of the job would stop the saving too.
    assert "timeout-minutes" not in JOB
    assert STEPS.index(ASKING[0]) < STEPS.index(ASKING[1]) < STEPS.index(step("save"))


def test_the_state_is_kept_also_when_a_step_failed_but_never_an_old_one() -> None:
    assert step("save")["if"] == "always() && steps.fill.outcome == 'success'"
    keep = step("keep")
    assert keep["uses"].startswith("actions/upload-artifact@")
    assert keep["if"] == (
        "always() && (steps.save.outcome == 'success'"
        " || steps.state.outcome == 'success' && steps.fill.outcome != 'success')"
    )
    assert keep["with"]["name"] == "state"
    once_more = STEPS[-1]
    assert once_more["uses"] == keep["uses"]
    assert once_more["if"] == "always() && steps.keep.outcome == 'failure'"
    assert once_more["with"] == {**keep["with"], "overwrite": True}


def test_a_list_of_runs_without_this_one_is_not_read_as_no_run_before() -> None:
    """Read as text, because the stand-in for `gh` ignores the filter. Tried with the real `gh` against the runs of ci.yml (#8)."""
    assert (
        "if any(.number == $GITHUB_RUN_NUMBER) then map(select(.number < $GITHUB_RUN_NUMBER)) | max_by(.number) | .databaseId // empty"
        ' else error(\\"this run is not in the list\\") end'
    ) in step("state")["run"]


def test_answers_without_their_calls_are_kept_under_another_name() -> None:
    """The next run looks for `state` only, so it stops instead of going on without knowing what was spent."""
    keep, records = step("keep"), STEPS[-3]
    assert records["uses"] == keep["uses"]
    assert records["if"] == "always() && steps.fill.outcome == 'success' && steps.save.outcome != 'success'"
    assert records["with"] == {"name": "records", "path": "runs", "retention-days": 90}


def test_its_postgres_is_the_one_the_tests_run_on() -> None:
    images = {job["services"]["postgres"]["image"] for job in read("ci.yml")["jobs"].values() if "services" in job}
    assert images == {JOB["services"]["postgres"]["image"]}


def find_bash() -> str | None:
    if os.name != "nt":
        return shutil.which("bash")
    # Git's own: the first `bash` on PATH can be that of WSL, which sees other paths.
    git = shutil.which("git")
    if not git:
        return None
    programs = subprocess.run([git, "--exec-path"], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return shutil.which(Path(programs.strip()).parents[2] / "usr" / "bin" / "bash.exe")


BASH = find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="There is no bash.")

# Each notes how it was called, and fails as often as FAILING names its first two words.
STAND_IN = """#!/bin/bash
echo "${0##*/} $*" >> "$CALLED"
if [ "$(grep -c "^${0##*/} $1 $2" "$CALLED")" -le "$(grep -cxF "$1 $2" "$FAILING")" ]; then failing=yes; fi
"""
STAND_INS = {
    "gh": """
run=${2#*/runs/}
case "$1 $2" in
  "run list") from=; ls "$GITHUB/runs" ;;
  "run download") from="$GITHUB/runs/$3/$5" ;;
  "release download") from="$GITHUB/release/$5" ;;
  "api repos/x/y/actions/runs/"*"/artifacts?name=state") from=; [ -n "$failing" ] || ls "$GITHUB/runs/${run%%/*}" | grep -cx state ;;
  *) exit 2 ;;
esac > "$CALLED.reply"
if [ -n "$failing" ]; then
  # What a download that broke off leaves behind, and what `gh api` prints on an error.
  if [ -n "$from" ]; then mkdir -p "$7"; echo half > "$7/calls.csv.gz"; fi
  if [ "$1" = api ]; then echo '{"message":"Bad Gateway"}'; fi
  echo "HTTP 502" >&2
  exit 1
fi
cat "$CALLED.reply"
if [ -n "$from" ]; then
  # Like gh, it writes over nothing.
  if [ ! -e "$from" ] || [ -e "$7/calls.csv.gz" ]; then exit 1; fi
  mkdir -p "$7"
  if [ -d "$from" ]; then cp -r "$from/." "$7"; else cp "$from" "$7"; fi
fi
""",
    "uv": """
if [ -n "$failing" ]; then exit 1; fi
if [ "$4 $5" = "company_search.eval_state load" ]; then echo "loaded: $(cat "$6")" >> "$CALLED"; fi
if [ "$4 $5" = "company_search.eval_state save" ]; then set -C; echo "calls of this run" > "$6"; fi
""",
    "docker": "",
    # Nothing is left to kill.
    "pkill": "exit 1",
    "sleep": "",
}


class Machine:
    """GitHub's machine: `github` holds what GitHub has, `state` is what the job carries, and `work` is its checkout."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.github, self.work = folder, folder / "github", folder / "work"
        self.state = folder / "temp" / "state"
        for made in (
            self.github / "runs",
            self.github / "release",
            self.work / "runs",
            folder / "temp",
            folder / "bin",
        ):
            made.mkdir(parents=True)
        for name, text in STAND_INS.items():
            write(folder / "bin" / name, STAND_IN + text).chmod(0o755)
        write(self.github / "release" / "calls.csv.gz", "calls of the laptop")
        write(self.github / "release" / "dataset.dump", "dataset")

    def run(self, step_id: str, *failing: str) -> tuple[int, str, list[str]]:
        """One step's script, as GitHub runs it: its exit code, what it printed, and the commands it called."""
        assert BASH
        called = write(self.folder / "called", "")
        environment = {
            **os.environ,
            "PATH": os.pathsep.join([str(self.folder / "bin"), str(Path(BASH).parent), os.environ["PATH"]]),
            "CALLED": called.as_posix(),
            "FAILING": write(self.folder / "failing", "".join(f"{command}\n" for command in failing)).as_posix(),
            "GITHUB": self.github.as_posix(),
            "GH_REPO": "x/y",
            "GITHUB_RUN_NUMBER": "8",
            "POSTGRES": "postgres",
            "RUNNER_TEMP": self.state.parent.as_posix(),
        }
        script = write(self.folder / "script.sh", step(step_id)["run"])
        done = subprocess.run(
            [BASH, "-e", script.as_posix()],
            cwd=self.work,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
            text=True,
            encoding="utf-8",
        )
        return done.returncode, done.stdout, called.read_text(encoding="utf-8").splitlines()


def write(file: Path, text: str) -> Path:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="\n")
    return file


def files(folder: Path) -> dict[str, str]:
    return {
        file.relative_to(folder).as_posix(): file.read_text(encoding="utf-8")
        for file in folder.rglob("*")
        if file.is_file()
    }


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


@pytest.fixture
def run_before(machine: Machine) -> Path:
    """Run 7, which left a state."""
    state = machine.github / "runs" / "7" / "state"
    write(state / "calls.csv.gz", "calls of run 7")
    write(state / "runs" / "sealed.jsonl", "answers of run 7")
    return state


DOWNLOAD, LIST, RELEASE = "run download", "run list", "release download"
ARTIFACTS = "api repos/x/y/actions/runs/7/artifacts?name=state"


@needs_bash
@pytest.mark.parametrize("failing", [[], [DOWNLOAD] * 2, [LIST] * 2], ids=["at once", "download", "list"])
def test_the_state_of_the_run_before_is_fetched_also_when_github_fails_for_a_moment(
    machine: Machine, run_before: Path, failing: list[str]
) -> None:
    code, printed, _ = machine.run("state", *failing)
    assert (code, "::error::" in printed) == (0, False)
    assert files(machine.state) == files(run_before)


@needs_bash
@pytest.mark.parametrize("failing", [[], [RELEASE] * 2], ids=["at once", "release"])
def test_the_first_run_starts_from_the_calls_of_the_release(machine: Machine, failing: list[str]) -> None:
    code, _, _ = machine.run("state", *failing)
    assert code == 0
    assert files(machine.state) == {"calls.csv.gz": "calls of the laptop"}


@needs_bash
@pytest.mark.parametrize(
    "failing", [[DOWNLOAD] * 9, [DOWNLOAD] * 9 + [ARTIFACTS] * 9, [LIST] * 9], ids=["download", "all", "list"]
)
def test_a_state_that_github_does_not_give_is_never_to_be_deleted(
    machine: Machine, run_before: Path, failing: list[str]
) -> None:
    """It can be the only copy of answers that were paid."""
    code, printed, called = machine.run("state", *failing)
    assert code == 1
    assert "Delete only this run" in printed
    assert "delete that run" not in printed
    # Nor does it start from the release, as if nothing was spent since.
    assert not [call for call in called if "release" in call]


@needs_bash
def test_without_the_release_only_the_new_run_is_to_be_deleted(machine: Machine) -> None:
    code, printed, _ = machine.run("state", *[RELEASE] * 9)
    assert code == 1
    assert "Delete only this run" in printed


@needs_bash
def test_a_run_before_without_a_state_stops_this_one(machine: Machine) -> None:
    write(machine.github / "runs" / "7" / "records" / "sealed.jsonl", "answers of run 7")
    code, printed, _ = machine.run("state")
    assert code == 1
    [error] = [line for line in printed.splitlines() if line.startswith("::error::")]
    # Its answers first, then its spending, and only then is it deleted.
    assert re.search(
        "Run 7 left no state.*records, download that.*SPENDING_CAP_RUPEES.*delete that run and this one", error
    )
    assert not machine.state.exists()


@needs_bash
def test_the_database_and_the_records_are_filled_from_the_state(machine: Machine, run_before: Path) -> None:
    write(machine.work / "runs" / "practice.jsonl", "a record that is in git")
    shutil.copytree(run_before, machine.state)
    code, _, called = machine.run("fill")
    assert code == 0
    assert called[-1] == "loaded: calls of run 7"
    assert files(machine.work / "runs") == {"sealed.jsonl": "answers of run 7"}


@needs_bash
def test_the_state_is_written_down_after_the_eval_is_killed(machine: Machine, run_before: Path) -> None:
    shutil.copytree(run_before, machine.state)
    write(machine.work / "runs" / "sealed.jsonl", "answers of run 7 and 8")
    code, _, called = machine.run("save")
    assert code == 0
    assert [call.split()[0] for call in called] == ["pkill", "uv"]
    assert called[0] == "pkill -KILL -f company_search.run_eval"
    assert files(machine.state) == {
        "calls.csv.gz": "calls of this run\n",
        "runs/sealed.jsonl": "answers of run 7 and 8",
    }


@needs_bash
def test_without_the_database_the_step_fails_and_the_answers_stay(machine: Machine, run_before: Path) -> None:
    """Then they are uploaded as `records`, and the old list of calls is not uploaded at all."""
    shutil.copytree(run_before, machine.state)
    write(machine.work / "runs" / "sealed.jsonl", "answers of run 7 and 8")
    code, _, _ = machine.run("save", "run python")
    assert code != 0
    assert files(machine.work / "runs") == {"sealed.jsonl": "answers of run 7 and 8"}
