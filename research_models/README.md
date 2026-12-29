# Fine-tuned model heads

**CLM Travel V4** is the shared Google travel checkpoint. It uses the
frozen Qwen3-8B encoder and one pair of learned projections to rank actions
on Flights, Hotels and Vacation Rentals. The benchmark alias is
`clm-travel-shared-v4`. See the [registry](../docs/research/CHECKPOINTS.md)
for checkpoint identities and [results](../docs/research/RESULTS.md#clm-travel-v4)
for the 30-task regression.

The earlier r206 Flights and r196 lodging specialists remain available as
historical comparisons. The r212 calendar variant is experimental.

## Historical backups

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
