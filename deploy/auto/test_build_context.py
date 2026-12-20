"""Fast privacy checks. Docker verification runs separately against a clean archive."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[2]
ML = "src/individual/MLCode"
WEB = "src/individual/FECode/web"
BE = "src/individual/BECode/BE_Daev_Sprint3"

TYPES = "docs/packages/contracts/typescript/src"
PRIVATE = [
    "docs/packages/contracts/pydantic/_events_cases_tmp.py",
    ".run/probe.txt", ".runtime/probe.txt", "deploy/.run/probe.json",
    "deploy/.runtime/probe.json", "deploy/.env.local", "archive.jsonl.gz",
    ".env", ".env.test", "team.env", "data.db", "data.db-wal", "data.sqlite-journal",
    "data.sqlite3", "data.sqlite3-shm", "private/probe.csv", "data.dump", "data.bak",
    f"{ML}/verification/local_runs/probe.json", f"{ML}/verification/worksheet.jsonl",
    f"{ML}/local_runs/probe.csv", f"{ML}/ANNOTATOR_A.zip", f"{ML}/model.safetensors",
    f"{ML}/ml_worker/probe.log", f"{ML}/.cache/huggingface/probe.json",
    f"{ML}/pytorch_model.bin", f"{WEB}/mobile/.env.local", f"{BE}/.env.test",
]
PUBLIC = [
    ".env.example", "deploy/.env.example", f"{WEB}/.env.example", f"{BE}/.env.example",
    f"{BE}/review_api/migrations/004_assignment_recovery.sql",
    f"{ML}/review_annotation/examples.json", f"{ML}/review_topics/catalog_v1.json",
    f"{WEB}/public/example.json", "docs/packages/contracts/events/cases.events.v1.json",
    "src/individual/DACode/migrations/001_initial_schema.sql",
    "src/individual/DQCode/DQ_Zatsepina_Sprint3/sample_reviews.csv",
]


class ArtifactRules(unittest.TestCase):
    def test_git_exclusions(self):
        paths = "\n".join(PRIVATE + PUBLIC) + "\n"
        result = subprocess.run(
            ["git", "check-ignore", "--no-index", "--stdin"], cwd=ROOT,
            input=paths, text=True, capture_output=True, check=True,
        )
        self.assertCountEqual(result.stdout.splitlines(), PRIVATE)

    def test_classic_builder_has_same_restrictions_as_buildkit(self):
        self.assertEqual((ROOT / ".dockerignore").read_text(),
                         (ROOT / "deploy/Dockerfile.dockerignore").read_text())

    def test_types_only_for_ui(self):
        exceptions = [line for line in (ROOT / ".dockerignore").read_text().splitlines()
                      if line.startswith("!docs/packages/contracts/typescript")]
        self.assertEqual(exceptions, [f"!{TYPES}/api.ts"])
        ui, runtime = (ROOT / "deploy/Dockerfile").read_text().split("FROM python:", 1)
        self.assertIn(f"COPY {TYPES}/api.ts /{TYPES}/api.ts", ui)
        self.assertNotRegex(runtime, r"(?im)^COPY\s+docs/packages/?\s")
        self.assertNotIn("typescript", runtime)

    def test_no_blanket_ml_copy(self):
        dockerfile = (ROOT / "deploy/Dockerfile").read_text()
        self.assertNotRegex(dockerfile, rf"(?im)^COPY\s+{ML}/?\s")
        ignore = (ROOT / "deploy/Dockerfile.dockerignore").read_text().splitlines()
        self.assertNotIn(f"!{ML}/**", ignore)

    def test_detect_marker_inside_layer_file_across_chunks(self):
        def archive(entries):
            result = BytesIO()
            with tarfile.open(fileobj=result, mode="w") as tar:
                for name, payload in entries.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(payload)
                    tar.addfile(info, BytesIO(payload))
            return result.getvalue()

        marker = "PRIVATE_synthetic"
        data = b"x" * (1024 * 1024 - 3) + marker.encode() + b"suffix"
        with tempfile.TemporaryDirectory() as work:
            saved = Path(work) / "images.tar"
            saved.write_bytes(archive({
                "manifest.json": b'[{"Layers":["layer.tar"]}]',
                "layer.tar": archive({"app/bundle": data}),
            }))
            self.check_layers(saved, "unrelated")
            with self.assertRaisesRegex(AssertionError, "app/bundle"):
                self.check_layers(saved, marker)

    @unittest.skipUnless(os.environ.get("VERIFY_DOCKER_IMAGES") == "1", "requires Docker Compose and BuildKit")
    def test_build_images(self):
        # Never pass the developer's checkout, ignored files or local secrets to the builder.
        with tempfile.TemporaryDirectory() as work:
            root = Path(work) / "source"
            archive = Path(work) / "source.tar"
            subprocess.run(["git", "archive", "-o", archive, "HEAD", ".dockerignore", "deploy",
                            "docs/packages", "src/individual"], cwd=ROOT, check=True)
            with tarfile.open(archive) as source:
                source.extractall(root, filter="data")
            marker = "PRIVATE_" + uuid.uuid4().hex + "=synthetic"
            for name in PRIVATE + [f"{TYPES}/probe.ts", f"{ML}/ml_worker/probe.json", f"{WEB}/public/probe.json",
                                   f"{BE}/review_api/probe.csv", f"{ML}/verification/local_runs/probe.py"]:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                self.assertFalse(path.exists())
                path.write_text(marker)

            # COPY . in a scratch target exercises the real Dockerfile-specific matcher.
            dockerfile = root / "deploy/Dockerfile"
            original = dockerfile.read_bytes()
            dockerfile.write_bytes(original + b"\nFROM scratch AS probe\nCOPY . /\n")
            context = Path(work) / "context"
            subprocess.run(["docker", "build", "-f", "deploy/Dockerfile", "--target", "probe",
                            "--output", f"type=local,dest={context}", "."], cwd=root, check=True)
            dockerfile.write_bytes(original)
            for path in context.rglob("*"):
                if path.is_file():
                    with path.open("rb") as stream:
                        self.assert_clean(stream, marker.encode(), path)
            self.assertTrue((context / ML / "review_topics/catalog_v1.json").is_file())
            self.assertFalse((context / ML / "verification").exists())
            self.assertEqual([p.name for p in (context / TYPES).iterdir()], ["api.ts"])

            project = "isfeed-test-" + uuid.uuid4().hex
            api, worker = f"{project}-api", f"{project}-worker"
            compose = ["docker", "compose", "-p", project, "-f", "deploy/compose.yaml"]
            try:
                subprocess.run([*compose, "build", "api", "worker"], cwd=root, check=True)
                for image, code in [(api, API_CHECK), (worker, WORKER_CHECK)]:
                    subprocess.run(["docker", "run", "--rm", "--pull", "never", "--network", "none",
                                    image, "python", "-c", code], check=True)
                saved = Path(work) / "images.tar"
                subprocess.run(["docker", "image", "save", "-o", saved, api, worker], check=True)
                self.check_layers(saved, marker)
            finally:
                # A partially failed build may have produced only one image.
                subprocess.run(["docker", "image", "rm", "--no-prune", api, worker], check=False)

    def assert_clean(self, stream, marker, name):
        # A build can concatenate a private file into a much larger bundle.
        tail = b""
        while chunk := stream.read(1024 * 1024):
            block = tail + chunk
            if marker in block:
                self.fail(f"Private marker found in {name}")
            tail = block[-(len(marker) - 1):]

    def check_layers(self, saved, marker):
        with tarfile.open(saved) as images:
            manifest = json.load(images.extractfile("manifest.json"))
            layers = {name for image in manifest for name in image["Layers"]}
            self.assertTrue(layers)
            for name in layers:
                with tarfile.open(fileobj=images.extractfile(name), mode="r|*") as layer:
                    for member in layer:
                        self.assertNotIn("packages/contracts/typescript/", member.name)
                        if member.isfile() and member.size >= len(marker):
                            with layer.extractfile(member) as stream:
                                self.assert_clean(stream, marker.encode(), member.name)


API_CHECK = """
from pathlib import Path
from fastapi.testclient import TestClient
from app.site import panel
from review_api.store import Store
assert not Path('packages/contracts/typescript').exists()
for migration in ('004_assignment_recovery', '004_review_batch_items', '005_case_event_failures'):
    assert Path('review_api/migrations', migration + '.sql').is_file()
with TestClient(panel(Store('/tmp/check.sqlite'))) as client:
    client.get('/panel/').raise_for_status()
    client.get('/panel/mobile/').raise_for_status()
    for path in ('/panel/app.js', '/panel/mobile/app.js'):
        assert client.get(path).raise_for_status().content
    assert client.get('/api/v1/cases').status_code == 401
"""

WORKER_CHECK = """
from pathlib import Path
from ml_worker.models import Models
from message_broker.project_contracts import SchemaValidation
for queue in ('reviews.labeling', 'cases.events'):
    SchemaValidation(queue)
assert not Path('verification').exists() and not Path('packages').exists()
"""
