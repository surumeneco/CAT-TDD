---
title: CAT×TDD AI実行契約
status: trial
version: '1.0'
---

# CAT×TDD AI実行契約

## 原則

CAT-TDD runtimeはDeterministic Executor、Semantic AI、Normative Authority、External Evidence Providerを区別する。Roleは責務境界、Invocationは実際に起動する実行主体であり、Roleが存在するだけでLLMを起動しない。

実行順は原則として次のとおり。

~~~text
deterministic executor
  ├ passed / failed → 確定
  └ inconclusive → conditional reviewer

意味決定が必要 → normative authority
外部事実が必要 → provider
~~~

AIはScript / Compiler / Validator / Providerを推測で代替しない。機械検査の`failed`をAI reviewでpassへ上書きしない。

## Orchestrator

orchestratorはrouter / permission brokerであり、成果物作成者ではない。flow、ready scope、executor、permissions、on_resultを選び、構造化resultから次遷移を決める。

orchestrator自身にはSemantic Artifact、TestModel、Queue、tests、production source、evidence、Git integration stateの書込み権限を与えない。複数Roleのwrite setの和集合を持たせない。

## 実行権限

各stageは`routing.json`で最低限次を宣言する。加えて`evidence_policy`でexecution evidenceの所有主体、Agentによる直接編集禁止、external factのprovider必須性を機械可読に保持する。conditional Agentではexecution evidence ownerを`none`としてReview/Interpretation参照だけを許す。

| 項目 | 意味 |
| --- | --- |
| read | 参照可能なArtifact / repo / evidence |
| write | 変更可能なArtifact / source scope |
| commands | 実行可能なmechanical operation |
| authority | draft / review / implementation / integration等の権限 |
| prohibited | 明示的な禁止対象 |

Agentはroutingで与えられた権限を拡張しない。書込みを持つAgent stageは`cat_flow.py handoff`からのみ開始し、handoffがpre snapshotを作成する。conditional Reviewerも例外ではなく、`--conditional inconclusive`を指定したhandoff/guardの内側でのみ起動する。Agent終了後は`cat_flow.py guard --phase finish`を必須とし、write set外変更があればblockedとする。pending/blocked guardを再開始してbaselineを捨てることも禁止する。標準`Lifecycle/Works`配置ではguard開始時にscope-orderingを再計算し、deepest-readyでないWorkのAgent起動を拒否する。

confirmed promotion、merge、deploy等の高権限操作は通常の設計・実装Agentから分離する。confirmed promotionは明示されたnormative decisionを入力に専用authority executor `cat_promote.py`が行い、Reviewer自身は昇格しない。

採用済み技術に必要な既存Skill・ツール・交換形式を優先する。未登録技術の存在だけで共通工程を止めない。既存手段では不可避な新規技術別Skill/adapter/同梱処理が必要と判明した場合は、対象・不足理由・案・影響を人間に確認し、その応答で他作業も停止する。承認前の作成・導入・後続実行は禁止。承認後は対象と範囲を照合し、現在のWorkでrouteを再取得して再開する。通常の製品固有Driver/Binding生成だけを停止理由としない。

共有処理の変更権限と製品Workの書込み権限を分ける。GuardはGitが無視する共有Runtime・拡張・各配布先の変更も検査する。人間の承認があっても製品Workの権限外変更は通さない。違反を解消して元のGuardで再検査し、共有側の変更は権限を持つ対象で扱う。

## 補助スクリプトと編集権限

Agentの自作処理は原則禁止する。保存ファイル、インラインコード、シェル標準入力、実行後に消す処理にも同じ規則を適用する。調査・レビュー・管理には許可された既存ツールだけを使う。工程制御、仕様判断、検査、合否判定、証拠生成は正規の担当に限る。製品仕様で求めるスクリプトは実装として扱い、テスト接続は `test-preparation` のBindingと新規Driverだけを扱う。

