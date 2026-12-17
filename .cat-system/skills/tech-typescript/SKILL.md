---
name: tech-typescript
description: "Apply TypeScript-specific typing, compile diagnostics and typed boundary checks to TypeScript source or tests. Use only when the component's technology document declares TypeScript and the Work changes TypeScript code."
---

# TypeScript implementation / diagnostics

1. 採用版、`tsconfig`、package manager、対象packageと型検査コマンドを技術構成文書・現行manifestから確認する。型検査の結果を仕様の根拠にしない。
2. PIが要求する入力・出力・不在・null・エラーの区別を境界の型定義へ対応させる。TypeScript上の型は実行時検証の代わりにしない。
3. JSON、UI、DB、外部APIなど型保証が消える境界は、実行時の検証・変換・契約テストの必要性を確認する。
4. プロジェクトで認められた型検査・lint・testを実行し、実行コマンド・結果・未実行範囲を記録する。型の追加でテストoracleを変更しない。

## Implementation conformance

`scripts/cat_typescript_conformance.py`は限定された純粋関数の能力閉集合を検査し、その他のexport/API名は調査候補として報告する。言語上のexportやAPI名は仕様上有意なInterface・実際の観測元・作用先の証拠ではない。AIによる全コード読解をGateの通常経路に置かない。

Workの`Compilation / Conformance binding`は`cat-typescript-conformance-binding/v1` JSONを参照する。bindingは少なくとも次を宣言する。

- `repository`: Workで宣言済みのrepository名。
- `source_globs`: 検査対象TypeScript source。
- `public_entrypoints`: 外部公開境界として扱うentrypoint。
- `interface_symbols`: 既存の候補対応（symbol → PI operation ID）。能力閉集合の証明に全symbol/PIの一致を要求しない。単独でPI適合を証明しない。
- `return_record_fields`（任意）: `typed-data-functions/v1` で実境界が加工されない戻りrecordである場合のみ、symbol → {実キー: 所有PIのsend field ID} を宣言する。既存の `interface_symbols` が一意のprovide operationを指し、所有PIの全send fieldを重複なく対応させる。単なるDTO・射影・未確認の対応には指定しない。
- `capabilities`: 能力class → Process Observation/Action ID は候補対応に留める。既存の限定値フローが実際の由来・作用先を抽出できる場合は、具体的な由来/対象と仕様上の能力の明示対応を同じmapに指定できる（例：`"clock:Date.now": "観測.現在時刻"`、`"random:Math.random": "観測.乱数"`、`"network:https://example.org/audit": "作用.監査通知"`）。実際の対応が確定した場合のみ指定する。Sourceを技術名・URLで記述させるものではない。class一致、宣言IDの存在、自由文の類似だけでは証明しない。
- `input_parameter_fields`（任意）: 同じ限定profileの実callableが、同一PIのaccept operationの全受信fieldを位置引数又は明示record key（再帰可）に一対一対応させる場合の明示対応。symbol → {"operation":"accept operation ID","fields":["位置順のfield ID", ...]}。Stateなし、単一Trigger・一意accept、位置fieldはrequired/undefined、record leafはrequired/optional/absent/undefined（不在はown keyを作らない）かつ有効Presenceに対応する正確な有限Domain、普通データの全直積128組以下の場合に限り、現行SourceのDomainから全入力環境を導出する。例えば fields: [{"payload":{"enabled":"input.enabled"}}] は実引数1個を表す。重複field・空record・__proto__は禁止し、標準Object.hasOwnによる既知recordの存在判定は同じ値フローで評価する。明示undefinedはSourceが指定する位置のみで評価し、未知のrecord形状は有限入力証明に使用しない。単一PIかつ入力だけに依存するPI constraintは、CAT本体の式型検査・参照検査・評価を共用して全合法組を抽出する。評価不能・空集合・出力依存・複数PIの制約は正の有限入力証明に使用しない。TS型・テストsample・未知の入力対応からは導出しない。

未宣言のPI/Observation/Action IDを明示対応先として指定した不正なbindingは`blocked`。export/API名の有無、未対応の候補、wildcardは診断に限り、それだけで規範違反・合格にしない。`checks`の`candidate`は未確認の抽出結果であり、個別の`interface.*`/`capability.*` coverageを与えない。public entrypointは検査対象source内でなければならない。実境界・由来・意味対応が未証明なら当該義務は`inconclusive`。

