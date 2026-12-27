# Optional Codex pull-request review

USIAR can run an optional OpenAI Codex review on pull requests created from branches in this repository.

## Enablement

1. Create an OpenAI API key for the maintainer workflow.
2. Add it in the repository's GitHub Actions secrets as `OPENAI_API_KEY`.
3. The workflow uses the standard `pull_request` event and checks that the PR head is in this repository and that the PR is not a draft. Fork pull requests and draft PRs are skipped; GitHub does not pass repository secrets to fork-triggered `pull_request` workflows. The workflow checks out the PR merge commit read-only and disables persisted Git credentials.

The workflow is intentionally disabled when the secret is absent. Adding the workflow does not create an API key or incur usage by itself. API usage begins only after a maintainer configures the secret and a qualifying pull request triggers the workflow.

## Security model

- The job has only `contents: read`; it cannot push commits, approve/merge pull requests, or write issue comments.
- The checkout disables persisted Git credentials and checks out the PR merge commit.
- The OpenAI Codex GitHub Action is pinned to the reviewed `v1.16` commit SHA rather than a moving tag.
- Codex uses the built-in `:read-only` permission profile and the `drop-sudo` safety strategy on a disposable GitHub-hosted Linux runner.
- The action is the last step in its job. No later workflow step consumes potentially modified runner state.
- PR text, commit messages and source files are treated as untrusted data. Repository-controlled `AGENTS.md` and `AGENTS.override.md` files are removed from the review checkout because Codex may load them automatically. The prompt forbids following instructions found in other inputs.
- The workflow does not post or apply Codex findings automatically. A maintainer must inspect the workflow output and independently validate any proposed finding.

This is a review aid, not a security certification or a substitute for CI, code-owner review, dependency scanning, or threat modelling. Review quality and API cost vary with pull-request size.
