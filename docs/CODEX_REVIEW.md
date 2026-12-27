# Optional Codex pull-request review

USIAR includes an optional OpenAI Codex review workflow for maintainer-authored pull requests.

## Enablement

1. Create an OpenAI API key for the maintainer workflow.
2. Add it in the repository's GitHub Actions secrets as `OPENAI_API_KEY`.
3. Open a non-draft pull request authored by the repository owner from a branch in this repository.

The workflow uses the standard `pull_request` event and requires both a same-repository head branch and an author matching `github.repository_owner`. Fork PRs, PRs opened by other contributors, and draft PRs are skipped. The workflow is intentionally disabled when the secret is absent. Adding the workflow does not create a key or incur API use by itself.

## Security model

- The job has only `contents: read`; it cannot push commits, approve/merge pull requests, or write issue comments.
- Checkout disables persisted Git credentials and uses the pull-request merge commit.
- The Codex action is pinned to the reviewed `v1.16` commit SHA rather than a moving tag.
- Codex uses the built-in `:read-only` permission profile and `drop-sudo` safety strategy on a disposable GitHub-hosted runner.
- The action is the final workflow step. No later step consumes modified runner state.
- Repository-controlled `AGENTS.md` and `AGENTS.override.md` files are removed before review because Codex may load them automatically. PR text, source, fixtures, commits and generated artifacts are treated as untrusted input.
- The workflow never posts or applies findings automatically. A maintainer must independently inspect and validate each finding.

This is a review aid, not a security certification or a substitute for CI, code-owner review, dependency scanning, threat modelling or an external penetration test. Review quality and API cost depend on the change size.
