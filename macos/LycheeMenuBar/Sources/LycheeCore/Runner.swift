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

    /// True while any process is left in the runtime's process group (e.g. stragglers after the leader died).
    public var groupAlive: Bool { cond.lock(); defer { cond.unlock() }; return pid > 0 && killpg(pid, 0) == 0 }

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
        if exited && !(pid > 0 && killpg(pid, 0) == 0) { cond.unlock(); return true }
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

/// Stable identity of a process: pid plus its start time, so a recycled pid is never mistaken for the original.
public struct ProcessIdentity: Equatable, Sendable {
    public var pid: Int
    public var startSec: Int64
    public var startUsec: Int64
    public init(pid: Int, startSec: Int64, startUsec: Int64) { self.pid = pid; self.startSec = startSec; self.startUsec = startUsec }
}

/// An already-running runtime that this app did not start (e.g. a previous app instance that died).
/// Everything here is deliberately strict in the kill direction: a wrong match means killing somebody's editor or
/// shell job. Blocking On is the safe direction, so it only needs a live process that matches argv + path + pid.
public enum ForeignProcess {
    public static let maxStatusAge: TimeInterval = 10
    /// Basenames accepted as "the lychee program": the console script, plus the dev fake used for testing.
    static let programNames: Set<String> = ["lychee", "fake_lychee.sh"]

    public static func isAlive(_ pid: Int) -> Bool {
        pid > 1 && (kill(pid_t(pid), 0) == 0 || errno == EPERM)
    }

    static func isInterpreter(_ path: String) -> Bool {
        let b = (path as NSString).lastPathComponent.lowercased()
        return b.hasPrefix("python") || ["sh", "bash", "zsh"].contains(b)
    }
    static func isLycheeModule(_ m: String) -> Bool { m == "marble_cognition.lychee" || m.hasPrefix("marble_cognition.lychee.") }

    /// Anchored invocation match. The program must sit where the runtime's real argv puts it:
    ///   argv[0] is the lychee script itself (`lychee`, `fake_lychee.sh`), or
    ///   argv[0] is an interpreter (python*, sh, bash, zsh) and argv[1] is the script, or
    ///   `-m marble_cognition.lychee[.*]` at position 1-2 (optionally after one single-dash interpreter flag such as -u).
    /// A `lychee` basename as any later operand (`vim lychee`, `cat .../bin/lychee`) does not count.
    public static func isLycheeInvocation(argv: [String]) -> Bool {
        guard let first = argv.first else { return false }
        if programNames.contains((first as NSString).lastPathComponent) { return true }
        guard isInterpreter(first), argv.count > 1 else { return false }
        if programNames.contains((argv[1] as NSString).lastPathComponent) { return true }
        for m in 1...2 where argv.count > m + 1 && argv[m] == "-m" {
            if m == 2 && !(argv[1].hasPrefix("-") && !argv[1].hasPrefix("--")) { continue }
            return isLycheeModule(argv[m + 1])
        }
        return false
    }

    /// Anchored program match AND an explicit `--status-file`. Substrings do not count:
    /// `vim docs/lychee/CONTRACT.md` and `.../LycheeMenuBar` are not runtimes.
    public static func isLycheeRuntime(argv: [String]) -> Bool {
        isLycheeInvocation(argv: argv) && statusFileArg(argv) != nil
    }

    /// The value the process would use for `--status-file` (the last occurrence wins, like argparse). nil if absent.
    public static func statusFileArg(_ argv: [String]) -> String? {
        var value: String?
        var i = 0
        while i < argv.count {
            let t = argv[i]
            if t == "--status-file" {
                value = i + 1 < argv.count ? argv[i + 1] : nil
                i += 2; continue
            }
            if t.hasPrefix("--status-file=") { value = String(t.dropFirst("--status-file=".count)) }
            i += 1
        }
        return value
    }

    /// realpath, tolerant of a missing leaf (the status file may not exist yet): resolve the deepest existing parent.
    static func canonical(_ path: String) -> String {
        if let r = realpath(path, nil) { defer { free(r) }; return String(cString: r) }
        let ns = path as NSString
        let parent = ns.deletingLastPathComponent
        if parent.isEmpty || parent == path || parent == "/" { return path }
        let base = ns.lastPathComponent
        let cp = canonical(parent)
        return cp == "/" ? "/" + base : cp + "/" + base
    }

    /// True when `arg` (a `--status-file` value from argv) resolves to the same file as `expected`.
    /// Relative values are refused: the process's cwd is unknown here, and our own launches are always absolute.
    public static func pathsMatch(arg: String, expected: String) -> Bool {
        guard arg.hasPrefix("/"), expected.hasPrefix("/") else { return false }
        return canonical((arg as NSString).standardizingPath) == canonical((expected as NSString).standardizingPath)
    }