このInspectorはTypeScript AST全体や任意ライブラリの副作用を完全証明するものではない。宣言された検査能力の範囲を超える意味はImplementation Conformance Obligationとして`inconclusive`に残す。

### 公開境界と委譲

実際に外部から直接呼び出されるモジュールだけに `module_boundary` を指定する。`entry` を唯一の `public_entrypoints` と一致させ、`peer` にPIの静的な相手を指定する。`typed-data-functions/v1` の全域検査と、同じ公開関数・入出力対応を使ったVitestの `direct_callable` による全合法入力の実行を照合する。内部関数やHTTP経由の実装には直接呼出し境界を指定しない。

NestJSの `nest.handler` による委譲では、型解析が担当したモジュールの証拠を実HTTP・起動処理・Controllerの検査結果と照合する。対象範囲と判定条件は `docs/機械的変換.md` を参照する。

### 限定された能力閉集合の証明

任意のTypeScriptを静的に完全解析する代わりに、Bindingに任意項目 `capability_analysis: "primitive-pure-functions/v1"` を指定できる。閉世界Processで追加のObservation/Actionが存在せず、`source_globs`が明示的なファイル一覧で`public_entrypoints`と完全一致し、全ファイルが限定純粋関数構文に収まる場合のみ`capability.closed-set`をcoverage IDに加える。

限定構文は公開関数宣言、primitive型または文字列literal unionの引数、単一return、引数とliteral、否定・短絡論理・厳密等値・条件式、静的キーのobject literal（`as const`可）に限る。全tokenを認識する。未解釈のimport・呼出し・property access・外部変数・初期化・その他の構文は`inconclusive`とし、未検出を閉包と扱わない。`capability_analysis`の証拠には検査scopeと各source SHAを含める。

正規Workでは既存の両限定profileの `analyzed_source_files` が明示production pathを覆う場合のみ、当該閉集合義務へのcoverageを与える。source SHAは鮮度用であり、型参照のみで読み込まれた依存ファイルに未検査のruntime宣言があればscopeを覆ったと扱わない。実ASTで型宣言のみと確認した依存は含められる。Workのproduction selectorは既存Guardの実ファイル集合へ解決し、解析済み実ファイル・hashと照合する。同じ集合を表すglobは許容し、未列挙・空selector・別repositoryの未検証scope・検査中の変更はinconclusiveとし、局所解析自体の結果を保存する。ディレクトリ名だけで明示対象sourceを除外しない。これはWorkの範囲外・実際のProcess境界の完全性の証明ではない。

この証明は指定されたsource module本体の能力使用に限る。呼出元、loader、build transform、任意のTypeScript型検査、PIの型意味の同値、他Processへの伝達や外部Providerは証明しない。外部参照など限定構文から外れる入力は`inconclusive`。明示された検査範囲の能力閉集合だけを証明し、個別Interface・観測元・作用先の適合性は別の証拠を必要とする。

採用済みstrict型検査は、`Compilation.technology_constraints` の `cat-project-typecheck/v1` を使って独立の実装制約として実行できる。実際のnpm lockfileとコンパイラ、対象ソース包含を検査する。型検査成功はPI・観測/作用能力・実行時挙動の証明ではない。詳細は `docs/機械的変換.md`。

`typed-data-functions/v1` はnpm lockfile一致の実TypeScript ASTで、明示したWork production pathの公開関数を型付き通常データ・局所関数・局所配列コピー/交換・限定標準intrinsicの範囲で検査する。未知の構文、外部参照、runtime import、入力書込み、未解析依存は合格にしない。通常データと未改変intrinsicを前提とし、proxy/getter、呼出元、build transform、実行時型妥当性、全域挙動、相手Processは証明しない。

### 既存資産仕様化・テスト接続準備での再利用

