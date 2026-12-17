---
title: CAT Artifact形式契約
status: trial
version: '1.1'
---

# CAT Artifact記法

## 1. 基本原則

CATの人間向け正本はMarkdownとする。新規の意味Artifactは `semantic_contract: markdown-v2` を使用し、Process / PI / TCE / CommonRule / DomainRule / DomainSpecを、人間が振る舞いと境界を直接読める形で記述する。

機械処理ではMarkdownを `cat-machine/v2` 相当の型付きIRへ正規化してよい。IRはコンパイラ内部・cache・debug用の派生物であり、意味の正本ではない。同じ意味をMarkdownとJSONへ二重入力しない。

旧 `semantic_contract: markdown-v1` と `machine-only` は互換入力として読み込めるが、新規作成の標準ではない。

### Artifactの二群

**Semantic Artifacts**はプロダクトの意味を保持する。

- `process`
- `pi`
- `tce`
- `common-rule`
- `domain-rule`
- `domain-spec`
- `test-model`

**Lifecycle / Evidence Artifacts**は開発作業・証拠を保持する。

- `candidate`
- `work`
- `gate`
- vectors / binding / execution evidence

Git branch、JUnit、command、framework等は後者に置いてよいが、Process / PI / TCEの意味定義へ混入させない。

## 2. 共通front matter

front matterは識別・索引・出典用の小さな機械メタデータに限定する。keyはtooling互換のため英語固定とする。本文は `language` に応じた日本語/英語表記を使用できる。

~~~yaml
---
cat_version: '0.3'
kind: tce
id: xplay.spot.save
status: confirmed
process: xplay.spot
source_refs:
  - Docs/Constraints/approved-requirements.md
decision_ref: user-decision-or-normative-url
refs:
  - xplay.spot.pi.input
base_revision: commit-or-revision-when-applicable
semantic_contract: markdown-v2
language: ja
---
~~~

`source_refs` は適用先プロジェクトが保持する出典参照であり、上例は利用側ワークスペース内の架空パスである。本パッケージに特定の私有ストレージへの接続を要求しない。実際の `confirmed` Source では、そのプロジェクトで検証可能な実在参照と承認根拠を指定する。

`language` は `ja / en`。`confirmed`では `decision_ref` を必須とする。Artifact ID / Process IDは参照安定性のためASCII安定IDを推奨する。一方、本文中のTrigger、field、state、observation、action、DomainRule parameter等はPython identifier互換のUnicode識別子と `.` による階層表現を使用できる。

## 3. 多言語表記

`markdown-v2`では少なくとも日本語と英語の次の見出しを同義として扱う。

| English | 日本語 |
| --- | --- |
| Contract | 契約 |
| Interfaces | 境界 |
| State | 仕様状態 |
| Observations | 観測能力 |
| Actions | 作用能力 |
| Triggers | 起点 |
| Boundary | 境界 |
| Fields | 項目 |
| Operations | 操作 |
| Constraints | 制約 |
| Behaviors | 振る舞い |
| Definitions | 定義 |
| Evidence | 証拠 |
| Scope | 範囲 |
| Technologies | 技術 |
| Repositories | リポジトリ |
| Checks | 検査 |
| Gates | ゲート |
| Compilation | 変換 |

日本語と英語は別仕様ではなく、同じ内部IRへ正規化される表示aliasである。

## 4. Process

Processは実装componentではなく、仕様上区別するブラックボックス境界である。`markdown-v2`では、境界、内部仕様状態、観測能力、作用能力、Triggerを第一級構文で宣言する。

~~~md
# Process: xplay.spot

## 契約
閉世界: 真

## 境界
| PI |
| --- |
| xplay.spot.pi.input |

## 仕様状態
| ID | Domain |
| --- | --- |
| 状態.保留 | 真偽 |

## 観測能力
| ID | 情報源 | Domain |
| --- | --- | --- |
| 観測.現在時刻 | システム時刻 | 整数[0..] |

## 作用能力
| ID | 対象 | Domain |
| --- | --- | --- |
| 作用.監査通知 | 監査通知先 | 真偽 |

## 起点
| ID | 由来 |
| --- | --- |
| 保存要求 | xplay.spot.pi.input/save |
~~~

### 意味

- `境界 / Interfaces`: このProcessに接続するPI Artifact ID。
- `仕様状態 / State`: 後続の振る舞いを変える内部仕様状態。実装上の一時変数は置かない。
- `観測能力 / Observations`: PI入力・仕様状態以外にConditionが読める仕様上の情報源。
- `作用能力 / Actions`: PI出力・仕様状態更新以外にEffectとして保証できる外部作用。
- `起点 / Triggers`: TCEを評価する起点。

PIの受信項目・Processの仕様状態・明示観測能力が、Conditionから参照可能な集合を構成する。PIの送信項目・仕様状態・明示作用能力が、Effectの作用可能集合を構成する。

## 5. PI

PIはProcess間の境界状態空間であり、実装上の型定義そのものではない。Process内部状態をPIへ混ぜない。

~~~md
# PI: xplay.spot.pi.input

## 境界
| 相手Process | 方向 |
| --- | --- |
| xplay.user | 双方向 |

## 項目
| ID | 方向 | Domain | 存在 |
| --- | --- | --- | --- |
| 入力.x | 受信 | 文字列<安全符号付き整数> | 必須 |
| 入力.z | 受信 | 文字列<安全符号付き整数> | 必須 |
| 出力.x | 送信 | 整数 | 必須 |
| 出力.z | 送信 | 整数 | 必須 |

## 操作
| ID | 方向 | 起点 |
| --- | --- | --- |
| save | 受付 | 保存要求 |

## 制約
| 式 |
| --- |
| `入力.x != "" または 入力.z != ""` |
~~~

`項目 / Fields` 表には任意の `定義理由 / Definition reason` 列を追加できる。全接続先に対応しない提供項目の存在理由を非空の自由文で記述するためのもので、項目のDomain・Presence・制約・許容結果・接続対応・実装手段を変更するものではない。空白は理由なしとする。同じ項目に対する理由を接続先ごとに重複記述しない。Compilerは理由をPI所有Fieldの `definition_reason` に保持し、JSON/Markdown TestModelから独立Source照合する。理由の意味上の妥当性は仕様承認者が判断する。

### 境界方向

| English | 日本語 | 意味 |
| --- | --- | --- |
| receive | 受信 | 相手からProcessへ入る境界 |
| send | 送信 | Processから相手へ出る境界 |
| bidirectional | 双方向 | PI全体が双方向 |

### 項目Presence

| English | 日本語 |
| --- | --- |
| required | 必須 |
| optional | 任意 |
| absent | 不在 |
| undefined | 未定義 |

PresenceはCATとして有効な意味であり、Domainの`nullable`とは独立している。`optional` の欠落、`absent`、`undefined`、`null`、空文字列、0、falseを同一値に変換しない。

### 非required Presenceを条件で扱う機械的表現

入力Presenceは `required / optional / absent / undefined`、Domainの `nullable` は独立する。非required入力を読むConditionは、値の通常参照に暗黙の既定値を設定しない。

| 条件式 | 意味 |
| --- | --- |
| `is_missing(input.x)` | PI入力のキーが存在しない場合のみ真 |
| `is_undefined(input.x)` | PI入力が明示的なundefined状態の場合のみ真 |
| `is_present(input.x)` | キーが実在する値である場合のみ真。`null` も値として存在するため真 |

これらの関数にはPI入力フィールド、または必須PI入力recordの直接項目を1個渡せる。Conditionは`and`/`or`を左から短絡評価するため、例えば `is_present(input.x) and input.x > 0` は値欠落時に通常参照を行わない。`is_missing`による欠落と`nullable`による`null`は別状態である。欠落/undefinedを通常演算で読む場合はClosureを`unproven`とし、TestModelの正本合格を認めない。

正規Compilerは、閉じた有限Domainの`optional`に欠落＋各値、`absent`に欠落のみ、`undefined`に明示undefinedのみ、`required`に各値を割り当てる。単一の受付Operationに対する操作別Presenceも適用する。受付Operationが曖昧な場合、出力のnonrequired Presence、無限・列挙上限超のDomain、nonrequired入力を直接読むEffectなどはまだ完全証明しない。

決定論的Vectorsでは欠落をキー省略、undefinedを `{"$cat_presence":"undefined"}` として区別する。undefinedをVitestで伝送する場合は、実装側のDriver Bindingに`undefined_transport: "js-undefined/v1"`を明示した場合だけ生成を許可する。生成されたテストはJSONの一時マーカーを**実際のJavaScript `undefined`**に変換してDriverへ渡し、Driverの`undefinedTransport`属性が同じプロトコルを申告することを実行時に確認する。未設定・別プロトコルはblockedを維持し、nullや通常値への置換を認めない。この契約は**Driverが実際に外部境界まで同値転送した証明ではなく**、正規の実テスト実行・Implementation Conformanceが別途必要。

PI全体の既定Presenceと操作別の例外を区別する場合、必要な行だけ`## 操作別存在`（英語:`## Operation presence`）に宣言する。

| 操作 | 項目 | 存在 |
| --- | --- | --- |
| save | 入力.x | 必須 |

操作IDと項目IDは同じPIに属していなければならず、重複した組を宣言してはならない。Compilerはこの表をTestModelの`operation_presence`へ出典PI付きで保存し、独立したModel Conformanceで照合する。

明示的なテストベクトルでは、受付操作を`operation`で特定し、任意項目の欠落は`input`のキーを省略し、`undefined`は`{"$cat_presence":"undefined"}`と表す。提供操作に応じた出力Presenceがある場合は、所有PIごとに一意に定まる全提供Operationを特定する。単一なら`output_operation`、異なる複数PIで当該Triggerに明示的に束縛される複数なら`output_operations`（重複なしのOperation ID配列）を使う。両者の同時指定、欠落・余剰・別Triggerの操作IDは拒否する。配列の順序は処理順を意味せず、決定論的selectorはIDをソートする。これらは値の同一性の規則であって、実装の動作確認結果ではない。

現行`rule-witness/v1`は非必須Presenceの全組合せを自動選択しない。対応不能な範囲は`BLOCKED / inconclusive`として残し、`draft / partial`を自動的にConfirmedへ昇格させない。単一の出力操作が明示されたVectorsは従来のDriver Binding `output_operation_transport: "js-driver-provide/v1"`を使用できる。生成VitestはDriverの`outputOperationTransport`と`triggerProvidedOperation(operationId, triggerId, input)`の実在を検証する。複数PIの出力を含む場合は`js-driver-provides/v1`を明示し、`triggerProvidedOperations(operationIds, triggerId, input)`で**1回の論理Trigger実行**からOperation ID→そのPIの観測出力項目record（全出力不在の場合も空record）の写像を受け取る。同Bindingでは単一提供操作も同じ写像で扱う。生成テストは全Operation IDの完全一致・各出力の所有PIを検査した後、一つの許容Outcomeとして全state/outputを照合する。操作毎の別実行・別Outcomeの結果の合成を認めない。このDriverはテストアダプターであり、製品の公開API・呼出方式・同期／非同期・出力順を指定するものではない。宣言がない・未知の方法・曖昧な提供操作はblockedを維持する。`undefined`入力も明示的な`js-undefined/v1` Bindingがなければ拒否する。**これらのBindingは検査可能なDriver契約であり、現実の外部送信や複数Processの相互作用の証明ではない。**補助Probeの成功は規範的なTCE vectors、Queue、実行テストの代替ではない。

複数の提供操作のうちどのOperationに紐付くかが決まらない場合、機械的に操作を選ばない。`## Operation presence`等で所有PIごとの提供Operationと`required`・`optional`・`absent`の全結果frameが局所証明された範囲に限り、決定論的Vectorsの出力操作を導出する。同一PI内の複数提供操作は下記の明示フレームがない限り未証明。未束縛の提供操作、`undefined`出力は未対応。JUnitのscalar transportは明示 `java-driver-provides/v1` により対応可能な値域で出力Operation identityを扱う。

### Outcomeごとの提供出力フレームと評価断面

同じPIで正常・例外等の提供Operationが排他的である場合、または提供Operationの送信と受信の評価Triggerが異なる場合に、`## 提供出力フレーム`（`## Output frames`）を明示できる。例（`request`は受付、`ok`・`fail`は同じPIの提供操作）:

| 起点 | 振る舞い | 結果 | 操作 | 活性 |
| --- | --- | --- | --- | --- | --- |
| lookup | found | 1 | ok | one |
| lookup | not-found | 1 | fail | one |

英語列は `Trigger / Behavior / Outcome / Operation / Mode`。Outcome番号はTCEの1始まりの番号。活性は `one`（必ず一つ）、`zero-or-one`（零または一つ）、`none`（非活性）。非活性は操作列を `—` とする。同じPI・Triggerでは同一Modeで全Behavior/Outcomeを一度ずつ宣言する。他PIの操作、受付操作、未宣言Trigger、重複・欠落、Modeに反する活性を拒否する。各提供操作は1個の出力評価Triggerに活性として現れ、宣言済み提供操作の入力評価Triggerも表の対象に含める。他のTriggerでは当該PIの提供出力は非活性。既存のOperation Triggerは受信項目を評価できる起点を保持し、送信項目の評価Triggerだけをこの表から導く。分割cutの送信引数を終端で再送しない。

操作別Presenceは活性な提供Operationの送信項目に適用し、非活性なPIの送信項目は不在を要求する。全結果に対して required 欠落、absent 出力、他PI/非活性の出力を検査する。この限定契約は同一PIで同時に複数の提供Operationを要求する世界や、同じOperationを複数の出力cutで活性化する世界を表す一般契約ではない。そのような表現は未対応として扱う。処理方式・時間順序・実配送・同じ要求の相関を証明するものではなく、PI/Trigger/Outcomeの仕様上の帰属を保存する。

`output_frames`を持つTestModelからは、Vectorの`output_operations`に選択Behaviorの全許容Outcomeで活性になり得る操作の和集合（空も可）を保持する。展開された各許容Outcomeには当該Outcomeの操作集合を保持する。生成テストは1回の実行で観測したOperation ID集合・所有PI・state/outputを同じ許容Outcomeへ照合する。未知・欠落・余剰・別Outcomeからの合成を拒否する。Vitestは`js-driver-provides/v1`、JUnitは`java-driver-provides/v1`の明示Bindingが必要。Driverに渡す操作ID集合は観測候補であって、実装への操作発動指示ではない。