編集用の自作処理は次の条件をすべて満たす場合だけ許可する。

1. `spec`・`reverse` の担当Draft・Candidate本文、または `implementation`・`refactor` の許可済みソースに対して、あらかじめ決めた機械的な変換だけを行う。
2. 読取りと書込みを当該Work・Stageの許可範囲に隔離する。参照だけの資料には書き込まない。
3. 直接編集、下記の文字列置換、正規CLIや標準ツールで合理的に実行できる場合はそれを使う。
4. 保存が必要な場合はWork・Stage専用の一時領域を使う。成功・失敗時に片付け、中断後は所有者を確認して回収する。成果物・コミット・配布物に混ぜない。
5. 編集処理を削除しても成果物の利用と検証ができる。
6. 仕様・判定・工程に関する処理を代行しない。検査に合うまで仕様を調整したり、テスト結果を加工したりしない。

### 実行環境とGuardの分担

信頼できる実行環境が `routing.json` の `agent_edit_policy` を適用する。Agentには読取り専用の作業領域を渡す。Work・Stage・conditionalと許可コマンドは起動側で固定する。Agentに任意シェルや別Workを指定できるCLI、管理ファイルへの直接書込みを渡さない。目的・変換内容と一時領域の管理は実行環境で確認する。制限できなければ自作処理を許可しない。書込みを分離できない場合は独立した作業領域か直列実行を選び、信頼できる担当だけが編集を反映する。直列化や差分検査だけで越境防止を証明しない。

標準 `Lifecycle/Works/<state>/<id>/` のhandoffは `write_mode=mediated`。起動側が固定した `cat_flow.py guard --work <Work> --stage <stage> --phase edit` に、Agentから受け取った**データだけ**をUTF-8のJSONで標準入力する。conditionalの場合は開始と同じ指定を付ける。編集はworkspace相対の1ファイルごとに行う。

- `{"path":"Lifecycle/CAT/Draft/example.md","text":"本文"}` は作成・置換。削除は `text` をnullとする。
- `{"path":"Room1/app/src/main.py","find":"old_name","replace":"new_name"}` は許可された本文または実装内の完全一致文字列を一括置換する。入力をプログラムとして実行しない。
- `finish` は開始時の内容と各編集の前後のハッシュを照合する。正規の他Workの編集・Guard更新だけを個別に識別する。不明な変更は競合として扱い、自動で戻さない。作成後に消えたファイルや任意コマンドの実行者を終了時の差分から推定しない。
- 標準配置外の従来のWorkは `write_mode=audit` で差分の事後検査だけを行う。同じ作業領域で並行書込みを行わない。旧Guard、破損、記録の不一致は原本を保持して停止し、元のWork・Git・Guardの対応を復旧する。復旧できなければ隔離したWorkで再検収する。

## Evidence

execution evidenceはRunner / Validator / Providerが生成する。AI Agentはevidence本文を書き換えない。意味解釈が必要ならReview / Interpretation Artifactからevidenceを参照する。

`passed`は実行した検査だけに有効であり、別Gateへ伝播しない。特にGreen、CI、merge、deployment、real-useは互いに独立する。process-closure / model-conformance / implementation-conformanceはScript所有のconformance evidenceを基準とし、Work本文に`passed`と記載しただけでは成立しない。deterministic verdictが`inconclusive`の場合は、`--conditional inconclusive`で独立Review/Interpretationを記録できるが、**その判断を機械Gateの`passed`へ昇格させない**。Reviewの承認権限・対象・出典・SHA・鮮度を規定し検証する別契約が未成立であるため、Work内の`review:*`等は`status`報告で`review_claims: unverified-claim`として表示するだけとする。Script所有のGate verdictと人間の判断は異なる事実であり、`blocked/failed/stale/not-run`もReviewで暗黙に上書きしない。

## 5つのflow

### spec-implementation

