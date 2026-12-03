import XCTest

/// The painting that follows you (issue #150), with real launches: `-autoLocation` is the phone's last known position, and the
/// phone is a fresh install with the index out of reach, so all it has of the other sets is what shipped with the app. The
/// painting's accessibility label and "Your local set" have to agree.
final class PlaceUITests: XCTestCase {
    @MainActor
    private func launch(_ arguments: [String]) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-inMemoryAlbum", "YES", "-collectionIntroShown", "YES", "-freshPackStorage", "YES", "-packIndexURL", "http://127.0.0.1:9/index.json"] + arguments
        app.launch()
        return app
    }

    @MainActor
    private func expectPainting(of set: String, in app: XCUIApplication, file: StaticString = #filePath, line: UInt = #line) {
        let painting = app.otherElements["listen-painting"].firstMatch
        let shows = NSPredicate(format: "label == %@", "\(set) cover, AI illustration")
        let found = expectation(for: shows, evaluatedWith: painting)
        XCTAssertEqual(XCTWaiter.wait(for: [found], timeout: 20), .completed, "the painting isn't \(set)'s; screen: \(app.debugDescription.prefix(3000))", file: file, line: line)
        XCTAssertTrue(app.buttons["Your local set, \(set)"].waitForExistence(timeout: 10), "\"Your local set\" names another; screen: \(app.debugDescription.prefix(3000))", file: file, line: line)
    }

    @MainActor
    func testAFreshInstallOfflineShowsThePaintingOfThePlaceItsIn() {
        // Outside every regional set, in Kansas or Chicago, it is the bundled North America set's plate (#220); Griffith Park is
        // in Los Angeles, whose field guide is a download.
        for (place, set) in [
            ("joshua-tree", "California Deserts"), ("orlando", "Orlando & Space Coast"), ("san-diego", "San Diego"), ("oakland", "SF Bay Area"), ("griffith", "Los Angeles"),
            ("kansas", BundledPack.setName), ("chicago", BundledPack.setName),
        ] {
            let app = launch(["-autoLocation", place])
            expectPainting(of: set, in: app)
            // Only the bundled set's field guide is on this phone: the others say that birds found there aren't sewn into them (issue #207).
            let notOnPhone = app.staticTexts["This set's field guide isn't on your iPhone yet, so birds you find here aren't sewn into this set."]
            XCTAssertEqual(notOnPhone.waitForExistence(timeout: set == BundledPack.setName ? 1 : 5), set != BundledPack.setName, "\(set); screen: \(app.debugDescription.prefix(3000))")
            app.terminate()
        }
    }

    /// The set you're in beats your newest sighting's. Outside every set, or with location denied, it's your last set: the
    /// set of the newest sighting that a set took. San Diego's field guide isn't on this phone, so a sighting there is the
    /// bundled North America set's (#220; Uncharted before it, #207), and Kansas is inside North America.
    @MainActor
    func testTheFallbackOrderWithSightings() {
        let inSanDiego = ["-seedNewestAt", "san-diego"]
        var app = launch(inSanDiego + ["-autoLocation", "joshua-tree"])
        expectPainting(of: "California Deserts", in: app)
        app.terminate()
        app = launch(inSanDiego + ["-autoLocation", "kansas"])
        expectPainting(of: BundledPack.setName, in: app)
        app.terminate()
        app = launch(inSanDiego + ["-autoLocation", "denied"])
        expectPainting(of: BundledPack.setName, in: app)
        app.terminate()
        app = launch(["-autoLocation", "denied", "-currentPlaceSetID", ""])
        expectPainting(of: BundledPack.setName, in: app)
    }

    /// A launch with permission undecided asks nothing and falls back to the bundled set. Only Start may ask.
    @MainActor
    func testNoPermissionPromptAtLaunch() {
        let app = XCUIApplication()
        app.resetAuthorizationStatus(for: .location)
        app.launchArguments = ["-inMemoryAlbum", "YES", "-collectionIntroShown", "YES", "-freshPackStorage", "YES", "-packIndexURL", "http://127.0.0.1:9/index.json", "-currentPlaceSetID", ""]
        app.launch()
        expectPainting(of: BundledPack.setName, in: app)
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        // Long enough for a prompt to have come up.
        XCTAssertFalse(springboard.alerts.firstMatch.waitForExistence(timeout: 4), "a prompt at launch: \(springboard.alerts.firstMatch.debugDescription)")
        XCTAssertTrue(app.buttons["Start listening"].isHittable, "something is over the page")
    }

    /// The name, not just its words, opens the page, and the thread beside it takes no touch from the patches below.
    @MainActor
    func testTheLocalSetAndItsLatestPatchOpen() {
        // The seeded journal's Griffith Park sightings are the bundled set's, and Kansas is in that set and no other.
        let app = launch(["-seedJournal", "YES", "-autoLocation", "kansas"])
        expectPainting(of: BundledPack.setName, in: app)
        let patch = app.buttons.matching(identifier: "board-patch").firstMatch
        if !patch.waitForExistence(timeout: 5) || !patch.isHittable { app.swipeUp() }
        XCTAssertTrue(patch.waitForExistence(timeout: 10), "no latest patch; screen: \(app.debugDescription.prefix(3000))")
        patch.tap()
        XCTAssertTrue(app.navigationBars.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "\(BundledPack.setName),")).firstMatch.waitForExistence(timeout: 10), "the patch's page; screen: \(app.debugDescription.prefix(3000))")
        app.navigationBars.buttons.element(boundBy: 0).tap()
        let local = app.buttons["Your local set, \(BundledPack.setName)"]
        XCTAssertTrue(local.waitForExistence(timeout: 10))
        local.tap()
        XCTAssertTrue(app.navigationBars[BundledPack.setName].waitForExistence(timeout: 10), "the set's page; screen: \(app.debugDescription.prefix(3000))")
    }

    /// Offline, a set the phone knows only from what shipped has its tile and page, with no Download to offer. It says that
    /// birds found there aren't sewn into it until its field guide is on the phone (issue #207).
    @MainActor
    func testASetKnownOnlyFromWhatShippedOpensInTheAtlas() {
        let app = launch(["-autoLocation", "joshua-tree", "-autoScreen", "guide"])
        let desert = app.buttons["guide-set-us-ca-desert"]
        // The tiles are lazy, and the tab bar floats over the page's foot.
        let inReach = app.windows.firstMatch.frame.insetBy(dx: 0, dy: 160)
        for _ in 0..<8 {
            if desert.waitForExistence(timeout: 2), inReach.contains(CGPoint(x: desert.frame.midX, y: desert.frame.midY)) { break }
            app.swipeUp()
        }
        XCTAssertTrue(desert.exists, "no tile; screen: \(app.debugDescription.prefix(3000))")
        XCTAssertFalse(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Download'")).firstMatch.exists, "nothing to download it from")
        desert.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.3)).tap()
        XCTAssertTrue(app.navigationBars["California Deserts"].waitForExistence(timeout: 10), "screen: \(app.debugDescription.prefix(3000))")
        XCTAssertTrue(app.staticTexts["155 still out there"].waitForExistence(timeout: 10), "screen: \(app.debugDescription.prefix(3000))")
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "aren't sewn into this set")).firstMatch.exists, "screen: \(app.debugDescription.prefix(3000))")
    }
}
