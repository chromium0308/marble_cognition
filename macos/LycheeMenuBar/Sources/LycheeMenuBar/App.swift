import SwiftUI
import AppKit
import LycheeCore

/// One runner for the whole process, so the app delegate and signal handlers can stop it too.
let sharedRunner = LycheeRunner()

/// Any way the app can be asked to quit (Quit item, logout, restart, `killall`, Activity Monitor) ends the runtime first.
final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard sharedRunner.isRunning else { return .terminateNow }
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
    @Published var externalPid: Int?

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
        externalPid.map { "Another Lychee runtime is running (pid \($0)). Stop it before turning Lychee on." }
    }
    var logURL: URL? { spec?.logFile }
    var logExists: Bool { logURL.map { FileManager.default.fileExists(atPath: $0.path) } ?? false }

    func poll() {
        guard let spec else { return }
        if let s = LycheeStatus.read(from: spec.statusFile) { status = s }  // keep last good on partial/invalid
        // External = fresh running status, a pid that is not ours, and argv that is really `lychee ... --status-file`.
        if !isOn, !busy, let s = status, ForeignProcess.isFreshRuntimeStatus(s), let p = s.pid,
           p != Int(runner.pid), ForeignProcess.isLychee(p) {
            externalPid = p
        } else if !busy { externalPid = nil }
    }

    func start() {
        guard let spec else { exitNote = "Repo not found; set LYCHEE_REPO"; return }
        guard !isOn, !busy, externalPid == nil else { return }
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
        guard let p = externalPid else { return }
        busy = true
        DispatchQueue.global().async {
            ForeignProcess.terminate(p)
            DispatchQueue.main.async { self.busy = false; self.externalPid = nil; self.exitNote = "Stopped the other runtime"; self.poll() }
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
        }
        Divider()
        Button("Open log") { if let u = model.logURL { NSWorkspace.shared.open(u) } }
            .disabled(!model.logExists)
        Button("Quit") { model.quit() }
            .keyboardShortcut("q")
    }
}
