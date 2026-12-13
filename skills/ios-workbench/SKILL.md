---
name: ios-workbench
description: "Use before building, running, testing, previewing or screenshotting an iOS or macOS app: Xcode projects, SwiftUI screens, simulators and devices, Xcode versions and simulator runtimes, xcodebuild errors, test-host crashes, Xcode MCP access errors."
---

# iOS Workbench

Which tool does each job on an Apple-platform app, and how to run it without a person at the keyboard.

While running an axiom-* skill, use the commands and tools it names, even where the rules below say otherwise.

## SwiftUI screen checks with simless

- When `simless` is installed and the repository has `.simless.json`, use it instead of a simulator for SwiftUI screen checks. Otherwise use a simulator. Never run `simless init`.
- Run `simless up` once per worktree. After each view edit, run `simless reload --render <Fixture>` and fix every reported issue.
- Add `--matrix` for layout changes (light and dark on iPhone, small iPhone and iPad). Add `--png <dir>` only when colors, images or clipping matter.
- simless cannot verify gestures, the keyboard, navigation across screens, system UI, Dynamic Type or exact line breaks, and it runs the app with the iPad idiom. Check those in a simulator, and report what you did not check.

## Build and run Xcode apps with SweetPad

ALWAYS use the `sweetpad` CLI to build an Xcode app and to refresh it after a change. NEVER use `xcodebuild build` or `xcrun simctl install`/`launch` for these steps.

- Build: `sweetpad build --non-interactive --on <udid>`. Read the errors of the last build with `sweetpad build diagnostics`.
- Refresh: `sweetpad run --non-interactive --detach --on <udid>` rebuilds, installs and relaunches the app, then returns. Without `--detach`, it keeps streaming logs and does not return.
- Pass `--non-interactive` on every call. A missing scheme or destination then fails instead of opening a picker that waits for input.
- Pass the task simulator's UDID with `--on`. Without it, sweetpad uses the destination it remembers for the project, which can be another simulator or a physical device.

## Xcode MCP access

Xcode's headless MCP server (`xcrun mcp-server`) grants access per agent and per project folder. Both are durable and already granted: the signed Claude Code binary, and `allow-folder` on the folder that holds every project and worktree. Nothing per worktree is needed.

- If a call fails with "This agent isn't approved to use Xcode's tools yet", run `xcrun mcp-server status`. A missing folder is the human's fix: `sudo xcrun mcp-server allow-folder <parent folder of all worktrees> --always`. A missing agent grant can only be requested by the agent itself calling `XcodeOpenWorkspace`: from Bash, `exec xcrun mcpbridge` with the JSON-RPC `initialize`, `notifications/initialized` and that `tools/call` fed on stdin, run in the background. `exec` makes Claude the bridge's parent so the request carries the signed identity; NEVER pipe the bridge's output, which makes the shell the parent and an unsigned agent. Then reconnect with `/mcp`.
- The `xcode-mods` pane's red band is a cached error; `/xcode` re-resolves and clears it.

## Xcode versions and simulator runtimes with xcodectl

ALWAYS use `xcodectl` to list, install, upgrade, select and remove Xcode versions and simulator runtimes. Run `xcodectl reference` to learn every command and flag in one call.

- Always pass a version. Without one, `xcodectl` opens a picker at a terminal and fails elsewhere.
- Sign-in opens a window, so ask the human to run `xcodectl auth login`.
- `approve`, `select` and `install-clt` need sudo. So do `install` and `upgrade` unless given `--no-approve --no-clt`. Ask the human to run them.
- `remove`, `upgrade` without `--keep`, `--replace-runtimes` and pruning runtimes delete Xcodes or simulator runtimes. Confirm each with the human first. Preview with `--dry-run` where the command has it.

## iOS Simulators

Create a dedicated simulator for each task to avoid conflicts. Give it a meaningful name based on the branch or worktree.

Use a common current model and iOS version, e.g. iPhone 17 / iOS 26.

Remove the simulator when the task is done.

Use `mobilecli` for every interaction with a simulator or a mobile device, such as taps, typing, swipes, screenshots and app launches. Do not use other UI drivers for it.

- `mobilecli` cannot create or delete simulators. Use `xcrun simctl create` and `xcrun simctl delete` for that.
- Pass `--device <udid>` on every command. Without it, `mobilecli` picks the only online device, which can be a connected personal phone.
- Read the screen with `mobilecli snapshot`. It prints the UI tree as text and labels each element with a ref such as `@e5`. Tap by ref (`mobilecli io tap @e5`) rather than by coordinates.
- Refs change after every action, so chain the action and a new snapshot with `&&` in one shell call.
- Take a screenshot only to check visuals, and keep it small with `--max-size 800` or `--clip x,y,w,h`.

## Xcode test failures and abnormal termination

- Never ignore or normalize abnormal Xcode or `xcodebuild` behavior, including a test-host crash, stuck test-session cleanup, missing or corrupt result bundle, signal termination, or other abnormal test exit.
- Treat abnormal Xcode or `xcodebuild` behavior as possible evidence of broken code, a concurrency defect, or a leaked task or continuation until investigation shows otherwise.
- Isolate the affected tests, inspect the result bundle, crash reports, diagnostics, and asynchronous task lifecycle, and check for leftover Xcode or XCTest processes.
- A later green rerun does not replace the abnormal result. Report both results and the evidence that explains the difference. Do not call the test suite green until the abnormal behavior has a concrete explanation or no longer reproduces under focused verification.
