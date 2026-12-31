---
name: cat-specification-gate
description: "Validate CAT artifact syntax and the independent process-closure, model-conformance and implementation-conformance gates. Use deterministic validators first and escalate only inconclusive semantics to the corresponding reviewer."
---

# CAT gates

適合検査の前に[各Gateの判定範囲](../../../.cat-system/docs/機械的変換.md#cat-conformance)を確認する。実装適合では[義務の集約](../../../.cat-system/docs/機械的変換.md#implementation-obligations)と該当する技術・境界の節を追加する。必須の節を参照できない場合は該当検査を停止する。

## Artifact lint

`scripts/cat_artifact_lint.py`は構文・参照形式・機械契約を検査する。lint passは意味承認ではない。

## process-closure

単一Processでは、独立したSource照合、全Triggerの網羅、Effectの全域性と値域、適用される仕様Ruleの証明を確認する。非有限領域や複数の許容Outcomeでも証明可能な範囲は検査する。有効な部分網羅や証明不足は `inconclusive`。不正入力、照合不一致、異常終了は `blocked`。複数Processでは構造接続だけで合格させない。

## model-conformance

`cat_model_conformance.py` がSourceから独立に導出した出典・意味・証明範囲を提出TestModelと照合する。欠落・余分な意味・偽の証明は `blocked`。再生成一致が必要な工程との区別は `.cat-system/docs/機械的変換.md` の「CAT conformance」を参照する。現行の `inconclusive` 証拠と許可が揃った場合だけ `cat-model-reviewer` へ渡す。

## implementation-conformance

`cat_flow.py obligations`でconfirmed assembled specificationから検査obligation骨格を決定論的に生成できる。生成時点は`not-run`であり、実測証拠によってのみ状態を進める。

`cat-implementation-obligations/v1`でInterface / Capability / Domain / implementation-constraintを独立obligationとして集約する。TCEの振る舞い・許容結果は生成テストの正規選択全件とGreen receiptの `tce_test_evidence` で独立判定し、実装適合義務に重複生成しない。各obligationは`source_ref`と検証`method`を持ち、passed/failedはevidence、not-run/inconclusiveはreasonを持つ。Green/CIをGate代替にしない。Technology Skillが決定論的Inspectorを提供する場合は同Gateから直接使用する。TypeScriptではexport/API名は診断候補に限り、実InterfaceやObservation/Actionへの個別coverageまたは規範違反の証拠にしない。実境界・意味対応の証拠が未成立ならinconclusiveとする。限定能力閉集合の検査範囲は `tech-typescript/SKILL.md` の契約を参照する。

Validator結果は`.cat-flow/conformance/`のScript所有証拠へ保存し、Work本文の`passed`だけではGateを成立させない。Reviewerは対象Artifactを修正せず、deterministic verdictが`inconclusive`の場合だけ独立Reviewを記録する。機械Gateを昇格させない。詳細は `.cat-system/docs/AI実行契約.md` に従う。仕様の証明義務と明示 `domain-conformance` の実装適合義務を区別し、後者の未検証だけで仕様閉包・Model生成を妨げない。

## Implementation obligation evaluation

`implementation-conformance`ではobligation skeletonをconfirmed sourceから再生成して一致を確認してから評価する。各obligationは`source_ref / method / status / limitation`を持ち、passed/failedはScript/Provider evidence、not-run/inconclusiveはreasonを必須とする。Aggregatorで確定不能な項目だけconditional reviewerへ渡す。
