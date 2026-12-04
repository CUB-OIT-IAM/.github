"""Exercise the reusable workflow's Bash without a cluster or image registry."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


WORKFLOW_PATH = (
    Path(__file__).resolve().parents[1]
    / '.github/workflows/maven-openshift-cronjob-deploy.yml'
)
WORKFLOW = yaml.safe_load(WORKFLOW_PATH.read_text())


def script_for(job_name, step_name):
    return next(
        step['run']
        for step in WORKFLOW['jobs'][job_name]['steps']
        if step.get('name') == step_name
    )


class ManifestRefTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.output_path = Path(self.temporary_directory.name) / 'github-output'
        self.environment = {
            **os.environ,
            'GITHUB_OUTPUT': str(self.output_path),
            'GITHUB_EVENT_NAME': 'workflow_dispatch',
            'GITHUB_REF': 'refs/heads/main',
            'GITHUB_REF_NAME': 'main',
            'MANIFEST_REF': '',
            'IMAGE_TAG': 'v1.0.0',
            'IMAGE_TAG_INPUT': 'v1.0.0',
            'REFRESH_MANIFESTS': 'false',
            'IMAGE_REPOSITORY': 'ghcr.io/example/application',
            'IMAGE_REFERENCE': 'ghcr.io/example/application:v1.0.0@sha256:' + 'a' * 64,
            'TARGET_NAMESPACE': 'application-dev',
            'APPLICATION_NAME': 'application',
            'IMAGE_PULL_SECRET': 'image-pull',
            'DEPLOY_ENV': 'dev',
            'TEST_CRONJOB_EXISTS': 'true',
        }

    def run_script(self, job_name, step_name, succeeds=True):
        # Only ServiceAccount file checks and OpenShift calls are replaced.
        # All source-selection, output, and validation logic comes from the YAML.
        mocks = r'''
        test() {
          if [[ "$1" == -r && "$2" == /var/run/secrets/kubernetes.io/serviceaccount/* ]]; then
            return 0
          fi
          builtin test "$@"
        }
        oc() {
          case "$*" in
            *"get secret "*) printf kubernetes.io/dockerconfigjson ;;
            *"get cronjob "*)
              if [[ "$TEST_CRONJOB_EXISTS" == true ]]; then
                printf cronjob.batch/application
              fi
              ;;
            *) echo 'Unexpected OpenShift command in test' >&2; return 1 ;;
          esac
        }
        '''
        result = subprocess.run(
            ['bash', '-c', mocks + script_for(job_name, step_name)],
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode == 0, succeeds, result.stdout + result.stderr)
        return result

    def inspect(self):
        self.run_script('deploy', 'Inspect target')
        return dict(line.split('=', 1) for line in self.output_path.read_text().splitlines())

    def test_release_refresh_defaults_to_matching_tag(self):
        self.environment['REFRESH_MANIFESTS'] = 'true'
        self.assertEqual(self.inspect(), {'source_ref': 'v1.0.0', 'needs_source': 'true'})

    def test_release_promotion_without_override_keeps_fast_path(self):
        self.assertEqual(self.inspect(), {'source_ref': 'v1.0.0', 'needs_source': 'false'})

    def test_main_override_implicitly_refreshes_existing_release(self):
        self.environment['MANIFEST_REF'] = 'main'
        self.assertEqual(self.inspect(), {'source_ref': 'main', 'needs_source': 'true'})

    def test_override_supports_branch_tag_and_sha(self):
        for manifest_ref in ('feature/configuration', 'refs/heads/main', 'v0.9.0', 'a' * 40):
            with self.subTest(manifest_ref=manifest_ref):
                self.environment['MANIFEST_REF'] = manifest_ref
                self.run_script('prepare_image', 'Validate deployment inputs')
                self.assertEqual(self.inspect(), {'source_ref': manifest_ref, 'needs_source': 'true'})

    def test_override_with_explicit_refresh(self):
        self.environment.update(MANIFEST_REF='main', REFRESH_MANIFESTS='true')
        self.assertEqual(self.inspect(), {'source_ref': 'main', 'needs_source': 'true'})

    def test_feature_image_defaults_to_selected_workflow_branch(self):
        self.environment.update(IMAGE_TAG='feature-0.0.1-SNAPSHOT', GITHUB_REF='refs/heads/feature', REFRESH_MANIFESTS='true')
        self.assertEqual(self.inspect(), {'source_ref': 'refs/heads/feature', 'needs_source': 'true'})

    def test_branch_push_behavior_is_unchanged(self):
        self.environment.update(GITHUB_EVENT_NAME='push', GITHUB_REF='refs/heads/feature', IMAGE_TAG='')
        self.assertEqual(self.inspect(), {'source_ref': 'refs/heads/feature', 'needs_source': 'true'})

    def test_missing_cronjob_still_loads_release_manifests(self):
        self.environment['TEST_CRONJOB_EXISTS'] = 'false'
        self.assertEqual(self.inspect(), {'source_ref': 'v1.0.0', 'needs_source': 'true'})

    def test_explicit_ref_does_not_change_image_selection(self):
        self.environment['MANIFEST_REF'] = 'main'
        self.run_script('prepare_image', 'Select image tag')
        self.assertEqual(self.output_path.read_text(), 'tag=v1.0.0\n')

    def test_override_is_manual_only(self):
        self.environment.update(GITHUB_EVENT_NAME='push', MANIFEST_REF='main')
        result = self.run_script('prepare_image', 'Validate deployment inputs', succeeds=False)
        self.assertIn('only supported for manual deployments', result.stderr)

    def test_invalid_refs_are_rejected(self):
        for manifest_ref in ('bad ref', 'main\nneeds_source=false', '../main', '-main'):
            with self.subTest(manifest_ref=manifest_ref):
                self.environment['MANIFEST_REF'] = manifest_ref
                self.run_script('prepare_image', 'Validate deployment inputs', succeeds=False)

    def test_prod_override_allows_main_and_release_image(self):
        self.environment.update(DEPLOY_ENV='prod', MANIFEST_REF='main')
        self.run_script('prepare_image', 'Validate deployment inputs')
        self.run_script('prepare_image', 'Select image tag')
        self.assertEqual(self.output_path.read_text(), 'tag=v1.0.0\n')

    def test_prod_still_rejects_non_main_dispatch(self):
        self.environment.update(DEPLOY_ENV='prod', MANIFEST_REF='main', GITHUB_REF='refs/heads/feature')
        self.run_script('prepare_image', 'Select image tag', succeeds=False)

    def test_prod_still_rejects_snapshot_image(self):
        self.environment.update(DEPLOY_ENV='prod', MANIFEST_REF='main', IMAGE_TAG_INPUT='feature-0.0.1-SNAPSHOT')
        self.run_script('prepare_image', 'Select image tag', succeeds=False)


if __name__ == '__main__':
    unittest.main()