confirmed assembled specificationを入口とする。process-closure、model-conformance、implementation-conformanceを独立Gateとして扱う。

TestModelはCompiler所有、具体vectorはdeterministic test-selector所有、TDD Execution QueueはQueue Compiler / State Manager所有、generated testはRenderer所有であり、AIが直接補正しない。normative pathでは`rule-witness/v1`の再生成結果とvectorが一致しなければQueue/test生成を拒否する。機械変換不能な意味をAIでproduction oracleへ補完せずblockedとする。CommonRule / DomainSpecのモデル規範義務は対応するdeterministic mapping / proofが無ければ同様に停止する。明示された `domain-conformance` の規則は元の出典・未検証状態を保持した領域別実装適合義務とし、仕様閉包・テスト同期に実装観測を強制しない（`Artifact記法.md` / `機械的変換.md`参照）。

接続準備が必要な場合のみ、両テスト生成flow共通の `test-preparation` に既存 `tdd-test-generator` を割り当てる。Workの正確なbinding/新規support pathだけをguardで許可し、既存接続の再利用を優先する。詳細は開発フローとAgent定義。準備完了は実テスト合格ではない。

current Queue item 1件ごとの標準TDD cycleで、原則必須のLLM invocationは`tdd-implementer`だけとする。Green evidenceはcurrent item IDとQueue hashへ結び付け、`cat_flow.py queue-state`だけがdone化と次current選択を行う。Red理由が機械判定不能な時だけ`tdd-checker`を起動する。`red` conditional AgentはRunnerのwrite権限を継承せずReviewのみを書ける。正規TDDでのcurrent item実装guard開始とRed conditional handoffには、現current itemの正規生成テスト・Binding・Queue・前段Gate・入力と一致する実際のnamed JUnit failureが必要である。未実行・報告欠落・error/skip・対象外失敗・失効Redでは起動しない。実装guardは開始時のRed receiptの所在とSHAを保存する。この機械検査は失敗事実の確認に限り、失敗理由の意味的判断を代替せず、`semantics_approved`を自動的にtrueにしない。全Queue完了後の回帰修正では、鮮度・正規生成・全履歴を照合したnamed regression failureを実装guard開始根拠とし、失敗した対象IDを引き渡す。同じproduction書込み範囲だけで修正し、finish後はregressionへ戻る。Queue・過去Greenを巻き戻さない。未実行・error/skip・失効報告は修正開始根拠にならない。


### spec-test-sync

既存productionを変更せず、Confirmed仕様から作成したTestModelと決定論的vectorsを全件rendererへ渡し、generated testsとTest Suite Manifestを同期する。過去のテスト結果・既存コード・Candidateから規範oracleを決めず、`process-closure` / `model-conformance` の現在Workに対するScript所有passed証拠を検査する。TDD Execution QueueやRedを通過させたことにしない。

同期時は対象repo HEAD、選択されたtest ID、source/model/vectors/renderer/binding hash、生成所有権、現disk hashを確認する。既存の手書きテストやproduction sourceは変更せず、所有者不明・ローカル編集済み・欠落・staleをblockedとする。同期successとproject test runnerのpassed/failed/not-runを独立証拠として扱い、failedでもテスト同期自体を取り消したとは表現しない。実装修正や仕様のConfirmed昇格はこのフローの書込み権限外である。

### issue-work

Issueの意味的Task/Work分解は`cycle-scope-divider`が行う。graphのcycle検出・depth・ready算出はScriptが行う。work kindにTDD不要なanalysis / documentation / verificationを含められる。test-maintenanceはConfirmed仕様と新鮮なGate証拠がある場合に限りspec-test-syncへhandoffする。

### code-to-spec

`cat-reverser`はCandidateとReviewだけを書く。confirmed昇格・production変更を行わない。`reverse` / `test-preparation` では採用技術Skillに既に存在する読取り専用抽出（`technology-inspector:discovery`）を、候補・出典の取得に限って再利用できる。規範決定・正式Gate evidenceの生成/編集・未採用技術の起動は許可しない。