### 必須input recordの型付きmember参照

`markdown-v2`のPI制約／TCE Condition・Effectでは、例えばPIが`input.request : record<id:string,expected_version:integer[1..]>`をrequiredで宣言した場合、`input.request.expected_version == state.version`や`input.request.id == state.target_id`と記述できる。既存の完全なField IDが一致する場合はそのFieldを優先する。そうでなければ、末尾の1要素を親recordの宣言済みrequired memberに束縛し、IRの`{"op":"member","args":[{"ref":"input.request"},{"literal":"expected_version"}]}`として保持する。Markdown TestModelでは`member[input.request, "expected_version"]`と表示する。親record自体とmemberのDomain・Presence、所有PI・当該受付Operationを元Sourceから独立に検査し、親の実値から読み取る。新しいPI Fieldやwire項目を追加する意味はない。

契約は一段のrequired・非nullable member（boolean/integer/real/rational/string/enum、解決済みsequence）と一意の受付Operationに限定する。列memberは `length(input.request.vertices)` や `sequence_at(input.request.vertices, input.request.index)` で使用できる。Guardの長さ比較は直接整数literalまたは全列挙可能な有限整数参照の場合に限って既存の分割証明を適用する。列内容の比較や無界添字との比較の一般閉包を証明済みとはしない。未宣言member、非required親／member、Operation別の非required上書き、他PI入力、曖昧な操作、未解決型、型違いの比較、hidden DomainRule、複数段や提供応答の射影は拒否する。Effectの直接member参照は宣言Domain包含を独立検査する。比較式を許すことと全域証明・Effect全域証明は別であり、判定不能な式は閉包を証明しない。旧whole-recordの参照・型・wire表現は変更しない。

### 複数peerに対するOperationの明示対応

同一PIの`## 境界 / ## Boundary`に複数の相手Processを宣言する場合は、各`## 操作 / ## Operations`に`相手Process / Peer process`列を追加し、**固定Process IDまたは動的な`実行元Process`を明示**する。単一peerのPIでは従来どおり列を省略できる。`実行元Process`の機械表現は`@execution-origin`であり、特定のProcess IDではない。

~~~md
## 境界
| 相手Process | 方向 |
| --- | --- |
| xplay.launcher | 双方向 |
| xplay.command-source | 双方向 |

## 操作
| ID | 方向 | 起点 | 相手Process |
| --- | --- | --- | --- |
| startup_sync | 受付 | startup_sync | xplay.launcher |
| manual_sync | 受付 | manual_sync | xplay.command-source |
~~~

- CompilerはOperationとpeerの対応を出典PI付きIRへ保持し、TestModelのJSON・Markdown両方で独立照合する。静的な指定を全peerへ自動展開したり、別peerの同名Operationで代用したりしない。`実行元Process`はこの例外として明示的に宣言された場合だけ実行時に束縛する。
- 複数の静的Peerに対する対応先の未指定、境界外の固定peer、重複した境界peerは規範上の曖昧さとして拒否する。動的指定がなければ、旧単一peerの暗黙対応だけを維持する。合成では送受双方のPI／Operation／相手Processを同一接続ごとに検査し、一部のOperationが接続できても別Operationの接続証拠を代用しない。
- **動的相手の記法**：PIの`境界`行の相手、および`操作`行の相手として`実行元Process`（英語・内部表現は`@execution-origin`）を指定できる。境界に指定した場合、個々の開始元を事前に有限個列挙する必要はない。同じOperationに指定した場合、相手は各実行の開始Processに解決され、別実行の開始Processを代用しない。既知の静的Peer集合のPIでも、その集合内の実行元へ共通Operationを返す用途で動的指定が可能。静的に型が一致しただけでは配送先の実行時相関は証明できず、Compositionは`inconclusive`を保持する。提出Traceの実行IDとpeerの一致は形式整合性であり、実配送・Provider真正性・規範Gateの`passed`を保証しない。
- `xplay.command-source`のような論理actor識別子を、実在する独立サービスやHTTP境界として捏造しない。対象Processが組立て集合外なら外部境界として`inconclusive`を維持する。型付き接続が成立しても外部Effect/配送/時系列の証明とは別である。

**実行元を事前列挙しないPIの例**（受付・提供の双方で実行元を参照する場合）：

~~~md
## 境界
| 相手Process | 方向 |
| --- | --- |
| 実行元Process | 双方向 |

## 操作
| ID | 方向 | 起点 | 相手Process |
| --- | --- | --- | --- |
| request | 受付 | request | 実行元Process |
| reply | 提供 | — | 実行元Process |
~~~

### 操作方向

| English | 日本語 |
| --- | --- |
| accept | 受付 |
| provide | 提供 |

受付操作がTCEの起点になる場合はTrigger IDを明示する。

## 6. Domain記法

| 種別 | English | 日本語 |
| --- | --- | --- |
| 真偽値 | `boolean` | `真偽` |
| 整数 | `integer`, `integer[0..100]` | `整数`, `整数[0..100]` |
| 既存実数 | `real`, `real[0..1]` | `実数`, `実数[0..1]` |
| 厳密有理数 | `rational` | `有理数` |
| JSON構造値 | json | JSON値 |
| JSON属性object | json-object | JSONオブジェクト |
| 瞬間の抽象値 | instant | 瞬間値 |
| 文字列 | `string` | `文字列` |
| 安全な整数文字列 | `string<safe-signed-integer>` | `文字列<安全符号付き整数>` |
| 列挙 | `enum{draft, published}` | `列挙{下書き, 公開}` |
| 集合 | `set<string>` | `集合<文字列>` |
| 順序列 | `sequence<integer>` | `列<整数>` |

null / undefined / optionalの一般的な値意味を、コンパイラ都合で無理に別Domainへ縮約しない。Presenceまたは領域別仕様として意味を保持し、機械変換非対応ならその事実を明示する。

### 数値Domainの意味

`integer` は厳密整数、`rational` は厳密有理数を扱う。既存の `real` は厳密整数値と有限binary64値を許容し、真偽値・非有限値は含まない。範囲端点は整数表記なら厳密整数、小数点を含む表記なら有限binary64へ丸めた値として扱う（TCEの小数literalも既存の有限binary64評価に従う）。例えば `real[9007199254740992..9007199254740993]` の整数端点は区別されるが、`real[9007199254740992.0..9007199254740993.0]` の小数端点は同値に丸められる。型付き値等価性では整数 `1` と小数 `1.0` を区別し、数値の大小比較とは別に扱う。JSONの数値等価性とは異なる。

この既存精度で保持できない区別が仕様上有意なら、厳密整数・`rational` 等の明示された意味を用いる。任意精度の実数や厳密十進小数を `real` が保証すると解釈しない。非有限のliteral/端点は拒否し、証明できない演算や値域包含を合格にしない。既存の整数同士の `/` とrealの演算、明示された安全整数文字列の値域は変更しない。数値Domainの意味と対象技術の表現・搬送・証明fragmentは別であり、特定の製品数値型を強制しない。

### JSON・時点の明示Domain

jsonは有限のJSON木、json-objectはそのobject根を表す。null、真偽、文字、有限数値、array順と文字列キーobjectを保持し、循環、undefined、非有限数値、非文字キーを拒否する。深度上限やbinary64上限を型の規範へ追加しない。名前付き型JSONを使用する場合も、DomainSpecの明示宣言が必要で、名前から自動推定しない。

instantは内部の厳密な瞬間carrierを表し、無制約stringや推測した日時精度ではない。明示codecの対象形式/暦範囲と抽象値域を区別し、各APIのwire形式・timezone・epoch単位を統一しない。サブmsの区別を内部で保持できても、既にJS Date等で失われた精度を復元したとはみなさない。

型付き値比較はsemantic_types.same_in_domain / compare_in_domain、ownerが選ぶ日時bindingはbind_in_domainで明示する。JSONではobjectキー順を無視、array順を保持し、数値1/1.0と0/-0を同値とするが真偽と数値は区別する。既存の型なしsameは変更しない。nullable/record/sequence/setと名前付き参照を辿り、曖昧なunion比較やbindingは推測せず拒否する。

semantic_json_instantは大整数/小数を保持するJSON解析・出力、明示offset/aware datetimeのcodecと型付き瞬間transportを提供する。codecの受理は製品入力の認可/書式許可ではない。データ形状以外のowner規則・Provider真正性は別に検証する。

JSONのその評価断面で読取可能な直接参照（宣言済み`json`/`json-object`のInput/State/取得可能Observation）について、`json_kind_is(v, "object")` は根の種別を、`json_has_member(v, "key")` はobjectの指定文字列キーの存在を、`json_member_kind_is(v, "key", "null")` は存在する項目の種別を、`json_member_equals(v, "key", "literal")` は存在する項目のscalar literalとのJSON等値を真偽値で返す。`json_keys_equal(v, ["a", "b"])` はobjectの全キー集合と明示文字列集合の完全一致を返す。順序は意味を持たず、余剰/欠落キー・非objectは偽。空の集合を許し、literal内の重複キー・非文字列は不正記法。種別は `null` / `boolean` / `number` / `string` / `array` / `object` に限定し、等値のliteralは文字列・boolean・null・厳密整数に限定する。非objectまたは指定キー不在の場合、3つの項目述語は偽。nullは存在するJSON値であり、欠落やundefinedと同一視しない。文字列・boolean・数値を相互変換しない。配列の添字をobjectのキーと同一視しない。literalと同値なJSON数値（1と1.0等）は等しく、真偽値と数値は区別する。動的キー・小数literalの精度規則・任意の入れ子読取・JSON textのparseはこのfragmentに含まない。optional入力は同じ評価断面の先行条件でPresenceを証明した場合のみ値を読む。元JSONの同じmemberの存在・種別が証明された場合は `record_get` と既存の対応Domain演算へ合成できる。完全キー集合が真なら、列挙されたキーの存在だけを導出し、値のkindまでは仮定しない。Guard/Effectの証明では元のJSON Domainを縮小せず、既存の型・Presence・取得断面制約を保持する。 `json_has_member` / `json_member_kind_is` / `json_member_equals` は、必須直接record参照の宣言済みrequired/optional JSON項目にも、record全体のDomainがJSON-objectに包含される場合に限り適用できる。元recordのDomainをJSON型へ変更しない。optional項目の欠落は偽、nullは存在するJSON値。未宣言項目・undefined・JSON非互換の他項目・Presence/型未証明の参照はこの拡張の対象外。`json_keys_equal` は全体がJSON-objectに包含される必須recordにも適用できる。 JSON値の列の `sequence_at` にも既存のJSON種別・形状述語を適用できる。ただし同一列・同一添字の読取全域性を独立に証明する。全域な選択述語 `json_kind_is(sequence_at(s, local.i), "string")` 等の真の下ではその同じ値のDomainを絞って列内包の結果包含を証明できる。別の列・添字・反復、未評価の条件からの型推定やnumberの整数化は行わない。

`utf16_all_in(s, [9, 10, 32])` は宣言済み必須の直接string参照sのUTF-16コード単位が全てliteral整数列に含まれる場合に真となる全域述語である。各整数は0..65535、重複は所属判定に影響せず、空文字列は真、空の単位集合では空文字列だけが真。暗黙の空白集合、正規化、文字列変換、特定言語のtrim/stripの呼出は行わない。適用する空白文字集合等は仕様で明示する。元のsを変更しない。取得可能Trigger・必須Presenceを保持し、任意の部分射影・nullable/optional値・動的集合は対象外。同じ必須string参照の `utf16_length(s)` と整数literalの相補順序比較は `total-predicate-logic/v1` の全域論理証明で併用できる。

JSON/instantは非有限Domainであり、代表値からfinite coverageを生成しない。必須の直接参照2個がともに宣言済みinstantの場合に限り、`<` / `<=` / `>` / `>=` を厳密な瞬間carrierの順序述語として使える。文字列やepoch数値への暗黙変換、nullable・optionalの読取、任意record射影・DomainRuleへの暗黙接続は行わない。Guardの全域性・適用Trigger/Presenceは別に検査し、同じ2参照の相補比較は `total-predicate-logic/v1` の範囲で閉包を証明できる。Vitest rendererは既存の明示exact-values bindingのみを利用し、未対応経路はblockedを維持する。新Domainの登録・構造的包含・Model再生成成功は、自由文規則の意味同値やProcess Closureの合格ではない。

## 7. TCE

人間向け正本では、Trigger → Condition → Effectを**振る舞い単位**で同じ行に置く。旧 `Rules / Effects` の二表分割は `markdown-v1` の互換入力に限る。

~~~md
# TCE: xplay.spot.save

網羅要求: closed

## 振る舞い
| ID | 起点 | 条件 | 結果 | 効果 |
| --- | --- | --- | ---: | --- |
| save.valid | 保存要求 | `入力.x != "" かつ 入力.z != ""` | 1 | `出力.x = 整数化(入力.x); 出力.z = 整数化(入力.z); 状態.保留 = 偽` |
| save.invalid | 保存要求 | `入力.x == "" または 入力.z == ""` | 1 | `状態.保留 = 真` |
~~~

`結果 / Outcome`は同一Conditionに複数の許容結果がある場合に番号を分ける。同じOutcome内のEffectsは同時に成立する。

Effectの `target = expression` は命令ではない。左辺が最終的に成立すべき仕様状態・境界出力・外部作用、右辺がその値または関係である。SQL、Repository呼出し、COMMIT、HTTP client等の実装手順を書かない。

書き込まれない宣言済みstateはTestModelで `unchanged`、書き込まれないoutput/actionは不在として導出する。

### 網羅要求と網羅検証を分ける

`網羅要求 / Coverage requirement` は仕様側の要求である。

- `closed`: 到達可能なTrigger/状態領域を仕様が閉じることを要求する。
- `partial`: 意図的に部分仕様として扱う。

