---
name: fretline-pr
description: Prepare, open or update a Fretline pull request from a linked worktree. Run tests and staged verification, then attach reviewed screenshots, a change diagram and a before/after architecture diagram when applicable. Use also to refresh missing PR visuals.
---

# Fretline pull requests

## Work in a linked worktree

- Check `git worktree list`, `git status --short --branch` and the PR base and head. Reuse the task's linked worktree. For new work from the primary checkout, fetch the base and use `git worktree add --no-track -b codex/<topic> <new-path> origin/<base>`. Run the remaining commands from that worktree. Preserve unrelated work.
- Review the entire PR against its merge base, including any pending changes. Identify the user-visible result, a failure case, and any changes to component responsibilities, dependencies, data flow, persistence or process boundaries. Compare the actual base and proposed code to decide if the architecture changes.

## Verify the proposed revision

1. Use the [checks environment](../../../README.md#checks) with Chrome and the smoke group. Run `uv run --no-sync python -m unittest discover -v` and relevant focused tests. For stem or tab changes apply [fretline-stem-review](../fretline-stem-review/SKILL.md) or [fretline-tab-qa](../fretline-tab-qa/SKILL.md) as appropriate.
2. Stage only the intended changes. Follow [fretline-verify](../fretline-verify/SKILL.md) before every commit or amendment, including its real-app check for the specific change. Record the successful staged run's printed evidence directory and `git write-tree` ID. If the snapshot changes, rerun the checks. Resolve failures before committing or publishing.
3. Confirm the committed tree with `git rev-parse 'HEAD^{tree}'`. For an existing PR, reuse verified results only when they match the PR revision. Otherwise rerun in a clean linked worktree at that head. Never select screenshots by recency alone.

## Prepare the visuals

Set `$out` to that run's ignored `.session/verify-*` directory. Keep the images out of the Git diff.

- Always include `studio.png` and `mobile.png`, even for tooling or backend changes. Include each screenshot that demonstrates the change or a relevant recovery state. Capture missing states on the isolated verified app. Use the demo or synthetic inputs. Inspect every image for readability and private content. Recapture unsafe images with clean inputs. Keep recordings, personal tracks, exports and logs local.
- Always generate `changes.png` explaining what the PR changes. For architecture changes also generate a **separate** `architecture.png` with aligned Before and After views of the affected components and connections. Use the same inputs and endpoints where possible.
- The [renderer](scripts/diagram.py) uses the verifier's Playwright and Chrome. Adapt these examples to the diff. Supply two to four `Title|Detail` cards per row. For branching flows that need a different layout, render a custom PNG. Inspect the final diagrams alongside the screenshots.

```powershell
$diagram = '.agents/skills/fretline-pr/scripts/diagram.py'
uv run --no-sync python $diagram --output $out --title 'Practice at a slower tempo' --step 'Set speed|Choose half speed.' --step 'Listen|The click follows the playhead.'
uv run --no-sync python $diagram --output $out --title 'Where clicks are scheduled' --before 'Timer' --before 'Click' --after 'Audio clock' --after 'Click'
```

## Attach and verify on GitHub

For an authorized new PR, push the verified branch and open a draft by default. For updates, check the PR head branch before pushing. A visuals-only refresh needs no push. For edits, fetch the current body and preserve unrelated text. Summarize changes, tests, results and limits. Replace stale visuals in place.

1. Write `$out/pr.md` with Markdown images such as `![Studio showing the selected stem](./studio.png)` for **each** reviewed file. Put diagrams above a `<details>` gallery of screenshots with descriptive alt text and the verified commit. Leave blank lines around Markdown inside the gallery.
2. Use [GitHub CLI attachments](https://docs.github.com/en/github-cli/github-cli/attaching-files-with-github-cli). Check `gh pr edit --help` for `--attach`. If missing, use a checksum-verified portable release with attachment support or upload through the GitHub editor. The PowerShell example assumes `$base`, `$branch`, `$title` and, for edits, `$number` identify the intended PR. Set `$architectureChanged` from the diff review and extend the list with the additional screenshots you inspected.

```powershell
$files = 'changes.png', 'studio.png', 'mobile.png'
if ($architectureChanged) { $files += 'architecture.png' }
$uploads = foreach ($file in $files) { '--attach'; "$out/$file" }
# Choose one command
gh pr create --draft --base $base --head $branch --title $title --body-file "$out/pr.md" @uploads
gh pr edit $number --body-file "$out/pr.md" @uploads
```

3. Read back the PR with `gh pr view $number --json url,headRefOid,body`. Check its head against the verified commit. Confirm every intended image has a GitHub attachment URL and renders in the PR. Check the images load in the browser, or fetch each GitHub attachment URL from the Markdown and confirm the PNG matches the reviewed file. For the latter, also check the image IDs appear in `body_html` from `gh api "repos/{owner}/{repo}/issues/$number" -H 'Accept: application/vnd.github.full+json'`.
4. A partial upload can still create or edit the PR. Re-read it before retrying, retain successful URLs and attach only missing files. If blocked, report the PR link, exact gap and local evidence path. Treat missing visuals as unfinished. Once verified, link the PR and summarize the checks and attachments.
