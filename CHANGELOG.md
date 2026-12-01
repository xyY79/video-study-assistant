# V1.2 (raw acquisition)

- Branch from V1.1 commit 63670380168f196f289bda206c864acf4af0cf35.
- Add unified deterministic raw pipeline with source manifest, local ASR, optional subtitle/comment acquisition, JSON and Markdown outputs, resume and no-overwrite checks.
- Reuse only the pinned upstream ASR and comment adapters from V2. Remove refinement, semantic ledgers, quality gates for edited articles, learning aids and agent-generated reports from this branch.
- Keep the legacy EPUB utility as an explicit standalone operation. Add mock integration tests. No real Windows/CUDA/Bilibili or billing validation claimed.
