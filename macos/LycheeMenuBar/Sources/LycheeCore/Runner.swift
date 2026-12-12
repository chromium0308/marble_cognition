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
        let logFd = open(spec.logFile.path, O_WRONLY | O_CREAT | O_APPEND, 0o644)
        let header = "\n--- LycheeMenuBar start \(Date()) : \(spec.executable) \(spec.arguments.joined(separator: " "))\n"
        if logFd >= 0 { _ = header.withCString { write(logFd, $0, strlen($0)) } }

        var fa: posix_spawn_file_actions_t? = nil
        posix_spawn_file_actions_init(&fa)
        defer { posix_spawn_file_actions_destroy(&fa) }
        posix_spawn_file_actions_addopen(&fa, 0, "/dev/null", O_RDONLY, 0)
        if logFd >= 0 {
            posix_spawn_file_actions_adddup2(&fa, logFd, 1)
            posix_spawn_file_actions_adddup2(&fa, logFd, 2)
        }
        posix_spawn_file_actions_addchdir_np(&fa, spec.cwd.path)
        var attr: posix_spawnattr_t? = nil
        posix_spawnattr_init(&attr)
        defer { posix_spawnattr_destroy(&attr) }
        posix_spawnattr_setflags(&attr, Int16(POSIX_SPAWN_SETPGROUP))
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

public enum ForeignProcess {
    public static func isAlive(_ pid: Int) -> Bool {
        pid > 1 && (kill(pid_t(pid), 0) == 0 || errno == EPERM)
    }

    /// Only treat a pid as ours to stop if its command line mentions lychee.
    public static func isLychee(_ pid: Int) -> Bool {
        guard isAlive(pid) else { return false }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/ps")
        p.arguments = ["-o", "command=", "-p", String(pid)]
        let pipe = Pipe(); p.standardOutput = pipe; p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { return false }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return (String(data: data, encoding: .utf8) ?? "").lowercased().contains("lychee")
    }

    public static func terminate(_ pid: Int, timeout: TimeInterval = 3) {
        guard isLychee(pid) else { return }
        let p = pid_t(pid)
        let useGroup = getpgid(p) == p && p != getpgrp()
        func send(_ s: Int32) { if useGroup { killpg(p, s) } else { kill(p, s) } }
        send(SIGTERM)
        let deadline = Date().addingTimeInterval(timeout)
        while isAlive(pid) && Date() < deadline { usleep(50_000) }
        if isAlive(pid) { send(SIGKILL) }
    }
}
