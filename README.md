## AI Concierge CLI / TUI

ローカル完結型・個人用業務AI秘書アプリ

### 概要

本アプリは、ローカル環境のみで完結する個人用AIコンシェルジュです。

ユーザーが日々の業務メモ・TODO・人物情報・ナレッジを自然言語で気軽に登録し、
朝の作業開始時に優先度付きTODOやサジェストを返す「秘書」のような役割を担います。

### 目的

以下を満たすことを目的とします。

機密情報を外部クラウドに送信しない
PCローカルのみで動作
CLI / TUI による高速操作
learning_logs によるユーザー専用最適化
将来的な拡張性を担保

### 技術スタック
- UI / CLI層
Go
Bubble Tea
bubbles
Cobra
- AIエンジン
Python
FastAPI
ローカルLLM（例：Ollama）
利用モデル候補：gemma-3-4B-it or gemma-3-12B-it
ユーザーのPC環境を検知し、最適なモデルを決定する。高品質オプション選択時に27B
- DB
SQLite

### アーキテクチャ
Presentation (Go TUI / CLI)
        ↓
Application (UseCase)
        ↓
Domain
        ↓
Infrastructure
        ↓
Python AI Engine + SQLite

### ディレクトリ構成
aicon/
├── cmd/
│   └── main.go
│
├── internal/
│   ├── presentation/
│   │   └── tui/
│   │
│   ├── application/
│   │   ├── usecase/
│   │   └── dto/
│   │
│   ├── domain/
│   │   ├── task/
│   │   ├── knowledge/
│   │   └── learning/
│   │
│   └── infrastructure/
│       ├── db/
│       ├── llm/
│       └── config/
│
├── python-ai/
│   ├── main.py
│   ├── parser/
│   ├── extractor/
│   └── llm/
│
└── README.md

### ドメイン設計
- Task
type Task struct {
    ID       string
    Title    string
    Owner    string
    DueDate  time.Time
    Status   string
}
- Knowledge
type Knowledge struct {
    ID      string
    Content string
    Type    string
}
- LearningLog
type LearningLog struct {
    Input             string
    PredictedIntent   string
    CorrectedIntent   string
}

### 入力処理フロー
自然言語入力
↓
意図解析
↓
エンティティ抽出
↓
構造化
↓
DB保存
↓
learning_logs蓄積

#### 例

入力：

田中さんが来週12日までに資料作成

構造化結果：

{
  "type": "task",
  "owner": "田中",
  "title": "資料作成",
  "due_date": "2026-04-12"
}

### learning_logs

本アプリの最重要学習データ。

目的

AIの誤判定を記録し、ユーザー専用ルールへ進化させる。

- テーブル
CREATE TABLE learning_logs (
    id TEXT PRIMARY KEY,
    input TEXT,
    predicted_intent TEXT,
    corrected_intent TEXT,
    predicted_entities TEXT,
    corrected_entities TEXT,
    created_at TIMESTAMP
);
- 活用
3回以上同じ修正
↓
user_rulesへ反映
↓
次回自動判定

### デザインパターン適用
#### Layered Architecture

##### Presentation
- CLI / TUI描画
- 入力受付
- コマンド処理

##### Application
UseCase
- LogKnowledge
- GetTodo
- FixPrediction

##### Domain
- Task
- Knowledge
- LearningLog

##### Infrastructure
- SQLite
- Python API Client
- Config

#### Strategy Pattern

入力解析戦略を切り替える。

type ParseStrategy interface {
    Parse(input string) ParsedResult
}

##### 実装候補
- RuleBasedParser
- LLMParser
- HybridParser

#### Factory Pattern
func NewParser(mode string) ParseStrategy {
    switch mode {
    case "rule":
        return &RuleBasedParser{}
    case "llm":
        return &LLMParser{}
    default:
        return &HybridParser{}
    }
}

#### Dependency Injection

Goでは手動DIを採用。

parser := NewParser("hybrid")
repo := NewSQLiteRepo()
usecase := NewLogKnowledgeUseCase(parser, repo)

#### Repository Pattern
type TaskRepository interface {
    Save(task Task) error
    FindAll() ([]Task, error)
}

#### Go / Python 責務分離
##### Go側
TUI
CLI
DB保存
learning_logs
コマンド処理

##### Python側
意図解析
エンティティ抽出
LLM連携
learning_logs分析

### 通信方式

ローカルAPI方式推奨。

Go TUI
   ↓ HTTP
localhost:8000
   ↓
Python FastAPI
   ↓
Ollama

### MVP優先機能
1. ナレッジ登録
aicon > 資料作成
2. TODO一覧
aicon > 今日やること
3. 修正コマンド
aicon > fix task
4. learning_logs保存

### 開発順序
- Phase 1
TUI起動
入力表示
SQLite保存
- Phase 2
Python parser API
task構造化
- Phase 3
learning_logs
fix機能
- Phase 4
自動ルール反映
user_rules

### 注意事項

- 機密情報クラウド送信禁止。すべてローカル完結。

- win環境ではwindows terminal推奨

### ログ

機密情報を平文で出力しない。

task saved: [redacted]

### 保存先

OS依存差分はGoで吸収。

os.UserConfigDir()
