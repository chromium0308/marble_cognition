import XCTest
@testable import LycheeCore

final class CoreTests: XCTestCase {
    func testParseFull() throws {
        let j = #"{"running": true, "pid": 123, "mode": "Offer", "reason": "Quiet: typed 0.8 s ago", "matched_runs": 5, "updated": "2026-12-12T03:04:05Z"}"#
        let s = try XCTUnwrap(LycheeStatus.parse(Data(j.utf8)))
        XCTAssertTrue(s.running); XCTAssertEqual(s.pid, 123); XCTAssertEqual(s.mode, "offer")
        XCTAssertEqual(s.matchedRuns, 5); XCTAssertEqual(s.reason, "Quiet: typed 0.8 s ago")
    }
    func testParseTolerant() {
        XCTAssertNil(LycheeStatus.parse(Data()))
        XCTAssertNil(LycheeStatus.parse(Data(#"{"running": tr"#.utf8)))
        XCTAssertNil(LycheeStatus.parse(Data("[1,2]".utf8)))
        let s = LycheeStatus.parse(Data(#"{"mode":"silent"}"#.utf8))
        XCTAssertEqual(s?.running, false); XCTAssertNil(s?.pid); XCTAssertNil(s?.matchedRuns)
    }
    func testRepoEnvOverride() {
        let r = RepoDiscovery.findRepoRoot(env: ["LYCHEE_REPO": "/tmp/x"], startPoints: [])
        XCTAssertEqual(r?.path, "/tmp/x")
    }
    func testRepoWalkUp() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("lychee-\(UUID().uuidString)")
        let deep = root.appendingPathComponent("a/b/c")
        try FileManager.default.createDirectory(at: deep, withIntermediateDirectories: true)
        try "[project]\nname = \"marble-cognition\"\n".write(to: root.appendingPathComponent("pyproject.toml"), atomically: true, encoding: .utf8)
        defer { try? FileManager.default.removeItem(at: root) }
        let r = RepoDiscovery.findRepoRoot(env: [:], startPoints: [deep])
        XCTAssertEqual(r?.resolvingSymlinksInPath().path, root.resolvingSymlinksInPath().path)
        try "name = \"other\"".write(to: root.appendingPathComponent("pyproject.toml"), atomically: true, encoding: .utf8)
        XCTAssertNil(RepoDiscovery.findRepoRoot(env: [:], startPoints: [deep]))
    }
    func testDefaultCommand() {
        let s = CommandBuilder.build(repo: URL(fileURLWithPath: "/r"), env: ["PATH": "/usr/bin"])
        XCTAssertEqual(s.executable, "/usr/bin/env")
        XCTAssertEqual(s.arguments, ["uv", "run", "lychee", "--status-file", "/r/out/lychee/status.json"])
        XCTAssertEqual(s.cwd.path, "/r")
        XCTAssertEqual(s.logFile.path, "/r/out/lychee/lychee.log")
        let path = s.environment["PATH"] ?? ""
        XCTAssertTrue(path.hasPrefix("/opt/homebrew/bin:/usr/local/bin:"))
        XCTAssertTrue(path.contains("/.local/bin")); XCTAssertTrue(path.contains("/.cargo/bin"))
    }
    func testCmdOverride() {
        let s = CommandBuilder.build(repo: URL(fileURLWithPath: "/r"), env: ["LYCHEE_CMD": "bash /x/fake.sh"])
        XCTAssertEqual(s.executable, "/bin/sh")
        XCTAssertEqual(s.arguments, ["-c", "exec bash /x/fake.sh --status-file '/r/out/lychee/status.json'"])
    }
    func testRunnerStopAndExitDetection() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("lychee-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: dir) }
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        var got: (Int32, Bool, Bool)?
        let r = LycheeRunner()
        let exp = expectation(description: "exit")
        r.onExit = { c, s, q in got = (c, s, q); exp.fulfill() }
        try r.start(CommandBuilder.build(repo: dir, env: ["LYCHEE_CMD": "sleep 30 #"]))
        XCTAssertTrue(r.isRunning)
        r.stop()
        wait(for: [exp], timeout: 5)
        XCTAssertFalse(r.isRunning); XCTAssertEqual(got?.2, true)
        // a runtime that exits by itself reports its code and is not "requested"
        let r2 = LycheeRunner(); let exp2 = expectation(description: "exit2")
        r2.onExit = { c, s, q in got = (c, s, q); exp2.fulfill() }
        try r2.start(CommandBuilder.build(repo: dir, env: ["LYCHEE_CMD": "sh -c 'exit 7' #"]))
        wait(for: [exp2], timeout: 5)
        XCTAssertEqual(got?.0, 7); XCTAssertEqual(got?.1, false); XCTAssertEqual(got?.2, false)
    }

    // MARK: external-runtime matcher (ForeignProcess)
    func testMatcherAcceptsRealRuntimes() {
        XCTAssertTrue(ForeignProcess.isLycheeRuntime(argv: ["uv", "run", "lychee", "--status-file", "x"]))
        XCTAssertTrue(ForeignProcess.isLycheeRuntime(argv: ["python", "-m", "marble_cognition.lychee.app", "--status-file", "x"]))
        XCTAssertTrue(ForeignProcess.isLycheeRuntime(argv: ["python", "-m", "marble_cognition.lychee", "--status-file=/o/status.json"]))
        XCTAssertTrue(ForeignProcess.isLycheeRuntime(argv: ["/r/.venv/bin/python3", "/r/.venv/bin/lychee", "--headless", "--status-file", "/o/s.json"]))
        XCTAssertTrue(ForeignProcess.isLycheeRuntime(argv: ["/bin/bash", "/r/scripts/fake_lychee.sh", "--status-file", "/o/s.json"]))
    }
    func testMatcherRejectsLookalikes() {
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["vim", "docs/lychee/CONTRACT.md"]))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["pytest", "tests/test_lychee_x.py"]))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["/x/macos/LycheeMenuBar/.build/release/LycheeMenuBar"]))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["/Applications/LycheeMenuBar.app/Contents/MacOS/LycheeMenuBar"]))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["uv", "run", "lychee"]))                       // no --status-file
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["tail", "-f", "out/lychee/lychee.log"]))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["cat", "--status-file", "x"]))                  // no lychee token
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["python", "-m", "marble_cognition.other", "--status-file", "x"]))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["python", "-c", "marble_cognition.lychee.app", "--status-file", "x"])) // not -m
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["cat", "--status-file", "/r/lychee"]))           // lychee only as a value
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: []))
    }
    func testProcArgs2ParsingAndLiveArgv() throws {
        var b: [UInt8] = [3, 0, 0, 0]
        b += Array("/usr/bin/env".utf8) + [0, 0, 0]
        b += Array("uv".utf8) + [0] + Array("run lychee".utf8) + [0] + Array("--status-file".utf8) + [0]
        b += Array("HOME=/x".utf8) + [0]
        XCTAssertEqual(ForeignProcess.parseProcArgs2(b), ["uv", "run lychee", "--status-file"])
        XCTAssertNil(ForeignProcess.parseProcArgs2([5, 0, 0, 0, 0]))
        // our own argv read through sysctl matches what the process was started with
        let live = try XCTUnwrap(ForeignProcess.argv(of: Int(getpid())))
        XCTAssertEqual(live.count, CommandLine.arguments.count)
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: live))
        XCTAssertFalse(ForeignProcess.isLychee(Int(getpid())))  // never matches ourselves
        XCTAssertFalse(ForeignProcess.isLychee(0)); XCTAssertFalse(ForeignProcess.isLychee(1))
    }
    func testLiveProcessMatching() throws {
        // a real child whose argv carries `lychee` and `--status-file` is matched; plain sleep is not
        let good = Process(); good.executableURL = URL(fileURLWithPath: "/bin/sh")
        good.arguments = ["-c", "sleep 20; true", "lychee", "--status-file", "x"]
        let bad = Process(); bad.executableURL = URL(fileURLWithPath: "/bin/sleep"); bad.arguments = ["20"]
        try good.run(); try bad.run()
        defer { good.terminate(); bad.terminate() }
        usleep(200_000)
        XCTAssertTrue(ForeignProcess.isLychee(Int(good.processIdentifier)))
        XCTAssertFalse(ForeignProcess.isLychee(Int(bad.processIdentifier)))
        ForeignProcess.terminate(Int(bad.processIdentifier), timeout: 0.2)   // refuses: still alive
        XCTAssertTrue(bad.isRunning)
        ForeignProcess.terminate(Int(good.processIdentifier))                // matched: stopped
        good.waitUntilExit()
        XCTAssertFalse(good.isRunning)
    }

    // MARK: status freshness
    func testFreshness() throws {
        let now = ISO8601DateFormatter().date(from: "2026-12-12T10:00:30Z")!
        func st(_ u: String?, running: Bool = true) -> LycheeStatus { LycheeStatus(running: running, pid: 5, updated: u) }
        XCTAssertTrue(st("2026-12-12T10:00:25Z").isFresh(now: now))
        XCTAssertTrue(st("2026-12-12T10:00:21Z").isFresh(now: now))           // 9 s
        XCTAssertFalse(st("2026-12-12T10:00:20Z").isFresh(now: now))          // exactly 10 s: stale
        XCTAssertFalse(st("2026-12-12T09:00:30Z").isFresh(now: now))
        XCTAssertTrue(st("2026-12-12T10:00:25.250Z").isFresh(now: now))       // fractional seconds
        XCTAssertTrue(st("2026-12-12T12:00:25+02:00").isFresh(now: now))      // offset
        XCTAssertFalse(st("2026-12-12T11:00:30Z").isFresh(now: now))          // far in the future
        XCTAssertFalse(st(nil).isFresh(now: now))
        XCTAssertFalse(st("yesterday").isFresh(now: now))
        XCTAssertTrue(ForeignProcess.isFreshRuntimeStatus(st("2026-12-12T10:00:25Z"), now: now))
        XCTAssertFalse(ForeignProcess.isFreshRuntimeStatus(st("2026-12-12T10:00:25Z", running: false), now: now))
        XCTAssertFalse(ForeignProcess.isFreshRuntimeStatus(st("2026-12-12T10:00:00Z"), now: now))
    }

    func testParentPidAndFdsPassedToChild() {
        let s = CommandBuilder.build(repo: URL(fileURLWithPath: "/r"), env: [:], parentPid: 4242)
        XCTAssertEqual(s.environment["LYCHEE_PARENT_PID"], "4242")
    }
}
