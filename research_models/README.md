# Fine-tuned model heads

The CLM heads require the external CLM runtime plus the frozen `Qwen/Qwen3-8B`
encoder. They are kept out of the normal Git/source archive so source review
stays lightweight. The selected broad Flights artifact is
`clm-flights-unified-r206` (308,485,643 bytes): one checkpoint containing the
ordinary base plus its conditional calendar, autocomplete, and constraint
modes. Experimental `clm-flights-unified-r212` (378,503,627 bytes) retains
those non-calendar modes and replaces only the calendar mode for long-horizon
one-way searches.

Byte-for-byte verified local backups currently live in the ignored directory:

```text
artifacts/checkpoints/r134/best_head.pt
artifacts/checkpoints/r128/best_head.pt
artifacts/checkpoints/r132/best_head.pt
artifacts/checkpoints/r73/best_head.pt
artifacts/checkpoints/calendar-multitask-v1/best_head.pt
artifacts/checkpoints/r125/best_head.pt
artifacts/checkpoints/r115/best_head.pt
```

r206 and r212 currently live on the GPU host at
`/root/clm-runtime/runs/google-flights-unified-r206/best_head.pt` and
`/root/clm-runtime/runs/google-flights-unified-r212/best_head.pt`. Neither has
been copied into the local ignored backup directory. Their exact
identities and construction inputs are recorded in `MANIFEST.json`.

`MANIFEST.json` records the served alias, role, byte size, SHA-256, upstream run
directory, and included training dataset for each file. The local hashes were
checked against `sha256sum` on the GPU host after download.

For sharing, upload the required files to private Hugging Face storage, Drive,
or Git LFS and preserve their relative names. Do not commit ordinary `.pt` files to
the Git repository. The Qwen3-8B encoder is not duplicated here; obtain it from
its upstream model repository.