`closed`と書くだけで閉包済みにはならない。機械判定可能ならTestModel生成時に `proved / uncovered / unproven` を導出する。一般Condition等で証明できない場合は `unproven` のままとする。`--allow-draft`を明示した調査用変換では未証明状態を保持した`draft` TestModelを生成できるが、normative compileでは全Triggerが`proved`でなければ停止する。必要なら独立レビュー証拠へ接続し、TCE正本へ「検証済み」として逆流させない。

## 8. 式記法

式は任意コードではなく、限定された仕様式である。日本語/英語aliasは同じASTへ正規化する。

| 分類 | English | 日本語例 |
| --- | --- | --- |
| literal | `true`, `false`, `null` | `真`, `偽`, `なし` |
| 論理積 | `a and b` | `a かつ b` |
| 論理和 | `a or b` | `a または b` |
| 否定 | `not(x)` / `not x` | `否定(x)` |
| 比較 | `==`, `!=`, `<`, `<=`, `>`, `>=` | 同左 |
| 算術 | `+`, `-`, `*`, `/` | 同左 |
| 整数剰余 | `a % b` | 同左 |
| 厳密有理数構築 | `rational(n,d)` | `有理数(n,d)` |
| 長さ | `length(x)` | `長さ(x)` |
| UTF-16 code unit長 | `utf16_length(s)` | `UTF16長(s)` |
| 整数化 | `to_int(x)` | `整数化(x)` |
| 連結 | `concat(a, b)` | `連結(a, b)` |
| 集合追加 | `set_add(s, x)` | `集合追加(s, x)` |
| 集合削除 | `set_remove(s, x)` | `集合削除(s, x)` |
| レコード値 | `{"id": input.id, "name": ""}` | `{"id": 入力.ID, "name": ""}` |
| bytes型等値 | `bytes_equal(a,b)` | `バイト列等値(a,b)` |
| bytes・オクテット列の明示変換 | `bytes_octets(b)` / `octets_bytes(s)` | `オクテット列(b)` / `バイト列化(s)` |
| 固定幅基数コード | `radix_match(text,alphabet,aliases,width,prefix)` / `radix_decode(text,alphabet,aliases,width,prefix)` / `radix_encode(n,alphabet,width,prefix)` | `基数一致` / `基数復号` / `基数符号化` |
| 半開区間・列連結・一段平坦化 | `sequence_slice(s,start,end)` / `sequence_concat(a,b,...)` / `sequence_flatten(s)` | `列区間` / `列連結` / `列平坦化` |
| 列要素参照 | `sequence_at(s, i)` | `列参照(s, i)` |
| record項目参照 | `record_get(r, "key")` | `項目参照(r, "key")` |
| 有限添字総和 | `sum_indices(s, "i", zero, expression)` | `添字総和(s, "i", zero, expression)` |
| 全文脈での観測等価 | `equal_for_all("C","u","D",left,right)` | `equal_for_all("C","u","D",left,right)` |
| 条件付き値 | `if_value("D", condition, yes, no)` | `if_value("D", condition, yes, no)` |
| 有限列の左畳み込み | `fold_sequence(s, "sequence<E>", seed, "A", "a", "e", step)` | `fold_sequence(s, "sequence<E>", seed, "A", "a", "e", step)` |
| 条件付き添字総和 | `sum_indices(s, "i", zero, predicate, expression)` | `添字総和(s, "i", zero, predicate, expression)` |
| 有限添字最小・最大 | `min_indices(s, "i", expression)` / `max_indices(s, "i", expression)` | `添字最小(s, "i", expression)` / `添字最大(s, "i", expression)` |
| 条件付き添字内包 | `filter_map_indices(s, "i", predicate, expression)` | `添字内包(s, "i", predicate, expression)` |
| 有限添字全称 | `all_indices(s, "i", predicate)` | `添字全称(s, "i", predicate)` |
| 有限添字存在 | `any_indices(s, "i", predicate)` | `添字存在(s, "i", predicate)` |
| 有限許容結果関係（出力・作用Effect専用） | `result_where("Domain", "r", predicate)` | `結果関係("Domain", "r", predicate)` |
| 構成的許容結果関係（出力・作用Effect専用） | `result_where("Domain", "r", predicate, witness)` | `結果関係("Domain", "r", predicate, witness)` |
| 列末尾追加 | `sequence_append(s, x)` | `列追加(s, x)` |
| 列位置交換 | `sequence_swap(s, i, j)` | `列交換(s, i, j)` |
| 列要素の項目更新 | `sequence_replace_member(s, i, "key", x)` | `列項目更新(s, i, "key", x)` |

`rational` は厳密な有理数値のDomainであり、`rational(n,d)` は整数の分子nと非零整数の分母dから値を構築する。値は既約分数・正の分母で一意に表され、整数/realの値をそのままDomainに入れることはない。有理数を含む整数との `+ - * /`、比較、`abs`、`floor` は厳密に評価する（floorは整数を返す）。整数同士の従来の `/` とrealの意味は変更しない。有理数とrealの暗黙変換を認めない。分母の非零性はDomainまたはGuardから証明する必要があり、証明できない式は未証明とする。必須有理数参照と整数literalまたは定数 `rational(n,d)` との直接の等値・不等値・大小比較及びBoolean結合は、厳密な点・開区間のGuard分割とVector生成に対応する。任意の有理数範囲・参照間比較・算術を含むGuardの一般証明・丸め変換・製品言語への搬送は未対応。

`length` の文字列長は従来どおりcode point数であり、bytes/sequence/setでは要素数を表す。`utf16_length` は文字列専用で、U+FFFF以下（受理されている孤立surrogateを含む）は1、U+10000以上は2として合計した非負整数を返す。原文の正規化、trim、書記素数、UTF-8 byte数とは別である。文字列の受理・搬送・正規化の契約自体は変更しない。 `utf16_prefix(s,n)` は非負整数nに対して先頭min(n, UTF-16単位長)単位を返す。`utf16_trim(s,left_units,right_units)` はそれぞれ明示されたliteral整数単位集合（0..65535、空集合可）に属する最大の左右端部を除去し、内部単位と順序を保持する。両演算は入力のstring包含、countの非負整数包含又は明示集合の妥当性を証明し、結果をstringとして扱う。保持部分の元のコードポイント表現を保存し、補助文字が切断される場合だけ孤立surrogateを返す。文字列等値、暗黙の空白、Unicode正規化、実装方式を変更しない。入れ子の演算及び結果の `length` / `utf16_length` を合成できる。未証明の部分読取・負count・型外単位を拒否する。

`equal_for_all("C","u","D",left,right)` は、Cの全ての値を同じ `local.u` に束縛したときの両観測のD上の厳密等値を表す。CとDは解決済みのDomainリテラル。Dには曖昧さのない全域な型付き等値が必要。束縛は左右の式に閉じ、外側の局所名と衝突できない。両式はC全域で定義され、Dに含まれることを先に証明する。例えば `equal_for_all("integer[1..]","w","integer",local.w*local.w-1,(local.w-1)*(local.w+1))` は真であり、`local.w` と `100` の比較は偽となる。

- 有限のCは全列挙できる。無界整数・有理数や、大きな整数区間、必須項目の直積recordでは、有限軸を全列挙し、残る各数値軸を区分多項式として扱える。軸は直接参照またはrecordの必須項目。数値軸に依存しない全域式を係数にでき、加減乗、分母が区間ごとに一定の `rational`、`if_value`、この形を保つ型付き呼出しを合成できる。軸と整数リテラルの比較では境界点を独立させ、両式で同じ区間分割を用いる。
- 各区間で次数上界がdの軸は異なるd+1点、点数がそれ未満なら全点を検査する。差多項式の根の個数から区間全域の恒等性が従う。複数軸では直積に同じ原理を順に適用する。任意の代表点や単一の表示条件による近似はしない。現行の検査予算は直積4,096点、式の展開8,192節点。予算超過や対応外の依存式は未証明であり、不一致の証明には使えない。
- `result_where` の内側では各候補に元の全称述語を適用する。入力自身を存在証明に用いても、表現の異なる同値な候補を排除しない。観測対象、文脈の値域、全ての適合条件の定義はSourceに明示する。観測式が扱わない性質を等価と推定しない。

型付きGuardで全域性を確認した純粋呼出しの長さ条件は、同じ引数の同じ列を参照するEffectに引き継げる。別名、全ての真分岐に共通する非空性、長さの等式、同じ存在添字での選択、先頭列が空のときにだけ採用する後続列の連結も証明対象となる。異なる存在添字の条件は結合しない。非空性から分かるのは添字0の存在までで、要素と出力Domainの包含は別途確認する。

`if_value("D", condition, yes, no)` は解決済みの値Domainを明示し、boolean条件が真ならyes、偽ならnoだけを評価する。両検査器は条件式の全域性、真の前提下のyes、偽の前提下のnoの全域性とDへの包含を独立に証明する。未選択側の部分演算は評価せず、選択側の型変換や値域外結果は認めない。条件により状態更新式を分岐する有限畳み込みにも利用でき、実装の制御構造を指定しない。

`fold_sequence` は有限順序列の先頭から末尾まで、状態 `local.a` と現在要素 `local.e` を束縛した純粋式stepを反復する。空列ではseedを返す。明示された列Domainと状態Domainは解決済みであり、seedの状態Domain包含、状態×要素の全域でstepが状態Domainへ閉じることを両検査器で確認する。有限長と帰納的閉包によって途中状態を含む停止・包含を証明し、任意の初期値や反復回数に対する未証明の性質を仮定しない。束縛の衝突・未知の局所参照・状態Domain外への遷移は拒否する。実装のループやデータ構造を指定しない。

### 固定標準意味の値演算

以下はDomainRule・Effectの純粋な値演算であり、製品の実装関数、任意の外部関数、Gateを追加しない。各引数の全域性・型包含と結果Domainの包含を独立に検査する。規格実装の版を指定する引数は文字列literalとし、可変な「latest」は受理しない。

- `unicode_nfkc(s, "node-22.16.0")` / `unicode_lower(s, "node-22.16.0")`: string → string。Unicode 16.0、ICU 77.1のNFKCとECMAScriptのdefault lowercase。locale依存の変換、casefold、DB照合順序とは異なる。
- `utf8_byte_length(s, "node-22.16.0")`: string → integer[0..]。固定Nodeの`Buffer.byteLength(s, "utf8")`と同じUTF-8バイト長。孤立surrogateは置換文字のUTF-8長、正しいsurrogate対は補助文字のUTF-8長として数える。元文字列の変換・UTF-16長・code point数とは区別する。
- `whatwg_usv_string(s, "node-22.16.0")`: string → string。WHATWG USVString変換（孤立surrogateをU+FFFDへ置換）。JavaScriptの文字列処理ではUTF-16の有効surrogate対を一つの補助文字として扱う。CAT stringの一般等値や値域を変更しない。
- `whatwg_form_parse(s, "node-22.16.0")`: raw form文字列 → `sequence<record<name:string,value:string>>`。重複・順序を保持。`whatwg_form_encode(pairs, "node-22.16.0")` はその列 → string。原値への無条件往復は証明しない。`whatwg_form_usv(pairs, "node-22.16.0")` は各name/valueのUSVString変換と順序・多重度を保存する。全域性を確認済みの構成的証明では、同じ固定profile・実引数の `whatwg_form_parse(whatwg_form_encode(pairs, profile), profile)` と `whatwg_form_usv(pairs, profile)` の厳密型付き等値を証明できる。例えば復号結果の明示型付き等値を `result_where` で要求する場合、原文がwitnessとなり、別の合法な符号化も受理できる。
- `whatwg_url_parse(s, base, "node-22.16.0")`: string と nullable<string> → `nullable<record<href:string,origin:string,protocol:string,username:string,password:string,host:string,hostname:string,port:string,pathname:string,search:string,hash:string,query:sequence<record<name:string,value:string>>>>`。base=nullは絶対URL解析。構文上解析不能ならnull。外部通信・URLの到達性・安全性・業務上のendpoint制約は含まない。構成的存在証明では、単一の終端query区切り?を持ちfragmentを含まない絶対HTTP(S)のliteral prefixを固定parserで確認し、同じprofileの `concat(prefix, whatwg_form_encode(pairs, profile))` を解析した場合、非null、元endpointのorigin/protocol/username/password/host/hostname/port/pathname/hash、queryの `whatwg_form_usv(pairs, profile)` を証明できる。href/searchの原文等値、raw pairsの無条件同一性、任意prefixのvalidityを仮定しない。型・全域性確認後、束縛を持たない型付きRuleの本体を存在証明で利用できる。
- `json_object_merge(left,right)`: json-object × json-object → json-object。両側がobjectの同一キーのみ再帰結合し、それ以外は右値で置換する。有限木の厳密な部分木だけを辿り、数値精度・配列・未更新項目を保持する。
- `json_encode(value)`: json → string。既存の厳密JSON符号化。HOCONの全解析・全候補所属を証明するものではない。
- `json_text_stable(value)`: json → boolean。厳密JSON符号化と復号の結果が同じJSON値である場合に限り真。surrogate対の正規化による異なる文字列又はobject keyの衝突は真としない。同一のjson-objectについてこの条件を真Guardで証明済みなら、固定閉HOCON演算で `hocon_document(json_encode(value), profile)` のkindがok、かつvalueが元と厳密等値となることを構成的存在証明に使用できる。別の値・否定条件・一部の選言・任意HOCON文書の全候補所属へ一般化しない。
- `json_view("D",value)` はJSON値が宣言どおりなら `{kind:"match",value:元の値}`、異なるなら `{kind:"other"}` を返す。DはJSON、文字列、文字列enum、真偽、null、これらのnullable、列、必須または省略可能な項目を持つ閉じたrecord。余剰項目を捨てず、数値の字句による区別、型変換、配列からbytesや集合への読み替えを行わない。タグを確認した同じ式からのみvalueを読める。例えばXML属性値を文字列として取り出してCSS構文の検査へ渡せる。
- `json_array_items(value)`: json → `union<record<kind:enum{array},items:sequence<json>>,record<kind:enum{other}>>`。配列なら正確な要素列を返し、空配列・null・非配列を区別する。
- `json_object_members(value)`: json → `union<record<kind:enum{object},members:sequence<record<key:string,value:json>>>,record<kind:enum{other}>>`。objectなら全キーと厳密値をコードポイント順の列として返す。空object・null・非objectを区別する。いずれも同じviewの真のkind条件からvariant項目を射影し、添字量化・内包に合成できる。反復前に読取りと値Domainが証明され、局所変数に依存しない同一JSON項目は量化のsource/bodyで同じ座標として扱う。反復内の事実のみに依存する別座標を共有しない。既存JSON種別/形状述語は読取全域性を証明した `record_get` のJSON値にも適用できる。先行する全域な同一標準結果のtag/非null比較は短絡評価で成立する極性にのみ、その中の型付きRule呼出・束縛の前提として保持する。
- `json_tree_entries(value)`: json → `sequence<record<path:sequence<union<string,integer[0..]>>,value:json>>`。root（空path）を含む全有限部分木をpreorderで返す。object keyはコードポイント順、array indexは昇順。stringのkeyと整数indexを区別し、各部分木の厳密値を保持する。
- `directed_acyclic(edges)`: `sequence<record<from:string,to:string>>` → boolean。指定された有向有限グラフの循環不存在を判定する。自己辺は循環、同じ辺の重複は新たな循環を作らない。参照の存在・対象型・辺抽出の網羅性は別の仕様式で定義する。
- `utf16_units(s)`: string → sequence<integer[0..65535]>。UTF-16単位列へ順に射影し、補助文字のsurrogate対・孤立surrogateを保存する。文字列に暗黙の照合順は付けない。
- `same_multiset("sequence<Domain>", a, b)`: 同一の解決済みで厳密等値が全域な列Domainの値を、順序を無視し全要素の多重度を保持して比較する。集合への変換、keyのみの比較、型なし等値ではない。
- `exact_equal("Domain", a, b)`: 明示された解決済みの厳密比較可能な同一Domainの値 → boolean。既存の型別等値（JSON数値の数学的等値、booleanとの区別、集合/列等）を使用する。

