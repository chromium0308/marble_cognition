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

    /// Starts the runtime, then delivers SIGTERM to ourselves: the installed handler must stop the runtime
    /// (group gone, status running:false) before the process exits. Exit code is decided in the handler's completion.
    public static func signalShutdown(env: [String: String] = ProcessInfo.processInfo.environment) -> Never {
        @Sendable func fail(_ m: String) -> Never { print("FAIL: \(m)"); exit(1) }
        guard let repo = RepoDiscovery.findRepoRoot(env: env, startPoints: RepoDiscovery.defaultStartPoints()) else {
            fail("repo root not found (set LYCHEE_REPO)")
        }
        let spec = CommandBuilder.build(repo: repo, env: env)
        try? FileManager.default.createDirectory(at: spec.statusFile.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? FileManager.default.removeItem(at: spec.statusFile)
        let runner = LycheeRunner()
        do { try runner.start(spec) } catch { fail("spawn: \(error)") }
        var up = false
        for _ in 0..<100 {
            if let s = LycheeStatus.read(from: spec.statusFile), s.running { up = true; break }
            usleep(100_000)
        }
        guard up else { runner.stop(); fail("no running status within 10 s") }
        let pgid = runner.pid
        SignalShutdown.install(runner: runner) {
            if killpg(pgid, 0) == 0 { fail("process group still alive after SIGTERM to the app") }
            guard let after = LycheeStatus.read(from: spec.statusFile), after.running == false else {
                fail("status file does not say running:false")
            }
            print("PASS (SIGTERM to the app stopped the runtime)")
            exit(0)
        }
        print("runtime up (pgid \(pgid)); sending SIGTERM to self")
        DispatchQueue.main.async { kill(getpid(), SIGTERM) }
        dispatchMain()
    }
}
