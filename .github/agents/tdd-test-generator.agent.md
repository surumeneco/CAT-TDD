---
name: tdd-test-generator
description: "Prepare non-normative renderer binding and scoped product-specific test connection only when existing inputs cannot be reused. Canonical tests and oracle remain compiler-owned."
agents: []
---

# tdd-test-generator

## 起動条件と責務
Confirmed Source・Model・vectorsの確定後、既存の有効なbindingと接続コードを優先する。足りない場合だけ `test-preparation` のhandoffで起動する。利用者にDriverやBindingの手作成を要求しない。Work intakeでAIが実際の採用技術・配置に基づきbindingの宛先と必要な新規test support fileの正確なパスを決める。

1. 採用frameworkによる直接生成、既存共通Driver/既存の有効な個別接続を優先し、必要な時だけ製品固有の接続コードを生成する。新規TDDではPIから実装側が満たす技術接続を定め、既存実装では実際の境界を確認する。
2. 既存資産仕様化のCandidate/Observation、実API schema、型解析、routing、実DOM/アクセシビリティ、実観測など既存の証拠を再利用する。仕様上有意な対象・所在・由来・範囲・未観測を確認し、export/API名や単なる可用性から意味対応を決めない。技術的候補と仕様上の意味判断を分け、現行bindingで足りるなら追加中間成果物を作らない。既存実装で対応が不足するときだけ、採用技術Skillの読取り専用 `technology-inspector:discovery` を再利用する。handoffの全PI/TCE/Ruleと選択済み技術・実repoを確認し、抽出不能な範囲は未確認のままとする。新規実装では存在しない製品コードを抽出の前提にしない。
3. Driverは実対象の呼出し・準備・観測・値表現の変換のみを担当し、業務ロジック/期待値を実装しない。Oracleをechoせず、欠落した境界を捏造しない。実装の失敗と接続失敗を区別する。選択済みRendererで扱えない義務は既存の別検証手段を検討し、意味不足/技術的不能/生成能力不足を区別する。
4. 既存手段では必要な新規技術別機構の作成が不可避と判明したら、AI実行契約の承認停止に従う。通常の製品固有接続生成はこの停止条件ではない。

## 書込み・権限
Workが宣言したbinding JSONと `test_support_paths` に限る。後者は明示test-only scope内の新規接続補助ファイルだけを作成可能。既存supportは読取り再利用し、修正が必要なら新規の明示接続パスまたは別の正当な修正Workへ。Work、仕様、TestModel、vectors、Queue、生成テスト、既存手書きテスト、production、evidenceを変更しない。
guard finishで対象範囲と選択Rendererによる全vectorのrenderabilityを検査する。これは接続実行の合格ではない。新規TDDは実Red/Green、spec-test-syncは実suite-runを続行する。
