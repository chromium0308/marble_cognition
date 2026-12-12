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
        XCTAssertTrue(ForeignProcess.isLycheeRuntime(argv: ["/r/.venv/bin/lychee", "--headless", "--status-file", "x"]))
        XCTAssertTrue(ForeignProcess.isLycheeRuntime(argv: ["python", "-u", "-m", "marble_cognition.lychee.app", "--status-file", "x"]))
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
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["/r/.venv/bin/lychee"]))                       // no --status-file
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["tail", "-f", "out/lychee/lychee.log"]))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["cat", "--status-file", "x"]))                  // no lychee token
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["python", "-m", "marble_cognition.other", "--status-file", "x"]))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["python", "-c", "marble_cognition.lychee.app", "--status-file", "x"])) // not -m
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["cat", "--status-file", "/r/lychee"]))           // lychee only as a value
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: []))
    }
    func testMatcherIsAnchoredToInvocationPosition() {
        let sf = ["--status-file", "/o/s.json"]
        // a lychee basename as a later operand is not the runtime
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["vim", "lychee"] + sf))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["cat", "/r/.venv/bin/lychee"] + sf))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["uv", "run", "lychee"] + sf))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["vim", "fake_lychee.sh"] + sf))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["python", "other.py", "lychee"] + sf))      // script is not argv[1]
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["python", "-c", "x", "-m", "marble_cognition.lychee"] + sf))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["python", "other.py", "-m", "marble_cognition.lychee"] + sf))
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["cat", "-m", "marble_cognition.lychee"] + sf)) // not an interpreter
        XCTAssertFalse(ForeignProcess.isLycheeRuntime(argv: ["python", "-m", "marble_cognition.lycheex"] + sf))
        // anchored positions that are accepted
        XCTAssertTrue(ForeignProcess.isLycheeInvocation(argv: ["lychee"]))
        XCTAssertTrue(ForeignProcess.isLycheeInvocation(argv: ["/usr/bin/python3", "/r/.venv/bin/lychee"]))
        XCTAssertTrue(ForeignProcess.isLycheeInvocation(argv: ["zsh", "/r/scripts/fake_lychee.sh"]))
        XCTAssertTrue(ForeignProcess.isLycheeInvocation(argv: ["python3.12", "-m", "marble_cognition.lychee"]))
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
        let me = LycheeStatus(running: true, pid: Int(getpid()), updated: nil)
        XCTAssertNil(ForeignProcess.findExternal(status: me, statusFile: URL(fileURLWithPath: "/x/status.json"), ownPid: 0))  // never ourselves
        XCTAssertNil(ForeignProcess.findExternal(status: LycheeStatus(running: true, pid: 1), statusFile: URL(fileURLWithPath: "/x"), ownPid: 0))
    }
    // MARK: path + pid + identity binding (pure functions)
    func testStatusFileArgExtraction() {
        XCTAssertEqual(ForeignProcess.statusFileArg(["lychee", "--status-file", "/a/s.json"]), "/a/s.json")
        XCTAssertEqual(ForeignProcess.statusFileArg(["lychee", "--status-file=/a/s.json"]), "/a/s.json")
        XCTAssertEqual(ForeignProcess.statusFileArg(["lychee", "--status-file", "/a", "--status-file", "/b"]), "/b")  // last wins
        XCTAssertNil(ForeignProcess.statusFileArg(["lychee", "--status-file"]))
        XCTAssertNil(ForeignProcess.statusFileArg(["lychee"]))
    }
    func testPathsMatchResolvesSymlinksAndDots() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("lychee-\(UUID().uuidString)")
        let real = root.appendingPathComponent("real/out"), link = root.appendingPathComponent("link")
        try FileManager.default.createDirectory(at: real, withIntermediateDirectories: true)
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: root.appendingPathComponent("real"))
        defer { try? FileManager.default.removeItem(at: root) }
        let exp = real.appendingPathComponent("status.json").path   // file need not exist
        XCTAssertTrue(ForeignProcess.pathsMatch(arg: exp, expected: exp))
        XCTAssertTrue(ForeignProcess.pathsMatch(arg: link.path + "/out/status.json", expected: exp))
        XCTAssertTrue(ForeignProcess.pathsMatch(arg: link.path + "/out/../out/status.json", expected: exp))
        XCTAssertFalse(ForeignProcess.pathsMatch(arg: real.appendingPathComponent("other.json").path, expected: exp))
        XCTAssertFalse(ForeignProcess.pathsMatch(arg: "out/status.json", expected: exp))     // relative: refused
        XCTAssertFalse(ForeignProcess.pathsMatch(arg: "/nonexistent/x/status.json", expected: exp))
    }
    func testMatchesRuntimeBindsPathAndPid() {
        let ok = ["/r/.venv/bin/python", "/r/.venv/bin/lychee", "--status-file", "/r/out/lychee/status.json"]
        let exp = "/r/out/lychee/status.json"
        XCTAssertTrue(ForeignProcess.matchesRuntime(argv: ok, expectedStatusPath: exp, statusPid: 42, pid: 42))
        // another checkout's runtime: same program, different status path
        XCTAssertFalse(ForeignProcess.matchesRuntime(argv: ["lychee", "--status-file", "/other/status.json"], expectedStatusPath: exp, statusPid: 42, pid: 42))
        // status file names a different pid than the process we found
        XCTAssertFalse(ForeignProcess.matchesRuntime(argv: ok, expectedStatusPath: exp, statusPid: 43, pid: 42))
        XCTAssertFalse(ForeignProcess.matchesRuntime(argv: ok, expectedStatusPath: exp, statusPid: nil, pid: 42))
        // path only appears as a decoy elsewhere in argv, real --status-file points elsewhere
        XCTAssertFalse(ForeignProcess.matchesRuntime(argv: ["lychee", exp, "--status-file", "/other.json"], expectedStatusPath: exp, statusPid: 42, pid: 42))
        // not a lychee runtime at all
        XCTAssertFalse(ForeignProcess.matchesRuntime(argv: ["cat", "--status-file", exp], expectedStatusPath: exp, statusPid: 42, pid: 42))
    }
    func testVerifiedRequiresSameStartTime() {
        let argv = ["lychee", "--status-file", "/r/s.json"]
        let rec = ProcessIdentity(pid: 42, startSec: 1000, startUsec: 5)
        func v(_ cur: ProcessIdentity?, _ a: [String]? = argv, pid: Int? = 42) -> Bool {
            ForeignProcess.isVerified(argv: a, expectedStatusPath: "/r/s.json", statusPid: pid, recorded: rec, current: cur)
        }
        XCTAssertTrue(v(rec))
        XCTAssertFalse(v(ProcessIdentity(pid: 42, startSec: 1001, startUsec: 5)))   // recycled pid: new start second
        XCTAssertFalse(v(ProcessIdentity(pid: 42, startSec: 1000, startUsec: 6)))   // recycled pid: new start microsecond
        XCTAssertFalse(v(ProcessIdentity(pid: 43, startSec: 1000, startUsec: 5)))
        XCTAssertFalse(v(nil))                                                      // process gone
        XCTAssertFalse(v(rec, nil))                                                 // argv unreadable
        XCTAssertFalse(v(rec, ["vim", "x"]))                                        // same start time but argv changed
        XCTAssertFalse(v(rec, pid: 41))
    }
    func testIdentityOfLiveProcess() throws {
        let a = try XCTUnwrap(ForeignProcess.identity(of: Int(getpid())))
        XCTAssertEqual(a, ForeignProcess.identity(of: Int(getpid())))   // stable
        XCTAssertGreaterThan(a.startSec, 1_600_000_000)
        XCTAssertNil(ForeignProcess.identity(of: 0)); XCTAssertNil(ForeignProcess.identity(of: 1))
        XCTAssertNil(ForeignProcess.identity(of: 2_000_000_000))
    }

    // MARK: live: On gate does not need freshness; the kill path does
    private func writeStatus(_ url: URL, pid: Int, updated: Date) throws {
        let iso = ISO8601DateFormatter().string(from: updated)
        try #"{"running": true, "pid": \#(pid), "mode": "silent", "reason": "r", "matched_runs": 0, "updated": "\#(iso)"}"#
            .write(to: url, atomically: true, encoding: .utf8)
    }
    func testLiveProcessGateAndKillPath() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("lychee-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let sf = dir.appendingPathComponent("status.json")
        let script = dir.appendingPathComponent("fake_lychee.sh")
        try "#!/bin/sh\nsleep 20\n".write(to: script, atomically: true, encoding: .utf8)
        let good = Process(); good.executableURL = URL(fileURLWithPath: "/bin/sh")
        good.arguments = [script.path, "--status-file", sf.path]
        let wrongPath = Process(); wrongPath.executableURL = URL(fileURLWithPath: "/bin/sh")
        wrongPath.arguments = [script.path, "--status-file", "/elsewhere/status.json"]
        let bad = Process(); bad.executableURL = URL(fileURLWithPath: "/bin/sleep"); bad.arguments = ["20"]
        try good.run(); try wrongPath.run(); try bad.run()
        defer { good.terminate(); wrongPath.terminate(); bad.terminate() }
        usleep(200_000)
        let gp = Int(good.processIdentifier)

        // STALE status (an hour old): the live matching process still blocks On...
        try writeStatus(sf, pid: gp, updated: Date().addingTimeInterval(-3600))
        let stale = try XCTUnwrap(LycheeStatus.read(from: sf))
        XCTAssertFalse(ForeignProcess.isFreshRuntimeStatus(stale))
        let id = try XCTUnwrap(ForeignProcess.findExternal(status: stale, statusFile: sf, ownPid: 0))
        XCTAssertEqual(id.pid, gp)
        // ...but is never signalled on a stale status
        XCTAssertFalse(ForeignProcess.terminate(id, statusFile: sf, timeout: 0.2))
        XCTAssertTrue(good.isRunning)

        // wrong path, wrong program, pid mismatch: not external, never killed
        try writeStatus(sf, pid: Int(wrongPath.processIdentifier), updated: Date())
        XCTAssertNil(ForeignProcess.findExternal(status: try XCTUnwrap(LycheeStatus.read(from: sf)), statusFile: sf, ownPid: 0))
        try writeStatus(sf, pid: Int(bad.processIdentifier), updated: Date())
        XCTAssertNil(ForeignProcess.findExternal(status: try XCTUnwrap(LycheeStatus.read(from: sf)), statusFile: sf, ownPid: 0))
        let bid = try XCTUnwrap(ForeignProcess.identity(of: Int(bad.processIdentifier)))
        XCTAssertFalse(ForeignProcess.terminate(bid, statusFile: sf, timeout: 0.2))
        XCTAssertTrue(bad.isRunning)
        try writeStatus(sf, pid: gp + 1, updated: Date())            // status names another pid than the process
        XCTAssertFalse(ForeignProcess.terminate(id, statusFile: sf, timeout: 0.2))
        XCTAssertTrue(good.isRunning)

        // recorded identity with a different start time (recycled pid): refused even with fresh, matching status
        try writeStatus(sf, pid: gp, updated: Date())
        let forged = ProcessIdentity(pid: gp, startSec: id.startSec - 5, startUsec: id.startUsec)
        XCTAssertFalse(ForeignProcess.terminate(forged, statusFile: sf, timeout: 0.2))
        XCTAssertTrue(good.isRunning)

        // fresh status + exact path + pid + identity: stopped
        XCTAssertTrue(ForeignProcess.terminate(id, statusFile: sf))
        good.waitUntilExit()
        XCTAssertFalse(good.isRunning)
    }

    // MARK: SIGKILL escalation re-verifies ownership
    private func stubbornRuntime(_ dir: URL, statusPath: String) throws -> Process {
        let script = dir.appendingPathComponent("fake_lychee.sh")
        try "#!/bin/sh\ntrap '' TERM\nwhile :; do sleep 0.1; done\n".write(to: script, atomically: true, encoding: .utf8)
        let p = Process(); p.executableURL = URL(fileURLWithPath: "/bin/sh")
        p.arguments = [script.path, "--status-file", statusPath]
        try p.run()
        usleep(300_000)  // let the shell install its trap
        return p
    }
    func testEscalationSkippedWhenOwnershipChangesAndTakenWhenItHolds() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("lychee-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let sf = dir.appendingPathComponent("status.json")

        // status file is re-pointed at another pid while we wait: SIGTERM was sent (ignored), SIGKILL must be skipped
        let p1 = try stubbornRuntime(dir, statusPath: sf.path)
        defer { p1.terminate(); kill(p1.processIdentifier, SIGKILL) }
        try writeStatus(sf, pid: Int(p1.processIdentifier), updated: Date())
        let id1 = try XCTUnwrap(ForeignProcess.identity(of: Int(p1.processIdentifier)))
        XCTAssertTrue(ForeignProcess.terminate(id1, statusFile: sf, timeout: 0.3) { [self] in
            try? writeStatus(sf, pid: Int(p1.processIdentifier) + 1, updated: Date())
        })
        XCTAssertTrue(p1.isRunning, "SIGKILL must be skipped when the status file no longer names this pid")

        // status file removed while we wait: skipped too
        try writeStatus(sf, pid: Int(p1.processIdentifier), updated: Date())
        XCTAssertTrue(ForeignProcess.terminate(id1, statusFile: sf, timeout: 0.3) { try? FileManager.default.removeItem(at: sf) })
        XCTAssertTrue(p1.isRunning)

        // identity changed (recorded start time no longer matches): ownership does not hold
        try writeStatus(sf, pid: Int(p1.processIdentifier), updated: Date())
        let forged = ProcessIdentity(pid: id1.pid, startSec: id1.startSec - 5, startUsec: id1.startUsec)
        XCTAssertFalse(ForeignProcess.ownershipHolds(forged, statusFile: sf))
        XCTAssertTrue(ForeignProcess.ownershipHolds(id1, statusFile: sf))

        // nothing changed: SIGKILL is taken
        XCTAssertTrue(ForeignProcess.terminate(id1, statusFile: sf, timeout: 0.3))
        p1.waitUntilExit()
        XCTAssertFalse(p1.isRunning)

        // status path changed (different file than the one the process was started with): ownership fails
        let p2 = try stubbornRuntime(dir, statusPath: "/elsewhere/status.json")
        defer { kill(p2.processIdentifier, SIGKILL) }
        try writeStatus(sf, pid: Int(p2.processIdentifier), updated: Date())
        let id2 = try XCTUnwrap(ForeignProcess.identity(of: Int(p2.processIdentifier)))
        XCTAssertFalse(ForeignProcess.ownershipHolds(id2, statusFile: sf))
        XCTAssertFalse(ForeignProcess.terminate(id2, statusFile: sf, timeout: 0.3))
        XCTAssertTrue(p2.isRunning)
    }

    func testFireOnce() {
        let f = FireOnce()
        XCTAssertTrue(f.claim()); XCTAssertFalse(f.claim()); XCTAssertFalse(f.claim())
        let g = FireOnce(); let q = DispatchQueue(label: "t", attributes: .concurrent)
        let lock = NSLock(); var wins = 0
        DispatchQueue.concurrentPerform(iterations: 50) { _ in
            if g.claim() { lock.lock(); wins += 1; lock.unlock() }
        }
        _ = q
        XCTAssertEqual(wins, 1)
    }
    func testGroupAliveAfterLeaderExit() throws {
        // leader exits at once, leaving a background child in its process group: stop() must still clean it up
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("lychee-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let r = LycheeRunner(); let exp = expectation(description: "exit")
        r.onExit = { _, _, _ in exp.fulfill() }
        try r.start(CommandBuilder.build(repo: dir, env: ["LYCHEE_CMD": "sh -c 'sleep 30 &' #"]))
        wait(for: [exp], timeout: 5)
        XCTAssertFalse(r.isRunning)
        XCTAssertTrue(r.groupAlive)
        r.stop()
        XCTAssertFalse(r.groupAlive)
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
