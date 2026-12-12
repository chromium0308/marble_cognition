import Foundation

/// Headless check of the on/off behaviour: start, wait for status, stop, confirm running:false.
public enum SelfTest {
    public static func startStop(env: [String: String] = ProcessInfo.processInfo.environment) -> Int32 {
        func fail(_ m: String) -> Int32 { print("FAIL: \(m)"); return 1 }
        guard let repo = RepoDiscovery.findRepoRoot(env: env, startPoints: RepoDiscovery.defaultStartPoints()) else {
            return fail("repo root not found (set LYCHEE_REPO)")
        }
        let spec = CommandBuilder.build(repo: repo, env: env)
        print("repo: \(repo.path)\ncommand: \(spec.executable) \(spec.arguments.joined(separator: " "))")
        try? FileManager.default.createDirectory(at: spec.statusFile.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? FileManager.default.removeItem(at: spec.statusFile)
        let runner = LycheeRunner()
        do { try runner.start(spec) } catch { return fail("spawn: \(error)") }
        defer { if runner.isRunning { runner.stop() } }

        var seen: LycheeStatus?
        let deadline = Date().addingTimeInterval(10)
        while Date() < deadline {
            if let s = LycheeStatus.read(from: spec.statusFile), s.running, s.mode != nil { seen = s; break }
            usleep(100_000)
        }
        guard let s = seen else { return fail("no running status within 10 s") }
        print("status while running: mode=\(s.mode ?? "?") pid=\(s.pid.map(String.init) ?? "?") reason=\(s.reason ?? "")")
        guard runner.isRunning else { return fail("runner not running after status") }

        let t0 = Date()
        let graceful = runner.stop()
        print(String(format: "stopped in %.2f s (graceful=%@)", Date().timeIntervalSince(t0), graceful ? "yes" : "no"))
        if runner.isRunning { return fail("still running after stop") }
        if killpg(runner.pid, 0) == 0 { return fail("process group still alive") }
        guard let after = LycheeStatus.read(from: spec.statusFile), after.running == false else {
            return fail("status file does not say running:false after stop")
        }
        print("status after stop: running=false")
        print("PASS")
        return 0
    }
}
