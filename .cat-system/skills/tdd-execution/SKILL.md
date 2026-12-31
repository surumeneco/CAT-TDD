---
name: tdd-execution
description: "Run deterministic CAT-TDD execution from confirmed TestModel through a lifecycle-only Queue, one current executable test, Red/Green evidence and minimal implementation. Use for normative TDD cycles without introducing a second specification."
---

# Model → Queue → Current Test → Red → Green

## 工程ごとの参照

現在の操作に対応する節を先に確認し、必要な条件・例外が欠けていればその操作を止める。

- [Vector選択](../../../.cat-system/docs/機械的変換.md#vector選択)では使用する規則ごとの証明範囲を確認する。出力を扱う場合は[提供出力](../../../.cat-system/docs/機械的変換.md#出力と値の選択)、観測があれば[観測の設定と実測](../../../.cat-system/docs/機械的変換.md#観測の設定と実測)も参照する。
- 新規実装では[Queueの遷移](../../../.cat-system/docs/機械的変換.md#queueの状態と証拠)、[currentの生成](../../../.cat-system/docs/機械的変換.md#current-item--executable-test)、[RedとGreenの証拠](../../../.cat-system/docs/機械的変換.md#red--green-evidence)を該当工程で読む。
- 既存テストの[Suite同期](../../../.cat-system/docs/機械的変換.md#confirmed仕様--test-suite同期tddとは独立)では全VectorとManifestを使う。生成前に両Flowで[Renderer選択](../../../.cat-system/docs/機械的変換.md#rendererの選択)と採用した技術のBindingを確認する。

## Independent test maintenance

This TDD Queue/current-test/Red procedure applies to `spec-implementation`. Existing-code test generation or regeneration uses independent `spec-test-sync`: confirmed Work and current conformance Gates, full deterministic vectors, generated-test/Manifest-only sync, then separate test execution. Do not manufacture Red or write TDD Queue from test maintenance. See `scripts/cat_spec_test_sync.py` and `docs/機械的変換.md`.

## Test preparation（必要時のみ）

有効な既存Binding/Driver/直接生成手段があれば再利用し、AIを起動しない。不足時はConfirmed・fresh Closure/Model Gate・canonical vectorsを確認後、`cat_flow.py handoff --stage test-preparation` で既存 `tdd-test-generator` を起動し、`guard --stage test-preparation --phase finish` を完了してからQueue/生成・Suite同期へ進む。WorkのBinding宛先と明示test-only `test_support_paths` はAIがintakeで定める。生成テストや業務ロジックを接続コードで代替しない。詳細はAgentと `.cat-system/docs/開発フロー.md`。

## Queue

`cat_compile_v2.py vectors`はconfirmed TestModelから`rule-witness/v1`でdeterministic vectorsを生成し、`cat_compile_v2.py queue`がそれを`cat-tdd-queue/v1`へ変換する。normative Queue/test生成ではvector再生成一致を必須とし、手入力追加やTestModel ruleの欠落を拒否する。証明済みの分割や構成的な選択が使える場合は正規selectorに従う。合法な値を選べない場合は生成を止め、AIが代表値を補わない。Queue itemが保持できるのは`id / model_ref / vector_ref / order / status / evidence_ref`だけで、Scenario、Expected Result、Oracle、Condition、Effectを記述しない。

`scripts/cat_queue.py` / `cat_flow.py queue-state`だけが`pending / current / done / blocked`を遷移させる。`current`は最大1件。normative done遷移には、現在のQueue hashとcurrent item IDへ結び付いたpassed Green evidenceを要求する。

## Executable test

`cat_compile_v2.py tests --queue ...`はQueueのcurrent item 1件だけをframework testへrenderする。normative pathではQueue無しのtest generationを禁止する。Renderer非対応をAI-written testで回避せず、renderer/binding改善Workへ分離する。

## Red / Green

Red/Green/回帰の事実は`cat_flow.py run`がexecution evidenceとして記録する。Greenと回帰のpassにReviewer Agentは不要。

Red対象が失敗した事実は機械判定し、失敗理由の意味だけが確定不能な時に`tdd-checker`へ限定委譲する。

## Implementation

標準cycleで通常起動するLLM Agentは`tdd-implementer`だけとする。current itemと固定oracleを満たす最小production変更だけを許可し、spec / TestModel / Queue / test / evidenceを変更させない。

Green後は`cat_flow.py queue-state --evidence <green-evidence>`がcurrentをdoneにし、次のpendingをcurrentにする。Green時点からQueueが変わっていればstaleとして拒否する。全Queue完了時は`cat_flow.py compile --work <Work.md> --kind regression`で全正規Vectorのテストとreport IDsを取得し、宣言済みregression Checkを実行する。現在の全Vector合格が最終実装適合の前提。正規の回帰failureなら実装guardで失敗対象だけを修正し、finish後に回帰を再実行する。Queue・履歴は変更しない。詳細は`docs/機械的変換.md`。Refactorはこのcycleの必須後段ではない。
