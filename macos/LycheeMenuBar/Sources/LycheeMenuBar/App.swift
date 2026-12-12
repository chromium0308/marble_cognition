import SwiftUI
import AppKit
import LycheeCore

@MainActor
final class AppModel: ObservableObject {
    @Published var isOn = false
    @Published var busy = false
    @Published var status: LycheeStatus?
    @Published var exitNote: String?
    @Published var externalPid: Int?

    let repo: URL?
    let spec: LaunchSpec?
    private let runner = LycheeRunner()
    private var timer: Timer?

    init() {
        let env = ProcessInfo.processInfo.environment
        repo = RepoDiscovery.findRepoRoot(env: env, startPoints: RepoDiscovery.defaultStartPoints())
        spec = repo.map { CommandBuilder.build(repo: $0, env: env) }
        runner.onExit = { [weak self] code, signaled, requested in
            DispatchQueue.main.async { self?.handleExit(code: code, signaled: signaled, requested: requested) }
        }
        timer = Timer.scheduledTimer(withTimeInterval: 0.7, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.poll() }
        }
        poll()
    }

    var title: String {
        guard isOn else { return "Lychee" }
        if let m = status?.mode, status?.running == true { return "Lychee \u{00B7} \(m)" }
        return "Lychee \u{00B7} on"
    }
    var symbol: String { isOn ? "leaf.fill" : "leaf" }

    var modeLine: String { isOn ? "Mode: \(status?.mode ?? "starting")" : "Off" }
    var reasonLine: String? { status?.reason ?? exitNote }
    var matchedLine: String? { status?.matchedRuns.map { "Matched \($0) past runs" } }
    var logURL: URL? { spec?.logFile }
    var logExists: Bool { logURL.map { FileManager.default.fileExists(atPath: $0.path) } ?? false }

    func poll() {
        guard let spec else { return }
        if let s = LycheeStatus.read(from: spec.statusFile) { status = s }  // keep last good on partial/invalid
        if !isOn, let s = status, s.running, let p = s.pid, p != Int(runner.pid), ForeignProcess.isAlive(p) {
            externalPid = p
        } else { externalPid = nil }
    }

    func start() {
        guard let spec else { exitNote = "Repo not found; set LYCHEE_REPO"; return }
        guard !isOn, !busy else { return }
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
            r.stop()
            DispatchQueue.main.async {
                self.isOn = false; self.busy = false
                self.exitNote = "Stopped"
                self.poll()
            }
        }
    }

    func stopExternal() {
        guard let p = externalPid else { return }
        busy = true
        DispatchQueue.global().async {
            ForeignProcess.terminate(p)
            DispatchQueue.main.async { self.busy = false; self.externalPid = nil; self.poll() }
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
        let r = runner
        DispatchQueue.global().async {
            r.stop()
            DispatchQueue.main.async { NSApplication.shared.terminate(nil) }
        }
    }
}

struct LycheeApp: App {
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
        .disabled(model.busy || model.repo == nil)
        Divider()
        Text(model.modeLine)
        if let r = model.reasonLine { Text(r) }
        if let m = model.matchedLine { Text(m) }
        if model.repo == nil { Text("Repo not found: set LYCHEE_REPO") }
        if let p = model.externalPid {
            Divider()
            Button("Stop external Lychee (pid \(p))") { model.stopExternal() }
        }
        Divider()
        Button("Open log") { if let u = model.logURL { NSWorkspace.shared.open(u) } }
            .disabled(!model.logExists)
        Button("Quit") { model.quit() }
            .keyboardShortcut("q")
    }
}
