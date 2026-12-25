"""Exercise sync commands and publication conditions in the actual workflows."""
import os
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]


def workflow(name):
    return yaml.load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def condition(expression, values):
    # These workflows use only boolean operators, comparisons and status checks.
    expression = re.sub(r"\b(?:needs|steps|inputs|github)\.[\w.]+", lambda match: repr(values.get(match[0], "")), expression)
    expression = expression.replace("always()", "True").replace("cancelled()", "False")
    expression = expression.replace("&&", " and ").replace("||", " or ")
    expression = re.sub(r"!(?!=)", " not ", expression)
    expression = re.sub(r"\btrue\b", "True", expression)
    expression = re.sub(r"\bfalse\b", "False", expression)
    return bool(eval(expression.strip(), {"__builtins__": {}}, {}))


def test_master_validation_is_called_directly_on_generated_commit():
    jobs = workflow("sync-master-data.yml")["jobs"]
    validate = jobs["validate_sync"]
    assert validate["uses"] == "./.github/workflows/validate.yml"
    assert validate["with"]["checkout_ref"] == "${{ needs.sync.outputs.head_sha }}"
    assert "validate_sync" in jobs["merge"]["needs"]
    checkout = workflow("validate.yml")["jobs"]["validate"]["steps"][0]
    assert checkout["with"]["ref"] == "${{ inputs.candidate_artifact && github.sha || inputs.checkout_ref || github.sha }}"
    assert "--event pull_request" not in str(jobs)


def test_sync_uses_only_standard_hosted_runners_and_propagates_failure():
    jobs = workflow("sync-master-data.yml")["jobs"]
    assert jobs["sync"]["runs-on"] == "macos-15-intel"
    assert jobs["merge"]["runs-on"] == "ubuntu-latest"
    assert jobs["deploy"]["runs-on"] == "ubuntu-latest"
    assert workflow("validate.yml")["jobs"]["validate"]["runs-on"] == "ubuntu-latest"
    assert "HOLODORI_MASTER_SYNC_RUNNER" not in str(jobs)
    sync = next(step for step in jobs["sync"]["steps"] if step.get("id") == "sync")
    assert sync["run"].index("set -euo pipefail") < sync["run"].index("holodori-sync")


def test_master_sync_avoids_empty_array_expansion_on_macos_bash():
    steps = workflow("sync-master-data.yml")["jobs"]["sync"]["steps"]
    script = next(step["run"] for step in steps if step.get("id") == "sync")
    # Ubuntu's newer Bash accepts empty arrays under nounset; macOS Bash 3.2
    # does not. Keep the regression detectable on the Ubuntu validation runner.
    assert not re.search(r"\$\{[^}]*\[@\]", script)


def test_metadata_only_result_skips_rebuild_diff_and_pr_validation():
    jobs = workflow("sync-master-data.yml")["jobs"]
    steps = jobs["sync"]["steps"]
    for name in ["Rebuild locale, chart, and Runtime Exact derived data", "Validate synchronized data",
                 "Evaluate Master auto-merge safety", "Detect generated diff", "Commit validation candidate"]:
        step = next(step for step in steps if step.get("name") == name)
        assert not condition(step["if"], {"steps.sync.outputs.changed": "false", "inputs.dry_run": False})
    assert not condition(jobs["validate_sync"]["if"], {"needs.sync.outputs.has_diff": "", "inputs.dry_run": False})
    assert set(jobs["merge"]["needs"]) == {"sync", "validate_sync"} and jobs["merge"]["if"] == "inputs.dry_run != true"
    assert any("tests/test_chart_asset_sync.py" in step.get("run", "") for step in steps)


def test_catalogue_observation_cache_is_narrow_and_disabled_in_dry_runs():
    steps = workflow("sync-master-data.yml")["jobs"]["sync"]["steps"]
    cache = next(step for step in steps if step.get("name") == "Restore verified catalogue high-water mark")
    assert re.fullmatch(r"actions/cache@[0-9a-f]{40}", cache["uses"])
    assert cache["with"]["path"] == ".local/chart-assets/catalog-observation.json"
    assert "github.run_id" in cache["with"]["key"] and "github.run_attempt" in cache["with"]["key"]
    assert cache["with"]["key"].startswith(cache["with"]["restore-keys"])
    assert condition(cache["if"], {"inputs.dry_run": False})
    assert not condition(cache["if"], {"inputs.dry_run": True})
    assert steps.index(cache) < next(i for i, step in enumerate(steps) if step.get("id") == "sync")


