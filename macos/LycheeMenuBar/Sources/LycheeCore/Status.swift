import Foundation

/// Contents of out/lychee/status.json (docs/lychee/CONTRACT.md section 4).
public struct LycheeStatus: Equatable {
    public var running: Bool
    public var pid: Int?
    public var mode: String?
    public var reason: String?
    public var matchedRuns: Int?
    public var updated: String?

    public init(running: Bool, pid: Int? = nil, mode: String? = nil, reason: String? = nil,
                matchedRuns: Int? = nil, updated: String? = nil) {
        self.running = running; self.pid = pid; self.mode = mode; self.reason = reason
        self.matchedRuns = matchedRuns; self.updated = updated
    }

    /// Tolerant parse: returns nil for empty, partial or invalid JSON (caller keeps the last good status).
    public static func parse(_ data: Data) -> LycheeStatus? {
        guard !data.isEmpty,
              let obj = try? JSONSerialization.jsonObject(with: data),
              let d = obj as? [String: Any] else { return nil }
        func int(_ v: Any?) -> Int? {
            if let n = v as? NSNumber { return n.intValue }
            if let s = v as? String { return Int(s) }
            return nil
        }
        let running = (d["running"] as? Bool) ?? false
        let mode = (d["mode"] as? String)?.lowercased()
        return LycheeStatus(running: running, pid: int(d["pid"]), mode: mode,
                            reason: d["reason"] as? String, matchedRuns: int(d["matched_runs"]),
                            updated: d["updated"] as? String)
    }

    /// Parses `updated` (ISO 8601, with or without fractional seconds / offset). nil if absent or malformed.
    public var updatedDate: Date? {
        guard let u = updated else { return nil }
        let plain = ISO8601DateFormatter()
        plain.formatOptions = [.withInternetDateTime]
        if let d = plain.date(from: u) { return d }
        let frac = ISO8601DateFormatter()
        frac.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return frac.date(from: u)
    }

    /// True when `updated` parses and is less than `maxAge` seconds old (small clock skew into the future is tolerated).
    public func isFresh(now: Date = Date(), maxAge: TimeInterval = 10) -> Bool {
        guard let d = updatedDate else { return false }
        let age = now.timeIntervalSince(d)
        return age < maxAge && age > -maxAge
    }

    public static func read(from url: URL) -> LycheeStatus? {
        guard let data = try? Data(contentsOf: url) else { return nil }
        return parse(data)
    }
}
