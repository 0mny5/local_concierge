# AI Concierge

AI Concierge は、Windows 向けに配布するローカル AI タスクコンシェルジュです。

配布物の中心は Go 製の `aicon.exe` です。`aicon.exe` が Bubble Tea TUI を起動し、内部で Python FastAPI 製の AI sidecar を起動します。AI sidecar は SQLite に保存されたデータを参照し、Ollama を使って自然言語の解析・回答を行います。

利用者向けのセットアップ・操作説明は [docs/user-manual-ja.md](docs/user-manual-ja.md) に分離しています。この README は開発者向けの入口です。

## アーキテクチャ

```text
cmd/main.go
  |
  v
internal/presentation/tui
  |
  v
internal/application/usecase
  |
  v
internal/infrastructure/llm
  |
  v
internal/infrastructure/runtime
  |
  v
python-ai FastAPI sidecar
  |
  +-- SQLite
  +-- Ollama
  +-- python-ai/domain/task_analysis.py
```

主な責務:

| レイヤー | 責務 |
| --- | --- |
| `cmd` | エントリポイント、起動前チェック、`setup-llm` 分岐、致命的エラー表示 |
| `internal/presentation/tui` | Bubble Tea TUI、REPLコマンド解析、ログ表示、スクロール、待機表示、キー操作 |
| `internal/application/usecase` | アプリケーション境界、コマンドユースケース、`AIClient` interface |
| `internal/infrastructure/llm` | Python AI sidecar への HTTP クライアント |
| `internal/infrastructure/runtime` | sidecar の展開、起動、疎通確認、終了処理 |
| `python-ai/main.py` | FastAPI endpoint、SQLiteアクセス、Ollama連携、add/fix/ask/chat の実処理 |
| `python-ai/domain/task_analysis.py` | 期限判定、優先度、完了予定、ask対象可否などのドメイン判定 |

Go 側は SQLite の詳細スキーマや LLM prompt を直接持たず、Python 側が AI 処理・永続化・ask context 生成を担当します。

## ディレクトリ構成

```text
work/aicon/
  cmd/                         Go entry point
  internal/
    application/usecase/        usecase と AIClient 境界
    infrastructure/
      config/                   runtime config
      llm/                      Python sidecar HTTP client
      notify/                   Windows message dialog
      runtime/                  embedded sidecar lifecycle
    presentation/tui/           Bubble Tea TUI / REPL
  python-ai/
    main.py                     FastAPI app
    domain/task_analysis.py     task domain analysis
    test_*.py                   Python-side tests
  docs/
    user-manual-ja.md           利用者向けマニュアル
    aicon-detailed-design-ja.xlsx
    diagrams/*.drawio
  scripts/
    build-windows.ps1           Windows package build
    build-windows-docker.ps1    Docker wrapper
  dist/aicon-windows/           generated Windows package
```

## 起動モデル

通常起動の流れ:

1. `cmd/main.go` が runtime config を解決する。
2. TUI に入る前に Ollama の疎通を確認する。
3. embedded Python sidecar をユーザーキャッシュへ展開する。
4. sidecar を local port で起動し、HTTP endpoint を待ち受ける。
5. TUI からのコマンドは Go の `AIClient` abstraction 経由で sidecar に送る。

`setup-llm` は通常 TUI 起動前に処理します。Ollama / model の準備ができていない状態で TUI を部分起動させないためです。

## コマンド境界

現在のコマンド surface:

| コマンド | 開発上の位置づけ |
| --- | --- |
| `add <memo>` | 自然文を task / knowledge に解析して保存する |
| `ask <question>` | DB context を生成し、TaskAnalysis と期間フィルタを通してから LLM に問い合わせる |
| `chat <message>` | DB context を使わない LLM chat |
| `recent` / `history` | `learning_logs` を番号付きで表示する |
| `fix last <correction>` | 直近参照エントリを再解析して置き換える |
| `fix <number> <correction>` | `recent` の番号を指定して再解析・置換する |
| `delete last` | 直近参照エントリを物理削除する |
| `delete` / `del` / `remove <number>` | `recent` の番号を指定して物理削除する |
| `setup-llm` | Ollama / model 状態を確認する |
| `setup-llm install` | default model を pull する |
| `setup-llm use <model>` | 使用 model を選択する |
| `health` | AI sidecar の疎通確認 |
| `quit` / `exit` | TUI 終了 |