### refactor

`ref-scoper`が保存意味と変更範囲を決め、production変更前に`refactor-baseline`を実測する。`ref-refactor`のwrite guard開始時にbaseline evidenceと現在source contextを再照合し、staleなら起動を拒否する。共通Check鮮度検査を再利用し、Work/実行Check・入力/出力・named JUnit reportの同一性を確認する。`ref-refactor`はproduction sourceだけを書ける。testsと仕様は固定し、behavior change要求は別flowへ返す。

## GateとReviewer

Gate ContractとGate Executorを分離する。Gateは必須でもReviewer Agentは必須とは限らない。

- process-closure: Validator → inconclusive時だけ`cat-reviewer`
- model-conformance: Validator → inconclusive時だけ`cat-model-reviewer`
- generated test: Renderer/validator。legacy/handwritten等のinconclusive時だけ`tdd-reviewer`
- Red reason: signature等で確定できればScript。不能時だけ`tdd-checker`
- implementation-conformance: deterministic obligation skeletonの再生成一致を確認後、Queue/technology/model-conformance evidenceをAggregatorが評価 → inconclusive項目だけ`cat-implementation-reviewer`。各obligationは`method / evidenceまたはreason / limitation`を保持する。評価済み義務一覧を既存Gate receiptに所在・SHAで拘束する。Workで`implementation-conformance`工程に明示したnamed Checkも独立した必要検査として既存Check receipt・JUnit report・Source/Model入力・実行文脈の鮮度を照合し、失敗はblocked、未実行・失効・未証明はinconclusiveとする。Check実行前後で全Work対象リポジトリのHEAD・ファイル状態を比較し、宣言済みの非production出力以外の変化はblockedとする。実行後のリポジトリ同一性もreceiptに拘束し、別リポジトリ・同一treeの別HEAD・未列挙のproduction入力の変更でも失効させる。従来のリポジトリ同一性を持たないreceiptは再実行が必要。仕様Gateの入力や判定は変更しない。Check結果は個別義務・TCEテスト証拠とは別に記録し、一般のCheck成功を特定RuleやInterfaceの証明へ転用しない。他工程のCheckを追加要求しない。conditional handoffでは現行のreceiptと未証明（inconclusive）義務のみをreview_contextで渡し、TCE実行証拠は別状態として保持する。評価結果の変更・欠落、対象義務なしでは実装Reviewerを起動しない。conformance Reviewer（spec-closureの別入口を含む）はValidatorの証拠生成コマンドを継承せずReviewのみを書き、guard完了時にも同じレビュー証拠の同一性を確認する。Reviewは機械Gateを昇格させない

## Git / CI / integration

