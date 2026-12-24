# Verified handoffs in existing workflows

## GitHub Actions

Use this for small **public** outputs from a trusted producer. GitHub transports the
base64 packet in workflow outputs. Anyone with access to the run might see the
contents. Never select credentials, hidden files, private code or user data.
No Silent Door server or separate artifact storage is involved. Both jobs need
Python 3.12+ on Linux. The source must be quiescent. The limit is 32 files
and 64,000 encoded characters including the manifest.

Insert the first step after your existing producer. Keep the two outputs in
the workflow controller. The reviewer gets only the new directory. No source
checkout is required in the reviewer job.

```yaml
jobs:
  produce:
    runs-on: ubuntu-24.04
    outputs:
      packet: ${{ steps.send.outputs.packet }}
      digest: ${{ steps.send.outputs.digest }}
    steps:
      # Your producer creates public/release.json in this workspace first.
      - id: send
        uses: aibitious/silent-door-handoff@c12892c2994f742acaa5b23f7ab1703aae2cd0fa
        with:
          mode: capture
          paths: '["public/release.json"]'
  review:
    needs: produce
    runs-on: ubuntu-24.04
    steps:
      - id: verified
        uses: aibitious/silent-door-handoff@c12892c2994f742acaa5b23f7ab1703aae2cd0fa
        with:
          mode: receive
          paths: '["public/release.json"]'
          packet: ${{ needs.produce.outputs.packet }}
          digest: ${{ needs.produce.outputs.digest }}
      - working-directory: ${{ steps.verified.outputs.directory }}
        run: python3 -m json.tool public/release.json > /dev/null
```

The digest is bound to the repository, commit and workflow run. A new run,
a missing file or modified bytes block delivery. Matching bytes do not establish
trust in the author. Do not execute received files. Never accept both outputs
from an untrusted source. Keep publication credentials out of these jobs.

[Our live release workflow](.github/workflows/release-handoff.yml) runs on pushes
to main and pull requests targeting main. Our PyPI and MCP publication workflows
also require a matching review before entering their publishing jobs.
[First two-runner handoff](https://github.com/aibitious/silent-door-handoff/actions/runs/51611505727).

## Deep Agents

This opt-in adapter uses two separate Deep Agents with models configured by
your controller. Use only a trusted machine and authorized model endpoints.
Each run creates a private directory. Only selected UTF-8 files reach the
reviewer, with at most eight files and 64 KiB in total. Keep the receipt and
clean up the private directories according to your retention requirements.
No automatic usage report is sent to Silent Door. Your model and tracing
providers may receive the data. Treat model output as untrusted text.

```sh
python -m pip install 'silent-door-deepagents-review @ git+https://github.com/aibitious/silent-door-handoff.git@bf2559b4d334e1d0f22877ff2a7795093aab9c30#subdirectory=integrations/deepagents'
```

```python
from silent_door_review import run_review

def review_changes(writer, reviewer, workspace, revision, release_data):
    return run_review(
        producer_model=writer, reviewer_model=reviewer, workspace=workspace,
        revision=revision, paths=["release.md"], required_values=[revision],
        produce=f"Write /release.md. Include revision {revision} and the changes in {release_data}.",
        review="Quote the exact revision and identify missing migration instructions.",
    )
```

The writer has a temporary state filesystem and a write tool. The controller
captures the selected outputs and binds their digests before delivering them.
It checks the read-back bytes immediately before the review. The reviewer
receives the selected text and no tools. Required literal values must appear
in the delivered files and review. This catches omissions without assessing
the correctness of the whole review. Handle a failure by stopping dependent work.

To run the [release checklist](examples/release_team.py) on this checkout with
an existing local Ollama server and an already installed qwen3.5:4b model,
use a new Python 3.12+ virtual environment and an existing private directory.
The command reads release metadata and stores notes, a receipt and a review.
It never publishes an artifact.

```sh
python -m pip install ./integrations/deepagents langchain-ollama==1.2.0
python examples/release_team.py --workspace /absolute/private/directory
```
