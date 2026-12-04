# Organization Default Configuration (`.github`)

This repository holds organization-wide default community health files, issue templates, and pull request templates for **UCB-OIT-IAM**.

## How Inheritance Works
- **Automatic Fallback:** Any repository in this organization without its own version of these files will automatically inherit the defaults defined here.
- **Local Overrides:** Creating a local version of a file (e.g., `.github/PULL_REQUEST_TEMPLATE.md` or `CONTRIBUTING.md`) in an individual repository completely overrides the organization default.
- **Issue Templates:** If a repository defines its own `.github/ISSUE_TEMPLATE/` folder, all organization-level issue templates are ignored for that repository.

## Updating Defaults
Changes to this repository affect all repositories across the organization. Please open an issue or pull request for review by DEVs.

## Reusable Maven verification

[`.github/workflows/maven-verify.yml`](.github/workflows/maven-verify.yml) checks out the calling repository, installs Temurin Java, caches Maven dependencies, and runs the caller's Maven Wrapper with `verify`. It runs on `ubuntu-latest` with `contents: read` and requires no additional secrets. Maven output is quiet, with transfer progress disabled and logging set to ERROR.

| Input | Default | Purpose |
| --- | --- | --- |
| `java-version` | `'21'` | Temurin JDK version |
| `working-directory` | `'.'` | Project directory containing `pom.xml` and an executable `mvnw`; also scopes the Maven cache dependency paths |

Keep event triggers in each application's workflow and call verification as a job:

```yaml
name: CI

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  verify:
    uses: cub-oit-iam/.github/.github/workflows/maven-verify.yml@main
    with:
      java-version: '17'
      # working-directory: service
```

Jobs that depend on verification can continue using `needs: verify`. A caller may add a job-level condition, such as `if: github.event_name == 'push'`, without changing the shared workflow. Both PR verification and branch-deployment verification can use it. Manual release recovery also verifies the selected tag inside the release-image workflow.

Publish this workflow to the shared repository's `main` branch before merging callers that reference it. If the shared repository is private, allow the calling repositories under **Settings → Actions → General → Access** and ensure their Actions policies permit the shared workflow. `@main` matches the existing semantic-release reference; callers can pin a published commit SHA for controlled upgrades. Reusable workflows add a nested job to check names, so confirm the actual names after the first run and update required status checks before merging.

