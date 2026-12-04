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
| `openshift-deployment.yml` | Manual dispatch | `image-repository`, `image-tag`, `application-name`, `namespace`; `contents: read`, `packages: read` |
| `semantic-pr.yml` | PR: opened, edited, synchronize, reopened | No inputs; `pull-requests: read` |

For CronJob deployment:

- Pass `environment` (`dev`/`test`/`prod`), manual `image-tag`, and boolean `refresh-manifests`. Optional `manifest-ref` selects a branch/tag/SHA and automatically refreshes manifests: use `main` with image `v1.0.0` for a configuration-only deployment. Leave it empty to use the matching Git tag for release images. Expose it as a string `manifest_ref` in manual dispatch and map it to `manifest-ref`.
- Provide Maven environment profiles plus `openshift`; follow the [JKube filename conventions](README.md#openshift-cronjob-deployment). Deployment/StatefulSet workloads are not supported.
- Allow the repo in runner group `iam-openshift-deploy`; grant its runner ServiceAccount access in each target namespace.
- Create GitHub environments, target-namespace application secrets, and the GHCR pull Secret. Set `external-secrets: false` if unused.
- Keep runner infrastructure and registration credentials out of application repos.

Run a PR verification and dev deployment; confirm nested check names before updating branch protection. Use published commit SHAs instead of `@main` when upgrades must be explicit.

## Deploy an existing image to an OpenShift Deployment

Call [openshift-deployment.yml](.github/workflows/openshift-deployment.yml) from a manual workflow in the application repository. This example promotes an image to an existing development Deployment:

```yaml
name: Promote development image
on:
  workflow_dispatch:
    inputs:
      image_tag:
        description: Existing GHCR image tag
        type: string
        required: true
      image_digest:
        description: Expected SHA-256 image digest
        type: string
        required: false
permissions:
  contents: read
  packages: read
jobs:
  deploy:
    uses: cub-oit-iam/.github/.github/workflows/openshift-deployment.yml@main
    with:
      image-repository: ghcr.io/cub-oit-iam/example-service
      image-tag: ${{ inputs.image_tag }}
      image-digest: ${{ inputs.image_digest }}
      application-name: example-service
      namespace: example-service-dev
      environment: dev
```

- The workflow resolves the tag to a digest before the environment approval and rejects a different digest when `image-digest` is supplied. It updates the named container and waits up to five minutes for rollout. `container-name` defaults to `application-name`. The workflow returns the verified `image` as `repository@sha256:...`.
- For an initial deployment or a manifest refresh, set `kustomize-overlay` to a directory such as `k8s/overlays/dev`. Set the target container's image to `application-image` in the overlay or its base. The workflow renders the calling repository's dispatch commit, substitutes the resolved digest, and checks the bundle with an OpenShift server dry run before applying it. The application owns the overlay, including image-pull secret references and any ConfigMap, Service, Route, or other resources. Provision any external dependencies needed for server validation and rollout.
- Configure package read access for the calling repository's token and GHCR pull access for the workload. Allow the application repository in the `iam-openshift-deploy` runner group and bind the runner ServiceAccount in each target namespace. For image-only promotions it needs to read, patch, and watch Deployments. For an overlay it also needs permission to read, create, and patch the resources being applied.
- Bind each GitHub environment to its intended namespace in the caller. Configure environment approvals and branch restrictions for test and production as appropriate. The shared workflow requires production dispatches from `main` and a stable `vX.Y.Z` tag.
