---
name: cat-tdd-entry
description: "Use CAT-TDD for software development in VS Code: implement features, fix bugs, maintain Issues, write tests, code-to-spec, and behavior-preserving refactors; 開発・実装・修正・バグ対応・テスト・仕様化・リファクタリング. Choose one of five independent flows and run shared deterministic CAT gates."
---

# CAT-TDD development entry

Apply root `AGENTS.md` first (in a template checkout use `.cat-system/entrypoints/AGENTS.md`). Reuse this Skill if it is already open. All paths start at the workspace root. Before acting, apply the common rules of `.cat-system/docs/AI実行契約.md` and the selected flow in that contract and `.cat-system/docs/開発フロー.md`. Stop if a required reference is unavailable.

## Choose one flow

Use the input and requested deliverable, even without a Work. Switch only by explicit handoff.

- New feature or bug → `issue-work`. Use `cycle-scope-divider` to derive Task and Work. Triage AI-discovered concerns before creating work.
- Existing code, tests or logs → `code-to-spec` for evidence-backed Candidates. Obtain design authority for state and observation boundaries before drafting.
- Confirmed specification → `spec-implementation` for production work on the current Queue item, or `spec-test-sync` for test-only synchronization over every selected Vector. Sync creates no Queue or artificial Red and cannot edit production.
- Explicit behavior-preserving scope → `refactor`. Require a valid baseline before editing. Green does not start refactoring.

Follow `.cat-system/config/routing.json` and `.cat-system/scripts/cat_scope_order.py` for Work execution. Consult `.cat-system/docs/VSCodeマルチエージェント.md` for installation only.

## Documentation-necessity rule

Update the existing semantic location when a requirement, decision, operating procedure, reference or necessary handoff changes. Preserve authority and status. Keep routine progress and transient logs in Issues, PRs and runs. Honor explicit document requests.
