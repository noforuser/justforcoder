# justforcoder (`jfu`)

[![Download Windows EXE](https://img.shields.io/badge/Download_for_Windows-justforcoder.exe_(x64)-10b981?style=for-the-badge&logo=windows)](https://github.com/noforuser/justforcoder/releases/latest/download/justforcoder.exe)
[![GitHub Release](https://img.shields.io/github/v/release/noforuser/justforcoder?style=for-the-badge&color=3b82f6)](https://github.com/noforuser/justforcoder/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b?style=for-the-badge)](./LICENSE)

> **Direct Windows Desktop Download (No installation required):**
> - **Standalone Executable:** [**`justforcoder.exe`**](https://github.com/noforuser/justforcoder/releases/latest/download/justforcoder.exe) *(Single-file Windows 10/11 x64 desktop studio)*
> - **Full Release Archive (`.zip`):** [**`justforcoder-v0.4.0-win64.zip`**](https://github.com/noforuser/justforcoder/releases/latest) *(Includes `justforcoder.exe`, `LICENSE.txt`, and `THIRD_PARTY_NOTICES.txt`)*

**Cross-Stack Blast Radius Studio, Folder-Agnostic AST Stack Classifier, Live Diagnostic Code Editor & Structural Twin Analyzer**

`justforcoder` is a native desktop studio, CLI, VS Code extension, and MCP server built to uncover cross-layer dependencies, contract breakages, and duplicated logic across polyglot codebases.

---

## Key Capabilities

1. **Clean Desktop Studio with 1-Click Project Import (`justforcoder.exe`) & Onboarding Hint Tour:**
   - Launches directly into a clean workspace powered by Microsoft Edge WebView2 — import any **local project directory**, **`.zip` archive**, or **public GitHub repository URL (`https://github.com/owner/repo`)** in one click.
   - Customizable **Category Colors** inside **Settings** or directly from the left sidebar (click any colored dot or right-click a category row to pick a color on the spot), plus an interactive bilingual **Hint Tour** (`?` button).
2. **Folder-Agnostic AST & Dependency-Graph Stack Inference:**
   - Classifies files and functions into **Frontend**, **API / HTTP**, **Backend**, **Database**, and **Config (`.env`)** purely from **AST code semantics** (JSX, DOM APIs, React/UI hooks, Flutter widgets, SwiftUI/UIKit, Jetpack Compose `@Composable`, Blazor `.razor`/MAUI, Python UI toolkits, HTTP route handlers, SQL/ORM queries, server runtimes) and **import/call graph propagation** — regardless of how directories are named.
   - Displays transparent **AST Stack Detection** proof tags on every node.
3. **Interactive Blast Simulator with Predicted Error Codes & Breakpoint Lines:**
   - Trace step-by-step propagation waves from `.env` keys and SQL / **Prisma** / **SQLAlchemy** / **JPA** / **EF Core** / **Diesel** / **SeaORM** / **Eloquent** / **ActiveRecord** / **Drift** / **Fluent** schemas through **FastAPI / Flask / Express / Spring Boot / Go / Actix-web / Axum / ASP.NET Core / Minimal API (`MapGroup`) / Laravel / Symfony / Rails / Sinatra / Ktor / Vapor / Shelf** routes up to **React / TypeScript**, **Flutter (Dart)**, **Blazor (`.razor`)**, **SwiftUI**, and **Jetpack Compose** UI components (`tsconfig.json` `paths` + `snake_case ↔ camelCase` DTO field matching).
   - Click any propagation wave card to inspect its **Predicted Error Code** (`TS2554 / TypeError`, `E0061 / E0432 (rustc)`, `CS1501 / CS0246 (C#)`, `dart analyze`, `kotlinc`, `swiftc`, `HTTP 500 / 422`, `SQLSTATE 42703`, `UI undefined`), simulated diagnostic console output, causal chain, and **highlighted breakpoint line** in the actual source code.
4. **Built-In Code Editor & Live Diagnostics (`Ctrl+S` Direct Disk Save):**
   - View all existing **syntax errors**, **broken API contracts**, **missing/unused `.env` keys**, **unknown SQL tables**, and **AST code twins** line-by-line inside the **Code Editor** tab.
   - Edit source files directly inside the app and press **`Save to File (Ctrl+S)`** to write changes back to disk and re-analyze the entire architecture immediately.
5. **AST Structural & Cross-Language Twins (with Baseline & Ignore Controls):**
   - Compares identifier-erased AST control-flow skeletons across **15 programming languages** (`Python`, `TypeScript/JavaScript`, `Java`, `Go`, `Rust`, `C# / Blazor`, `Dart / Flutter`, `PHP`, `C`, `C++`, `Ruby`, `Kotlin`, `Swift`, `Scala`, and `Bash`) to catch duplicated business rules across files and languages.
   - Supports `# jfu:ignore` / `// jfu:ignore` comments and `.jfu-baseline.json` (`jfu clones --write-baseline`).
6. **What-If Drag-and-Drop Refactor Sandbox & Pull Request Shield:**
   - Simulate moving functions between files or merging structural twins before editing code (computing Tarjan SCC circular dependency deltas and import rewrites).
   - Includes `jfu diff --markdown` and a sticky Pull Request review GitHub Action (`.github/workflows/pr-shield.yml`).
7. **Opt-In BYOK AI Agent & Local CLI / MCP Panel (Far-Right Dock):**
   - Hidden by default to keep the workspace clean; when enabled under **Settings → AI Agent & CLI (BYOK)**, opens a collapsible far-right agent panel powered by your own **OpenAI / OpenRouter / DeepSeek / Ollama**, **Anthropic (Claude)**, or **Google Gemini** API key (stored browser-only, never logged or saved on disk).
   - The agent natively invokes `justforcoder` tools (`jfu_diagnostics`, `jfu_blast_radius`, `jfu_find_twins`, `read_file`, `write_file` with diff approval cards, and user-approved test commands) to write code and immediately verify it with `justforcoder`, or connects to locally installed CLIs (`claude`, `codex`, `gemini`, `agy`) and `jfu mcp`.
8. **VS Code Extension, MCP Server & Tamper-Evident Security Store:**
   - Native VS Code extension (`vscode-ext/`) with CodeLens across all 15 languages and MCP stdio server (`jfu mcp`) for AI coding agents.
   - Optional local authentication (`--require-auth`) with `scrypt` password hashing, Personal Access Tokens (`jfu_pat_...`), and an **HMAC-SHA256 hash-chained audit trail**.
   - Built-in **English (`EN`)** and **Turkish (`TR`)** localization, plus in-app **MIT License & Third-Party Open-Source Notices** viewer.

---

## Supported Languages & Frameworks

| Language | Extensions | Frameworks, ORMs & Signals Detected |
| :--- | :--- | :--- |
| **Python** | `.py` | FastAPI (`APIRouter`), Flask (`Blueprint`), Django, SQLAlchemy, SQLModel, `os.environ` / `os.getenv`, Streamlit / Qt / Tkinter UI |
| **TypeScript / JavaScript** | `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs`, `.cjs` | React / Next.js / Vue / Svelte, Express (`Router`), Fastify, NestJS, Prisma Client, `fetch` / `axios`, `tsconfig.json` `paths` |
| **Java** | `.java` | Spring Boot (`@RequestMapping`, `@GetMapping`..`@DeleteMapping`), JPA (`@Entity`, `@Table`), `System.getenv` |
| **Go** | `.go` | `net/http`, Gin, Echo, Fiber, Chi, `os.Getenv` / `viper.GetString`, SQL queries |
| **Rust** | `.rs` | Actix-web / Rocket (`#[get]`..`#[delete]`), Axum (`.route(...)`), SQLx, Diesel `table!`, SeaORM, `env::var` / `env!`, `use` / `mod` |
| **C# / .NET & Blazor** | `.cs`, `.razor` | ASP.NET Core (`[Route]`, `[HttpGet..Delete]`), Minimal APIs (`MapGet..`, `MapGroup`), Blazor `.razor` (`@code`, `HttpClient`), EF Core (`[Table]`, `DbSet<T>`), MAUI / Avalonia / WPF |
| **Dart & Flutter** | `.dart` | Flutter widgets (`StatelessWidget`, `StatefulWidget`, `Riverpod`, `Bloc`), `dio` / `http` API clients, Shelf / Dart Frog routes, Drift `Table`, `String.fromEnvironment`, `Platform.environment` |
| **PHP** | `.php` | Laravel (`Route::get..`, Eloquent `$table`/`$fillable`), Symfony (`#[Route]`), Slim, `getenv` / `env` / `$_ENV`, `use` / `require` |
| **C** | `.c`, `.h` | `#include` header-to-implementation linking, `getenv`, SQL queries, AST structural twins |
| **C++** | `.cpp`, `.cc`, `.cxx`, `.hpp`, `.hh`, `.hxx` | `#include`, classes & namespaces, Crow (`CROW_ROUTE`), `cpp-httplib`, `std::getenv`, SQL queries |
| **Ruby** | `.rb` | Rails / Sinatra (`get`, `post`, `resources`), ActiveRecord (`ApplicationRecord`, `table_name`), `ENV[...]` / `ENV.fetch`, `require_relative` |
| **Kotlin** | `.kt`, `.kts` | Spring Boot annotations, Ktor routing DSL, JPA entities, Jetpack Compose (`@Composable`) & Android UI detection |
| **Swift** | `.swift` | Vapor routes (`app.get..`), Fluent models (`schema`, `@Field`), SwiftUI / UIKit frontend detection, `ProcessInfo` / `Environment.get` |
| **Scala** | `.scala` | Classes / objects / traits, Play / Akka HTTP / Http4s routes, `sys.env` / `System.getenv`, SQL queries |
| **Bash / Shell** | `.sh`, `.bash` | `source` / `.` imports, external `$ENV_VAR` references, `curl` / `wget` HTTP calls to backend routes, SQL CLI commands |
| **Schemas & Config** | `.sql`, `.prisma`, `.env*`, `docker-compose*.yml` | SQL `CREATE TABLE` / columns, Prisma models, `.env` keys & Compose environment variables |

---

## Repository Structure

```text
justforcoder/
├── desktop/      # Native Windows WebView2 launcher, .ico generator, PE VersionInfo & OSS license collector
├── engine/       # Core AST parsers (15 languages + SQL & Prisma), stack inference, clones & What-If
├── server/       # Embedded FastAPI engine, ZIP/GitHub importer, live file editor API & security audit store
├── web/          # React 19 + TypeScript + Cytoscape studio UI (Map, Blast Simulator, Code Editor, Twins, Audit)
├── cli/          # Rich terminal CLI (`jfu`) + standalone HTML report exporter
├── vscode-ext/   # VS Code extension: CodeLens, Diagnostics, Webview & MCP tool provider
├── examples/     # Full-stack polyglot sample project (`demo-shop`) for automated tests & CLI demos
└── tests/        # End-to-end pytest suite (25 integration, polyglot, AI agent & security tests)
```

---

## Running & Building from Source

### 1. Run the Desktop App or CLI from Source
```bash
python -m venv .venv
# Windows:
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\pip install pywebview pillow pyinstaller
.\.venv\Scripts\pip install --no-deps -e .

# Build Frontend UI:
cd web && npm install && npm run build && cd ..

# Launch Native Desktop Window:
.\.venv\Scripts\python desktop/launcher.py
```

### 2. Compile Standalone Windows `justforcoder.exe`
```powershell
.\.venv\Scripts\python desktop\make_icon.py
.\.venv\Scripts\python desktop\collect_licenses.py
.\.venv\Scripts\pyinstaller --noconfirm justforcoder.spec
# Output: dist\justforcoder.exe
```

### 3. CLI & MCP Commands
```bash
# Scan a project directory in the terminal:
jfu scan path/to/project

# Inspect cross-stack blast radius & forgotten twins:
jfu impact path/to/project calculate_total

# Check PR diff blast radius and fail CI on unupdated structural twins:
jfu diff . --base HEAD~1 --fail-on-twins

# Start the Model Context Protocol (MCP) server over stdio:
jfu mcp path/to/project
```

---

## Running the Test Suite

```bash
pytest -v
```

---

## License

Released under the [MIT License](./LICENSE). Third-party open-source attributions and license texts for bundled dependencies are documented in [`THIRD_PARTY_NOTICES.txt`](./THIRD_PARTY_NOTICES.txt).
