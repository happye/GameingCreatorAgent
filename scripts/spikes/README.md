# Agent-architecture validation spikes (2026-12-11)

Throwaway-quality experiments that back the decisions in
`docs/design-docs/adr-006-agent-runtime.md` and
`docs/exec-plans/evidence-ledger-v3.md`. They call the real project code where it matters
(`apply_timeline_command`, `build_revision`, `LocalEmbeddingProvider` cache, `retrieval._cosine`,
`parse_brief_sentence`) and use scripted fakes only for paid or blocked providers
(DeepSeek is unreachable in the authoring environment; no footage, no FFmpeg there).

Run from the repo root after `. ./scripts/env.ps1`:

| Spike | Command | Question | Evidence file |
|---|---|---|---|
| E1 | `python -B scripts/spikes/e1_fast_path.py` | Can the existing rule parser be the deterministic fast path without ever making a wrong edit? | `docs/exec-plans/evidence/spike-e1-fast-path.json` |
| E2 | `python -B scripts/spikes/e2_agent_runtime.py` | Does a small task/step/effect kernel with mandate, outbox and state-over-action survive crashes without double paid calls? | `.../spike-e2-agent-runtime.json` |
| E4 | `python -B scripts/spikes/e4_vector_scale.py` | Where does today's per-document JSON embedding cache stop scaling, and is a float32 matrix enough before an ANN/vector DB? | `.../spike-e4-vector-scale.json` |
| E5 | `python -B scripts/spikes/e5_mcp_bridge.py` | Can read-only project tools be exposed over MCP stdio with the same results as in-process calls? | `.../spike-e5-mcp-bridge.json` |

E3 (state-over-action final-state validation) is folded into E2: `proposal.submit` sends the
whole final clip list and the real `build_revision` validates it.

Limits: the E1 corpus and its labels were written by the agent, so E1 is engineering evidence,
not user acceptance. E2 uses a fixture EDL and a fake vision provider. E4 uses random unit
vectors (ranking quality is not measured, only cost). None of these flips `passes` or any
delivery status.
