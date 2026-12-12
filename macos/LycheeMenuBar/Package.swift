// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "LycheeMenuBar",
    platforms: [.macOS(.v13)],
    products: [
        .executable(name: "LycheeMenuBar", targets: ["LycheeMenuBar"]),
        .library(name: "LycheeCore", targets: ["LycheeCore"]),
    ],
    targets: [
        .target(name: "LycheeCore"),
        .executableTarget(name: "LycheeMenuBar", dependencies: ["LycheeCore"]),
        .testTarget(name: "LycheeCoreTests", dependencies: ["LycheeCore"]),
    ]
)
