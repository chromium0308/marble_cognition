import Foundation
import Darwin

public enum RunnerError: Error { case spawnFailed(Int32) }

/// Owns the runtime child process: its own process group, SIGTERM then SIGKILL, exit detection.
public final class LycheeRunner: @unchecked Sendable {
    public private(set) var pid: pid_t = 0
    private let cond = NSCondition()
    private var exited = true
    private var stopRequested = false
    /// (exit code or signal number, killedBySignal, wasRequestedByUs). Called on a background thread.
    public var onExit: ((Int32, Bool, Bool) -> Void)?

    public init() {}

    public var isRunning: Bool { cond.lock(); defer { cond.unlock() }; return !exited }

    public func start(_ spec: LaunchSpec) throws {
        cond.lock()
        if !exited { cond.unlock(); return }
        cond.unlock()
        try? FileManager.default.createDirectory(at: spec.logFile.deletingLastPathComponent(), withIntermediateDirectories: true)
        let logFd = open(spec.logFile.path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0o644)
        let header = "\n--- LycheeMenuBar start \(Date()) : \(spec.executable) \(spec.arguments.joined(separator: " "))\n"
        if logFd >= 0 { _ = header.withCString { write(logFd, $0, strlen($0)) } }

        var fa: posix_spawn_file_actions_t? = nil
        posix_spawn_file_actions_init(&fa)
        defer { posix_spawn_file_actions_destroy(&fa) }
        // POSIX_SPAWN_CLOEXEC_DEFAULT below closes every inherited fd, so 0/1/2 are given explicitly.
        posix_spawn_file_actions_addopen(&fa, 0, "/dev/null", O_RDONLY, 0)
        if logFd >= 0 {
            posix_spawn_file_actions_adddup2(&fa, logFd, 1)
            posix_spawn_file_actions_adddup2(&fa, logFd, 2)
        } else {
            posix_spawn_file_actions_addopen(&fa, 1, "/dev/null", O_WRONLY, 0)
            posix_spawn_file_actions_addopen(&fa, 2, "/dev/null", O_WRONLY, 0)
        }
        posix_spawn_file_actions_addchdir_np(&fa, spec.cwd.path)
        var attr: posix_spawnattr_t? = nil
        posix_spawnattr_init(&attr)
        defer { posix_spawnattr_destroy(&attr) }
        posix_spawnattr_setflags(&attr, Int16(POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_CLOEXEC_DEFAULT))
        posix_spawnattr_setpgroup(&attr, 0)

        let argv: [UnsafeMutablePointer<CChar>?] = ([spec.executable] + spec.arguments).map { strdup($0) } + [nil]
        let envp: [UnsafeMutablePointer<CChar>?] = spec.environment.map { strdup("\($0.key)=\($0.value)") } + [nil]
        defer { argv.forEach { free($0) }; envp.forEach { free($0) } }

        var child: pid_t = 0
        let rc = posix_spawn(&child, spec.executable, &fa, &attr, argv, envp)
        if logFd >= 0 { close(logFd) }
        guard rc == 0 else { throw RunnerError.spawnFailed(rc) }

        cond.lock(); pid = child; exited = false; stopRequested = false; cond.unlock()
        Thread.detachNewThread { [weak self] in
            var st: Int32 = 0
            while waitpid(child, &st, 0) < 0 && errno == EINTR {}
            let signaled = (st & 0x7f) != 0
            let code: Int32 = signaled ? (st & 0x7f) : ((st >> 8) & 0xff)
            guard let self = self else { return }
            self.cond.lock()
            self.exited = true
            let requested = self.stopRequested
            self.cond.broadcast(); self.cond.unlock()
            self.onExit?(code, signaled, requested)
        }
    }

    /// SIGTERM the process group, wait up to `timeout`, then SIGKILL. Returns true if it ended gracefully.
    @discardableResult
    public func stop(timeout: TimeInterval = 3) -> Bool {
        cond.lock()
        if exited { cond.unlock(); return true }
        stopRequested = true
        let g = pid
        cond.unlock()
        killpg(g, SIGTERM)
        let deadline = Date().addingTimeInterval(timeout)
        cond.lock()
        while !exited && cond.wait(until: deadline) {}
        var graceful = exited
        cond.unlock()
        // leader gone: give stragglers in the group until the deadline, then SIGKILL the group
        while killpg(g, 0) == 0 && Date() < deadline { usleep(50_000) }
        if !graceful || killpg(g, 0) == 0 {
            graceful = false
            killpg(g, SIGKILL)
            cond.lock()
            let d2 = Date().addingTimeInterval(2)
            while !exited && cond.wait(until: d2) {}
            cond.unlock()
        }
        return graceful
    }
}