固定NodeプロファイルはNode 22.16.0、Ada 2.9.2、ICU 77.1、Unicode 16.0、CLDR 47.0、V8 12.4.254.21-node.26を照合する。必要な場合のみ利用し、未導入・不一致・実行不能は評価不能であって仕様上のfalse/nullではない。製品側RuntimeやDBの採用技術・版を指定するものではない。規格実装を用いる具体値評価と、全域性・包含・結果存在の証明を分離する。任意の規格呼出・HOCON外部文脈・SVGの全表示条件等価・不明なDB照合を自動的に証明済みとはしない。

#### 標準文書の構造・具体値解析

以下の演算は解析結果を型付き値として返す。`ok` / `parsed` / `decoded` は指定した処理の結果であり、別の規格、製品の許容集合、証明全体への合格証明ではない。

- `hocon_document(s, "typesafe-config-1.4.3/closed")`: string → `union<record<kind:enum{ok},value:json-object,syntax:json-object>,record<kind:enum{invalid}>,record<kind:enum{context-required}>,record<kind:enum{unproved}>>`。重複のない厳密JSON object部分集合を正確な数値字句・代入path・順序を保持して解析する（syntaxのseparatorは固定Configの表現に合わせ `':'`）。それ以外のHOCON object文書を固定Config 1.4.3で解析し、閉じた文書内のsubstitutionとobject mergeを解決する。外部include、必須の未解決参照はcontext-required。環境変数、file、URL、classpathを暗黙参照しない。閉じた文書での未解決optional substitutionは省略。syntaxは解析時の構造、各代入path・順序・多重度・値構造を保持する（コメント等の原文は入力sが正本）。重複代入を解決後のvalueだけで隠さない。数値は元の数値字句を厳密値として取得する。固定Configがsigned-64-bit範囲外の数値字句をunquoted stringとして分類した場合は、元数値字句を保持するNUMBER tokenへ補正してから同一parserで閉解決する。部分文字列・引用文字列・連結結果の文字列を数値へ変換しない。解決済みの数値は字句から厳密値を復元し、丸められた内部数値を出力に使わない。精度・資源等によって厳密値解釈が不足する場合はunproved。JARは `CAT_STANDARD_HOCON_JAR` でホストが指定しSHA256 `8ada4c185ce72416712d63e0b5afdc5f009c0cdf405e5f26efecdf156aa5dfb6` を照合。Javaの固定ヘルパーも実行同一性に含む。製品の重複禁止、参照/shape、全候補membership、JSON符号化witnessの無条件往復は別。
- `xml_document(b, "xml-1.0/expat-2.7.1")`: bytes → `union<record<kind:enum{ok},events:sequence<json-object>>,record<kind:enum{invalid}>,record<kind:enum{doctype}>,record<kind:enum{unproved}>>`。XML 1.0のnamespace付き構造を、展開名・prefix・属性値・テキスト・コメント・処理命令・namespace宣言の順序とともに保持する。DTDを認識した時点でdoctypeを返し、展開や外部読取はしない。doctypeは文書全体の妥当性を意味しない。対応外encoding/版・資源制約はunproved。SVGの要素・属性・CSS・参照・描画の意味は別。
- `css_document(s, mode, "tinycss2-1.5.1")`: modeはstylesheet/declarations/values、結果 `record<kind:enum{parsed},nodes:sequence<json-object>>`。CSS構文木のtoken、関数・URL・at-rule・宣言・入れ子・parse errorを保持し、数値字句を丸めない。全CSS propertyの適用可能性・値域・cascade・描画は証明しない。
- `zlib_stream(b, maximum, "rfc1950-1951/closed")`: bytes × integer[0..] → `union<record<kind:enum{ok},data:bytes>,record<kind:enum{invalid}>,record<kind:enum{dictionary-required}>,record<kind:enum{output-limit}>,record<kind:enum{unproved}>>`。RFC1950のheader/FCHECK/CMF、RFC1951の全block・Huffman・逆参照・終端、Adler-32、全入力byteの消費を検査し、閉じた単一streamの正確な展開値を返す。外部辞書は暗黙に探索せずdictionary-required。明示maximumを越える展開prefixが成立した時点でoutput-limit（後続の構文適合は未判定）。ホスト資源保護は別のunprovedであり規格不適合としない。余剰byte・途中切断・不正符号をokとしない。PNGのIDAT等の文書固有のchunk順、画素構造、展開後長さ/値域の制約は元byte列と結果のdataを用いる別の関係で定義する。
- `png_scanlines_valid(b, header, "png-3/scanlines")`: 展開済みbytesと `record<width:integer[1..2147483647],height:integer[1..2147483647],depth:integer[1..16],color:integer[0..255],interlace:integer[0..1],palette_size:nullable<integer[1..256]>>` → boolean。PNG第三版の色種別・bit depth組合せ、通常/Adam7 passの走査線長と全体extent、各filter種別を検査する。indexed colorはfilterを逆変換し、実際の各pixelのindexが明示palette個数内にあることを検査する（packed走査線末尾の未使用bitはpixelではない）。passごとに前行を初期化する。headerは元文書/実frameから仕様式で取得する値であり外部のvalidity flagではない。chunk順/CRC/PLTE等のchunk成立・APNGのframe配置/圧縮・metadataの意味を本演算のみで証明しない。
- `raster_decode(b, format, "pillow-12.3.0/jpeg-turbo-3.1.4.1/webp-1.6.0/zlib-1.3.1")`: bytes、formatはJPEG/PNG/WEBP、結果 `union<record<kind:enum{decoded},frames:integer[1..]>,record<kind:enum{rejected}>,record<kind:enum{unproved}>>`。固定復号器の全フレーム読取結果。decoderのrejectedは規格上のinvalidの同義語ではなく、decodedはbyte全体のmarker/chunk・CRC・終端・全符号化構造の妥当性とは別。必要な構造条件を同じ元bytesに対する既存式で合成する。資源制約はunproved。復号器の成功だけで製品の画像妥当性を証明しない。

各操作の固定実装が未導入・不一致・実行不能なら評価不能として扱う。解析結果を任意の外部成功flagで代替せず、未証明の規格意味を不正や合格に変換しない。

固定標準演算の結果を既存の型付き式に合成できる。`concat` は全域性とstring包含を証明した部分式を連結し、`record_get` は同じ標準演算の解決済み結果Domainから宣言済み項目を射影する。nullable結果の項目読取は同一式の非nullが真と証明された場合に限る。tagged unionのvariant固有項目は同じ式のタグを真Guard又は短絡評価の先行条件が限定する場合に限る。`json-object` 項目は元の厳密JSON値を保持し、既存の型付きJSON演算へ合成できる。例：`whatwg_url_parse(s, null, profile) != null and record_get(whatwg_url_parse(s, null, profile), "origin") == "https://example.org"`（profileは固定版literal）。宣言済みrecordのnullable項目も、同じ読取可能なliteral項目pathへの非null比較が真と証明された場合に限り非null型へ絞る。比較はnullとの等値・非等値のみを追加で受理し、欠落・undefinedをnullへ変換しない。異なる入力・設定・演算結果、成立しない極性や一部の選言からPresence・非null・タグを補完しない。入力の全域性・結果型包含と実際の評価可能性を区別し、これらの合成だけで規格全体の適合や結果存在を証明したとはしない。


レコード値のkeyは重複のない文字列literalとし、宣言済み閉じたrecordの必須・任意・不在・undefinedを区別する。値にliteral、直接参照等の仕様式を置ける。

列要素参照は宣言済みの列sの0始まり整数位置iの要素値を返す。`0 <= i` かつ `i < length(s)` が成立する場合に限り定義され、範囲外の値をnull・末尾・既定値等に読み替えない。Guard/Domainによる全域性と要素Domainの包含を別々に検査する。現行fragmentは直接の必須列・必須recordの列memberと、`record_get`、`bytes_octets`、区間射影、連結、対応する内包、平坦化による型付き派生列を扱う。算出整数添字は添字式自体の全域性と同一sourceの範囲を別々に証明する。別の列から読んだ添字を使う場合も、その読取元の安全性を先に証明する。任意の式・Guardの一般閉包証明は含めない。

整数剰余 `a % b` は整数a、正の整数bに対する数学的な非負剰余（`0 <= a % b < b`）を返す。負のaでも同じ範囲となる。bが0または負のときは未定義であり、Guard/Domainから正であることを証明する。`sequence_at(s, i % length(s))` はs自身が非空であることを証明した場合の明示的な巡回添字で、通常の列要素参照の範囲外動作を変更しない。

`record_get(r, "key")` は解決済みrecord値の宣言済み項目を参照する。rはrequired PI入力record、宣言済みObservationの解決済みrecord（利用可能Triggerの制約に従う）、`sequence_at` のrecord結果、又は別の `record_get` のrecord結果とし、keyは文字列literalに限る。必須PI入力recordの直接optional項目は同じ式への真 `is_present(record_get(r,"key"))` の含意がある場合のみ全域な値読取として扱う。例えば `is_present(record_get(r,"key")) and P(record_get(r,"key"))` では、左辺が真のときだけ型付き述語の引数を読む。`or` の右辺は左辺が偽のときに評価する。到達する全経路で同じ親の同じ項目の存在が確定していなければ、この前提を使えない。`is_missing`／`is_undefined`／`is_present` はこの直接項目のPresenceを値読取なしで判定できる。解決済みUnionでは、宣言済み必須項目の可能な結果Domainの和集合を型検査で導出する。型が導出できることと値読取が全域であることは別であり、Guardで残る全variantに当該必須項目がある場合に限り全域性を証明する。optional項目や不在の項目を値へ補完しない。共通文字列項目と全域な文字列参照の等値・不等値は列内包の述語として検査できる。元の列参照の添字有効性を含む全域性を保持し、optional・absent・undefined・未宣言項目を補完しない。現行の対応結果Domainはinteger/real/rational/boolean/string/record/sequence/bytes等の実装済み射影fragmentに限定する。既存の一段のドット記法とwire形式は変更しない。 Observationの射影は明示record_getによる必須項目の値読取であり、PI入力への再分類、観測取得の保証、観測値の自動搬送、任意のGuard閉包を追加しない。複合射影を含むGuardの一般的な閉包は別能力である。

直接のrequired PI入力又は取得済みObservationのrecord直和では、全variantが同じ必須項目に互いに異なる単一文字列enumを持つ場合、その項目は全域なタグとして `record_get` で参照できる。タグと文字列literalの等値・不等値を検査できる。特定variantにのみ存在する必須項目は、同一の値式（安全な列要素・record射影を含む）のタグ等値（又は不等値の否定）をGuardが含意し、残る全variantで必須である場合に全域な値読取を証明する。各段で元の読取の全域性と結果Domainの包含を別途証明する。真の論理積の一枝又は真の論理和の全枝で含意を証明する。別値のタグ・optional項目・nullable base・任意の型絞込はこの限定fragmentに含めない。 同一の必須tagged union recordの宣言済み文字列enum項目のliteral等値／不等値は、元のvariantごとの有限相関を保持してGuardの網羅・排他を検査する。別record、非必須・非有限項目の相関を推定せず、Guardの全域性と各Ruleの合法な具体到達性は別に検査する。 同一の全域な `length` 式の整数literal比較は全非負整数長の真偽相関を保持する。前提なしの全域な型付きBoolean DomainRuleの真は、その定義本体の論理積で明示した仮引数の `length` 比較を同じ実引数について含意する。Ruleが偽の場合や論理和・別実引数からは推定しない。 全体のGuard全域性を確認済みの場合に限り、型付き純粋定義の実引数束縛と局所添字のscopeを保存した構造同値（束縛名の変更を含む）を論理証明に利用できる。元Sourceの式・型・前提・呼出・評価順序は変更しない。