採用済みTypeScriptの既存Inspectorは、同じcompilerの `source_discovery` に実export/aliasの宣言所在・call signature/parameter/return型、呼出しsite・解決済み宣言・出典、限定した直接関数呼出し経路のroot、標準宣言に解決されたclock/random/network候補を返す。内部同名helperを標準APIと同一視しない。型だけのexportと値exportを区別し、`new Date(value)` を時刻取得とは扱わない。独立抽出は `node .../cat_typed_data_capabilities.mjs <repo> --discover <exact-source-files...>`。全対象fileが同じ実tsconfigに属する場合はそのCompiler設定・paths・extendsを利用し、設定ファイルも鮮度対象に含める。複数projectは個別に抽出し、非標準名のconfigは `--discover --project <config>` と明示できる。実configを取得できない場合の限定既定設定と、project設定による抽出を `configuration` で区別する。閉集合の限定純粋性証明の条件は変更しない。既存のnpm lockと実compilerを利用できる選択済みInspectorで自動取得する（他のpackage manager/設定・非対応sourceは未確認であり採用必須ではない）。直接関数呼出し経路には、関数宣言に加え、単一のconst識別子へ直接初期化したarrow function/function expressionを含める。可変binding、間接代入、動的dispatchを当該経路と確定しない。呼出しsiteとsignatureだけで実行可能性・動的dispatch・データフロー・意味上有意な観測/作用・PI型包含を確定しない。候補は `candidate`、未解決は未確認、個別義務coverageや閉集合合格は付与しない。純粋関数の既存限定証明は同じ条件を満たす非export helperも解析する。仕様の記法・閉包・Model・技術選択規則を変更しない。

