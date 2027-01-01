---
name: cat-artifacts
description: "Define and draft CAT Semantic Artifacts in human-readable markdown-v2: Process, PI, TCE, CommonRule, DomainRule and DomainSpec. Use when creating or changing a CAT specification Draft, process boundary, interface, behavior, cross-cutting rule or domain specification; do not use for Work or evidence management."
---

# CAT Artifact authoring

使用局面: 要求の意味が決まっており、Process/PI/TCE/CommonRule/DomainRule/DomainSpecをDraftへ具体化するとき。新規Semantic Artifactは`semantic_contract: markdown-v2`で作成する。未承認の候補なら`cat-reverse`を使う。

## 作成前に参照する節

最初に[基本原則](../../../.cat-system/docs/Artifact記法.md#1-基本原則)、[共通項目](../../../.cat-system/docs/Artifact記法.md#2-共通front-matter)、[表記](../../../.cat-system/docs/Artifact記法.md#3-多言語表記)を確認する。以下では対象の行と成立する条件だけを辿る。参照先の本文・例外を確認できない場合は該当する判断の前で止める。

- [Process](../../../.cat-system/docs/Artifact記法.md#4-process) の「意味」で責務、観測能力・作用能力、起点を確認する。項目を具体化するときに型を参照する。
- [PI](../../../.cat-system/docs/Artifact記法.md#5-pi) では境界・操作方向、peerが複数なら操作の対応も確認する。
- [TCE](../../../.cat-system/docs/Artifact記法.md#7-tce) では網羅要求と検証を区別し、対象PIの操作、[型](../../../.cat-system/docs/Artifact記法.md#6-domain記法)、[式](../../../.cat-system/docs/Artifact記法.md#8-式記法)を照合する。出力省略・非必須項目では[Presence](../../../.cat-system/docs/Artifact記法.md#項目presence)、[条件付き参照](../../../.cat-system/docs/Artifact記法.md#非required-presenceを条件で扱う機械的表現)、[出力フレームと評価断面](../../../.cat-system/docs/Artifact記法.md#outcomeごとの提供出力フレームと評価断面)を併読する。不在、null、操作の非活性を区別する。
- 型・式は使用する演算の前提、上限、例外まで読む。入れ子なら[Record内部](../../../.cat-system/docs/Artifact記法.md#record内部のpresence記法)、参照型なら[型参照](../../../.cat-system/docs/Artifact記法.md#汎用型参照明示的に定義されたdomainへの参照)と定義元を確認する。
- 計算は[Domain Rule](../../../.cat-system/docs/Artifact記法.md#9-domain-rule)、横断規則は[Common Rule](../../../.cat-system/docs/Artifact記法.md#10-common-rule)、領域別の要求は[Domain Specification](../../../.cat-system/docs/Artifact記法.md#11-domain-specification)と[全対象検証](../../../.cat-system/docs/Artifact記法.md#domainspecの全対象検証)を確認する。
- 派生物の確認時だけ[TestModelと派生物](../../../.cat-system/docs/Artifact記法.md#13-testmodelと機械用派生物)と対象工程の参照先を使う。候補には[CandidateとGate](../../../.cat-system/docs/Artifact記法.md#14-candidategate)、旧形式には[移行](../../../.cat-system/docs/Artifact記法.md#15-後方互換と移行)、昇格判断には[承認条件](../../../.cat-system/docs/Artifact記法.md#16-confirmed昇格)が必要になる。

## 記述手順

1. Workの要求決定、対象Process、外部観測者、親子境界、正本revisionを明示する。**仕様化前の設計判断**として保証すべき性質・受入条件、観測境界、環境側の前提・対象外を確認する。CATのCompilerやGateに要求範囲の独断的な選択を委ねず、未承認の抽象化を確定仕様にしない。
2. Processの観測可能な責務を先に固定し、内部moduleと混同しない。具体状態の差異が保証対象の観測・後続の遷移・外部副作用に影響するかを判断し、意味を保持できる場合に限り同値な抽象状態へ統合する。外部サービスのあらゆる非決定的内部状態を列挙して証明することを既定の要求にしない。他方、結果不明の外部処理や再試行・永続化で結果が分かれる状態を根拠なく統合しない。決定済みの境界を`Contract / Interfaces / State / Observations / Actions / Triggers`（日本語alias可）として記述する。
3. PIはProcess間境界として`Boundary / Fields / Operations / Constraints`を記述する。Fieldsはdirection・domain・presenceを持ち、Process内部stateをPIへ入れない。JSON ASTを手書きしない。
4. TCEは`Behaviors / 振る舞い`表でTrigger・Condition・Outcome・Effectsを同じ振る舞い単位にまとめる。`Coverage requirement / 網羅要求`は要求であり検証結果ではない。内部SQL・API method呼出しそのものをEffectにしない。
5. 式はArtifact記法で許可された限定構文だけを使う。任意コード、未定義演算、暗黙の型変換を持ち込まない。
6. 複数Artifactへ横断するプロダクト規則はCommonRule、PI/TCEへ自然に還元しづらい構造・複数実行・視覚・DOM・accessibility等はDomainSpecとして対象・要求・検証方式を明示する。式として再利用できる計算だけDomainRuleに置く。
7. 別ProcessへのEffect接続、変更されない宣言済み作用先、親Processの外部結果への経路を追跡する。
8. 抽象化の採否・環境仮定・対象外に未解消の意味分岐がある場合は`unknown`/`conflict`として分離し、権限ある決定を求める。未検証を`passed`、未承認の設計をconfirmedと偽装しない。

## 定型構造はスクリプトで生成

新規Semantic Artifactの空構造は、インストール後の`python .cat-system/skills/cat-artifacts/scripts/cat_artifact_scaffold.py <kind> --id <id> --process <process-id> --source-ref <url> -o <file>`を使う。`process / pi / tce / common-rule / domain-rule / domain-spec`に対応し、必須front matter・見出し・表だけを決定論的に作る。生成時は`status: candidate`と`TO_BE_DEFINED`を明示し、要求の意味、Condition、Outcome、field、rule等を推測しない。既存ファイルは上書きしない。

機械変換が必要な場合も、`cat_compile_v2.py`にMarkdown正本を渡し、内部`cat-machine/v2` IRは生成物として扱う。旧`machine-only` JSONは移行用互換形式であり、新規作成しない。

出力: CAT/Draft下のMarkdown、使用した決定URLとProcess/PI/TCE/Rule ID、未決定事項。コード実装や実装依存テストの生成は本Skillの対象外。
