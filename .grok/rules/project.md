# Grok Build — Gaming Creator Agent

Use [AGENTS.md](../../AGENTS.md) for delivery, permissions, handoff and testing, including resumed work.

- If instruction discovery is unclear, run `grok inspect` at the root. Discovery order alone does not establish precedence. Ignore Claude-only instructions.
- Use Grok's own model names, bounded context and explicit ownership. Check runtime metadata before claiming a model ran.
- Keep credentials and session history local.