`direct_return_flows`・`direct_action_calls`・`direct_return_records` は同一の限定値フロー解析から導出する。関数宣言・constのarrow/function expressionにおけるconst別名、直接helperの引数/戻り値、静的record/arrayの構築と確定したown memberの射影を合成する。boolean条件の値が解析中に確定した分岐のみをたどり、exact解析での未知の入力値からの分岐選択・property参照、未知の呼出し、未対応演算、再帰、mutableな書込み、型のみの宣言と直接const関数定義以外のmodule初期化等は証明しない。`direct_return_flows` は標準clock/randomの観測値が公開関数の戻り値にそのまま到達したこと、または実作用の引数値への直接の値フロー・後述の限定制御依存・実標準fetchから取得した応答値への依存を示す。未使用の観測値や未呼出し関数を違反としない。`direct_action_calls` は同じ値フローで確定したHTTP(S)文字列宛先（credentialなし）への標準fetchの直接呼出しを示す。戻り値の使用を必要としない。実通信・到達・配送成功の証明ではない。既知の宛先・有効な標準method・文字列bodyの組を同じ値フローで解析し、標準String変換されたclock/RNGのbodyへの流入を観測として扱う。標準fetch由来のawait済みResponseに対する標準json/textのawait結果またはok/statusの使用は `network-response:<実URL>` の観測identity候補であり、対応する明示Observation IDとの照合を要する。未使用応答・生Promiseと取得データを混同しない。非対応optionや動的な宛先は未証明。asyncの例外・reject経路は未証明のため個別の正常経路証拠のみを保持し、閉集合・全戻り値適合は合格にしない。通常データ・未改変intrinsicという既存profileの前提の下で、明示した `typed-data-functions/v1` の閉世界Process、完全一致する明示source inventory・その中のentrypoint、曖昧でない既存のcallable対応に限り、観測宣言が空なら直接返却された観測値を、作用宣言が空なら直接呼出しの作用を、それぞれ独立に `blocked` にする。他方の宣言の有無に依存しない。当該種別の宣言が非空の場合、実compilerで解決した観測由来と、同じ値フローで確定した作用先のexact identityを明示対応と照合する。role違い・未宣言IDは不正Binding。対応の成立した実利用だけを個別能力coverageとする。未対応の実identityは異なる表現である可能性もあるため、そのまま違反と断定せず未証明に残す。当該反証は `refuted_obligation_ids` の `capability.closed-set` として個別義務の不合格に接続する。全ての実行時export rootが同じ値フローで完全に解析され、宣言済み能力の全てについて明示identity対応があり、実際の観測流入・作用呼出しの全てがその対応に含まれるなら、同じ既存限定profileの `capability.closed-set` を証明できる。空集合の既存証明もこの条件に含まれる。実際の利用がない宣言能力の個別義務は未証明のままとし、閉集合だけで存在を証明しない。有限入力だけの完全性は閉集合に使用しない。exact解析でrootを覆えない場合は、同じ値フローを使い、通常データの未知入力条件・厳密等値・解決済み外部述語を両方に分けて保守的な全経路上界を探索する。未知通常データの静的キー射影は未知値を伝搬し、標準Object.hasOwnは両真偽を探索する。通常データの読み取りが例外で短縮される経路は新たな外部能力を付加しないが、正常戻り値だけの一致から外部制御依存を消去しない。未知キーの型強制・任意getter/proxy/呼出しは対象外。既存の安全整数演算・順序比較の保守的解釈では、型解析で通常の数値同士または文字列同士と確認できる未知operandを確定値にせず、未知結果または比較の両分岐として伝搬する。観測値・any/unknown型・非対応呼出しは消去しない。丸め・型強制・例外の可能性を含む未知演算は正常値の一致による外部制御依存の除外にも用いず、exact合法入力の証拠・PI値域・実行時入力型の証明に使用しない。全leaf完了、全可能観測・作用の明示identity照合、既存Work scope照合が成立した場合のみ `conservative-ordinary-paths/v1` の閉集合証拠とする。最大7分岐深さ・255探索、未知呼出し・async制御・未解析leafは未証明。同じ決定からの全leafで厳密な戻り値と完全な実request列が一致する場合だけ、その制御述語を可能観測集合から除く。未知値・不完全なrequest・直接の観測流入は除外しない。過大近似の経路は実到達や依存の個別義務・反証・PI recordの証拠には使用しない。合法入力のexact経路による個別能力証拠と独立する。外部通信の戻り値が結果に流入する場合は未解析の観測であり閉集合を証明しない。正規Workでは個別能力証拠にも完全なproduction scopeを要求する。未使用の時計読取り・非到達helperを未宣言利用と誤認しない。未知の分岐・外部呼出し・未解析root・Workの範囲外を合格にしない。これは当該対応の反証であり、一般の実境界・他の到達経路・一般の作用先・型意味・個別義務の合格を証明しない。対応なし・曖昧・証明外の構文は候補/未確認に留める。
既存値フローは実compilerで解決した相対runtime import/re-exportの対象がすべて選択済み通常ソースmoduleで、全moduleの初期化が限定解析に適合する場合にも、同じ直接callable/引数/戻り値解析を使う。全選択moduleのruntime exportは能力上界の検査対象に残し、entrypoint以外のexportを個別PI対応とみなさない。型依存のhashだけでruntime検査済みとせず、未選択module・外部package・動的import・未解析初期化は非passed。個別義務・合法入力の評価・接続候補には明示entrypoint上の一意な実callableとの既存対応を要求し、内部再export元との同名だけでPI対応を曖昧としない。複数の公開entrypointの同名対応は未証明とし、helper rootの上界に現れる能力だけを実利用証拠・反証にしない。

制御依存も同じ値フローと単一の外部述語の再実行を再利用する。未改変の標準clock/RNGの値域で両真偽が区別される順序比較、実fetch由来の標準Response.okの真偽、別名・否定・短絡・boolean等値を合成し、両分岐を解析する。時刻は標準の有効なTimeValueの範囲を使い、現在時刻や実発生頻度を証明しない。正常経路が成立する非同期実応答についても個別依存を抽出するが、例外・reject経路の未証明を保持する。確定した通常データの戻り値（recordのkey順は無視）または実行される作用の宛先・method・bodyの列（確定した実request値）が異なる場合にだけ観測能力を確定する。同じ戻り値と同じ実request列なら当該述語の観測は振る舞いを決めない。実行され得る両経路の作用先を合成し、同じ個別義務と閉集合判定に渡す。`resolved-control-dependency/v1` は限定静的証拠であり、乱数の実分布・発生頻度・配送・個々の実行結果の証明ではない。複数の未解決比較、確定しない戻り値、外部応答流入は未証明とする。各成立経路のraw return recordは同じ解析結果として保持し、既存のPresence/Domain検査へ渡す。経路間のfieldを合成せず、全経路・全合法入力組の全recordが適合した場合だけ個別provide義務を合格にする。一部経路の具体的な余剰・必須欠落・型違反は独立反証となり、recordでない経路や未解析経路は正のcoverageを阻止する。

