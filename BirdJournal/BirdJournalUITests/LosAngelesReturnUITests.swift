import CryptoKit
import XCTest

/// Los Angeles comes back for birders who had it (issue #224, of #206), with real launches. The birder is seeded with the
/// journal's sightings around Griffith Park (`-seedJournal`), on a fresh phone with only North America on it, and an index this
/// test writes that lists the Los Angeles stand-in (`us-ca-la-stand-in.zip` among the Pack tests' fixtures) as a 194 MB download
/// served from its zip, so it downloads and installs through the app's own download path with no network. `-networkKind` says
/// what network the phone is on.
final class LosAngelesReturnUITests: XCTestCase {
    private static let title = "Los Angeles is now a download"
    /// The finch is seeded twice in Griffith Park: one patch, seen 2 times, in whichever set takes it.
    private static let finch = "House Finch"

    /// An index that lists the Los Angeles stand-in by its zip on this Mac's disk, at Los Angeles's real size.
    private static func index() throws -> URL {
        let zip = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appending(path: "BirdJournalKit/Tests/PackTests/Fixtures/us-ca-la-stand-in.zip")
        let data = try Data(contentsOf: zip)
        let pack: [String: Any] = [
            "id": "us-ca-la", "name": "Los Angeles", "version": 12, "url": zip.absoluteString,
            "sha256": SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined(), "byteCount": 194_000_000,
            "speciesCount": 2, "photoCount": 6, "region": "Los Angeles County, California, US", "soundCount": 0, "schemaVersion": 5,
        ]
        let file = FileManager.default.temporaryDirectory.appending(path: "los-angeles-return-index-\(UUID().uuidString).json")
        try JSONSerialization.data(withJSONObject: ["packs": [pack]]).write(to: file)
        return file
    }

