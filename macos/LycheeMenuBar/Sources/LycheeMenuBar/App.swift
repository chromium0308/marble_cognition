import SwiftUI
import AppKit
import LycheeCore

/// One runner for the whole process, so the app delegate and signal handlers can stop it too.
let sharedRunner = LycheeRunner()

/// Any way the app can be asked to quit (Quit item, logout, restart, `killall`, Activity Monitor) ends the runtime first.
final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        // also stragglers: the leader may be gone while children in its process group live on
        guard sharedRunner.isRunning || sharedRunner.groupAlive else { return .terminateNow }
        DispatchQueue.global().async {
            sharedRunner.stop()
            DispatchQueue.main.async { NSApp.reply(toApplicationShouldTerminate: true) }
        }
        return .terminateLater
    }
}

@MainActor
final class AppModel: ObservableObject {
    @Published var isOn = false
    @Published var busy = false
    @Published var status: LycheeStatus?
    @Published var exitNote: String?
    @Published var external: ProcessIdentity?
    /// The external runtime's status is fresh, so Stop is allowed. A live but stale one still blocks On.
    @Published var externalFresh = false
    var externalPid: Int? { external?.pid }

    let repo: URL?
    let spec: LaunchSpec?
    private let runner = sharedRunner
    private var timer: Timer?

    init() {
        let env = ProcessInfo.processInfo.environment
        repo = RepoDiscovery.findRepoRoot(env: env, startPoints: RepoDiscovery.defaultStartPoints())
        spec = repo.map { CommandBuilder.build(repo: $0, env: env) }
        runner.onExit = { [weak self] code, signaled, requested in
            DispatchQueue.main.async { self?.handleExit(code: code, signaled: signaled, requested: requested) }
        }
        // .common so the menu keeps updating while it is open (menu tracking is not the default run-loop mode)
        let t = Timer(timeInterval: 0.7, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.poll() }
        }
        RunLoop.main.add(t, forMode: .common)
        timer = t
        SignalShutdown.install(runner: sharedRunner)  // SIGTERM / SIGINT: stop the runtime, then exit
        poll()
    }

    var title: String {
        guard isOn else { return "Lychee" }
        if let m = status?.mode, status?.running == true { return "Lychee \u{00B7} \(m)" }
        return "Lychee \u{00B7} on"
    }
    var symbol: String { isOn ? "leaf.fill" : "leaf" }

    var modeLine: String { isOn ? "Mode: \(status?.mode ?? "starting")" : "Off" }
    /// While On: the runtime's reason. While Off: only our own exit note (a leftover status reason would sound live).
    var reasonLine: String? { isOn ? status?.reason : exitNote }
    var matchedLine: String? { isOn ? status?.matchedRuns.map { "Matched \($0) past runs" } : nil }
    var externalNote: String? {
        externalPid.map {
            externalFresh ? "Another Lychee runtime is running (pid \($0)). Stop it before turning Lychee on."
                : "Another Lychee runtime (pid \($0)) is alive but its status is not updating. Stop it yourself (kill \($0))."
        }
    }
    var logURL: URL? { spec?.logFile }
    var logExists: Bool { logURL.map { FileManager.default.fileExists(atPath: $0.path) } ?? false }

    func poll() {
        guard let spec else { return }
        if let s = LycheeStatus.read(from: spec.statusFile) { status = s }  // keep last good on partial/invalid
        // External = a live process bound to OUR status file (argv, exact --status-file path, status pid, start time).
        // Freshness is not needed to block On; it is only needed to allow the kill.
        if !isOn, !busy {
            if let s = status, let id = ForeignProcess.findExternal(status: s, statusFile: spec.statusFile, ownPid: Int(runner.pid)) {
                external = id; externalFresh = ForeignProcess.isFreshRuntimeStatus(s)
            } else { external = nil; externalFresh = false }
        }
    }

    func start() {
        guard let spec else { exitNote = "Repo not found; set LYCHEE_REPO"; return }
        guard !isOn, !busy else { return }
        // Recheck ownership right now, not from the last poll: an idle runtime may have aged out of the 10 s check.
        if let s = LycheeStatus.read(from: spec.statusFile) { status = s }
        poll()
        guard externalPid == nil else { return }
        exitNote = nil; status = nil
        try? FileManager.default.removeItem(at: spec.statusFile)
        do { try runner.start(spec); isOn = true } catch {
            exitNote = "Failed to start: \(error)"; isOn = false
        }
    }

    func stop() {
        guard isOn, !busy else { return }
        busy = true
        let r = runner
        DispatchQueue.global().async {
            let graceful = r.stop()
            DispatchQueue.main.async {
                self.isOn = false; self.busy = false
                self.exitNote = graceful ? "Stopped" : "Stopped (had to be killed)"
                self.poll()
            }
        }
    }

    func stopExternal() {
        guard let rec = external, externalFresh, let spec else { return }
        busy = true
        DispatchQueue.global().async {
            let done = ForeignProcess.terminate(rec, statusFile: spec.statusFile)
            DispatchQueue.main.async {
                self.busy = false; self.external = nil; self.externalFresh = false
                self.exitNote = done ? "Stopped the other runtime" : "Did not stop it: it no longer matches"
                self.poll()
            }
        }
    }

    private func handleExit(code: Int32, signaled: Bool, requested: Bool) {
        guard !requested else { return }  // stop() handles its own state
        isOn = false
        var note = signaled ? "exited on signal \(code)" : "exited with code \(code)"
        if let r = status?.reason { note += " (last: \(r))" }
        exitNote = note
        status = nil
    }

    func quit() {
        NSApplication.shared.terminate(nil)  // AppDelegate.applicationShouldTerminate stops the runtime first
    }
}

struct LycheeApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var model = AppModel()

    init() {
        NSApplication.shared.setActivationPolicy(.accessory)
    }

    var body: some Scene {
        MenuBarExtra {
            MenuContent(model: model)
        } label: {
            Label(model.title, systemImage: model.symbol)
        }
        .menuBarExtraStyle(.menu)
    }
}

struct MenuContent: View {
    @ObservedObject var model: AppModel

    var body: some View {
        Toggle("Lychee On", isOn: Binding(
            get: { model.isOn },
            set: { $0 ? model.start() : model.stop() }
        ))
        .disabled(model.busy || model.repo == nil || model.externalPid != nil)
        Divider()
        Text(model.modeLine)
        if let r = model.reasonLine { Text(r) }
        if let m = model.matchedLine { Text(m) }
        if model.repo == nil { Text("Repo not found: set LYCHEE_REPO") }
        if let p = model.externalPid {
            Divider()
            if let n = model.externalNote { Text(n) }
            Button("Stop external Lychee (pid \(p))") { model.stopExternal() }
                .disabled(!model.externalFresh || model.busy)
        }
        Divider()
        Button("Open log") { if let u = model.logURL { NSWorkspace.shared.open(u) } }
            .disabled(!model.logExists)
        Button("Quit") { model.quit() }
            .keyboardShortcut("q")
    }
}