`direct_return_records` は同じ限定profileと明示scopeにおいて実際に戻る、構築済みの通常recordの確定したown key集合と確定scalar literalを抽出する。helperやconst別名を経由したrecordも同じ意味として扱う。spread・未知キー・未確定分岐等は反証対象外。観測・作用宣言の有無にかかわらず、`return_record_fields` による完全な実境界対応がある場合のみ、余剰・必須欠落・操作別不在・確定したscalar literalのdomain違反を `interface.<provide operation ID>` の反証として返す。同じ明示された実境界対応と完全なWork production scopeで、すべての対応callableの全fieldについて既知のPresenceと正確な普通データ値のDomain包含が成立するとき、当該provide operationの個別義務に限り正のcoverageを返す。入れ子の普通record/sequenceは同じ構築値から再帰的に検査する。未知の引数値・未解決型・未対応carrier固有の表現は合格にしない。既存の同じ `return_record_fields` に対して `return_record_carriers: {symbol: standard-response-json}` を明示すると、標準ライブラリに解決された既定の `Response.json(record)` の実JSON body全体を同じ検査に渡す。通常データの全値が確定したrecordに限り、実serialization siteも保存する。追加status/header・任意serializer・unknown値・配送とHTTP route/peerの閉集合は証明しない。普通record用の直接Binding候補とは区別し、carrierの相違・明示対応欠落を合格にしない。相手Process・配送・Interface閉集合・他のaccept operationの合格は証明しない。

PIの制約を所有fieldの由来で入力専用・出力専用に分離し、既存の型検査・述語評価器を再利用する。入力専用制約は合法有限入力組の抽出に、出力専用制約は同じ実戻りrecord全体に適用する。field別の型適合だけでは組合せ制約を満たしたと扱わない。実値による出力専用制約違反は当該provide義務の反証となる。入力制約のある空または未証明入力集合を無制約経路で代用しない。異なるcutにまたがる制約・未対応述語は未証明とし、PI閉包・相手Processへの伝達を証明しない。

有限入力対応が成立した場合は、既存の値フローで全組を個別に静的解釈する。 有効な操作別Presenceと共通の有限入力区画を再利用し、明示undefinedの位置引数・record leafは実undefinedとして評価し、不在のleafはown keyを作らない。通常recordのmarker類似値はSourceでundefinedとされた引数位置以外では変換しない。undefined出力、実acceptの保証、prototype/accessorや未解決入力の一般証明には拡張しない。既知booleanの条件・否定・短絡、厳密scalar等値/不等値、安全整数同士・文字列同士の順序比較、安全整数の符号反転・加減乗除・剰余を合成する。除算は非零除数で整数商に限り、型強制・非整数商・非安全整数・零除数・未知operandを正の値証明にしない。未知分岐・未知呼出し・非有限域は未証明とする。入力組と実callable所在を照合し、個別の合法な組に対する反証と、全組の成功を要求する正のcoverageを区別する。入力値の網羅が証明されても実際のHTTP配送・任意のJS値の実行時検証・Interface閉集合の一般証明にはならない。合法な入力組だけの成功を実行時の能力閉集合の合格にせず、既存の入力に依存しない閉集合証明が別途必要である。既存の明示 `return_record_fields` と実境界対応を保つ。

同じ限定解析の `export_candidates`（symbol、source path、実ASTでは行・列）と `source_sha256` を、既存資産仕様化のObservationおよびテスト接続準備の境界候補として再利用できる。Confirmed仕様がまだ無い場合でも、既存の `node .cat-system/skills/tech-typescript/scripts/cat_typed_data_capabilities.mjs <repo> <exact-source-files...>` は採用済みlockfile/実compilerを使って解析できる。追加Bindingや別の抽出成果物は要求しない。限定構文以外ではinconclusiveとし、既存API schema・routing・実観測等を優先する。候補の所在・鮮度は実際のPI対応や観測/作用の意味、必須/許容境界全体の証明ではない。
