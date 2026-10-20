# Local artifacts and sharing policy

`artifacts/` is ignored by Git and excluded from the share archive. It currently
contains roughly 12 GB of local evidence:

| Local directory | Approximate size | Contents |
| --- | ---: | --- |
| `artifacts/datasets/` | 4.7 GB | Success-only trajectory exports, derived CLM rows, embedding caches |
| `artifacts/browser/` | 3.9 GB | Disposable Chrome profiles and browser caches |
| `artifacts/evaluations/` | 1.6 GB | Google replay and live evaluation traces |
| `artifacts/trajectories/` | 746 MB | Raw Jev/CLM browser trajectories |
| `artifacts/multisite-flights/` | 336 MB | Booking/Expedia data and evaluations |
| `artifacts/recordings/`, `artifacts/demos/` | 353 MB | MP4s plus raw recording frames |
| `artifacts/checkpoints/` | varies | Verified local backups of the selected CLM heads |

The selected Markdown reports, compact evidence JSON, two r134 demonstration
MP4s, and checkpoint hashes are copied into `docs/research/`. Curated decision
datasets and training summaries are copied into `research_data/`. Raw artifacts
should be retained in private storage if another
researcher needs a full audit, but they should not be sent as part of the source
repository. Browser profiles and raw video frames are reproducible scratch data;
they can be deleted after the corresponding trace and MP4 are backed up.

Checkpoint weights are the exception: preserve `artifacts/checkpoints/` and
share them separately through private model storage. Their hashes and mapping to
model aliases are in `research_models/MANIFEST.json`.

Create the source-only archive with:

```bash
python scripts/package_research_repo.py
```

The command uses Git's ignore rules, scans candidate files for common API/private
key patterns, and writes `dist/browser-agent-research-share.tar.gz`. It therefore
excludes `.env`, `.venv`, `artifacts/`, build outputs, caches, and the Git worktree
metadata.