    /// - Parameters:
    ///   - network: `unmetered`, `expensive` or `constrained`.
    ///   - fresh: forget what an earlier launch offered or dismissed, as the first launch after the update has.
    ///   - seed: the album's seed flags; the journal's Griffith Park sightings by default.
    @MainActor
    private func launch(network: String, index: URL, fresh: Bool = true, at place: String = "griffith", seed: [String] = ["-seedJournal", "YES"]) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = [
            "-inMemoryAlbum", "YES", "-collectionIntroShown", "YES", "-freshPackStorage", "YES", "-packIndexURL", index.absoluteString,
            "-autoLocation", place, "-reduceMotion", "YES", "-networkKind", network,
        ] + seed + (fresh ? ["-resetLosAngelesReturn", "YES", "-resetFieldGuideOffers", "YES"] : [])
        app.launch()
        return app
    }

    /// Scrolls Listen until `element` is clear of the tab bar that floats over the page's foot.
    @MainActor
    private func bringUp(_ element: XCUIElement, in app: XCUIApplication) {
        let inReach = app.windows.firstMatch.frame.insetBy(dx: 0, dy: 140)
        for _ in 0..<4 where element.exists && !inReach.contains(CGPoint(x: element.frame.midX, y: element.frame.midY)) {
            app.swipeUp()
        }
    }

    /// The finch's patch on the Collection tab's board, by its edition.
    @MainActor
    private func finchPatch(_ app: XCUIApplication, edition: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "\(Self.finch), \(edition) patch, seen 2 times")).firstMatch
    }

    @MainActor
    func testOnAnExpensiveNetworkTheCardShowsTheSizeAndItsButtonBringsTheCitrusPatchesBack() throws {
        let index = try Self.index()
        addTeardownBlock { try? FileManager.default.removeItem(at: index) }
        let app = launch(network: "expensive", index: index)

        XCTAssertTrue(app.staticTexts[Self.title].waitForExistence(timeout: 30), "no card; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "back in the Citrus edition")).firstMatch.exists, "screen: \(app.debugDescription.prefix(4000))")
        let download = app.buttons["pack-download-us-ca-la"]
        XCTAssertEqual(download.label, "Download, 194 MB")
        XCTAssertEqual(app.buttons.matching(identifier: "pack-download-us-ca-la").count, 1, "one Download for Los Angeles on Listen: the place's offer doesn't make it again")
        XCTAssertTrue(app.buttons["Not now"].exists)

        // Meanwhile the finch is a Continental patch, never a blank.
        app.tabBars.buttons["Collection"].tap()
        XCTAssertTrue(finchPatch(app, edition: "Continental edition").waitForExistence(timeout: 20), "screen: \(app.debugDescription.prefix(4000))")
        app.tabBars.buttons["Listen"].tap()

        bringUp(download, in: app)
        download.tap()

        // The stand-in is small, so it is on the phone in a moment: the card goes, and the finch is a Citrus patch again, seen 2 times.
        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: app.staticTexts[Self.title])
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 60), .completed, "the card stayed; screen: \(app.debugDescription.prefix(4000))")
        app.tabBars.buttons["Collection"].tap()
        XCTAssertTrue(finchPatch(app, edition: "Citrus edition").waitForExistence(timeout: 20), "no Citrus patch; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertFalse(finchPatch(app, edition: "Continental edition").exists, "moved, not copied")
    }

    @MainActor
    func testOnAnUnmeteredNetworkItComesBackWithoutATapAndNoCard() throws {
        let index = try Self.index()
        addTeardownBlock { try? FileManager.default.removeItem(at: index) }
        let app = launch(network: "unmetered", index: index, seed: ["-seedJournal", "YES", "-autoScreen", "journal"])

        XCTAssertTrue(finchPatch(app, edition: "Citrus edition").waitForExistence(timeout: 60), "Los Angeles never came; screen: \(app.debugDescription.prefix(4000))")
        app.tabBars.buttons["Listen"].tap()
        XCTAssertTrue(app.buttons["Your local set, Los Angeles"].waitForExistence(timeout: 20), "screen: \(app.debugDescription.prefix(4000))")
        XCTAssertFalse(app.staticTexts[Self.title].exists, "no card")
        XCTAssertFalse(app.buttons["Not now"].exists)
    }

    @MainActor
    func testTheCardShowsOnceAndAfterNotNowTheAtlasStillOffersTheDownload() throws {
        let index = try Self.index()
        addTeardownBlock { try? FileManager.default.removeItem(at: index) }
        var app = launch(network: "expensive", index: index)
        XCTAssertTrue(app.staticTexts[Self.title].waitForExistence(timeout: 30), "no card; screen: \(app.debugDescription.prefix(4000))")

        app.buttons["Not now"].tap()

        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: app.staticTexts[Self.title])
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 10), .completed, "still up; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertFalse(app.otherElements["field-guide-offer"].exists, "and the place's offer doesn't take its place")
        app.terminate()

        // The next launch remembers, on any network.
        app = launch(network: "unmetered", index: index, fresh: false)
        XCTAssertTrue(app.buttons["Your local set, Los Angeles"].waitForExistence(timeout: 30), "screen: \(app.debugDescription.prefix(4000))")
        XCTAssertTrue(app.staticTexts["This set's field guide isn't on your iPhone yet, so birds you find here aren't sewn into this set."].waitForExistence(timeout: 10), "screen: \(app.debugDescription.prefix(4000))")
        XCTAssertFalse(app.staticTexts[Self.title].exists, "offered again after a dismissal")
        XCTAssertFalse(app.otherElements["field-guide-offer"].exists)

        // The Atlas still has the download, on the set's page.
        let local = app.buttons["Your local set, Los Angeles"]
        bringUp(local, in: app)
        local.tap()
        XCTAssertTrue(app.navigationBars["Los Angeles"].waitForExistence(timeout: 10), "the set's page; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertEqual(app.buttons["pack-download-us-ca-la"].label, "Download, 194 MB", "screen: \(app.debugDescription.prefix(4000))")
        XCTAssertFalse(app.otherElements["field-guide-offer"].exists)
    }

    @MainActor
    func testABirderWithNoLosAngelesSightingsSeesNeitherADownloadNorTheCard() throws {
        let index = try Self.index()
        addTeardownBlock { try? FileManager.default.removeItem(at: index) }
        // The finch, once, in Kansas: North America's place and no regional set's.
        let app = launch(network: "unmetered", index: index, at: "kansas", seed: ["-seedNewestAt", "kansas", "-autoScreen", "guide"])

        // The index has been read: the Atlas lists Los Angeles with its Download.
        let tile = app.buttons["guide-set-us-ca-la"]
        for _ in 0..<8 where !tile.waitForExistence(timeout: 3) { app.swipeUp() }
        XCTAssertTrue(tile.exists, "screen: \(app.debugDescription.prefix(4000))")
        tile.tap()
        let download = app.buttons["pack-download-us-ca-la"]
        XCTAssertTrue(download.waitForExistence(timeout: 10), "screen: \(app.debugDescription.prefix(4000))")
        // Long enough for a download that started by itself to have finished: the stand-in installs in a second or two.
        sleep(5)
        XCTAssertEqual(download.label, "Download, 194 MB", "nothing downloaded by itself; screen: \(app.debugDescription.prefix(4000))")
        app.tabBars.buttons["Listen"].tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Your local set, ")).firstMatch.waitForExistence(timeout: 10))
        XCTAssertFalse(app.staticTexts[Self.title].exists, "no card")
    }
}