`sum_indices(s, "i", zero, expression)` は列sの全添字 `0 <= local.i < length(s)` における式の値の数学的総和を表す。局所名は単純identifierの文字列literalで、`local.i` は本体の内部だけで束縛される。既存のField・外側束縛との同名衝突、未束縛参照、任意DomainRule呼出は認めない。異なる名前の有限添字集約・量化・対応する派生列の合成は可とし、元Guardで全域なsource式から局所有効添字を導く。zeroは厳密整数 `0` または有理数 `rational(0,1)` で、本体は同じ厳密型を返す。空列の結果はその加法単位元。4引数では全反復で本体の全域性を要求する。5引数では同じ局所添字で全反復のboolean predicateを評価し、真の場合だけ本体を評価・加算する。predicateの全域性とその成立時の本体全域性を独立に要求し、対象が空（空列又は全件不成立）なら型付きzeroを返す。predicate・本体はそれぞれ既存の型・全域性fragment内で異名の入れ子の有限集約や量化を含められる。製品の反復順序・アルゴリズムや列長上限は指定しない。総和に対する一般の入れ子・Guard証明とは区別する。

`min_indices(s, "i", expression)`／`max_indices(s, "i", expression)` は同じ局所有効添字範囲における厳密整数又は厳密有理数の最小値／最大値を表す。sが非空であることを元のGuard/Domainから証明し、全有効添字について本体の全域性と同一厳密型を確認する。空列での既定値は導入しない。現行fragmentでは総和と同じ列参照・局所名・本体の制限を適用する。製品の反復順序・探索アルゴリズムは指定しない。

`output.x = result_where("integer[0..3]", "r", local.r <= 2)` は単一の値を計算する式ではなく、候補Domain内でpredicateが真となる全結果を許容する出力Effectである。同じ関係を宣言済みの作用Effectにも用いることができる。候補Domainは代入先Domainとは別に明示し、代入先の範囲外を暗黙に除外しない。局所変数は関係の本体内に限る。現行の有限fragmentでは、各有効入力に少なくとも一つの許容結果が存在し、すべての許容結果が代入先Domainに包含されることを全候補の列挙で証明する。状態書込みには用いず、1 Outcomeにつき1結果関係を許し、他のEffectと同一評価断面を維持する。通常の式・Guard・DomainRuleに関係自体を埋め込まず、未対応の入れ子束縛・外部呼出・後述の構成的fragmentに含まれない非有限Domainは未証明又は記法検査で拒否する。有限fragmentのpredicateは、登録済みの型付きDomainRuleを既存の型付きBoolean述語fragmentとして呼び出せる。結果局所変数を候補Domain上の独立した字句束縛とし、実Operationの有効Presence及び真Guardの証明済み前提で、既存の型付き式・局所添字量化と同じ引数包含・前提条件・全域性・Boolean結果を検査する。内側のbinderが結果局所変数と衝突する場合は拒否し、候補recordの参照をPI入力参照と混同しない。定義本体を実評価して全候補を判定し、型付き呼出の結果Domainだけから真偽を決めない。未登録・型なし・未証明呼出は非合格。検証器の列挙上限は製品の仕様上限ではない。

4引数の構成的結果関係では `witness` は存在証明用の式であり、結果の固定値でも製品の計算方法でもない。厳密な型付き式の共通証明では、全許容結果の代入先包含（候補Domain全体の包含、または真Guardと述語の既存Domain絞り込みによる包含証明）、全候補上の述語の全域性、真Guard上のwitnessの全域性・候補Domain包含、witness代入後の述語の成立を別々に確認する。元の述語は変更しない。既存の型付き定義・局所束縛・論理含意を合成する。全域性証明済み述語の真の比較から、同一実引数への束縛と整数座標間の順序関係を保って上下界を導出できるが、置換によって意味が変わる式、未証明の前提・束縛衝突・未対応型は拒否する。局所結果変数は述語内に限り、witnessに参照しない。例えば `result_where("integer", "r", local.r >= input.x, input.x)` は input.x 以上の全整数を許容し、`result_where("sequence<integer>", "r", length(local.r) == length(input.s), input.s)` は同じ長さの全列を許容する。従来の文字列等値・不等値、bytes等値及び限定record回転の証明も維持する。`result_where("string", "r", local.r != "forbidden", "ok")` は `"ok"` のみでなく `"forbidden"` 以外の全ての文字列を許容する。存在証明が成立しても技術別runnerの搬送対応を意味しない。一般関係の具体Caseは候補Domain・元述語・字句束縛・選択済み自由参照の値と型・必要な型付き定義を保存し、正規式評価器による候補所属判定を行う。未対応の搬送は拒否し、非有限結果を有限個の期待値に置換しない。

一般の構成的結果関係では、候補recordの必須項目を明示構成record witnessの同名項目へ置換した後、入れ子の `record_get` を厳密値へ簡約して存在を証明できる。witness全体のDomain包含と全候補に対する元述語の全域性を先に確認し、字句束縛を跨がない。簡約後の式も実Guard下で再検査する。簡約は存在証明内部だけに適用し、元述語・候補Domain・未拘束項目の全許容値は保持する。別の項目、重複キー、未証明の値や束縛を同一視しない。

構成的record結果関係の限定fragmentでは、`record_get(local.r, "value")` のように局所結果recordの必須列を参照できる。列長一致と、非空の構成列上の存在添字（回転量）、同じ列上の全称添字での結果側添字境界・同一要素又は同一member射影の等値を宣言する。構成列をそのmemberに含むrecord witnessについて、回転量0で全称式を満たすことを証明する。例：`result_where("record<value:sequence<integer>>", "r", length(record_get(local.r, "value")) == length(input.s) and any_indices(input.s, "k", all_indices(input.s, "i", local.i < length(record_get(local.r, "value")) and sequence_at(record_get(local.r, "value"), local.i) == sequence_at(input.s, (local.k + local.i) % length(input.s)))), {"value": input.s})`。Guardで`length(input.s) > 0`を保証する等、構成列の全域性・非空とwitnessの候補Domain包含、全候補上の述語の全域性、代入先への包含を別々に要求する。局所結果はPI入力ではなく、witnessや外部の式へ漏出させない。束縛衝突、別の列やmember、未証明の付加条件、任意のDomainRule呼出をこの限定回転証明では受理しない。結果は回転量0に固定されず、元述語を満たす全候補を許容する。具体Vectorでは、元述語の等値射影が候補列要素の全必須項目を決定し、その他の候補record項目が有限全列挙可能な厳密型である場合、選択入力の構成列の全回転とその他の項目の全値を既存Outcome集合へ展開できる。witnessの項目値に固定しない。未決定の部分射影・非有限の追加項目・特殊型・予算超過では有限列挙を拒否し、一般関係の証明と厳密な搬送が成立する場合のみ元述語による所属判定へ移行する。Sourceの値域を狭めない。既存rendererの搬送可能範囲は別途検査する。

`all_indices(s, "i", predicate)`／`any_indices(s, "i", predicate)` は同じ有効添字範囲における全称／存在量化である。本体は全有効添字で定義されたboolean式とし、空列の全称は真、存在は偽。異なる局所名での入れ子の量化は可とし、外側の局所名を参照できる。同名の束縛・宣言済みFieldとの衝突・未束縛参照を禁止する。対応する本体はboolean値・安全な射影・厳密整数/有理数の比較・boolean論理式・対応する入れ子の量化。対応する厳密総和・最小最大・派生列との入れ子も可とする。現行fragmentでは任意DomainRule呼出、再帰、非有限精度を伴う比較の一般証明を扱わない。全域性の証明と、量化結果に依存するGuardの網羅性・排他性・到達性の証明は別である。

`filter_map_indices(s, "i", predicate, expression)` は列sの有効添字を昇順に対応させ、predicateが真となる添字だけのexpression値を元の添字順で列にする。predicateは全有効添字で定義されたboolean式、expressionはpredicate成立時に全域であり代入先列の要素Domainに含まれる必要がある。空列・選択なしの結果は空列。局所束縛はpredicateとexpressionの内部に限り、predicate内の異名の量化、選択時bodyの対応する入れ子内包及び全域な派生列の合成を許す。内包を別の列sourceとする場合は要素Domainを導出し、全域性と包含を再確認する。製品の反復アルゴリズムを指定しない。

`sequence_slice(s,start,end)` は0始まり半開区間[start,end)を順序どおり返し、`0 <= start <= end <= length(s)` を証明する。`sequence_concat` は二列以上の順序と多重度を保存し、共通上位要素Domainを必要とする。`sequence_flatten` は `sequence<sequence<T>>` の一段のみを順序・多重度を保って `sequence<T>` にする。空列・空区間は合法だが、未定義sourceや範囲外を暗黙に補正しない。

`bytes_equal` はbytes Domainの値に対する順序付きオクテット同値で、型なし等値やsequenceとの区別は不変。`bytes_octets` は0..255整数列への明示射影、`octets_bytes` はその要素Domain包含が証明された列からの明示変換。実装carrierや画像形式を強制しない。

固定幅基数コードのmatch/decodeはSourceに指定した接頭辞、桁数、canonical alphabet及び同位置のaliasesでのみ判定する。decodeには同一文法の真match又は合法literalを、encodeには0..base^width-1の整数包含を必要とする。先頭0を保持し、暗黙trim・大小変換・Unicode正規化を行わない。具体的な証明fragmentと容量は機械的変換の該当節を参照。

列末尾追加は既存順序と全要素を保持し、要素xを末尾に1個追加する。 元の列式の全域性・列Domain包含と追加要素式の全域性・要素Domain包含を、既存の式証明を再帰適用して確認する。record構築の各必須memberにも同じ式証明を適用し、空列literalは要素を含まない列として扱う。列位置交換は0始まりの整数位置i,jが共に範囲内ならその2要素のみを交換し、どちらかが範囲外なら列全体を変更しない。同じ位置の交換も不変。列要素の項目更新は範囲内の位置iにあるrecordの宣言済み必須member一つのみを更新し、範囲外では不変。いずれも元の値を変更せず、新しい列値を表す。IDの一意性、採番、選択位置と業務IDの対応、追加上限等はこの演算の保証ではない。

相異なる2個の直接数値参照の和・差を整数定数と大小比較する限定断片では、受け取った有限の数値の正確な値を比較し、中間結果を浮動小数点に丸めない。一般の算術式や数値Effect値の評価とは区別し、型区別付き等値を大小比較の等値に読み替えない。閉包証明の適用範囲は機械的変換の `two-reference-linear-order-partition/v1` を参照する。

文字列literal内の日本語をkeyword変換しない。式はPython風の外観を利用してもPythonコードとして実行しない。

## 9. Domain Rule

式として再利用できる領域規則を定義する。

~~~md
# Domain Rule: xplay.rectangle

## 定義
| ID | 引数 | 式 |
| --- | --- | --- |
| 長方面積 | 幅, 奥行 | `幅 * 奥行` |
~~~

DomainRuleは式関数であり、DOM、視覚、統計、複数実行間の関係等を無理に押し込まない。

型付き部分式は既存定義表の任意の第4列 `結果Domain`（英語 `Result Domain`）で宣言できる。引数列では各引数を `名前: Domain` として明示する。旧3列と結果Domainが「—」の行は従来の型なし定義を維持する。

| ID | 引数 | 式 | 結果Domain |
| --- | --- | --- | --- |
| Twice | x: 整数 | x + x | 整数 |
| FourTimes | x: 整数 | Twice(x) + Twice(x) | 整数 |

証明fragmentは整数・有理数・真偽・bytes・string・json・instant・enum・nullと、それらを再帰的に含むnullable・union・record・sequence・setの純粋式（名前付き型は実DomainSpecから解決し、定義出典とSHAを保持する。record項目Presenceは宣言どおり保持し、非必須項目の読取を自動許可しない）、非循環の型付き定義間呼出、TCEのEffect式内の型付き呼出（既存の算術・record構築/射影・列追加・集合追加/削除などの証明可能な合成）、全域なBoolean Guard及び有限結果関係の全域なBoolean述語に限定する。引数区切りはDomain内部のカンマとは区別する。既存の添字量化・集約・派生列・record射影の証明を再利用できる。添字に依存しない全域な同一呼出は量化元と本体で同じ証明座標を共有する。全引数Domainに対する本体の全域性・結果包含を確認し、呼出時に各引数の全域性・宣言Domain包含及び結果Domainの出力先包含を検査する。未証明、外部参照、再帰、型なし定義への依存、任意外部関数は非合格。局所添字依存呼出は量化・集約・列内包の式内で、実際の局所添字と対象列長の範囲及び全域性証明済みの選択条件から各引数の全域性・Domain包含・前提条件を証明する。複合・入れ子呼出でも局所依存を保持し、同一の添字非依存呼出と区別する。異なる反復の結果値の相関や具体値を仮定しない。TCE Guardでは型付き呼出の全域性を有効Operationの値域・Presenceで確認し、既存の論理網羅・排他と具体到達性検査へ接続する。Guard自身を引数前提に用いない。PI制約、既存の全域性・包含fragmentで証明できない複合式、未解決・循環・競合する名前付き型は非合格。署名の構造型はTCEの既存Domain包含規則で比較し、外側の型名一致を包含の代用にしない。式の構文、値読取の全域性と対象Domainへの包含を区別する。enumやtagged union、nullable等を含む親recordの各射影は既存の型・Presence・添字範囲・同一tagの真Guardに基づき個別に全域性を検査する。`record_get` で得るenumの等値比較は宣言済み値域を保持し、文字列enumとstringの比較に暗黙変換を加えない。未使用のJSON/instant等の兄弟項目を射影値の型と混同しない。string/JSON/instant引数は元Domainの値をそのまま使用し、既存の型付き文字列比較・UTF16述語・JSON種別/項目述語・厳密instant順序比較の全域性を再利用する。optional JSON項目は既存の全域な項目述語を使い、無保証の部分読取や暗黙変換は許さない。 `ecma_regex_test(x, pattern, flags)` は必須直接string、literalの `^...$`（ASCII英数字、外側の `-` / `_`、正のASCII英数字文字クラス・昇順範囲、固定 `{n}` 反復、flagなし又は `i`）に限定し、そのECMAScript RegExp.testと同じ真偽を返す。grammarの展開長は4096以下（入力Domainの制限ではない）。`ascii_lower(x)` はASCII A..Zだけをa..zへ写し、それ以外のUTF-16 code unitと順序を保存する。trim、Unicode casefold、変換対象の補完は行わない。正規表現の一般機能・任意flag・動的patternは対象外。型付き定義表には任意の第5列 `前提条件`（英語 `Precondition`）を追加できる。省略・「—」は従来の全引数Domain上の全域定義。対応は整数引数・整数literal・列引数のlengthの比較、同一string引数に対する上記限定 `ecma_regex_test`、それらの論理積。Effectの真Guardから同一literal pattern/flag・同一引数の述語を含意として利用できる。型付きBoolean定義の呼出が実引数で全域であると証明できた場合は、その評価済み極性から既存の比較・lexical前提を字句束縛を保って導出できる。非循環の入れ子呼出も同じ規則を使い、未評価部分や真の選言から個別条件を推定しない。 必須の直接PI入力recordの宣言済み必須memberを型付きRuleへ渡す場合、既存のドット記法と `record_get` は同じ親・memberの射影として扱う。必須の直接観測recordは明示 `record_get` を用いる。前提の同一性は元の親とmemberで比較し、別の親・別member・不在や型未証明の値へ拡張しない。 短絡論理積の後続operandには全域性証明済みの先行operandの真、短絡論理和には偽から導ける既存の整数比較・同一引数のlexical述語の前提を利用できる。否定による極性反転を保持し、真の論理積・偽の論理和からは各子条件を利用するが、真の論理和・偽の論理積から個別条件を推定しない。Guardの型付き呼出のSource受理と全域性証明は同じ実OperationのPresenceに基づく。量化開始前の前提で検証できる添字非依存呼出のみ結果座標を共有する。局所前提を必要とする呼出の結果はその出現箇所だけの証明座標とし、量化内の条件を外側や別反復へ流用しない。前提述語の全域性、真の場合の式全域性と結果包含、呼出元での前提条件の成立をそれぞれ検査する。呼出元の必須Domain、同一列の局所添字範囲、全域な選択述語及びEffectの真Guardの直接比較を使用し、同じ整数項（列長を含む）の真のliteral比較から上下界を精密化できる。異なる列・未証明条件・Guard自身を仮定する循環は拒否する。型付き定義と呼出をModelへ保存する。記法上の定義は製品実装の関数名・分割・キャッシュを要求しない。

