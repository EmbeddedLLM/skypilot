# Publishing branch wheels

1. Merge a PR into `ellm-0.14.3`. Each push to this branch automatically runs
   **Actions → Publish Branch Wheel and Image** for the triggering commit.
2. Wait for the workflow to finish in **Actions**.
3. Open the new GitHub release under **Releases**, marked **Latest**, and download the wheel.
   Install it with `python -m pip install --upgrade /path/to/skypilot-*.whl`.
4. Edit the release on GitHub to add your notes.

The wheel does not include the dashboard. Its filename contains the branch version
and UTC build date plus a per-day counter, for example:

```text
skypilot-0.14.3+ellm.20261123.1-py3-none-any.whl
```

The base version comes from the `ellm-<version>` branch name. Each build reserves
a unique `wheel-<version>+ellm.YYYYMMDD.N` tag.

When moving to a new version branch, update the `on.push.branches` filter in
`.github/workflows/publish-branch-wheel-and-image.yml` and the branch name in this guide.

## Docker image

After the wheel is published, the same workflow run builds the API server image
from source (dashboard included) and pushes it to GHCR under the same version.
Docker tags cannot contain `+`, so it becomes `-`:

```text
ghcr.io/embeddedllm/skypilot:v0.14.3-ellm.20261123.1
```

Each tag is pushed once and never overwritten. The workflow does not move
`v0.14.3` or `v0.14.3-dev`; promote a build to those by hand.