/// An already-running runtime that this app did not start (e.g. a previous app instance that died).
/// Everything here is deliberately strict: a wrong match means killing somebody's editor or shell job.
public enum ForeignProcess {
    public static let maxStatusAge: TimeInterval = 10
    /// Basenames accepted as "the lychee program": the console script, plus the dev fake used for testing.
    static let programNames: Set<String> = ["lychee", "fake_lychee.sh"]

    public static func isAlive(_ pid: Int) -> Bool {
        pid > 1 && (kill(pid_t(pid), 0) == 0 || errno == EPERM)
    }

    /// argv tokens must contain the lychee console script (or `-m marble_cognition.lychee[...]`) AND `--status-file`.
    /// Substrings do not count: `vim docs/lychee/CONTRACT.md` and `.../LycheeMenuBar` are not runtimes.
    public static func isLycheeRuntime(argv: [String]) -> Bool {
        var hasStatusFile = false, hasProgram = false
        var skipNext = false
        for (i, tok) in argv.enumerated() {
            if skipNext { skipNext = false; continue }  // the value of --status-file is a path, not a program
            if tok == "--status-file" { hasStatusFile = true; skipNext = true; continue }
            if tok.hasPrefix("--status-file=") { hasStatusFile = true; continue }
            if programNames.contains((tok as NSString).lastPathComponent) { hasProgram = true; continue }
            if i > 0, argv[i - 1] == "-m", tok == "marble_cognition.lychee" || tok.hasPrefix("marble_cognition.lychee.") {
                hasProgram = true
            }
        }
        return hasStatusFile && hasProgram
    }

    /// A status file is only trusted to describe a live runtime if it says running and was updated recently.
    public static func isFreshRuntimeStatus(_ s: LycheeStatus, now: Date = Date()) -> Bool {
        s.running && s.isFresh(now: now, maxAge: maxStatusAge)
    }

    /// Exact argv of a process via sysctl KERN_PROCARGS2 (same-user processes only). nil if unreadable.
    public static func argv(of pid: Int) -> [String]? {
        var mib: [Int32] = [CTL_KERN, KERN_PROCARGS2, Int32(pid)]
        var size = 0
        guard sysctl(&mib, 3, nil, &size, nil, 0) == 0, size > 4 else { return nil }
        var buf = [UInt8](repeating: 0, count: size)
        guard sysctl(&mib, 3, &buf, &size, nil, 0) == 0 else { return nil }
        return parseProcArgs2(Array(buf[0..<size]))
    }

    /// KERN_PROCARGS2 layout: int32 argc, exec path, NUL padding, argc NUL-terminated argv strings, then environ.
    static func parseProcArgs2(_ b: [UInt8]) -> [String]? {
        guard b.count > 4 else { return nil }
        let argc = Int(b[0]) | Int(b[1]) << 8 | Int(b[2]) << 16 | Int(b[3]) << 24  // host is little-endian
        var i = 4
        while i < b.count, b[i] != 0 { i += 1 }  // exec path
        while i < b.count, b[i] == 0 { i += 1 }  // padding
        var out: [String] = []
        while out.count < argc, i < b.count {
            let start = i
            while i < b.count, b[i] != 0 { i += 1 }
            out.append(String(decoding: b[start..<i], as: UTF8.self))
            i += 1
        }
        return out.count == argc ? out : nil
    }

    public static func isLychee(_ pid: Int) -> Bool {
        guard isAlive(pid), pid_t(pid) != getpid(), let a = argv(of: pid) else { return false }
        return isLycheeRuntime(argv: a)
    }

    /// SIGTERM the matched process itself (never its process group: it may be a shell job's leader), then SIGKILL
    /// after `timeout` if it is still the same lychee process.
    public static func terminate(_ pid: Int, timeout: TimeInterval = 3) {
        guard isLychee(pid) else { return }
        let p = pid_t(pid)
        kill(p, SIGTERM)
        let deadline = Date().addingTimeInterval(timeout)
        while isAlive(pid) && Date() < deadline { usleep(50_000) }
        if isLychee(pid) { kill(p, SIGKILL) }
    }
}