`todo` / `today` / `knowledge` の専用コマンドは廃止済みです。確認系の体験は `ask` に寄せています。

## 日付と ask 対象範囲

LLM context の肥大化と誤回答を抑えるため、task の扱いには明示的な期間制限を設けています。

`add` の扱い:

- 日付付き task は「今日から再来週末まで」を登録可能範囲とする。
- 過去日を持つ task は登録対象外とする。
- 対応範囲より先の日付を持つ task も登録対象外とする。
- 日付なしの knowledge / memo は期間制限の対象外とする。
- 日付なし task は通常の `ask` context には含めない。

`ask` の扱い:

- 通常の task 質問は「今日から再来週末まで」を対象とする。
- 期限切れを明示的に問う場合のみ、直近1週間以内に期限切れとなった task を対象に含める。
- それより古い期限切れ task は storage / history には残るが、ask context からは除外する。
- LLM に渡す前に Python 側で deterministic なフィルタを適用する。

中核は `TaskAnalysis` です。期日範囲、完了予定、優先度、表示可否のような仕様上重要な判定は、LLM の自由回答だけに任せない方針です。

## 永続化

SQLite をローカル保存に使います。現行の app-owned table:

- `tasks`
- `knowledge`
- `learning_logs`
- `app_state`

アップデート配布時にユーザーデータを保持できるよう、schema evolution は破壊的 reset ではなく互換マイグレーションを優先します。

## ビルド

Windows package build:

```powershell
.\scripts\build-windows.ps1
```

処理概要:

1. Python sidecar を PyInstaller でビルドする。
2. 生成された sidecar binary を Go の embedded assets にコピーする。
3. `aicon.exe` をビルドする。
4. `dist/aicon-windows` に配布物を配置する。

主なオプション:

```powershell
.\scripts\build-windows.ps1 -ForceDockerGo
.\scripts\build-windows.ps1 -NoEmbedSidecar
.\scripts\build-windows.ps1 -SkipPython
```

補足:

- PyInstaller step には host Python が必要です。
- host Go がない場合、Go build は Docker にフォールバック可能です。
- 配布先ユーザーに Go / Python / Docker は要求しない方針です。

## 開発

Go:

```powershell
go test ./...
go run ./cmd health
go run ./cmd add "来週月曜に上長面談"
```

Python:

```powershell
cd python-ai
pip install -r requirements.txt
uvicorn main:app --reload
```

Python tests:

```powershell
cd python-ai
python -m unittest test_task_participants.py test_fix_parsing.py test_ask_context.py test_relative_dates.py test_task_analysis.py
```

Docker-based development:

```powershell
docker compose up -d ai
docker compose run --rm tui
```

Docker は開発・検証用です。配布先ユーザーの runtime には含めません。

## 環境変数

| 変数 | 用途 |
| --- | --- |
| `AICON_API_URL` | 既に起動している AI sidecar を使う |
| `AICON_AI_EXE` | sidecar executable path を上書きする |
| `AICON_LOG_DIR` | sidecar log directory を上書きする |
| `AICON_DB_PATH` | SQLite database path を上書きする |
| `AICON_OLLAMA_URL` | Ollama API base URL を上書きする |

## 設計成果物

| 成果物 | Path |
| --- | --- |
| 詳細設計書 | `docs/aicon-detailed-design-ja.xlsx` |
| 利用者向けマニュアル | `docs/user-manual-ja.md` |
| ask期間判定フロー | `docs/diagrams/ask-time-scope-flow.drawio` |
| 期間フィルタタイムライン | `docs/diagrams/date-filter-timeline.drawio` |
| レイヤード活用図 | `docs/diagrams/layered-architecture.drawio` |
| クラス関係図 | `docs/diagrams/class-relationship.drawio` |
| 主要フロー図 | `docs/diagrams/main-flows.drawio` |

`.drawio` ファイルは diagrams.net / draw.io で開いて編集します。
