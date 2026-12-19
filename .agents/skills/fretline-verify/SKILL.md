---
name: fretline-verify
description: Verify staged Fretline changes end to end in the actual studio before every Codex commit or amend, including direct commits without a PR. Use for explicit requests to verify the running app too.
---

# Verify Fretline before committing

## Decide what would prove the change

Review `git status --short` and `git diff --cached` against the request. Stage only the intended changes when preparing an authorized commit. For an amend include the original commit in the review. Identify a user action, the visible or audible result expected, and a failure or adjacent behavior worth checking. For a bug fix, reproduce the original failure when practical.

## Run the staged app

From the repository root run

```powershell
uv run --no-sync python -m tests.verify
```

Use the environment described in [README](../../../README.md#checks) with Playwright and Chrome. In a linked worktree you can reuse the primary checkout's Python executable and pass `--models PATH` pointing at its .models directory. Keep the working directory here. Use `--working-tree` for exploration before staging.

The default command runs the staged scripts and assets on a private loopback port with temporary audio. It exercises the generated demo, rejected playlist, fresh upload, separation, WAV download, retuning, channel and capo changes, export, playback, mobile layout and reset. Avoid pointing tests/smoke.py at the user's live studio. Keep recordings and raw artifacts local. For pull requests, attach reviewed screenshots and diagrams using [fretline-pr](../fretline-pr/SKILL.md).

## Verify the actual change

Identify the assertion in [tests/smoke.py](../../../tests/smoke.py) that would fail if the change broke. If the scenario is missing, extend the browser journey or drive the changed path separately on an isolated instance of the staged app. Use real inputs, models and downloads. Test a relevant boundary or recovery path. Unit tests and a passing baseline alone cannot establish an uncovered result.

- For UI changes, inspect the new desktop and mobile screenshots in the printed evidence directory. Interact with the affected control and check the resulting state.
- For audio and tab changes, check the affected model, passage and settings. Use [stem review](../fretline-stem-review/SKILL.md) or [tab QA](../fretline-tab-qa/SKILL.md) as appropriate. The demo's quiet guitar estimate and an advancing playback clock cannot establish sound quality.
- For YouTube imports, the default run only tests rejection. Set `FRETLINE_TEST_YOUTUBE` to a permitted single video for a real import when relevant. For launcher changes, exercise the launcher itself in an isolated copy.
- For docs and tooling, run the baseline and exercise the changed instructions or command. For verification changes, demonstrate a meaningful failure as well as success.

## Commit decision

Require a successful staged run and evidence for the changed behavior. If a check fails, inspect the notice, screenshot, console and traceback, correct the cause and rerun. If blocked, report the exact gap and leave the commit pending. Recheck the staged diff before committing and rerun if it changed. Summarize what ran, what was observed, the local evidence path and remaining limits. This skill grants no permission to commit or push.
