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
}
