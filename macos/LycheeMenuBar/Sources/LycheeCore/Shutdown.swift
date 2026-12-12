import Foundation
import Darwin

/// Lets exactly one caller through, however many times it is asked (thread-safe).
public final class FireOnce: @unchecked Sendable {
    private let lock = NSLock()
    private var fired = false
    public init() {}
    /// true for the first call only.
    public func claim() -> Bool { lock.lock(); defer { lock.unlock() }; if fired { return false }; fired = true; return true }
}

/// SIGTERM / SIGINT handling: stop the runtime (off the main thread), then run `done` (default: exit(0)).
public enum SignalShutdown {
    nonisolated(unsafe) private static var sources: [DispatchSourceSignal] = []

    public static func install(runner: LycheeRunner, done: @escaping @Sendable () -> Void = { exit(0) }) {
        let once = FireOnce()  // one shutdown per process: later signals must not start a second stop()+exit()
        for sig in [SIGTERM, SIGINT] {
            signal(sig, SIG_IGN)  // the dispatch source takes over delivery
            let src = DispatchSource.makeSignalSource(signal: sig, queue: .main)
            src.setEventHandler {
                guard once.claim() else { return }
                DispatchQueue.global().async { runner.stop(); done() }
            }
            src.resume()
            sources.append(src)
        }
    }
}
