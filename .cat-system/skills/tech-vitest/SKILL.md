---
name: tech-vitest
description: "Generate, run and review Vitest unit or integration tests from approved CAT TestModels with deterministic fixtures, mocks and observed Red/Green results. Use only for components that adopt Vitest and Work that needs Vitest tests."
---

# Vitest test execution

1. `package.json`等の現行設定、テスト配置・setup・実行コマンドを技術構成文書とrepoから確認する。未導入なら勝手に追加しない。
2. TestModelのstate partition、Trigger、許容結果、不変対象をテスト名・入力・assertionへ対応付ける。実装値を期待値として複写しない。
3. mock/fixtureは観測境界と副作用の範囲を明示し、実際のAPI/DB/ブラウザ契約まで検証したとみなさない。asyncと時計の制御はプロジェクト設定に従う。
4. 定義済みコマンドでRedとGreenを実測し、失敗理由・実行時点・scopeを報告する。VitestのpassだけでE2Eや本番確認済みにしない。

## CAT v2 test generation

workspaceルートから`.cat-system/scripts/cat_compile_v2.py tests`を使う。Vitest用のBindingにより`--framework vitest`が選択される。共通compilerは`cat-test-model/v2`と具体ケースを扱い、TypeScriptの出力は本Skillの`scripts/cat_vitest_renderer.py`へ委譲する。TDDの現在の項目を生成するときは`--queue`にQueueのパスを指定する。

rendererをCAT意味の決定や具体値選択に使わない。driverは`prepare(pre,input)`で実状態を成立させ、`trigger(name,input)`で操作して宣言出力を返し、`observeState()`で宣言したstateを前後とも観測する。生成テストは`prepare`へ初期stateと入力の独立した複製を渡し、元の期待初期stateおよびTrigger入力を保持する。生成コードの`allowed`は仕様由来。実装内部の期待値を写さず、既存テストと独立したfixture由来を検証する。Operation別出力Presenceを観測する場合、単一の`js-driver-provide/v1`または明示的な`js-driver-provides/v1` Bindingを使用する。後者のDriver `triggerProvidedOperations(operationIds, triggerId, input)`は一回の論理Trigger実行に対応するOperation ID→観測出力項目recordの写像（空frameも明示）を返す。全操作identityと所有PIを検査し、全結果を単一の許容Outcomeと比較する。これはテストDriverの射影であって、製品側の実装API、実行順・同期方式・外部配送真正性を指定または証明しない。取得済み有限観測の明示 `observation_transport: "js-driver-observed/v1"` は `observationTransport` 属性、`prepareObservations(scope, values)` と `triggerObserved(operationIds, triggerId, input)` を使用する。前者はSourceが束縛した観測元・peer・operation・cutの条件を試験環境に設定する。 観測設定値は入れ子を含む独立した複製を渡し、元の期待観測値を保持する。後者は**同じ論理実行**で取得した実値 `observations` と `output` を返し、生成器は観測ID/値の完全一致と一つの許容state/outputを照合する。設定値の単なるechoは禁止。操作IDがある場合は `js-driver-provides/v1` を併用しoutputをOperation→field recordとする。未証明観測・未対応Action能力はblocked。これもDriver射影であり実装方式や外部Provider真正性の証明ではない。`driver.stub.ts`は`BINDING_NOT_IMPLEMENTED`を投げる未接続例である。`--allow-draft`で生成した証拠用コードを本番テストのoracleとして採用しない。


一般 `cat-result-membership/v1` の判定はCAT共通Python評価器を呼び出し、Renderer・Driverに述語評価を再実装しない。正規Workのred/green/regression/suite-runは `CAT_RESULT_MEMBERSHIP_PYTHON` と `CAT_RESULT_MEMBERSHIP_COMPILER` を現行Runtimeに設定する。単独実行では同一版のPython/Compilerを明示する必要がある。生成テストが保持するRuntime digestの不一致や搬送不能を期待Redとして扱わない。実観測値は既存の厳密CAT値表現に従い、安全整数Number/BigInt・密な配列・データrecord等を可逆に搬送する。realや曖昧なUnicode等の非可逆搬送は拒否し、製品の値域を縮小しない。 有理数は `cat-exact-values/v1` の既存タグ付き表現を明示し、入力・状態・固定出力・一般関係出力・対応済み観測を搬送する。固定値は共通評価器の `comparison` で型付き等値を検査する。既存の限定文字列/bytes関係と固定値照合を維持する。

### 直接生成（既存Driverを必要としない場合）

