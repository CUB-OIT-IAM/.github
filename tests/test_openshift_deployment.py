"""Exercise Deployment promotion without a cluster or registry."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from textwrap import dedent
import unittest

import yaml


WORKFLOW_PATH = (
    Path(__file__).resolve().parents[1]
    / '.github/workflows/openshift-deployment.yml'
)
WORKFLOW = yaml.safe_load(WORKFLOW_PATH.read_text())


def script_for(job_name, step_name):
    return next(
        step['run']
        for step in WORKFLOW['jobs'][job_name]['steps']
        if step.get('name') == step_name
    )


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.workspace = Path(temporary_directory.name)
        self.output = self.workspace / 'github-output'
        self.cluster_log = self.workspace / 'cluster-log'
        image_repository = 'ghcr.io/example/service'
        self.digest = 'sha256:' + 'a' * 64
        self.image = f'{image_repository}@{self.digest}'
        self.environment = {
            **os.environ,
            'GITHUB_WORKSPACE': str(self.workspace),
            'GITHUB_OUTPUT': str(self.output),
            'GITHUB_EVENT_NAME': 'workflow_dispatch',
            'GITHUB_REF': 'refs/heads/main',
            'DEPLOY_ENV': 'dev',
            'APPLICATION_NAME': 'service',
            'CONTAINER_NAME': 'application',
            'TARGET_NAMESPACE': 'service-dev',
            'KUSTOMIZE_OVERLAY': '',
            'IMAGE_REPOSITORY': image_repository,
            'IMAGE_TAG': 'v1.2.3',
            'EXPECTED_DIGEST': '',
            'IMAGE_REFERENCE': self.image,
            'TEST_DIGEST': self.digest,
            'TEST_LIVE_IMAGE': self.image,
            'TEST_ROLLOUT_SUCCEEDS': 'true',
            'TEST_CLUSTER_LOG': str(self.cluster_log),
        }

    def run_step(self, job_name, step_name, succeeds=True):
        mocks = r'''
        test() {
          if [[ "$1" == -r && "$2" == /var/run/secrets/kubernetes.io/serviceaccount/* ]]; then
            return 0
          fi
          builtin test "$@"
        }
        docker() {
          [[ "$*" == "buildx imagetools inspect $IMAGE_REPOSITORY:$IMAGE_TAG "* ]] || return 1
          printf '%s' "$TEST_DIGEST"
        }
        oc() {
          if [[ "$1" == kustomize ]]; then
            command oc "$@"
            return
          fi
          [[ "$1" == -n && "$2" == "$TARGET_NAMESPACE" ]] || return 1
          shift 2
          printf '%s\n' "$*" >> "$TEST_CLUSTER_LOG"
          case "$1 $2" in
            'apply --dry-run=server')
              python3 -c '
        import sys, yaml
        for obj in yaml.safe_load_all(open(sys.argv[1])):
            containers = obj.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])
            print(obj["kind"], obj["metadata"]["name"], " ".join("{}={}".format(c["name"], c["image"]) for c in containers))
        ' "$4"
              ;;
            'set image'|'apply -f') ;;
            'rollout status') [[ "$TEST_ROLLOUT_SUCCEEDS" == true ]] ;;
            *)
              if [[ "$1 $2" == "get deployment/$APPLICATION_NAME" && "$4" == *"\"$CONTAINER_NAME\""* ]]; then
                printf '%s' "$TEST_LIVE_IMAGE"
              else
                return 1
              fi
              ;;
          esac
        }
        '''
        result = subprocess.run(
            ['bash', '-c', dedent(mocks) + script_for(job_name, step_name)],
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode == 0, succeeds, result.stdout + result.stderr)
        return result

    def test_production_requires_main_and_stable_tag(self):
        self.environment['DEPLOY_ENV'] = 'prod'
        self.run_step('resolve_image', 'Validate deployment inputs')
        for ref, tag in [('refs/heads/feature', 'v1.2.3'), ('refs/heads/main', 'snapshot')]:
            with self.subTest(ref=ref, tag=tag):
                self.environment.update(GITHUB_REF=ref, IMAGE_TAG=tag)
                self.run_step('resolve_image', 'Validate deployment inputs', succeeds=False)

    def test_push_cannot_deploy(self):
        self.environment['GITHUB_EVENT_NAME'] = 'push'
        self.run_step('resolve_image', 'Validate deployment inputs', succeeds=False)

    def test_image_resolution_pins_digest(self):
        self.environment['EXPECTED_DIGEST'] = self.digest
        self.run_step('resolve_image', 'Resolve immutable image')
        self.assertEqual(self.output.read_text(), f'image={self.image}\n')

    def test_moved_tag_fails(self):
        self.environment['EXPECTED_DIGEST'] = 'sha256:' + 'b' * 64
        self.run_step('resolve_image', 'Resolve immutable image', succeeds=False)
        self.assertFalse(self.output.exists())

    def test_promotion_sets_named_container_then_verifies_rollout(self):
        self.run_step('deploy', 'Promote existing Deployment image')
        self.run_step('deploy', 'Verify Deployment rollout')
        self.assertEqual(self.cluster_log.read_text().splitlines()[:2], [
            f'set image deployment/service application={self.image}',
            'rollout status deployment/service --timeout=5m',
        ])
        self.assertEqual(self.output.read_text(), f'image={self.image}\n')

    def test_rollout_failure_and_image_mismatch_do_not_report_success(self):
        self.environment['TEST_ROLLOUT_SUCCEEDS'] = 'false'
        self.run_step('deploy', 'Verify Deployment rollout', succeeds=False)
        self.environment.update(TEST_ROLLOUT_SUCCEEDS='true', TEST_LIVE_IMAGE='other-image')
        self.run_step('deploy', 'Verify Deployment rollout', succeeds=False)
        self.assertFalse(self.output.exists())

    def test_overlay_cannot_resolve_outside_checkout(self):
        self.environment['KUSTOMIZE_OVERLAY'] = '..'
        self.run_step('deploy', 'Apply Kustomize overlay', succeeds=False)
        self.assertFalse(self.cluster_log.exists())

    @unittest.skipUnless(shutil.which('oc'), 'requires oc for local Kustomize rendering')
    def test_overlay_applies_only_when_named_container_has_resolved_digest(self):
        self.environment['KUSTOMIZE_OVERLAY'] = 'k8s/dev'
        overlay = self.workspace / 'k8s/dev'
        overlay.mkdir(parents=True)
        (overlay / 'kustomization.yaml').write_text('resources: [deployment.yaml]\n')
        deployment = overlay / 'deployment.yaml'
        manifest = '''\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: service
spec:
  template:
    spec:
      containers:
        - name: sidecar
          image: sidecar-image
        - name: application
          image: PLACEHOLDER
'''
        deployment.write_text(manifest.replace('PLACEHOLDER', 'unrelated-image'))
        result = self.run_step('deploy', 'Apply Kustomize overlay', succeeds=False)
        self.assertIn('must use the application-image placeholder', result.stderr)
        self.assertNotIn('apply -f', self.cluster_log.read_text())
        deployment.write_text(manifest.replace('PLACEHOLDER', 'application-image'))
        self.run_step('deploy', 'Apply Kustomize overlay')
        self.assertIn('apply -f', self.cluster_log.read_text())


if __name__ == '__main__':
    unittest.main()
