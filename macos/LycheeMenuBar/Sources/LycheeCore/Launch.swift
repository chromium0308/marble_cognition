import Foundation

public enum RepoDiscovery {
    /// LYCHEE_REPO wins; otherwise walk up from each start point looking for a pyproject.toml naming marble-cognition.
    public static func findRepoRoot(env: [String: String], startPoints: [URL]) -> URL? {
        if let r = env["LYCHEE_REPO"], !r.isEmpty {
            return URL(fileURLWithPath: (r as NSString).expandingTildeInPath).standardizedFileURL
        }
        let fm = FileManager.default
        for start in startPoints {
            var dir = start.standardizedFileURL
            var isDir: ObjCBool = false
            if fm.fileExists(atPath: dir.path, isDirectory: &isDir), !isDir.boolValue {
                dir = dir.deletingLastPathComponent()
            }
            while true {
                let py = dir.appendingPathComponent("pyproject.toml")
                if let s = try? String(contentsOf: py, encoding: .utf8), s.contains("marble-cognition") {
                    return dir
                }
                // NSString keeps "/" fixed; URL.deletingLastPathComponent() on "/" yields "/.." forever.
                let parentPath = (dir.path as NSString).deletingLastPathComponent
                if parentPath.isEmpty || parentPath == dir.path { break }
                dir = URL(fileURLWithPath: parentPath, isDirectory: true)
            }
        }
        return nil
    }

    public static func defaultStartPoints() -> [URL] {
        var pts: [URL] = []
        if let e = Bundle.main.executableURL { pts.append(e.resolvingSymlinksInPath()) }
        pts.append(URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath())
        pts.append(URL(fileURLWithPath: FileManager.default.currentDirectoryPath))
        return pts
    }
}

public struct LaunchSpec: Equatable, Sendable {
    public var executable: String
    public var arguments: [String]
    public var environment: [String: String]
    public var cwd: URL
    public var logFile: URL
    public var statusFile: URL
}

public enum CommandBuilder {
    public static let extraPath = ["/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin", "~/.cargo/bin"]

    /// Directory for status.json and lychee.log (override with LYCHEE_OUT_DIR, mainly for tests).
    public static func outDir(repo: URL, env: [String: String]) -> URL {
        if let o = env["LYCHEE_OUT_DIR"], !o.isEmpty { return URL(fileURLWithPath: o) }
        return repo.appendingPathComponent("out/lychee")
    }

    public static func augmentedPath(env: [String: String], home: String = NSHomeDirectory()) -> String {
        let extra = extraPath.map { $0.hasPrefix("~") ? home + $0.dropFirst() : $0 }
        let base = (env["PATH"] ?? "").split(separator: ":").map(String.init)
        var seen = Set<String>(); var out: [String] = []
        for p in extra + base + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"] where !p.isEmpty && seen.insert(p).inserted {
            out.append(p)
        }
        return out.joined(separator: ":")
    }

    static func shQuote(_ s: String) -> String { "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'" }

    /// Default: /usr/bin/env uv run lychee --status-file <repo>/out/lychee/status.json
    /// With LYCHEE_CMD: /bin/sh -c "exec $LYCHEE_CMD --status-file <path>" (exec keeps the pid).
    public static func build(repo: URL, env: [String: String],
                             parentPid: Int32 = ProcessInfo.processInfo.processIdentifier) -> LaunchSpec {
        let out = outDir(repo: repo, env: env)
        let status = out.appendingPathComponent("status.json")
        var childEnv = env
        childEnv["PATH"] = augmentedPath(env: env)
        childEnv["LYCHEE_STATUS_FILE"] = status.path
        childEnv["LYCHEE_PARENT_PID"] = String(parentPid)  // the runtime may exit when this process disappears
        let exe: String, args: [String]
        if let cmd = env["LYCHEE_CMD"], !cmd.trimmingCharacters(in: .whitespaces).isEmpty {
            exe = "/bin/sh"
            args = ["-c", "exec \(cmd) --status-file \(shQuote(status.path))"]
        } else {
            exe = "/usr/bin/env"
            args = ["uv", "run", "lychee", "--status-file", status.path]
        }
        return LaunchSpec(executable: exe, arguments: args, environment: childEnv, cwd: repo,
                          logFile: out.appendingPathComponent("lychee.log"), statusFile: status)
    }
}