同じ `cat-test-driver/v2` Bindingの任意 `direct_callable` は、実装の実callableと仕様のPI fieldが明示的に対応する単一Trigger・通常データ境界だけに使う。`driver` は生成テストから実production moduleへの拡張子付き相対path、`direct_callable` は `{"export":"submit","parameters":["input.enabled"],"return_fields":{"accepted":"output.accepted"}}` のような実export・引数順・実record key→PI field IDの完全対応。`parameters` の各要素はfield ID又は実record key→field IDの再帰recordとし、全fieldを一対一に対応させる。例えば `[{"payload":{"enabled":"input.enabled"}}]` は実引数1個を表す。recordのoptional/absent leafはVectorで不在ならown keyを作らない。明示undefined入力は既存 `undefined_transport: js-undefined/v1` の同じdecoderを再利用し、位置引数もrecord leafも実undefinedとして渡す（recordのown keyを維持）。既存接続候補生成・位置引数の可否・undefined decoderは共通CompilerのTrigger/Operation束縛から得る有効Presenceを使用し、PIの既定Presenceやmarkerの表記だけで再判定しない。位置fieldの欠落、重複対応、その他の特殊搬送はこの直接経路では受理しない。既存の実装抽出と仕様を照合してAIが対応を決める。export名から意味を推定しない。生成器は実moduleを直接importし、実引数を渡し、実record全体を対応付けて既存Oracleに渡す。余剰key・欠落・誤値は正規assertionで拒否し、欠落module/exportは接続エラーであり期待Redとしない。手書きDriverを要求しない。実production scope外・test supportへの接続はWorkで拒否し、実行Checkには対象sourceを明示inputとして束縛する。stateを持つ場合は、同じ `direct_callable` の `export` に代えて `method` と `receiver` を指定する。例：`{"method":"submit","parameters":["input.enabled"],"return_fields":{"accepted":"output.accepted"},"receiver":{"export":"Subject","kind":"constructor","parameters":["state.ready"],"observe":"observe","return_fields":{"ready":"state.ready"}}}`。`receiver.kind` は実constructorまたはfactory（`factory`）。準備は実constructor/factoryへ全state引数を渡し、Trigger前後とも同じ実instanceの観測methodを呼び、実recordを完全対応でOracleに渡す。期待stateの保持・模倣・echoは行わない。実receiver・method・観測methodの欠落は接続エラーである。単一Trigger・statelessの標準Response JSON bodyは、既存Inspectorの明示carrier対応と実抽出結果を再利用して `direct_callable.return_carrier: standard-response-json` を指定できる。生成テストは実Responseを受け取り、標準JSON body読み取りで得たrecord全体を同じPI対応・Oracleへ渡す。別recordを代用せず、Response欠落を接続エラーとして扱い、JSON解析不能・余剰/欠落/誤値を実観測結果の失敗として扱う。HTTP配送・status/header・他のcarrier・対応できない状態準備・観測/作用・operation frameには既存Driver/搬送を利用する。これは新しい技術Skillや実装方式の強制ではない。
直接callableは、Vectorにprovide IDがないことだけで単一断面と判断しない。Source由来のTestModelのPI owner・受付／提供Operation集合から、一つのTriggerに対応する一意のPI断面を確認する。複数のOperation・peerを直接戻り値に平坦化せず、既存Driver接続へ委ねる。既存の未束縛の単一provideは許容する。Inspectorからの自動接続候補も同一のPI・accept・provide IDと照合し、実peer・配送やInterface閉集合の証明へ昇格させない。

既存の採用済みTypeScript Inspectorに `input_parameter_fields` と `return_record_fields` の実PI対応が既にある場合、`python .cat-system/skills/tech-vitest/scripts/cat_vitest_renderer.py --work <Work>` で同じ現行compiler抽出から直接Binding候補を得られる（spec-test-syncの非既定配置では実際の `--prefix` を指定）。既存の有効なBindingがない場合の読取り専用準備であり、別の対応表・中間ファイルを要求しない。実callable所在・固定引数数・明示対応・全Vectorの既存Renderer適用条件を照合し、曖昧・欠落・未対応は候補を生成しない。出力の `status: candidate` は合格証拠ではない。候補を既存guard内でBindingへ反映し、実Red/Greenまたはsuite-runを行う。実装の不適合出力だけを理由に候補抽出を止めない。TypeScript採用やConformance bindingの新規作成を強制せず、既存の個別接続準備は維持する。

直接接続の初期化失敗・接続先欠落・実初期状態の不一致は `CAT test connection:` による実行不能証拠として扱い、JUnit交換形式で意味的なTCE Redから区別する。実初期状態が成立して初めて対象Triggerの結果を判定する。接続失敗でimplementationへのhandoffを開始しない。

## JUnit evidence adapter

Workの`checks`に、現行Vitestの対象テストを実行し`{report}`へJUnit XMLを書き出す**実際に検証したargv配列**を定義する。`cat_flow.py run --id <check-id> --execute`はテスト名を一意照合し、欠損・skip・error・対象外失敗を区別する。Redにおける失敗理由の同一性は機械だけでは確定しない。実WebAppで実行する場合はDocker/DB fixture・本番データ非破壊を正本文書とTESTING.mdで確認する。

実装適合の採用技術制約は `cat_test_technology.py` が全current-itemの独立Queue証拠と、再生成したテスト、Driver/Binding、宣言入力、実runner/HEAD・named JUnitの一致を確認する場合に限り充足できる。単なる成功終了やQueue doneを証明として扱わない。


`semantic_value_transport: "cat-exact-values/v2"` は明示の共通厳密runner搬送。既存field-ID mapと操作frameを維持し各field値を可逆treeにする。整数/binary64、code point/surrogate、再帰構造を区別し、固定等値と許容所属は共通評価器で検査する。値形式・エラー契約は [機械的変換](../../../.cat-system/docs/機械的変換.md) の共通厳密runner搬送を参照。Driverは実観測からtreeを構成し、期待値を流用しない。有効なinput Presenceがundefinedなら `['undefined']`、欠落はkeyなし、nullは `['null']` とする。一般の値／結果のundefinedは受理しない。VitestのDriverは `semanticValueTransport` を同版として宣言する。

`action_transport: "cat-driver-actions/v1"` を明示した既存Driverは `triggerExecuted(operations, trigger, input)` で同一実行の `output`、`observations`、`actions` を返す。各実作用は `{id, target, value}`（valueは共通tree）。作用と状態・PI出力を同じ許容Outcomeで検査する。宣言された観測も既存搬送でカバーし、期待値の転記で実観測を代用しない。VitestのDriverは `actionTransport` に同版を宣言する。