@pytest.mark.parametrize("outcome", ["success", "failure"])
def test_job_summary_reports_latest_verified_revision_only_after_success(tmp_path, outcome):
    steps = workflow("sync-master-data.yml")["jobs"]["sync"]["steps"]
    script = next(step["run"] for step in steps if step.get("name") == "Job summary")
    script = re.sub(r"\$\{\{(.*?)\}\}", lambda match: outcome if match[1].strip() == "steps.sync.outcome" else "n/a", script)
    if outcome == "success":
        path = tmp_path / ".local/chart-assets/catalog-observation.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"catalogRevision": 108, "committedRevision": 103, "decision": "metadata-only"}))
    summary = tmp_path / "summary.md"
    completed = subprocess.run(["/bin/bash", "-e", "-c", script], cwd=tmp_path,
        env={**os.environ, "GITHUB_STEP_SUMMARY": str(summary)}, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    output = summary.read_text()
    assert ("verified catalogue revision: 108" in output) is (outcome == "success")
    assert ("chart asset decision: metadata-only" in output) is (outcome == "success")


@pytest.mark.parametrize("force,expected_args", [("false", ["2", "--commit", "a" * 40]), ("true", ["3", "--commit", "a" * 40, "--force"])])
@pytest.mark.parametrize("changed,exit_code", [("false", 0), ("true", 0), ("true", 23)])
def test_master_sync_command_arguments_outputs_and_failure(tmp_path, force, expected_args, changed, exit_code):
    steps = workflow("sync-master-data.yml")["jobs"]["sync"]["steps"]
    script = next(step["run"] for step in steps if step.get("id") == "sync")
    # Missing schedule inputs resolve to false, as does an explicit non-force dispatch.
    force_expression = "${{ inputs.force || false }}"
    assert force_expression in script
    script = script.replace(force_expression, force).replace("/tmp/sync-result.json", "sync-result.json")
    args_file = tmp_path / "sync-args.txt"
    output_file = tmp_path / "github-output.txt"
    output_file.touch()
    stub = tmp_path / "holodori-sync"
    stub.write_text(
        '#!/bin/bash\n'
        'printf \'%s\\n\' "$#" "$@" > "$SYNC_ARGS"\n'
        f'printf \'%s\\n\' \'{{"changed": {changed}, "master_version": "test-version", "upstream_commit": "test-commit"}}\'\n'
        'exit "$SYNC_EXIT_CODE"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    result = subprocess.run(
        ["/bin/bash", "--noprofile", "--norc", "-e", "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
             "GITHUB_OUTPUT": str(output_file), "UPSTREAM_COMMIT": "a" * 40, "SYNC_ARGS": str(args_file), "SYNC_EXIT_CODE": str(exit_code)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == exit_code, result.stderr
    assert args_file.read_text(encoding="utf-8").splitlines() == expected_args
    if exit_code:
        # The stub emits valid JSON even on failure: tee must not hide its exit
        # status, and the subsequent Python output publication must not run.
        assert output_file.read_text(encoding="utf-8") == ""
    else:
        assert output_file.read_text(encoding="utf-8").splitlines() == [
            f"changed={changed}", "master_version=test-version", "upstream_commit=test-commit",
        ]


def test_master_schedule_preserves_full_catalogue_checks_alongside_fast_sha_checks():
    definition = workflow("sync-master-data.yml")
    assert definition["on"]["schedule"] == [{"cron": "15 3,15 * * *"}, {"cron": "37 0-22/2 * * *"}]
    jobs = definition["jobs"]
    assert jobs["preflight"]["permissions"] == {"contents": "read"}
    assert jobs["sync"]["needs"] == "preflight"
    assert jobs["sync"]["if"] == "needs.preflight.outputs.run_sync == 'true'"


def test_master_pr_branch_is_not_updated_until_full_validation_passes():
    jobs = workflow("sync-master-data.yml")["jobs"]
    sync = jobs["sync"]["steps"]
    candidate = next(step for step in sync if step.get("name") == "Push non-dry-run validation candidate")
    assert candidate["env"]["SYNC_BRANCH"] == "automation/master-data-candidate"
    assert "git push" in candidate["run"]
    assert not any("gh pr " in step.get("run", "") for step in sync)
    assert "automation/master-data-sync" not in str(sync)
    publish = jobs["merge"]
    assert set(publish["needs"]) == {"sync", "validate_sync"}
    # success() is still implicit; do not add always() or bypass failed validation.
    assert publish["if"] == "inputs.dry_run != true"
    assert publish["steps"][0]["with"]["ref"] == "${{ needs.sync.outputs.head_sha }}"
    push = next(step for step in publish["steps"] if "git push" in step.get("run", ""))
    assert 'test "$(git rev-parse HEAD)" = "$EXPECTED_HEAD"' in push["run"]
    assert "HEAD:refs/heads/automation/master-data-sync" in push["run"]
    merge = next(step for step in publish["steps"] if step.get("id") == "auto_merge")
    assert merge["run"] == "python scripts/sync-pr.py merge"
    assert merge["env"]["EXPECTED_HEAD"] == "${{ needs.sync.outputs.head_sha }}"


@pytest.mark.parametrize("safe,event,auto_merge,can_merge", [
    ("true", "schedule", False, True),
    ("false", "schedule", False, False),
    ("true", "workflow_dispatch", True, True),
    ("true", "workflow_dispatch", False, False),
    ("false", "workflow_dispatch", True, False),
])
def test_review_only_updates_still_require_full_validation(safe, event, auto_merge, can_merge):
    jobs = workflow("sync-master-data.yml")["jobs"]
    values = {"needs.sync.outputs.has_diff": "true", "inputs.dry_run": False,
              "needs.sync.outputs.safe": safe, "github.event_name": event, "inputs.auto_merge": auto_merge}
    assert condition(jobs["validate_sync"]["if"], values)
    merge = next(step for step in jobs["merge"]["steps"] if step.get("id") == "auto_merge")
    assert condition(merge["if"], values) is can_merge
    assert condition(jobs["validate_sync"]["if"], {**values, "inputs.dry_run": True})
    assert not condition(jobs["merge"]["if"], {**values, "inputs.dry_run": True})
    assert not condition(jobs["validate_sync"]["if"], {**values, "needs.sync.outputs.has_diff": "false"})


@pytest.mark.parametrize("diff,merge_result,merged,sync_result,dry_run,expected", [
    ("true", "success", "true", "success", False, True),
    ("false", "skipped", "", "success", False, True),
    ("true", "failure", "", "success", False, False),
    ("true", "failure", "true", "success", False, False),
    ("true", "skipped", "", "success", False, False),
    ("true", "success", "", "success", False, False),  # review PR, not merged
    ("false", "skipped", "", "failure", False, False),
    ("true", "success", "true", "success", True, False),
])
def test_data_deployment_does_not_depend_on_portrait_result(diff, merge_result, merged, sync_result, dry_run, expected):
    job = workflow("sync-master-data.yml")["jobs"]["deploy"]
    assert set(job["needs"]) == {"preflight", "sync", "merge"}
    assert "sync-card-assets" not in str(job)
    assert condition(job["if"], {"github.event_name": "schedule", "inputs.dry_run": dry_run,
        "needs.preflight.result": "success", "needs.preflight.outputs.run_sync": "true",
        "needs.sync.result": sync_result, "needs.merge.result": merge_result,
        "needs.merge.outputs.merged": merged,
        "needs.sync.outputs.has_diff": diff}) is expected


@pytest.mark.parametrize("pending,errors", [(0, 0), (1, 0), (0, 1), (1, 1)])
def test_partial_images_require_common_ci_before_publication_and_error_reporting(pending, errors):
    jobs = workflow("sync-card-assets.yml")["jobs"]
    steps = {step.get("id"): step for step in jobs['sync']['steps']}
    values = {"github.event_name": "schedule", "inputs.dry_run": False,
        "steps.diff.outputs.has_diff": "true", "needs.sync.outputs.safe": "true",
        "steps.sync_assets.outputs.pending_count": str(pending),
        "steps.sync_assets.outputs.error_count": str(errors)}
    assert condition(steps['asset_commit']['if'], values)
    assert jobs['validate_sync']['uses'] == './.github/workflows/validate.yml'
    assert set(jobs['merge']['needs']) == {'sync', 'validate_sync'}
    merge = next(step for step in jobs['merge']['steps'] if step.get('id') == 'auto_merge')
    assert condition(merge['if'], values)
    assert set(jobs['report']['needs']) == {'sync', 'validate_sync', 'merge', 'deploy'}
    assert not any('sync-pr.py merge' in step.get('run', '') for step in jobs['sync']['steps'])
    assert 'git diff --cached --name-status' in steps['diff']['run']


def test_portrait_schedule_runs_twice_daily_in_korean_time():
    assert workflow("sync-card-assets.yml")["on"]["schedule"] == [{"cron": "23 2,14 * * *"}]


def test_master_polls_repair_pages_and_dispatches_missing_portraits_only_after_merge():
    jobs = workflow("sync-master-data.yml")["jobs"]
    assert condition(jobs["deploy"]["if"], {
        "needs.preflight.result": "success", "needs.preflight.outputs.run_sync": "false",
        "needs.sync.result": "skipped", "needs.merge.result": "skipped", "inputs.dry_run": False,
        "github.event_name": "schedule",
    })
    portrait = jobs["portraits"]
    assert "gh workflow run sync-card-assets.yml" in portrait["steps"][0]["run"]
    for merged, needed in [("true", "true"), ("true", "false"), ("", "true")]:
        assert condition(portrait["if"], {"needs.merge.outputs.merged": merged,
                                          "needs.sync.outputs.portraits_needed": needed}) is (merged == needed == "true")


@pytest.mark.parametrize("preflight,dry_run,expected", [("success", False, True), ("success", True, False), ("failure", False, False)])
def test_deferred_master_never_collects_but_can_reconcile_current_pages(preflight, dry_run, expected):
    jobs = workflow("sync-master-data.yml")["jobs"]
    values = {"needs.preflight.result": preflight, "needs.preflight.outputs.run_sync": "false",
        "needs.preflight.outputs.publication_status": "deferred", "needs.sync.result": "skipped",
        "needs.merge.result": "skipped", "inputs.dry_run": dry_run, "github.event_name": "schedule"}
    assert jobs["preflight"]["outputs"]["publication_status"] == "${{ steps.plan.outputs.status }}"
    assert not condition(jobs["sync"]["if"], values)
    assert not condition(jobs["validate_sync"]["if"], values)
    assert not condition(jobs["portraits"]["if"], values)
    assert condition(jobs["deploy"]["if"], values) is expected


def test_portrait_collection_uses_the_verified_octo_hosted_runner():
    # Ubuntu can pass the public snapshot sync while its Octo fallback returns
    # 403. Keep both game-asset collectors on the verified hosted environment.
    master_jobs = workflow("sync-master-data.yml")["jobs"]
    portrait_job = workflow("sync-card-assets.yml")["jobs"]["sync"]
    assert master_jobs["sync"]["runs-on"] == "macos-15-intel"
    assert portrait_job["runs-on"] == "${{ needs.preflight.outputs.collector }}"
    preflight = workflow("sync-card-assets.yml")["jobs"]["preflight"]
    assert preflight['runs-on'] == 'ubuntu-latest'
    assert "macos-15-intel' if card_count or member_count else 'ubuntu-latest" in next(step["run"] for step in preflight["steps"] if step.get("id") == "plan")
    assert master_jobs["merge"]["runs-on"] == "ubuntu-latest"
    steps = {step["id"]: step for step in portrait_job["steps"] if "id" in step}
    assert "--catalog-cache /tmp/holodori-octo-list.json" in steps["sync_assets"]["run"]
    assert "--catalog-cache /tmp/holodori-octo-list.json" in steps["sync_characters"]["run"]


@pytest.mark.parametrize("name,job", [("sync-master-data.yml", "merge"), ("sync-card-assets.yml", "merge")])
def test_generated_commit_status_requires_successful_validation_and_exact_head(name, job):
    definition = workflow(name)
    assert definition["permissions"]["statuses"] == "write"
    merge = next(step for step in definition["jobs"][job]["steps"] if step.get("id") == "auto_merge")
    script = merge["run"]
    assert script == "python scripts/sync-pr.py merge"
    assert "EXPECTED_HEAD" in merge["env"]
    assert "safe == 'true'" in merge["if"]


@pytest.mark.parametrize("step_name", [
    "Validate transport, cache and CSS regressions",
    "Build optimized Pages artifact",
    "Test optimized public application and actual browser cache",
])
def test_public_static_pipelines_stop_after_failed_node_command(tmp_path, step_name):
    definition = workflow("validate.yml")
    job = definition["jobs"]["public"]
    step = next(step for step in job["steps"] if step.get("name") == step_name)
    workflow_shell = definition.get("defaults", {}).get("run", {}).get("shell")
    job_shell = job.get("defaults", {}).get("run", {}).get("shell", workflow_shell)
    shell = step.get("shell", job_shell)
    # Match Actions: implicit Bash uses -e, while explicit Bash adds pipefail.
    command = ["/bin/bash", "--noprofile", "--norc", "-e"]
    if shell == "bash":
        command += ["-o", "pipefail"]
    else:
        assert shell is None
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / ".local").mkdir()
    calls = tmp_path / "node-calls.txt"
    for name, script in {
        "node": 'echo called >> "$NODE_CALLS"\necho simulated-node-failure >&2\nexit 23\n',
        "python": 'echo called >> "$NODE_CALLS"\nexit 23\n',
        "cp": "exit 0\n",
    }.items():
        stub = bin_dir / name
        stub.write_text("#!/bin/bash\n" + script, encoding="utf-8")
        stub.chmod(0o755)
    result = subprocess.run(
        command + ["-c", step["run"]], cwd=tmp_path,
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
             "NODE_CALLS": str(calls)},
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 23, result.stderr
    assert calls.read_text(encoding="utf-8").splitlines() == ["called"]


@pytest.mark.parametrize("result,exit_code", [("success", 0), ("failure", 1), ("cancelled", 1), ("skipped", 1)])
def test_required_validation_fails_when_workflow_checks_do_not_pass(tmp_path, result, exit_code):
    jobs = workflow("validate.yml")["jobs"]
    assert "workflow_contracts" not in jobs  # Covered once by the full pytest suite.
    assert all(job["runs-on"] == "ubuntu-latest" for job in jobs.values())
    assert any("python -m pytest -q" in step.get("run", "") for step in jobs["app"]["steps"])
    validate = jobs["validate"]
    assert set(validate["needs"]) == {"changes", "metadata", "app", "public", "historical"}
    assert validate["if"] == "always() && !cancelled()"
    gate = next(step for step in validate["steps"] if step.get("name") == "Require all selected checks")
    plan = {"app": True, "public": True, "historical": True}
    needs = {job: {"result": "success"} for job in validate["needs"]}
    needs["app"]["result"] = result
    completed = subprocess.run(
        ["/bin/bash", "-e", "-c", gate["run"]], cwd=ROOT,
        env={**os.environ, "CI_PLAN": json.dumps(plan), "CI_NEEDS": json.dumps(needs)},
        capture_output=True, text=True, timeout=10,
    )
    assert completed.returncode == exit_code, completed.stderr


@pytest.mark.parametrize("name", ["validate.yml"])
def test_pr_validation_does_not_duplicate_push_runs_or_cancel_sync(name):
    definition = workflow(name)
    assert "push" not in definition["on"]
    assert definition["on"]["pull_request"]["branches"] == ["main"]
    assert "workflow_dispatch" in definition["on"]
    group = definition["concurrency"]["group"]
    assert "github.event_name" in group
    assert "github.event.pull_request.number || github.run_id" in group
    cancellation = definition["concurrency"]["cancel-in-progress"].removeprefix("${{").removesuffix("}}")
    for event in ["pull_request", "schedule", "workflow_dispatch"]:
        assert condition(cancellation, {"github.event_name": event}) is (event == "pull_request")
    if name == "validate.yml":
        assert "workflow_call" in definition["on"]
        for trigger in ["workflow_dispatch", "workflow_call"]:
            assert definition["on"][trigger]["inputs"]["full_validation"]["type"] == "boolean"


def test_source_and_built_browser_coverage_are_both_retained_without_duplicate_source_run():
    jobs = workflow("validate.yml")["jobs"]
    validate = jobs["app"]["steps"]
    public = jobs["public"]["steps"]
    app_commands = "\n".join(step.get("run", "") for step in validate)
    assert "node scripts/run-app-validation.mjs" in app_commands
    source_commands = (ROOT / "scripts/run-app-validation.mjs").read_text()
    public_commands = "\n".join(step.get("run", "") for step in public)
    assert source_commands.count('"test-browser-smoke"') == 1
    assert source_commands.count('"test-board-browser"') == 1
    assert '"test-optimizer-client"' not in source_commands  # wrapper owns this test
    assert "node scripts/test-browser-smoke.mjs" not in public_commands
    assert 'BROWSER_SMOKE_ROOT="$PWD/_site"' in public_commands
    assert "node scripts/test-browser-smoke-core.mjs" in public_commands
    assert "node scripts/test-board-browser.mjs" in public_commands


def test_pages_uses_same_build_and_only_runs_production_smoke_after_deployment():
    pages = workflow('pages.yml')['jobs']
    assert pages['smoke']['needs'] == 'deploy'
    assert pages['smoke']['steps'][0]['uses'].startswith('actions/checkout@')
    assert any(step.get('env', {}).get('DEPLOYMENT_SHA') == '${{ github.sha }}' for step in pages['smoke']['steps'])
    ci = workflow('validate.yml')['jobs']['public']['steps']
    for steps in [ci, pages['deploy']['steps']]:
        assert sum('scripts/build-pages-artifact.py' in step.get('run', '') for step in steps) == 1
    deployment_commands = '\n'.join(step.get('run', '') for step in pages['deploy']['steps'])
    assert 'pytest' not in deployment_commands and 'run-core-regressions' not in deployment_commands
    assert not (ROOT / '.github/workflows/static-performance.yml').exists()
    assert not (ROOT / '.github/workflows/production-smoke.yml').exists()


def test_asset_fallback_install_covers_cards_and_member_icons():
    steps = workflow('sync-card-assets.yml')['jobs']['sync']['steps']
    install = next(step for step in steps if step.get('name') == 'Install pinned asset tooling when fallback may be needed')
    for cards, characters, expected in [('0', '0', False), ('1', '0', True), ('0', '1', True)]:
        assert condition(install['if'], {'needs.preflight.outputs.cards_missing': cards,
            'needs.preflight.outputs.members_missing': characters}) is expected


def test_network_diagnostics_aggregate_access_failures_instead_of_failing_each_environment():
    jobs = workflow('check-sync-network.yml')['jobs']
    # Inline diagnostics have no checkout or project dependency file to hash.
    setup = next(step for step in jobs['catalogue']['steps'] if 'setup-python@' in step.get('uses', ''))
    assert 'cache' not in setup['with']
    probe = next(step['run'] for step in jobs['catalogue']['steps'] if step.get('shell') == 'python')
    assert "raise SystemExit" not in probe
    assert jobs['summary']['needs'] == 'catalogue'
    assert any('asset_verified' in step.get('run', '') and 'raise SystemExit' in step.get('run', '') for step in jobs['summary']['steps'])


@pytest.mark.parametrize('verified,expected_status', [(False, 1), (True, 0)])
def test_network_summary_requires_an_actual_verified_download(tmp_path, verified, expected_status):
    summary = workflow('check-sync-network.yml')['jobs']['summary']
    script = next(step['run'] for step in summary['steps'] if step.get('shell') == 'python')
    for runner in ['ubuntu-latest', 'macos-15-intel']:
        directory = tmp_path / 'reports' / f'catalogue-{runner}'
        directory.mkdir(parents=True)
        row = {'runner': runner, 'ok': runner == 'macos-15-intel',
               'asset_verified': verified and runner == 'macos-15-intel'}
        (directory / 'catalogue.json').write_text(json.dumps([row]))
    completed = subprocess.run([sys.executable, '-c', script], cwd=tmp_path,
        env={**os.environ, 'GITHUB_STEP_SUMMARY': str(tmp_path / 'summary.md')}, capture_output=True)
    assert completed.returncode == expected_status


@pytest.mark.parametrize('result,expected_status', [('success', 0), ('failure', 1), ('cancelled', 1), ('skipped', 1)])
def test_network_summary_does_not_hide_a_probe_execution_failure(tmp_path, result, expected_status):
    summary = workflow('check-sync-network.yml')['jobs']['summary']
    script = next(step['run'] for step in summary['steps'] if step.get('name') == 'Require complete network probes')
    completed = subprocess.run(['/bin/bash', '-e', '-c', script], cwd=tmp_path,
        env={**os.environ, 'PROBE_RESULT': result}, capture_output=True)
    assert completed.returncode == expected_status


@pytest.mark.parametrize("reuse,should_run", [("true", False), ("false", True), ("", True)])
def test_only_expensive_suites_can_be_skipped_with_explicit_matching_proof(reuse, should_run):
    steps = workflow("validate.yml")["jobs"]["app"]["steps"]
    for step_name, proof_id in [("Validate recommendation inventories", "recommendation_validation")]:
        step = next(step for step in steps if step.get("name") == step_name)
        assert condition(step["if"], {f"steps.{proof_id}.outputs.reuse": reuse}) is should_run
        assert "continue-on-error" not in step
    # The production regression group and source browser checks always run.
    scoring = next(step for step in steps if step.get("name") == "Validate scoring, search and source browser regressions")
    assert "if" not in scoring and "continue-on-error" not in scoring
    assert "node scripts/run-app-validation.mjs" in scoring["run"]


@pytest.mark.parametrize("fail_index", [None, 0, 8, 10, -1])
def test_shared_production_regressions_preserve_process_isolation_and_stop_on_failure(tmp_path, fail_index):
    script = (ROOT / "scripts/run-core-regressions.mjs").read_text()
    tests = re.findall(r'"(scripts/test-[\w-]+\.mjs)"', script)
    assert len(tests) == len(set(tests))
    assert "scripts/test-holiday-master-scoring.mjs" in tests
    if fail_index == -1:
        fail_index = len(tests) - 1
    assert tests.count("scripts/test-unit-support-costumes.mjs") == 1
    assert (ROOT / "scripts/run-app-validation.mjs").read_text().count('"run-core-regressions"') == 1
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/run-core-regressions.mjs").write_text(script)
    for index, name in enumerate(tests):
        (tmp_path / name).write_text(
            'import { appendFileSync } from "node:fs";\n'
            f'appendFileSync("calls.txt", {json.dumps(name + chr(10))});\n'
            f'process.exit({23 if index == fail_index else 0});\n'
        )
    completed = subprocess.run([shutil.which("node"), "scripts/run-core-regressions.mjs"],
                               cwd=tmp_path, capture_output=True, text=True, timeout=15)
    assert completed.returncode == (0 if fail_index is None else 23), completed.stderr
    assert (tmp_path / "calls.txt").read_text().splitlines() == tests[:None if fail_index is None else fail_index + 1]


def test_master_dry_run_transfers_and_validates_exact_candidate_without_push():
    jobs = workflow("sync-master-data.yml")["jobs"]
    steps = jobs["sync"]["steps"]
    by_name = {step.get("name"): step for step in steps}
    for dry_run in (False, True):
        values = {"steps.diff.outputs.has_diff": "true", "inputs.dry_run": dry_run}
        assert condition(by_name["Commit validation candidate"]["if"], values)
        assert condition(by_name["Push non-dry-run validation candidate"]["if"], values) is not dry_run
        assert condition(by_name["Bundle dry-run validation candidate without pushing"]["if"], values) is dry_run
        assert condition(by_name["Upload dry-run validation candidate"]["if"], values) is dry_run
    assert "git push" not in by_name["Commit validation candidate"]["run"]
    assert "git push" not in by_name["Bundle dry-run validation candidate without pushing"]["run"]
    validate = jobs["validate_sync"]["with"]
    assert validate["candidate_artifact"] == "${{ inputs.dry_run && 'master-sync-candidate' || '' }}"
    assert validate["full_validation"] == "${{ inputs.dry_run == true }}"
    for validation_job in workflow("validate.yml")["jobs"].values():
        checkout, restore, *_ = validation_job["steps"]
        assert checkout["with"]["ref"] == "${{ inputs.candidate_artifact && github.sha || inputs.checkout_ref || github.sha }}"
        assert restore["uses"] == "./.github/actions/restore-sync-candidate"
        assert restore["with"] == {"artifact": "${{ inputs.candidate_artifact }}", "sha": "${{ inputs.checkout_ref }}"}


def test_dry_run_bundle_restores_exact_sha_on_shallow_checkout(tmp_path):
    def git(*args, cwd, **kwargs):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, **kwargs).stdout.strip()
    source = tmp_path / "source"
    source.mkdir()
    git("init", cwd=source)
    git("config", "user.name", "fixture", cwd=source)
    git("config", "user.email", "fixture@example.invalid", cwd=source)
    git("commit", "--allow-empty", "-m", "baseline", cwd=source)
    base = git("rev-parse", "HEAD", cwd=source)
    checking = tmp_path / "checking"
    git("clone", "--depth=1", source.as_uri(), str(checking), cwd=tmp_path)
    (source / "manifest.json").write_text('{"master":"new"}')
    git("add", "manifest.json", cwd=source)
    git("commit", "-m", "candidate", cwd=source)
    candidate = git("rev-parse", "HEAD", cwd=source)
    runner_temp = tmp_path / "runner"
    artifact = runner_temp / "master-sync-candidate"
    artifact.mkdir(parents=True)
    step = next(step for step in workflow("sync-master-data.yml")["jobs"]["sync"]["steps"]
                if step.get("name") == "Bundle dry-run validation candidate without pushing")
    # Upload/download Actions preserve the file inside the artifact directory.
    cmd = step["run"].replace("$RUNNER_TEMP", str(artifact))
    subprocess.run(["bash", "-e", "-c", cmd], cwd=source, check=True, capture_output=True)
    restore = yaml.load((ROOT / ".github/actions/restore-sync-candidate/action.yml").read_text(),
                        Loader=yaml.BaseLoader)["runs"]["steps"][-1]["run"]
    env = {**os.environ, "RUNNER_TEMP": str(runner_temp)}
    bad = subprocess.run(["bash", "-c", restore], cwd=checking, env={**env, "EXPECTED_HEAD": base},
                         capture_output=True)
    assert bad.returncode != 0
    assert git("rev-parse", "HEAD", cwd=checking) == base
    subprocess.run(["bash", "-c", restore], cwd=checking, env={**env, "EXPECTED_HEAD": candidate},
                   check=True, capture_output=True)
    assert git("rev-parse", "HEAD", cwd=checking) == candidate
    assert (checking / "manifest.json").read_text() == '{"master":"new"}'


def test_only_common_ci_certifies_candidates_and_dry_run_has_no_status_write():
    jobs = workflow('validate.yml')['jobs']
    steps = jobs['validate']['steps']
    certify = next(step for step in steps if step.get('name') == 'Record successful validation of the exact sync candidate')
    gate = next(step for step in steps if step.get('name') == 'Require all selected checks')
    assert steps.index(gate) < steps.index(certify)
    assert not condition(certify['if'], {'inputs.checkout_ref': 'a'*40, 'inputs.candidate_artifact': 'asset-sync-candidate'})
    assert condition(certify['if'], {'inputs.checkout_ref': 'a'*40, 'inputs.candidate_artifact': ''})
    assert '/statuses/' not in (ROOT/'scripts/sync-pr.py').read_text()


def test_image_ci_failure_cannot_publish_or_dispatch_deployment():
    jobs = workflow('sync-card-assets.yml')['jobs']
    assert jobs['merge']['if'] == 'inputs.dry_run != true'  # implicit success() on both needs
    for result in ('failure', 'skipped', 'cancelled'):
        assert not condition(jobs['deploy']['if'], {
            'github.event_name': 'schedule', 'inputs.dry_run': False,
            'needs.sync.result': 'success', 'needs.sync.outputs.has_diff': 'true',
            'needs.merge.result': result, 'needs.merge.outputs.merged': '',
        })
    for name in ('sync-card-assets.yml', 'sync-master-data.yml'):
        job = workflow(name)['jobs']['validate_sync']
        assert job['permissions']['statuses'] == 'write'


def test_master_hold_is_visible_and_collection_is_bound_to_the_preflight_receipt():
    jobs = workflow("sync-master-data.yml")["jobs"]
    hold = jobs["report_hold"]
    assert hold["needs"] == "preflight" and hold["permissions"] == {}
    assert hold["if"] == "needs.preflight.outputs.publication_status == 'deferred'"
    assert "exit 1" in hold["steps"][0]["run"]
    assert jobs["preflight"]["outputs"]["publication_proof"] == "${{ steps.plan.outputs.publication_proof }}"
    step = next(s for s in jobs["sync"]["steps"] if s.get("id") == "sync")
    assert step["env"]["EXPECTED_MASTER_PROOF"] == "${{ needs.preflight.outputs.publication_proof }}"
