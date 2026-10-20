# Fine-tuned model heads

The selected CLM heads are 73 MB each and require the external CLM runtime plus
the frozen `Qwen/Qwen3-8B` encoder. They are kept out of the normal Git/source
archive so source review stays lightweight.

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

`MANIFEST.json` records the served alias, role, byte size, SHA-256, upstream run
directory, and included training dataset for each file. The local hashes were
checked against `sha256sum` on the GPU host after download.

For sharing, upload these seven files to private Hugging Face storage, Drive, or
Git LFS and preserve their relative names. Do not commit ordinary `.pt` files to
the Git repository. The Qwen3-8B encoder is not duplicated here; obtain it from
its upstream model repository.