~~~md
| ID | Parameters | Expression | Result Domain | Precondition |
| --- | --- | --- | --- | --- |
| At | xs: sequence<integer>, i: integer | sequence_at(xs,i) | integer | i>=0 and i<length(xs) |
~~~

有限の決定的な区画長関係を表す `partition_offsets(s)`／`区画境界(s)` は整数列sの位置0から開始し、現在位置iでs[i]を区画長とする。正長かつ終端を超えない場合のみ次境界i+s[i]へ進む。終端length(s)へ到達すれば0と終端を含む全境界の昇順列を返し、非正長・終端超過なら空列を返す。空入力の正常結果は[0]であり不正の空列と区別する。連続する境界間が正長半開区間で、正常時は隙間・重複なく入力全域を被覆する。sはraw入力の各位置と一対一対応する候補区画長列として製品の明示式から導出できるが、演算自体は画像形式、分類、文法、一意性一般を推定しない。区画開始でない位置の値は参照しない。各位置に複数の合法長が存在する関係をこの演算で一意に縮約しない。未対応の関係は未証明とする。

## 10. Common Rule

`kind: common-rule` は複数PI/TCEへ横断適用される**プロダクト固有**の共通規則を保持する。CAT理論そのもののClosed-world規則を各プロジェクトへ複製しない。

~~~md
## 規則
| ID | 適用対象 | 要求 | 検証 |
| --- | --- | --- | --- |
| ownership.visible | xplay.asset.* | 所有者変更後は全参照境界で同じ所有者が観測される | integration model |
~~~

`Verification`はその規則をどのTestModel・静的検査・領域別検証へ接続するかを示す。 `domain-conformance` の `Verification` に `cat:check/<check-id>`（Work Check IDと同じ記法）を明示すると、同一Workの `implementation-conformance` Checkの実行証拠を対応する個別Rule義務へ紐付ける。これは実行手段の選択であり、Ruleの意味変更・合格認定ではない。

### DomainSpecの全対象検証

`Responsibility` が `domain-conformance` の規則で、適用範囲全体を検査する方法と対象を仕様の決定者が確認できる場合、`Verification` に次の形式を1行で記述できる。例は真偽値それぞれについて、同じ引数で連続して呼んだときに独立したレコードを返す規則を想定する。

~~~text
cat:check-all/v1 {"id":"isolation","repository":"app","subjects":["src/subject.ts"],"targets":["isolation true","isolation false"],"verifier":{"tests/isolation.test.ts":"<sha256>"}}
~~~

- `id` は同じWorkの実装適合Check、`repository` は実行先、`subjects` はその規則の検証対象となる全実装ファイルを指す。パスはリポジトリ相対とする。
- `targets` は実行する全テストID、`verifier` は検査コードとその検査用依存ファイルのパスから実バイトのSHA-256（例の `<sha256>` を小文字16進64桁に置換）への対応を表す。各集合は空にできず、重複も認めない。
- `Condition` と `Requirement` に対して検査内容と列挙が十分である根拠を確認し、契約を含むSourceを承認する。検査器はこの意味上の十分性を自動推定しない。範囲未確定・抜き取り検査は従来どおり証拠の関連付けに留める。検査コードまたは適用範囲を変更した場合は契約を見直す。

### nullable参照の等値Guard分割

`nullable-reference-equality-partition/v1` は同一の非null基底Domain（制約なしstringまたは同じ整数区間）のrequired参照とそのnullable参照の直接 `==` / `!=` に限定する。Boolean結合の下で、参照比較による連結成分ごとに最大5参照、少なくとも1つnullable参照を含む場合、全比較定数・null（nullableのみ）・参照数以下の相異なる非null代表を用いて全等値パターンを保存する。有限基底区間は実在値を超えて代表を作らない。nullableの単独参照と非null定数の比較も同じ分割で扱う（既存のnullのみの文字列分割は維持）。別連結成分は独立に分割し、通常の証明予算を適用する。これは任意のIDや改訂値の具体列挙ではない。optional/absent/undefinedとの混同、異種基底型間比較、順序・加工・非対応関数の混在はこのprofileでは証明しない。独立Source検査が同じ許容真理値類を再導出する。局所Guardの証明に限定し、観測元の真正性、Effectの全域適合、任意の外部作用、到達可能性を証明しない。

### CommonRule / DomainSpecで証明できる機械規則の限定語彙

規則表には任意の `Responsibility`（`責務`）列を置ける。省略時の `model` は従来のモデル規範義務であり、閉包に必要な証明を要求する。`domain-conformance` は承認済みDomainSpecの**領域別実装適合条件**だけに使用する。構造・視覚・複数実行間の追加適合条件を表す。振る舞い、状態遷移、値域、許容Outcomeを制約する規範はPI/TCEに保持し、ここへ退避させない。`Condition` / `Requirement` / `Verification` は引き続き必須で、責務欄は検査手段や合格を宣言するものではない。CommonRule、`@cat:`のモデル命題、`cat:intrinsic-model/`の機械証明契約に `domain-conformance` を付与すること、未知・空の責務、重複責務列は拒否する。既存規則を自動分類しない。自由文の参照・矛盾・振る舞い混入はSource承認時に確認する必要があり、ラベルだけで意味の妥当性を証明したとは扱わない。宣言元Process・Scope・型解決・重複ID・Sourceの確認要件は維持する。

~~~md
## Rules
| ID | Condition | Requirement | Verification | Responsibility |
| --- | --- | --- | --- | --- |
| layout.legibility | assembled-process | Layout is legible | view inspection | domain-conformance |
~~~

任意の自然言語Ruleを機械証明へ変換しない。規範Artifactを正当にConfirmedにした上で、次の**完全一致の表現**だけを `cat:intrinsic-model/v1` の意味として扱う。これはあくまで**組み立て済みCATモデルに関する性質**であり、外部システムが実際に送信・反映・表示を行った証明ではない。

~~~md
## Rules
| ID | Condition | Requirement | Verification |
| --- | --- | --- | --- |
| declared.effects | assembled-process | @cat:effect-targets-declared/v1 | cat:intrinsic-model/v1 |
| declared.triggers | assembled-process | @cat:tce-triggers-declared/v1 | cat:intrinsic-model/v1 |
| resolved.domains | assembled-process | @cat:field-domains-resolved/v1 | cat:intrinsic-model/v1 |
| response.presence | fresh-output example.pi reply submit output.result | @cat:declared-outcome-output-presence/v1 | cat:intrinsic-model/v1 |
| state.agreement | initial-state-equality state.left state.right | @cat:all-trigger-state-equality-preservation/v1 | cat:intrinsic-model/v1 |
| state.invariant | initial-state-relation state.visible == (state.status == "published") | @cat:finite-state-guard-invariant/v1 | cat:intrinsic-model/v1 |
~~~

| Requirement | 厳密な判定対象 |
| --- | --- |
| `@cat:effect-targets-declared/v1` | 組み立て済みTCEの全Effect作用先がProcess/PIで宣言済みのstate/output/actionであること |
| `@cat:tce-triggers-declared/v1` | 組み立て済みTCEの全TriggerがProcessに宣言済みであること |
| `@cat:field-domains-resolved/v1` | 組み立て済みモデルの全フィールドDomainが再帰的に解決済みであること |
| `@cat:declared-outcome-output-presence/v1` | 指定の提供Operation・Triggerの全宣言Outcomeで、指定出力の値域および有効Presenceに反しないこと |
| `@cat:all-trigger-state-equality-preservation/v1` | 明示された初期状態の等値関係が全宣言Trigger・全許容Outcomeで帰納的に保存されること |
| `@cat:finite-state-guard-invariant/v1` | 明示された有限State初期関係の非空性と全宣言Outcomeでの帰納的保存に基づく有効Guard領域 |
| `@cat:trigger-observation-relation/v1` | 明示Triggerで利用可能な有限観測とStateの入力関係の非空性・全Stateへの射影 |
| `@cat:finite-transition-relation/v1` | 指定Operation・Trigger・peerにおける全許容Outcomeの有限射影と、明示したbefore/after関係の完全一致 |
| `@cat:observed-transition-relation/v1` | 同一実行の宣言済み取得観測を含む有限before/afterの許容結果関係の完全一致 |
| `@cat:finite-structural-transition-relation/v1` | 厳密に有限列挙できる型付き構造のbefore/after射影と全許容結果関係の完全一致 |
| `@cat:structural-copy-relation/v1` | 同一型の構造値の任意長sequence/record/setおよびJSON/instantについて、全許容Outcomeの直接等値射影を象徴的に証明 |
| `@cat:trigger-frame-footprint/v1` | 同一PI・Trigger・Operation scopeにおける全許容OutcomeのState保持と出力・作用のfootprintを象徴的に照合 |
| `@cat:collection-relation/v1` | 同一型のrequired record集合/列の条件選択、整数keyによる安定整列を全長で象徴的に証明 |

- 最初の3述語の `Condition` は **`assembled-process`**、`Verification` は **`cat:intrinsic-model/v1`**、`Requirement` は上表の対応する値と完全一致する必要がある。本文の自然言語要求や他のVerifier契約をこの文字列に置き換えて無断で意味変更してはならない。
- 出力Presence述語の `Condition` は厳密に `fresh-output <PI ID> <provide Operation ID> <Trigger ID> <output Field ID>` とする。これは当該応答の出力を各Outcome開始時に未生成とする明示的な規範宣言であり、永続状態・以前の応答・外部配信を初期化する意味ではない。所有PI内の提供Operationを一意に解決でき、所有PI・Trigger・Fieldが一致し、Domainが解決済みで、全宣言Outcomeについて代入が高々1回かつ型／値域証明済みである場合だけ証明する。Operation別Presence（なければ基本Presence）が required なら全Outcomeで代入、absent なら全Outcomeで非代入、optional なら両方を許す。undefined、曖昧な提供Operation、宣言Outcomeが空のものは未証明とする。非代入は当該fresh outputの不在に限り、外部送信・到達可能性・Guardの網羅性は別に検査する。
- 状態等値保存述語の `Condition` は厳密に `initial-state-equality <State ID> <State ID>` とする。これは規範上の初期状態を等値に限定する明示宣言であり、実装が初期化を行った証拠ではない。同一Processの相異なるStateで、同じboolean/integer/string/enum Domainを持つ2項に限定する。全宣言TriggerにOutcomeが存在し、各Outcomeについて型・値域証明済みの直接参照または定数を代入するか、非代入ならFrameでbefore値を維持し、両項のafter値がbefore等値の下で一致することを証明する。Effectの読取りは同時代入前の値であり、Guardによる例外・演算式による等値・未知の初期条件を推測しない。この証明をGuardの有効領域縮小には使用せず、実行相関・到達可能性・実Providerの検証とも分離する。
- 有効Guard領域述語の `Condition` は `initial-state-relation <CAT boolean expression>`。同一ProcessのConfirmed Domain Specificationから、参照がStateのみで有限直積4096組以下、関係を満たす初期状態が非空、全Outcomeの関連代入が型・値域証明済みで関係内のbefore値のみを参照し、全関係内状態で同時代入後も関係が成立する場合に限り有効領域を制限する。未代入StateはFrameに従う。Guardに依存した例外や未宣言初期条件を推測しない。Compilerと独立Source検査で再計算し、`guard_invariant_rule_ids` をCoverage証拠に記録する。選択・展開するVectorにも関係を適用する。初期化実装、任意の実行経路、外部観測の真正性は証明しない。複数の関係の共通領域が空ならClosureは未証明とする。
- 観測領域述語の `Condition` は `observation-relation <Trigger ID> <CAT boolean expression>`。同一ProcessのConfirmed Domain Specificationが、指定Triggerに明示的に `Available on` を持つ観測とStateのみを参照して有効な観測値領域を定義する。有限直積4096組以下で、同じTriggerの全宣言観測関係を結合しても、全State値組に対して少なくとも1つの観測値組が存在することをCompilerと独立検査で証明する。これにより実到達Stateを観測値の矛盾で勝手に排除しない。成立した関係だけ当該TriggerのGuard領域に適用し `observation_relation_rule_ids` を記録する。将来観測・時点未宣言・未知関係は利用しない。観測値の実Provider真正性や技術別観測Vector/Driverは別責務であり、この証明によるテスト生成の無断補完は禁止する。
- 有限遷移関係述語の `Condition` は `transition-relation <JSON object>`。必須キーは `trigger`, `pi`, `operation`（accept）, `peer`（固定相手）, `when`（CAT boolean式）, `fields`（after射影対象IDの配列）, `relation`（CAT boolean式）。outputを射影する場合に限り `provide`（同じPI・相手・Triggerの一意なprovide Operation ID）を追加する。`when` はbeforeのState/当該受付のrequired Inputのみ、`relation` はそれらに加えて `after.<field ID>` を参照できる。例：