The calling project must keep its Maven Wrapper, POM, and tests in its own repository. Projects that require private dependency credentials or additional build settings need an explicit extension to this workflow; those credentials are not inherited automatically. See [GitHub's reusable workflow documentation](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows).

## Shared application workflows

| Workflow | Purpose | Required inputs |
| --- | --- | --- |
| `maven-ci-release.yml` | Verify PRs and main pushes; on main, calculate a release tag and publish its image | `image-repository` |
| `maven-jib-release.yml` | Publish an existing `vX.Y.Z` Git tag with Jib; reject existing image tags and validate the digest | `image-repository`, `tag` |
| `maven-openshift-cronjob-deploy.yml` | Verify/build branch images or promote existing images, then deploy a JKube CronJob | `image-repository`, `application-name`, `namespace` |
| `semantic-pr.yml` | Validate conventional PR titles | None |

All Maven workflows default to Temurin Java 21; callers may set `java-version`. CI, release-image publication, and deployment currently expect the Maven Wrapper and `pom.xml` at the repository root. Standalone `maven-verify.yml` additionally supports `working-directory`.

### CI and release configuration

A calling application's CI workflow keeps its events and supplies its image repository:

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
      image-repository: ghcr.io/cub-oit-iam/my-application
```

The permissions include those required by the existing nested `maven-semantic-release.yml`; it requests PR write permission even when automatic SNAPSHOT PR creation is disabled. PRs run verification; release/tag/image publication only runs on a push to `main`.

Each caller must provide `.releaserc.json`. For tag-only image releases, use:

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

This configuration creates Git tags, reports `version` through the release step's `GITHUB_OUTPUT`, and leaves POM versions unchanged. It does not publish Maven artifacts, create GitHub Release pages, or create SNAPSHOT branches/PRs. Conventional `fix` and `feat` commits produce patch and minor releases; breaking changes produce major releases. Commits that do not warrant a release skip image publication. `maven-ci-release.yml` reads the semantic workflow's `release-version` output and publishes `v<release-version>` from the verified caller commit. This orchestration expects stable `vX.Y.Z` tags; applications with other tag formats or release strategies should compose the individual workflows instead.

For manual release-image recovery, call `maven-jib-release.yml` from a local `workflow_dispatch` workflow with `tag`, `image-repository`, and `java-version`. Its optional `sha` checks the tagged commit; `verify` defaults to true and should remain enabled for manual recovery. Only the CI orchestration disables it after successful verification. The tag must point to a commit on `main`. The image workflow returns an `image` output containing its tag and digest. Configure the caller's `GITHUB_TOKEN` with `contents: read` and `packages: write`, and grant that repository access to its GHCR package.

### OpenShift Deployment promotion

Use [`openshift-deployment.yml`](.github/workflows/openshift-deployment.yml) to promote an existing GHCR image by digest to a named container and verify the rollout. An optional Kustomize overlay supports initial deployment and manifest updates. See the [caller example and prerequisites](USING-WORKFLOWS.md#deploy-an-existing-image-to-an-openshift-deployment).

### OpenShift CronJob deployment

Keep branch-push and manual-dispatch events in the application workflow. A calling job supplies:

```yaml
jobs:
  deploy:
    uses: cub-oit-iam/.github/.github/workflows/maven-openshift-cronjob-deploy.yml@main
    permissions:
      contents: read
      packages: write
    with:
      java-version: '17'
      image-repository: ghcr.io/cub-oit-iam/my-application
      application-name: my-application
      namespace: oit-iam-integration-svc-${{ inputs.environment || 'dev' }}
      environment: ${{ inputs.environment || 'dev' }}
      image-tag: ${{ inputs.image_tag || '' }}
      refresh-manifests: ${{ inputs.refresh_manifests == true }}
      manifest-ref: ${{ inputs.manifest_ref || '' }}
```

The caller defines manual inputs named `environment` (dev/test/prod), `image_tag`, `refresh_manifests`, and optional string `manifest_ref`; the names are translated to reusable-workflow inputs in `with`. Feature-branch pushes verify and publish a SNAPSHOT image before deploying to dev. Manual dispatch resolves an existing image without rebuilding it. Prod requires `main` and a stable `vX.Y.Z` image tag. All deployments use immutable image digests. A push or explicit refresh regenerates manifests; an existing CronJob otherwise receives only image, image-pull Secret, and `APP_ENV` changes. A missing CronJob triggers initial manifest generation. Supply `manifest-ref` to select a manifest branch, tag, or SHA independently of the image; this also forces manifest regeneration, even when `refresh-manifests` is false. For example, `image-tag: v1.0.0` and `manifest-ref: main` apply current main manifests with the existing release image. Leave `manifest-ref` empty to preserve the default: stable image tags use their matching Git tag, and other images use the selected workflow ref. The override is only supported for manual deployments; production still requires dispatch from `main` with a stable release image.

Optional inputs are `environment` (default `dev`), `image-tag` (empty), `manifest-ref` (empty), `refresh-manifests` (false), `java-version` (`21`), `runner-group` (`iam-openshift-deploy`), `image-pull-secret` (`ucb-iamadmin-imagepull`), and `external-secrets` (true). The deployment job uses the chosen GitHub environment and runs on the configured runner group with labels `self-hosted`, `linux`, and `openshift-deploy`. The calling repository must be allowed to use that group, and the runner ServiceAccount needs namespace-local deployment permissions. No runner registration PAT or OpenShift credential is passed through application workflows. Concurrency serializes deployments per target namespace within each calling repository; it does not coordinate separate repositories.

This workflow supports the established **CronJob** conventions, not Deployment/StatefulSet workloads. Applications must provide `dev`, `test`, and `prod` Maven profiles plus an `openshift` profile with JKube and accept `-Ddeploy.image`. The shared workflow supplies `-Djkube.namespace` from `namespace`. Generated resources must use these filenames under `target/classes/META-INF/jkube/openshift`:

- `<application-name>-serviceaccount.yml`
- `<application-name>-configmap.yml`
- `<application-name>-cronjob.yml`
- `<application-name>-secretstore-cr.yml` and `<application-name>-externalsecret-cr.yml` when `external-secrets` is true

The CronJob's application container must be first and named `<application-name>`. Promotion sets its `APP_ENV` to the selected environment. External Secrets readiness waits use `<application-name>-secretstore` and `<application-name>-externalsecret`. Set `external-secrets: false` for applications that provision secrets another way. Application schedules, resource templates, Vault paths, and runtime credentials stay in application repositories/namespaces.

### PR titles and rollout

Call `semantic-pr.yml` from a local `pull_request` workflow that includes `opened`, `edited`, `synchronize`, and `reopened`; grant `pull-requests: read`. It uses the caller's built-in `GITHUB_TOKEN` without extra secrets.

Publish these workflow files together to this repository's `main` before updating consumers that reference `@main`; nested local workflow calls resolve from the same shared commit. The application retains only triggers and input values in its caller files. Confirm nested required check names and update branch protection after validation. Pin published SHAs if consumers should upgrade independently. `.github/actionlint.yaml` declares the organization's `openshift-deploy` runner label for local workflow linting.

### Testing manifest source selection

```bash
python3 -m pip install -r tests/requirements.txt
python3 -m unittest discover -s tests -p 'test_*.py'
```

The tests execute the workflow's Bash source-selection logic with mocked OpenShift commands; they do not access a cluster or publish images.
