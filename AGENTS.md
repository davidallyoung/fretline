# Before committing

Run [$fretline-verify](.agents/skills/fretline-verify/SKILL.md) before every
Codex commit, including amendments and direct commits without a pull request.
Verify the staged snapshot and exercise the behavior changed by the diff in
the real app. If verification fails or is blocked, leave the commit pending
and report the reason. Rerun after changing what will be committed.