~~~text
transition-relation {"trigger":"receive","pi":"example.pi","operation":"accept-request","peer":"example.client","when":"true","fields":["state.request"],"relation":"after.state.request == input.request"}
~~~

- 同一ProcessのConfirmed Domain Specification、boolean/enum/有限integerの完全なbefore×after領域、または制約なしstringのbefore/after最大5参照の厳密な等値類（直接等値・不等値、文字列定数、コピー代入に限定、全体で最大65536組）、有効PI制約・証明済み有限初期不変条件、型・値域証明済みEffectを前提に、指定 `when` の非空な各状態で一意なTCE Ruleの全Outcomeを同時代入・非代入Frameで計算し、`relation` が許容する全射影結果の集合と両方向に一致することを検査する。許容される値を1つだけ列挙すること、または過大なFrameで独立した作用まで禁止することは集合欠落として未証明となる。複数Triggerの相関は、明示State上の相関IDと順序を各Triggerの関係で保持する。実際の相関ID、実Provider、全実行の進行性・公平性、限定等値類以外の無界ID関係や未来観測は証明しない。独立Source検査が同じ関係を全域で再構成し、出典SHAとScopeが一致したときだけ正式Gateが受理する。対象を明示せず自由文や部分fixtureを渡す契約ではない。
- `@cat:observed-transition-relation/v1` は `observed-transition-relation <JSON object>` とし、上記有限遷移関係のキーに `observations`（参照するObservation IDの重複なし非空配列）を追加する。Observationはboolean/enumで、Processの `Available on` が当該Triggerのみ、`Source` が `same-execution-observation <JSON object>` であることを要求する。Source objectのキーは `trigger`, `pi`, `operation`, `peer`, `cut`（`trigger-entry`）, `source`（空でない意味上の観測元）。前4項は規範関係のScopeに一致させる。例：

~~~text
same-execution-observation {"trigger":"receive","pi":"example.pi","operation":"accept-request","peer":"example.client","cut":"trigger-entry","source":"declared-result"}
observed-transition-relation {"trigger":"receive","pi":"example.pi","operation":"accept-request","peer":"example.client","provide":"reply","when":"true","fields":["output.result"],"observations":["observation.received"],"relation":"after.output.result == observation.received"}
~~~

  当該Triggerに適用される証明済み観測領域・初期不変条件・有効PI制約と `when` の非空な共通領域で、全許容Outcomeと規範関係の双方向一致を厳密に検査する。未取得・未来・別実行・別受付・別peerを同じ値として補完しない。これは取得済み値の**仕様上の評価断面**を宣言する契約で、実Providerからの取得、同期的な呼出し、永続相関ID等を実装に要求または証明するものではない。
- `@cat:finite-structural-transition-relation/v1` は `finite-structural-transition-relation <JSON object>` とし、既存有限遷移関係のScope・Frame・required Presenceを維持した上で、既存型registryが完全列挙できるrecord/nullable/union/resolved reference/nullを認める。recordの不在とnullを区別し、項目順は意味上の差としない。既存のrequired scalar member記法を関係式中の `after.<field ID>.<member>` にも使用できる（Scope内のrequired after値のみ）。全record等値と、全required memberの等値を表す同値な関係は同じ許容結果集合で判定する。optional memberを省略した不完全な関係、未定義member、無限Domain、任意長sequence、未束縛型は証明しない。構造値のEffectは既存の型・値域証明を経る。
- `@cat:trigger-frame-footprint/v1` は `trigger-frame-footprint <JSON object>` とし、`trigger`、`pi`、`accept`（受付なしはnull）、`peer`（静的peerまたは宣言された `@execution-origin`）、`cases`（非空）を指定する。各caseは `when`、`provide`（提供なしはnull）、`required`、`allowed` を持つ。各cutの全Operationが指定PI・peerに属し、全caseとTCEの正規化条件が一致し、全提供Operationを指定し、各Outcomeに対する明示Output Frameまたは一意の提供Operationが一致する範囲に限る。Stateの未書換えまたは同一beforeへの明示自己代入、全出力・作用の必須集合⊆実際の宣言集合⊆許容集合、各Effectの値域証明を照合する。異なる値関係・実Provider・同一実行相関・到達可能性はこの述語だけでは証明しない。Guard網羅性・Presenceは別のGate条件であり、未対応の条件同値性や曖昧なOperationは未証明とする。任意外部fixture成功を規範証明へ昇格しない。元Ruleの一部分だけがこの形式に対応する場合、元Rule全体を置換しない。
- `same-execution-observation` の明示Scopeは直接コピー等の結果関係と別に検査できる。Sourceから独立検査したModelで閉包・全Effectが証明され、取得Trigger・一意accept Operation・PI・静的peer・`trigger-entry` cutが一致する場合、当該観測を一般の結果関係を含むVector/Queueの合法な環境座標にできる。既存の宣言済みintrinsic規範は引き続き個別証明が必要。具体値選択は全域証明ではなく、未証明・誤束縛は拒否する。実Providerや技術別runnerの適格性をこの束縛で保証しない。
- `@cat:structural-copy-relation/v1` は `structural-copy-relation <JSON object>` とし、有限遷移関係と同じScopeキーを使用する。固定peer・一意accept/provide・同一Trigger、解決済み同一Domainのrequired before/after、`when: "true"`、制約なしの1個の無条件Ruleと非空の全Outcomeを対象とする。`relation` は各対象afterとbeforeの直接等値（等式の左右は任意）の論理積で、各after対象が一意に定義されることを要求する。少なくとも1対象はsequence、record、set、JSON/instantであり、入れ子型のrecord Presence・nullable・boolean・integer・string・enum・null・解決済み参照を保持する。全Outcomeで型／値域証明済みの同一before参照か、Stateの明示された不変Frameを照合する。任意長sequenceの空列・順序・重複は値として保存し、有限長の列挙や入力同型のみで証明しない。set（入れ子・解決済み参照を含む）は既存要素型の集合等値（順序非依存、要素の欠落・余剰・重複を許さない）を保存する。JSON（json/json-object）はkind別の構造等値（objectのkey順不問、array順・重複、数値同値、nullとmember不在の区別）、instantは厳密な瞬間値の等値を保存する。同一cutの `same-execution-observation` 構造値は明示scopeが一致する場合だけbefore参照とする。Booleanのrequired InputまたはState参照を `when` に持つoptional Outputのみ、正負の相補Guardが一意かつ非空で、正側全Outcomeが直接等値、負側全Outcomeが不在の場合に証明する。未知型・その他の条件／演算関係は未証明。JSON変換・時刻順序・codecや製品実装の正しさをこの直接等値だけで証明しない。これは観測可能な値の関係であり、実装でのコピー関数、メモリ表現、同期方式を要求しない。Compilerと独立Source検査は各Outcomeから関係を再構成し、出典SHAを保持する。
- `@cat:collection-relation/v1` は `collection-relation <JSON object>` とし、直接等値と同じScope（単一対象、required同一Domain、無条件Rule、固定peer/操作）を使用する。`after.output.items == filter_by(input.items, "enabled", true)` は宣言済みrequired scalar memberと型適合定数または同じ評価時点で読み取れる必須入力・状態参照との型付き等値に合う全要素のみを保持し、列の相対順序と多重度、集合の要素同一性を保持する。`after.output.items == stable_sort_by(input.items, "id", "asc")` はrequired integer keyに対する非減少順の安定順列（同keyの相対順序保持）を表し、`"desc"` は非増加順を表す。全Outcomeの式が同じ関係を表す場合に限り証明し、欠落/余剰、別入力、誤Scopeを受理しない。`filter_by` の定数による選択は宣言済み・取得可能なObservationの同じrecord集合/列にも適用できる。観測を利用する `@cat:collection-relation/v1` のScopeおよびVector搬送には直接等値profileと同じ `same-execution-observation` の明示断面を要求する。任意述語・複合key・null順序・観測の動的selectorやsort・別Domainへの写像は対象外。製品側の実装関数やアルゴリズムは規定しない。 既存 `filter_by` / `stable_sort_by` の型付き全域式は、適合する必須引数と結果Domainを持つDomainRule内でも使用できる。型付き呼出・既存添字量化等の合成を許すが、このこと自体で上記intrinsic規範の証明範囲・キーの型・観測の搬送条件を拡張しない。

一般の型付き式としては、上記intrinsic profileとは別に、`stable_sort_by(rows, ["rank", "asc", "required", "at", "desc", "last"])` を使用できる。キー指定はmember名・方向（asc/desc）・null方針（required/first/last）の三つ組の列であり、整数・instant・整数の任意長列（sequence<integer>及びその包含Domain）・それらのnullable型に限定する。整数列の順序は最初の異なる単位の整数順、共通prefixの場合は短い列を先とする全順序（descは反転）。同一キーの原要素は同順位とする。旧3引数intrinsicの範囲は変更しない。requiredは非nullable、first/lastは明示的なnull配置を表す。文字列照合順序は仮定しない。照合順を表現する場合は宣言した値・規範から明示的な整数列キーを全域射影する。例えばUTF-16順を採用する規範ならutf16_unitsで得るキーを使えるが、DB既定順やlocaleを自動補完しない。`ordered_permutation(candidate, source, "sequence<record<...>>", keys)` は指定された列Domainで全recordの値と多重度が一致し、複合キーの辞書式順序を満たすことを要求する。同順位要素の相対順序は拘束しない。`result_where` のwitnessとして同じsource/keysの `stable_sort_by` を使用できるが、witnessの順序を唯一の許容結果にはしない。

同じ一般式のキー射影形式 `stable_sort_by(rows, keys, "row", "record<rank:integer,at:nullable<instant>>", Key(local.row))` と `ordered_permutation(candidate, source, "sequence<record<...>>", keys, "row", "record<rank:integer,at:nullable<instant>>", Key(local.row))` は、各原要素に束縛したローカル値から明示キーrecordを構成する。射影式の全域性と宣言キーDomainへの包含を全原要素について証明し、既存三つ組指定の順序を適用する。結果は元の要素の順列であり、キーだけの列へ変換しない。構成witnessと所属判定には同じsource、keys、キーDomain、射影式を要求する（束縛名の変更は可）。暗黙の文字列照合や未証明の任意比較関係は導入しない。
- 上記の有限observed/structural profileは厳密な有限before×after領域（最大65536組）を対象にし、Compilerと独立Source検査がそれぞれ同じ規範関係を再構成する。有限性や証明予算は検査器の対応範囲であって、プロダクト仕様の値域を狭める要件ではない。実装の関数・class・SQL/ORM・同期方式・データ配置は、明示された仕様上の差や実装制約がない限り検証条件にしない。証明できないものは未証明とし、意味を保存する別の健全な証明方式を排除しない。既存有限遷移関係v1の記法・意味は維持する。
- 正当にConfirmedとなった規範Artifactの出典ID・SHA-256と決定根拠が揃い、モデル条件が実証された場合だけ、Compilerが `intrinsic_rule_proofs` を生成する。独立 `model-conformance` は元Artifactから同じ性質を再検査し、結果・出典を比較する。
- 未承認Artifact、未知の述語、条件の変更、自由記述、外部通信・DOM・データベース・Discord送信等の実装・複数実行に関するRuleは**未証明**である。登録済みfixtureやrunnerの単なる `passed` を自然言語要求の証明に代用しない。
- この限定語彙を超える意味は、別の規範上の意味定義・Verifierの責任範囲・正当な承認と結合した機械証明手段が成立するまで `inconclusive/blocked` のまま扱う。


## 11. Domain Specification

`kind: domain-spec` はPI/TCE単体では自然に保持しにくいが、プロダクト適合判定には必要な構造・複数実行関係を保持する。

~~~md
## 対象
| Ref | Aspect |
| --- | --- |
| xplay.notice.form | accessibility |

## 規則
| ID | 条件 | 要求 | 検証 |
| --- | --- | --- | --- |
| label.link | form表示時 | 各入力は意味上のlabelと対応する | accessibility tree |
~~~

対象例はDOM構造、視覚、accessibility、統計的性質、複数実行間の関係等。単にTCEへ書きにくい内容を未定義のまま置く分類ではなく、対象・要求・検証方法を持つ。

### Record内部のPresence記法

構造Recordのフィールドでは、名前の直後に `[optional]`、`[absent]`、`[undefined]` を明示できる。指定しない場合のPresenceは `required`。外側のPIフィールドPresenceと内側のRecordフィールドPresenceは別々に保持する。

~~~text
レコード<name:文字列,note[optional]:文字列またはnull>
record<id:integer,note[optional]:nullable<string>>
record<x[absent]:boolean,y[undefined]:boolean>
~~~

`note[optional]` はキー欠落を許すが、明示nullを許すかどうかは記述されたDomainで決まる。`[absent]` はキーの不在のみ、`[undefined]` は明示的な未定義状態のみを許す。異なるPresence属性で同一名を2回宣言することも重複として拒否する。ParserはRecord内部のPresenceを型付きIRに保持し、Markdown formatterは同属性を再出力する。JSONでの未定義値のwire符号化や実装テストのtransport証明をこの構文だけで完了とみなさない。 有限Domainとして列挙できるRecordでは、`required`は各Domainの値、`optional`はキー欠落と各Domainの値、`absent`はキー欠落のみを組み合わせる（入れ子Recordも同じ）。有限積が上限を超える場合や要素Domainが無限の場合は列挙せずinconclusiveとし、`undefined`のRecord内部値はJSON標準の値として偽装せず、明示的なtransportがない限り有限列挙を行わない。
### 汎用型参照（明示的に定義されたDomainへの参照）

