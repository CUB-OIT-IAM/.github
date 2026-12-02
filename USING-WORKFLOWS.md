# Adopt the shared workflows

1. Publish the shared workflows to `cub-oit-iam/.github` → `main` first.
2. Allow the consuming repo under the shared repo's **Settings → Actions → General → Access** if private.
3. Add caller files under the consuming repo's `.github/workflows/`. Keep triggers there.

## CI and image releases

Add `ci.yml`; replace the image repository and Java version:

```yaml
name: CI & Release
on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
permissions:
  contents: read
jobs:
  ci:
    uses: cub-oit-iam/.github/.github/workflows/maven-ci-release.yml@main
    permissions:
      contents: write
      packages: write
      pull-requests: write
    with:
      java-version: '17'
      image-repository: ghcr.io/cub-oit-iam/REPLACE-ME
```

Requires root-level `pom.xml`, executable `mvnw`, Jib, GHCR package access, and `.releaserc.json`:

```json
{
  "branches": ["main"],
  "tagFormat": "v${version}",
  "plugins": [
    ["@semantic-release/commit-analyzer", {"preset": "conventionalcommits"}],
    ["@semantic-release/exec", {
      "successCmd": "printf 'version=${nextRelease.version}\\n' >> \"$GITHUB_OUTPUT\""
    }]
  ]
}
```

PRs verify. Main pushes create release tags/images when commits warrant it; POM versions stay unchanged.

## Other callers

Use `cub-oit-iam/.github/.github/workflows/<file>@main` at job level:

| Shared file | Caller trigger | Inputs / permissions |
| --- | --- | --- |
| `maven-verify.yml` | PR/push | Optional `java-version`, `working-directory`; `contents: read` |
| `maven-jib-release.yml` | Manual dispatch | `image-repository`, `tag`; optional `sha`, `java-version`; `contents: read`, `packages: write`; keep `verify: true` |
| `maven-openshift-cronjob-deploy.yml` | Non-main push/manual dispatch | `image-repository`, `application-name`, `namespace`; `contents: read`, `packages: write` |
| `semantic-pr.yml` | PR: opened, edited, synchronize, reopened | No inputs; `pull-requests: read` |

For CronJob deployment:

- Pass `environment` (`dev`/`test`/`prod`), manual `image-tag`, and boolean `refresh-manifests`.
- Provide Maven environment profiles plus `openshift`; follow the [JKube filename conventions](README.md#openshift-cronjob-deployment). Deployment/StatefulSet workloads are not supported.
- Allow the repo in runner group `iam-openshift-deploy`; grant its runner ServiceAccount access in each target namespace.
- Create GitHub environments, target-namespace application secrets, and the GHCR pull Secret. Set `external-secrets: false` if unused.
- Keep runner infrastructure and registration credentials out of application repos.

Run a PR verification and dev deployment; confirm nested check names before updating branch protection. Use published commit SHAs instead of `@main` when upgrades must be explicit.
