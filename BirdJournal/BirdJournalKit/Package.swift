// swift-tools-version: 6.4

import PackageDescription

// BirdJournalKit holds the app's testable seams as separate modules.
//
// - Identification: audio windowing + BirdNET inference (ONNX Runtime), and rarity from the geomodel under the
//                   committed `RarityCalibration.json`. No UI, no toolkit dependency. Its
//                   `Models` resource folder is a symlink to the repo's `models/` directory (populated by
//                   `scripts/download-models.sh`), so the model files ship inside the package's resource bundle.
// - LensSession:    pure lens page state machine and card renderer. Depends on Identification for the
//                   CandidateStack it pages through; no toolkit dependency, unit-tested without the glasses.
// - Pack:           species packs (the bundled North America pack, downloadable regional packs). Its `Packs` resource folder is a
//                   symlink to the repo's `packs/` directory (fetched by `scripts/download-pack.sh` from the GitHub
//                   Release that `packs/manifest.json` pins, or built by `scripts/build-pack.sh`), so the bundled
//                   pack's SQLite and JPEGs ship in the package's resource bundle like the models do. Everything under
//                   `packs/` ships, so nothing but packs belongs there.
// - Album:          saved sightings (SwiftData), their frames on disk and the album's crop of them (CoreGraphics).
//
// The Device Access Toolkit is linked by the app target only, where the thin glasses adapter lives
// (docs/spec-v1-glasses-bird-id.md, "Architecture: three modules behind two seams"). Mock Device Kit smoke
// tests need an app-hosted test target: `Wearables.configure()` reads the main bundle's name, version and
// build number, which a hostless package test bundle lacks, so `MockDeviceKit.enable()` traps there.
//
// ONNX Runtime ships a binary framework built for iOS, so build and test this package through the
// `BirdJournalKit-Package` scheme on an iOS simulator (`scripts/build-and-test.sh`), not with `swift test` on macOS.
let package = Package(
    name: "BirdJournalKit",
    platforms: [.iOS(.v27)],
    products: [
        .library(name: "Identification", targets: ["Identification"]),
        .library(name: "LensSession", targets: ["LensSession"]),
        .library(name: "Pack", targets: ["Pack"]),
        .library(name: "Album", targets: ["Album"]),
    ],
    dependencies: [
        .package(url: "https://github.com/lightsailvr/onnxruntime-swift-package-manager", exact: "1.24.2-lightsailvr.1"),
    ],
    targets: [
        .target(
            name: "Identification",
            dependencies: [
                .product(name: "onnxruntime", package: "onnxruntime-swift-package-manager"),
            ],
            resources: [.copy("Models"), .copy("RarityCalibration.json")]
        ),
        .testTarget(
            name: "IdentificationTests",
            dependencies: [
                "Identification",
                .product(name: "onnxruntime", package: "onnxruntime-swift-package-manager"),
            ],
            resources: [.copy("Fixtures")]
        ),

        .target(name: "LensSession", dependencies: ["Identification"]),
        .testTarget(name: "LensSessionTests", dependencies: ["LensSession", "Identification"]),

        .target(name: "Pack", resources: [.copy("Packs"), .copy("Covers")]),
        .testTarget(name: "PackTests", dependencies: ["Pack", "PackFixture"], resources: [.copy("Fixtures")]),

        .target(name: "Album"),
        .testTarget(name: "AlbumTests", dependencies: ["Album", "PackFixture"], resources: [.copy("Fixtures")]),

        // What the tests know of the bundled pack (#209): its id, its set's name, its birds. The app's test targets
        // compile the same file in.
        .target(name: "PackFixture", path: "Tests/Support"),
    ],
    swiftLanguageModes: [.v6]
)