`型参照<UUID>` / `ref<UUID>` はRecord型への決め打ちではなく、DomainSpecの `## 型定義 / ## Types` 内に同名で宣言されたDomainを引用する**汎用型参照**である。型本体を創作せず、同名の実定義がないときは `resolved: false` を保持して規範完了に進めない。

`null` / `明示null` は値域が `{null}` の**単一null Domain**である。`nullable<T>` はnullとTの値域を結合するが、`null`は他の通常値を一切許可しない。いずれもフィールドPresenceの`absent`（キー欠落）や`undefined`（未定義）と混同しない。`型参照<明示null>`はこのDomainを自動確定せず、正式なDomainSpecの`## Types`で同名を`null`として明示宣言した場合のみ解決する。有限列挙は`null`に対してちょうど1値であり、`nullable<null>`にも二重のnullを発生させない。

~~~md
## Types
| ID | Domain |
| --- | --- |
| UUID | string |
| Edition | enum{JE,BE} |
| Identity | record<edition:型参照<Edition>,username:string> |
~~~

ここで `UUID | string` は**宣言された型が文字列である**という構造上の契約に過ぎず、UUIDの妥当な形式、値の同一性、認可条件やwire表現を保証しない。そのような追加制約は独立した規範RuleやDomainSpecへ明記・証明する必要がある。`型参照<UUID>` のような曖昧な既存仕様を、**自動で** `string` に置き換えてはならない。

Resolverは参照先の構造・宣言Artifact ID・SHA-256を型付きIRへ保持し、独立Model Conformanceでソースから照合する。Unknown/循環参照/宣言重複を証明済みとして扱わない。既存の `record<Name>` 記法は引き続き **Recordの形状のみ**参照可能であり、一般の `型参照<Name>` と混同しない。
### DomainSpec の名前付き構造Domain（宣言のある場合のみ）

DomainSpecでは既存の `## 規則 / ## Rules` に加え、構造Domainを名前で参照するため、`## 型定義 / ## Types` を使用できる。型宣言だけのDomainSpecも有効である。既存の規則のみのDomainSpecとCommonRuleの解釈は変えない。

~~~md
## Types
| ID | Domain |
| --- | --- |
| User | record<name:string,active:boolean> |
| Change | record<owner:record<User>,mode:nullable<enum{A,B}>> |
~~~

- PI/ProcessのDomain欄では `record<Change>`（日本語なら`レコード<Change>`）と参照する。定義の本体は同じProcess、または適用可能な祖先スコープのDomainSpecに置き、実際のCompiler呼出しへ明示的に `--domain-spec` を渡す。
- Resolverは**明示的なDomainSpec内の構造定義だけ**を使用する。未定義の名前からフィールドを推測しない。型名重複、循環する型定義、構造として解決できない宣言はエラーまたは未解決としてfail closedとする。
- 変換後のJSON TestModelには、各参照の実際のフィールド構造と、出典Artifact ID、出典SHA-256を保存する。JSONに対する独立 `model-conformance` はこれらをソースから再解決して比較する。
- 現時点のMarkdown TestModel rendererは型定義の詳細構造・出典を完全表現しないため、**名前付き構造型があるときのMarkdown Model Conformanceを合格証拠としない**。JSONの正式比較を使用する。
- 型定義はデータ構造の形だけを決める。RuleのVerification（自然言語）を機械的にprovedにしたり、非有限ConditionのProcess Closureを自動証明するものではない。
- 構造定義はプロダクト固有の規範入力であるため、そのDomainSpecを `confirmed` に昇格するには通常どおり正当な `decision_ref` が必要である。型宣言があるだけで未承認のプロダクト仕様はconfirmedとならない。

## 12. Issue / Task / Work

Issue / Task / Workは開発Lifecycleを段階的に具体化するArtifactである。通常運用では**人間が直接入力する開発要求の単位はIssue**とし、人間にTaskやWorkの手作成を要求しない。

- `Issue`: 人間が要求・問題・目的・観測可能な完了条件・対象外・未決定事項を記述する入口。CAT/TDDの用語やProcess分割を知らなくても記述できることを前提とする。
- `Task`: AIの`cycle-scope-divider`がIssueをProcess責務ごとに分解した単位。Process境界と子Workの依存関係を保持する。
- `Work`: AIの`cycle-scope-divider`がTaskを、単独で仕様化・検証できる仕様差分へ分解した実行単位。人間可読なMarkdownであることは、人間による手作成を要求するという意味ではない。

意味上の選択肢が複数ありIssueだけから確定できない場合、AIはその意味を補完せず、該当Task/Workを停止して人間へ判断を返す。Issue→Task→Workの構造化自体はAIの責務であり、人間の意味決定責務とは区別する。

### Work

WorkはSemantic ArtifactではなくLifecycle Artifactである。`Work.md`のfront matterと表を `cat_flow.py` が内部 `cat-work/v1`へ正規化する。front matterは `flow / work_kind / parent / depends_on` を持ち、独立flowとscope graphを明示する。Git、repository、runner、command、JUnit等はここに存在してよい。`cat_flow.py`は作成済みWorkを機械処理するもので、Issue→Task→Workの意味的分解は行わない。

WorkのLifecycle進捗は`Lifecycle/Works/{New,InProgress,Blocked,Completed,Cancelled}/<work>/`という**配置**で表す。同じ情報を`lifecycle_status`としてfront matterへ重複させない。front matterの`status`や`spec_status`はLifecycleフォルダの代替ではない。Work状態を変えるときはWorkディレクトリ全体を移動し、`@work/`相対参照を維持する。

本文の日本語/英語見出し・列名は同義として読める。front matter keyと内部schemaは機械互換のため英語固定とする。

~~~md
---
kind: work
id: notice.publish
entry: confirmed-spec
mode: implementation
flow: spec-implementation
work_kind: implementation
parent: ''
depends_on: []
---

# Work: notice.publish

## 証拠
| 参照 |
| --- |
| repo/path@commit |

## 範囲
| プロセスID | 変更ID | 保持ID |
| --- | --- | --- |
| notice | notice.publish.tce | notice.publish.pi |

## 技術
| 技術 |
| --- |
| TypeScript |
| Vitest |

## ゲート
| ゲート | 状態 | 証拠 |
| --- | --- | --- |
| process-closure | 成功 | validator:process-closure |
| model-conformance | 成功 | validator:model-conformance |
| implementation-conformance | 未実行 | — |
| semantic-review | 成功 | decision:https://example.invalid/decision/123 |
| test-oracle-review | 成功 | review:oracle-42 |
| red-review | 成功 | review:red-17 |
| ci | 対象外 | CI未採用 |
| real-use | 成功 | manual-check:2026-10-05 |
~~~

Gate statusの日本語aliasは `成功 / 対象外 / 未実行 / 停止 / 不確定`。内部では `passed / not-applicable / not-run / blocked / inconclusive`へ正規化する。CAT適合性3 Gateの最終状態はScript所有の `.cat-flow/conformance/` 証拠を基準とし、Work表の `passed` だけでは成立しない。機械判定が `inconclusive` の場合に限り独立Reviewを記録できるが、機械Gateを昇格させない。Reviewの扱いは [AI実行契約](AI実行契約.md) に従う。

### Compilation

決定論的コンパイルを使用するWorkだけ `Compilation / 変換` を追加する。TCEセルは`;`区切りで同一Processの複数confirmed TCEを列挙でき、closure/model生成ではassembled specificationとして扱う。`Conformance binding / 適合接続`は技術固有Inspectorが実装境界を仕様IDへ結び付ける機械設定であり、仕様そのものではない。 `Technology constraints / 技術制約接続` は採用済みのコンパイラ等の実装制約の検査設定への参照であり、PI適合証明とは独立する。 `Runtime constraints / 実行基盤制約接続` は採用済み技術に対する任意の限定実runtime検査Bindingを参照する。別技術の採用や特定の製品実装方式を要求するものではない。

~~~md
## 変換
| プロセス | PI | TCE | DomainRule | モデル | 具体値 | キュー | 接続 | テスト | 適合義務 | Draft許可 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| @work/CAT/Process.md | @work/CAT/PI.md | @work/CAT/TCE.md | — | @work/TestModel.md | @work/vectors.json | @work/TDD/Queue.json | @work/binding.json | @work/generated/current.test.ts | @work/implementation-obligations.json | 偽 |
~~~

無印相対パスと `@work/` はWorkディレクトリ、`@workspace/` はworkspace、`@repo:<name>/` は宣言repo、`@package/` はCAT packageを境界とする。絶対パスと `..` 脱出は禁止する。

## 13. TestModelと機械用派生物

TestModelの人間向け表現にはMarkdownを使う。拡張子が大文字小文字を問わず `.md` のときだけMarkdownとし、拡張子がない場合を含むその他の出力はJSONとする。生成・照合・テスト・合成の各工程で同じ規則を使い、解析に失敗しても別形式を試さない。旧来の別名で保存したMarkdownは元のSourceから `.md` として再生成する。`language: ja` の入力からは日本語見出しを生成できる。

Markdown表では、各セルのバックスラッシュを2個にした後、縦棒の前にバックスラッシュを1個付ける。読み手はこの2種類だけを1層復元し、正規表現やJSON内の他のエスケープを保つ。見出し・区切り・データの列数は一致させる。

TestModelでは次を明確に分ける。

- Coverage requirement: TCEが要求した `closed / partial`。
- Coverage verification: `proved / uncovered / unproven` 等の検査結果。

内部IR、TestModel JSON、vectors、binding、execution evidenceは機械用派生物としてJSON等を使用できる。これらを人間向け意味正本へ昇格させない。normative vectorsは`cat_compile_v2.py vectors`のtest-selection ruleから生成される派生物であり、人間やAIが必要ケースを直接追記するTest Listとして扱わない。


### Test Suite Manifest（spec-test-sync）

既存実装向けの規範テスト整備は`flow: spec-test-sync`、`work_kind: test-maintenance`のWorkで実施する。WorkのCompilationにはConfirmed Process / PI / TCE / TestModel / Vectors / 技術Bindingを指定し、TDD Queueは指定・作成しない。Process ClosureとModel ConformanceのScript-owned passed evidenceが必要である。TDDの`current=1`制限はspec-implementationにだけ適用する。

`cat-test-suite-manifest/v1`は同期した生成物の管理用Lifecycleメタデータであり、第二の仕様書ではない。`inputs`はsource/model/vectors/renderer/bindingのhashとselection rule・repo revisionを保持する。`entries`は生成相対パスをキーとしてtest ID、generated/handwritten所有者、ファイル内容SHA-256、由来hash群を保持する。TCEのCondition、Oracle、Expected Result等の意味を書き込まない。既存手書きテストとproduction sourceは不変、未選択の旧生成テストは自動削除しない。

同期結果`test-suite-synced`、試験実行結果`test-execution-passed / failed / not-run`、CAT適合性Gateの証拠は相互に代用しない。詳細は[機械的変換](機械的変換.md)を参照する。

### TDD Execution Queue

QueueはTestModelから導出されたテスト実行順と進捗だけを保持するLifecycle Artifactであり、第二の仕様書ではない。

~~~json
{
  "schema": "cat-tdd-queue/v1",
  "process": "notice",
  "model_sha256": "...",
  "vectors_sha256": "...",
  "items": [
    {
      "id": "notice.valid",
      "model_ref": "notice.publish.valid",
      "vector_ref": "notice.valid",
      "order": 1,
      "status": "current",
      "evidence_ref": null
    }
  ]
}
~~~

Queue itemにScenario、Expected Result、Oracle、Condition、Effect、input/output値を記述してはならない。`pending / current / done / blocked`の遷移はQueue State Managerが機械的に行い、`current`は最大1件とする。done化にはcurrent item IDとQueue hashへ結び付いたpassed Green evidenceを必須とし、古いGreen証拠や別itemの証拠では遷移できない。実行可能testはcurrent itemだけから生成する。

### Implementation obligations

`cat-implementation-obligations/v1`は実装適合性GateのLifecycle/Evidence Artifactである。categoryは `interface / capability / domain / implementation-constraint` を使用する。TCE由来の振る舞い・許容Outcome集合への所属は `tce_test_evidence` の責務であり、旧 `behavior / invariant.allowed-set` を現在の実装適合義務として再生成しない。各obligationは少なくとも `category / source_ref / method / status / limitation` を持ち、`passed / failed` は具体的な `evidence`、`inconclusive / not-run` は `reason` を持つ。normative Gateでは骨格をconfirmed sourceから再生成して完全一致を確認してから、Script/Provider evidenceで評価する。Green/CIの結果だけを全categoryへ複製しない。

## 14. Candidate・Gate

Candidateは `Observation / Source / Proposed semantics / Unknown / Status` を基本項目とする。Gateは `stage / input revision / checks / executed command / exit code / evidence / verdict / not-run` を基本項目とする。

これらはLifecycle/Evidence側であり、観測されたコード・テスト結果を自動的にSemantic Artifactへ昇格させない。

## 15. 後方互換と移行

- `machine-only`: legacy互換入力。
- `markdown-v1`: 旧人間可読形式。`Rules / Effects`、PI内state等を互換読取する。
- `markdown-v2`: 新規標準。

一回の決定論的compileではsemantic contractを混在させない。新規Artifact・fixture・例はv2を使用する。

コンパイラ非対応の意味要素は、別の意味へ縮約して通さない。Artifactとして保持したまま `unsupported / BLOCKED` とし、production TestModelをAIで作成・補正しない。とくにCommonRule / DomainSpecのモデル規範義務が現在のnormative compilerへ写像されていない場合、必要な仕様Gateを停止する。Compiler / schema改善Workへ分離する。明示的な `domain-conformance` はModelへの出典付き意味保存・型/Scope等の整合を要求し、実装適合未証明は後段の義務として保持する。

## 16. confirmed昇格

Candidate / Draftからconfirmedへの昇格はReview本文の編集ではない。明示されたnormative decisionを入力とする専用authority executorが、既存Artifactの意味本文を変えずにconfirmed配置へ移動し、`status: confirmed`と`decision_ref`を設定する。ReviewerやDesignerはこのpromotion権限を持たない。