    /// Matching a process to OUR status file: lychee argv, `--status-file` resolving to `expectedStatusPath`,
    /// and the status file's pid equal to this very process.
    public static func matchesRuntime(argv: [String], expectedStatusPath: String, statusPid: Int?, pid: Int) -> Bool {
        guard let sp = statusPid, sp == pid, isLycheeRuntime(argv: argv),
              let arg = statusFileArg(argv) else { return false }
        return pathsMatch(arg: arg, expected: expectedStatusPath)
    }

    /// Full check before signalling: the argv/path/pid binding above AND the same process incarnation as recorded
    /// (start time unchanged), so a recycled pid can never be signalled.
    public static func isVerified(argv: [String]?, expectedStatusPath: String, statusPid: Int?,
                                  recorded: ProcessIdentity, current: ProcessIdentity?) -> Bool {
        guard let argv, let current, current == recorded else { return false }
        return matchesRuntime(argv: argv, expectedStatusPath: expectedStatusPath, statusPid: statusPid, pid: recorded.pid)
    }

    /// A status file is only trusted to describe a live runtime if it says running and was updated recently.
    /// Required for the kill path only; the On gate does not need it.
    public static func isFreshRuntimeStatus(_ s: LycheeStatus, now: Date = Date()) -> Bool {
        s.running && s.isFresh(now: now, maxAge: maxStatusAge)
    }

    /// Start time of a process (proc_pidinfo PROC_PIDTBSDINFO). nil if the process does not exist.
    public static func identity(of pid: Int) -> ProcessIdentity? {
        guard pid > 1 else { return nil }
        var info = proc_bsdinfo()
        let n = proc_pidinfo(Int32(pid), PROC_PIDTBSDINFO, 0, &info, Int32(MemoryLayout<proc_bsdinfo>.size))
        guard n == Int32(MemoryLayout<proc_bsdinfo>.size), Int(info.pbi_pid) == pid else { return nil }
        return ProcessIdentity(pid: pid, startSec: Int64(info.pbi_start_tvsec), startUsec: Int64(info.pbi_start_tvusec))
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

    /// A live process that is bound to our status file (argv + exact path + status pid). Staleness is irrelevant here:
    /// this gates On, and a wrong block is only an inconvenience. Returns its identity for later kill-time rechecks.
    public static func findExternal(status: LycheeStatus, statusFile: URL, ownPid: Int) -> ProcessIdentity? {
        guard let p = status.pid, p > 1, p != Int(getpid()), p != ownPid, isAlive(p),
              let id = identity(of: p),
              isVerified(argv: argv(of: p), expectedStatusPath: statusFile.path, statusPid: p, recorded: id, current: id)
        else { return nil }
        return id
    }

    /// SIGTERM the recorded process itself (never its process group: it may be a shell job's leader). Requires a fresh
    /// running status naming this pid, and re-verifies identity + argv + path immediately before each signal. SIGKILL
    /// only after `timeout`, and only after re-reading the status file and re-verifying ownership.
    /// Ownership re-check used before each signal: the status file still names this pid, and identity (start time),
    /// argv and exact status path still match. Deliberately not a freshness check: a hung runtime stops updating.
    static func ownershipHolds(_ rec: ProcessIdentity, statusFile: URL) -> Bool {
        guard let s = LycheeStatus.read(from: statusFile), s.pid == rec.pid else { return false }
        return isVerified(argv: argv(of: rec.pid), expectedStatusPath: statusFile.path, statusPid: s.pid,
                          recorded: rec, current: identity(of: rec.pid))
    }

    @discardableResult
    public static func terminate(_ rec: ProcessIdentity, statusFile: URL, timeout: TimeInterval = 3,
                                 beforeEscalation: (() -> Void)? = nil) -> Bool {
        guard let s = LycheeStatus.read(from: statusFile), s.pid == rec.pid, isFreshRuntimeStatus(s),
              ownershipHolds(rec, statusFile: statusFile) else { return false }
        kill(pid_t(rec.pid), SIGTERM)
        let deadline = Date().addingTimeInterval(timeout)
        while identity(of: rec.pid) == rec && isAlive(rec.pid) && Date() < deadline { usleep(50_000) }
        beforeEscalation?()
        // Re-read the status file and re-verify ownership: if anything changed while we waited, do not SIGKILL.
        if ownershipHolds(rec, statusFile: statusFile) { kill(pid_t(rec.pid), SIGKILL) }
        return true
    }
}