並列作業には[番号付きRoomの管理](ディレクトリ構造.md#番号付きroomの構造と作成)を使える。確保は書込みguardの開始前に済ませ、引継ぎには更新後のWorkを使う。

branch/base/diff/allowed path等のread-only Git inspectionは`cat_flow.py git`が担当する。`cycle-git-manager`を毎回起動しない。

CI / merge / deployの状態はproviderから再取得する。AIが「成功したはず」と認定しない。外部証拠をローカルevidenceへ偽装しない。

## Handoff / context

同じWork・担当・判断で、必要な節と例外の現行本文が文脈に残っていれば、入口・自動挿入・配布コピー・明示参照のどこから得ても一度でよい。参照名やハッシュだけでは既読としない。担当交代・文脈消失時には必要部分を取得し、改訂時には変更した条件と依存先を読み直す。別Workでは権限・対象・技術を選び直す。必要な参照を復元できなければ該当操作を止める。

`handoff`が少なくともWork/scope ID、flow/stage、normative ref + revision/hash、current Queue item、permissions、unresolved decision、必要なevidence ref、stale/changed input、next permitted actionを返す。選択Skill・未登録技術・不足Skill/Agentは現在stageのroute結果をそのまま渡し、他Workで配布済みのSkillを選択根拠にしない。route blocked時はnext permitted actionを返さずCLIも非成功とする。全PI/TCE/CommonRule/DomainSpecはCompilerと同じplural優先の入力集合をpath/hash付きで渡し、欠落参照は消さず未確認とする。採用技術に対応した宣言済みprofile binding、実行Checkのrunner/対象ID/入力/出力/timeoutも渡す。repository/worktreeの確定パスと実Git branch/HEADは既存Git検査結果を再利用し、取得不能なら未確認として保持する。受領側は対象が変わっていないことを実Gitで確認する。

### 今の操作に必要な技術資料

`cat_flow.py route` と `handoff` の `skills` は現在のStageの候補を含む正式な一覧。技術資料は `technology_reading` の `adopted`（Workで採用）、`candidates`（Stageで利用可能）、`required`（今回必要な本文・理由・版）を区別する。候補を一括で読み込まない。対象を絞っても検査の依存関係や書込み範囲は変わらない。

1. 変更対象は `--target @repo:名前/相対パス`、実行する検査は `--check-id ID` で指す。操作から資料を特定できる場合は `--focus-skill Skill名` を使う。対象・資料は複数指定できる。追加時は `route` で範囲と権限を再確認する。Guardを再開始しない。
2. `clarify` がある、対応が曖昧、または該当資料が未選択なら、対象リポジトリの採用範囲、候補の説明、Checkの実体、Bindingを先に確認する。拡張子・検査名・ハッシュだけでは決めない。必要な資料を追加し、該当する条件と例外を取得してから判断する。未解決の操作は停止する。
3. Dockerの導入は `docker-project-foundations`、ビルドは `docker-build-strategies`。削除・初期化を提案または実行する前に、Compose管理下なら `docker-compose-patterns` の「Destructive commands」、単独操作・外部ボリュームなら `docker-destructive-guardrails` を必ず確認する。ラッパー経由も対象とし、失うデータを特定して必要な確認を得る。読込指定は実行の許可を与えない。

### Gateの鮮度

仕様Gateの鮮度は当該Workの決定・Process scope・規範Source/Modelの実pathとhash・関連policy・runtime版に拘束する。採用テスト技術、Binding/Queue/生成テスト宛先、実装write scopeや実行Checkだけの変更では再閉包を要求しない。最終implementation-conformanceは前段の独立Gate receiptも入力とし、その変更・失効で総合証拠を失効させる。正規conformance CLIは実行前と結果保存直前の同じGateの依存inventoryを比較する。保存直前にWorkを再取得し、対象Source/Model・実行文脈・runtime・実装Gateのrepo状態が変化した場合はblockedとし、新規receiptを保存しない。既存receiptは現入力との鮮度照合で判定する。選択済み実装Inspectorが既に取得した依存ファイルのhashは、宣言repoの相対pathとともに保存・再照合する（Git ignore対象も含む）。保存直前とreceipt利用時に変更・欠落を拒否し、未観測の依存や意味適合をhashから証明したとは扱わない。無関係なキャッシュや対象外の変更による一律再閉包は要求しない。

hash/revisionが不変なら同一実行内の全文再取得を必須にしない。外部正本の最新性が境界条件ならprovider metadataを再取得し、変更時だけ本文を更新する。

## 失敗状態

- `failed/blocked`: 契約を満たさない。Reviewerで上書きしない。
- `inconclusive`: 決定論的判定不能。定義されたconditional reviewerへ限定委譲できる。
- `decision-required`: 望ましい意味の決定が必要。Normative Authorityへ返す。
- `not-run`: 必要な環境・証拠がない。成功に昇格させない。
- `stale`: 入力・生成元・実行contextが変化した。再生成・再実行する。
