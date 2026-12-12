import Foundation
import LycheeCore

// Hidden headless flag: starts the runtime (use LYCHEE_CMD for a fake), waits for status, stops, checks running:false.
if CommandLine.arguments.contains("--selftest-start-stop") || CommandLine.arguments.contains("--selftest") {
    exit(SelfTest.startStop())
}
if CommandLine.arguments.contains("--selftest-signal") {
    SelfTest.signalShutdown()
}
LycheeApp.main()
