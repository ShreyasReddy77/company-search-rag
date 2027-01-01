"""The button on GitHub, read as a file: it can't be started before it is on `main`, and a wrong line there costs a sealed question,
money or a key."""

import re
from pathlib import Path
from typing import Any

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
    assert len(actions) == 3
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
    keep = STEPS[-1]
    assert keep["uses"].startswith("actions/upload-artifact@")
    assert keep["if"] == (
        "always() && (steps.save.outcome == 'success'"
        " || steps.state.outcome == 'success' && steps.fill.outcome != 'success')"
    )
    assert keep["with"]["name"] == "state"


def test_its_postgres_is_the_one_the_tests_run_on() -> None:
    images = {job["services"]["postgres"]["image"] for job in read("ci.yml")["jobs"].values() if "services" in job}
    assert images == {JOB["services"]["postgres"]["image"]}
