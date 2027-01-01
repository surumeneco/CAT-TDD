---
name: cat-test-model
description: "Compile confirmed CAT Process/PI/TCE/domain-rule artifacts into a human-readable TestModel and check independent Source-to-Model semantics. Use for deterministic TestModel production or compiler investigation; never fill unsupported normative semantics with AI."
---

# CAT specification → TestModel

Production TestModelはconfirmed CAT仕様から`scripts/cat_compile_v2.py model`で生成する。AIがproduction TestModel本文を作成・補正しない。

変換前に[Modelの入力・出典](../../../.cat-system/docs/機械的変換.md#cat-source--testmodel)と[独立検査](../../../.cat-system/docs/機械的変換.md#cat-conformance)を確認する。GuardやEffectを扱うときは[証明条件](../../../.cat-system/docs/機械的変換.md#guardとeffectの証明)から該当する型・演算・証明方法とその限界まで辿る。必要な節がなければ停止する。

1. Process / PI / TCE / DomainRuleのID、status、refs、source hashを固定する。
2. CompilerがTrigger、field、Condition、Allowed Outcome、frame condition、coverage verificationを保持したsymbolic relationを生成する。
3. `source_semantic_map`で入力Artifactの意味要素と生成要素の対応を保持する。
4. normative compileでunsupported / uncovered / unprovenが残る場合はblockedとし、意味をAIで補完しない。対象仕様にCommonRule / DomainSpecが含まれるのにcompilerまたは専用deterministic verifierへ未写像なら、同様にproduction pathを停止する。
5. `model-conformance` ではValidatorがSourceから独立に導いた意味と出典を生成Modelに照合する。判定と委譲の条件は `.cat-system/skills/cat-specification-gate/SKILL.md` の「model-conformance」を参照する。

`--allow-draft`はcompiler開発・shadow検証専用であり、production oracleの代替にしない。TestModelは派生物なので手修正せず、欠落があればcompiler/schemaを修正して再生成する。
