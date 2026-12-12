import Foundation
import Darwin

/// SIGTERM / SIGINT handling: stop the runtime (off the main thread), then run `done` (default: exit(0)).
public enum SignalShutdown {
    nonisolated(unsafe) private static var sources: [DispatchSourceSignal] = []

    public static func install(runner: LycheeRunner, done: @escaping @Sendable () -> Void = { exit(0) }) {
        for sig in [SIGTERM, SIGINT] {
            signal(sig, SIG_IGN)  // the dispatch source takes over delivery
            let src = DispatchSource.makeSignalSource(signal: sig, queue: .main)
            src.setEventHandler {
                DispatchQueue.global().async { runner.stop(); done() }
            }
            src.resume()
            sources.append(src)
        }
    }
}
