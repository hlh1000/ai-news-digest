## AI News Digest (`latest_digest.md`)
When asked about AI news or "today's digest":
1. Read `latest_digest.md` first (run `git pull` only if it's a local clone and older than today UTC). Do not fetch external feeds unless explicitly asked.
2. Prioritize items tagged `agents`, `open-weights`, `inference`, or `coding` and items with score `S:>=4`.
3. Skip PR, funding rounds, customer case studies, policy commentary, and consumer novelty launches unless directly tied to developer tooling or APIs.
4. Output format:
   - Return at most **5 bullets** (or all matching items if a specific tag/topic was requested).
   - Format each bullet as: **`Title`** (`tags`, source) — 1-sentence technical takeaway + link.
   - If nothing meets the bar, say so in one line instead of padding with lower-score items.
