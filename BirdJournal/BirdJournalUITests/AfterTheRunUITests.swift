import XCTest

/// Issue #150, slice 10, with real taps: a run ends on a paper recap whose image can be shared, skipped birds can still be
/// added, and the widget's link opens a patch. Skipped when the clip is not on disk (`scripts/download-clips.sh`). The Live
/// Activity and the widget themselves are checked by hand on a phone.
final class AfterTheRunUITests: XCTestCase {
    private static func clip() throws -> String {
        let clip = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appending(path: "fixtures/clips/birdnet-example-soundscape.wav")
            .path(percentEncoded: false)
        guard FileManager.default.fileExists(atPath: clip) else { throw XCTSkip("no example soundscape at \(clip)") }
        return clip
    }

    /// A recap's label in its sentences: the date and the city if it's known, the time listened, the birds heard, the patches.
    private static func sentences(_ label: String) -> [String] {
        label.components(separatedBy: ". ")
    }

    @MainActor
    private func recap(_ app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any)["run-recap"]
    }

    @MainActor
    private func launchRecap(_ extra: [String] = []) throws -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = [
            "-inMemoryAlbum", "YES", "-collectionIntroShown", "YES",
            "-autoPhoneListening", try Self.clip(), "-autoLocation", "griffith", "-autoScreen", "recap", "-stitchInSeconds", "0",
        ] + extra
        app.launch()
        return app
    }

    @MainActor
    func testARunEndsOnARecapThatCountsWhatItSaysAndBirdsCanStillBeAdded() throws {
        let app = try launchRecap()
        let card = recap(app)
        XCTAssertTrue(card.waitForExistence(timeout: 120), "no recap; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertTrue(card.label.contains("Listened for"), card.label)
        XCTAssertTrue(card.label.contains("0 patches sewn"), card.label)
        XCTAssertFalse(card.label.contains("·"), "no dots for VoiceOver: \(card.label)")
        let share = app.buttons["recap-share"]
        XCTAssertTrue(share.waitForExistence(timeout: 20), "the image isn't ready; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertTrue(share.isHittable, "Share is in reach")

        let rest = app.staticTexts["Only the birds you add are kept. The rest are forgotten when you close this."]
        // The clip's birds in Griffith Park are all on North America's list (#220), so each is a patch waiting to be sewn
        // straight from its row; with Los Angeles bundled, those it didn't describe opened a review instead.
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Sew it, '")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "no birds to add; screen: \(app.debugDescription.prefix(4000))")
        var scrolls = 0
        while !rest.isHittable, scrolls < 8 {
            app.swipeUp()
            scrolls += 1
        }
        XCTAssertTrue(rest.exists, "it says what becomes of the rest")
        while !row.isHittable, scrolls > 0 {
            app.swipeDown()
            scrolls -= 1
        }

        // A skipped bird added from here sews its patch, and the recap counts it.
        row.tap()
        let done = app.buttons["Done"].firstMatch
        XCTAssertTrue(done.waitForExistence(timeout: 20), "no way off the reveal; screen: \(app.debugDescription.prefix(4000))")
        if app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'New patch'")).firstMatch.waitForExistence(timeout: 10) { done.tap() }
        let back = app.navigationBars.buttons.firstMatch
        if !card.waitForExistence(timeout: 3), back.exists { back.tap() }
        XCTAssertTrue(card.waitForExistence(timeout: 10), "back to the recap; screen: \(app.debugDescription.prefix(4000))")
        expectation(for: NSPredicate(format: "label CONTAINS '1 patch sewn'"), evaluatedWith: card)
        waitForExpectations(timeout: 10)
    }

    /// Stop on the strip with another tab showing, which is where Stop on the Island or the Lock Screen also finds a birder.
    @MainActor
    func testStopFromAnotherTabLandsOnTheRecapWithItsBirds() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-inMemoryAlbum", "YES", "-collectionIntroShown", "YES", "-autoPhoneListening", try Self.clip(), "-autoLocation", "griffith", "-autoScreen", "listening"]
        app.launch()
        let row = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'new patch waiting'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 120), "no bird heard; screen: \(app.debugDescription.prefix(3000))")

        app.tabBars.buttons["Collection"].tap()
        let stop = app.buttons["Stop listening"]
        XCTAssertTrue(stop.waitForExistence(timeout: 10), "no strip; screen: \(app.debugDescription.prefix(3000))")
        stop.tap()

        let card = recap(app)
        XCTAssertTrue(card.waitForExistence(timeout: 15), "no recap on Collection; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertFalse(card.label.contains("0 birds heard"), card.label)
        XCTAssertTrue(app.staticTexts["What you heard"].exists)
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'new patch waiting'")).firstMatch.exists, "its birds are listed; screen: \(app.debugDescription.prefix(4000))")

        app.buttons["Done"].firstMatch.tap()
        XCTAssertFalse(card.waitForExistence(timeout: 3), "Done closes it")
        XCTAssertTrue(app.navigationBars["Collection"].exists, "and the birder is where they were")
    }

    /// A recap landing while New Guild is up waits for it, and what's typed there stays.
    @MainActor
    func testARecapWaitsForASheetAlreadyUpAndWhatsTypedInIt() throws {
        let app = XCUIApplication()
        app.launchArguments = [
            "-inMemoryAlbum", "YES", "-collectionIntroShown", "YES", "-fakeAccount", "signedIn", "-fakeCircles", "some", "-autoScreen", "circle-new",
            "-autoRunStopAfter", "20", "-fakeRunBirds", "\(BundledPack.finch.label),\(BundledPack.phoebe.label)",
            "-autoPhoneListening", try Self.clip(), "-autoLocation", "griffith",
        ]
        app.launch()
        let name = app.textFields.firstMatch
        XCTAssertTrue(name.waitForExistence(timeout: 15), "no New Guild; screen: \(app.debugDescription.prefix(3000))")
        name.tap()
        name.typeText("Dawn chorus")
        XCTAssertFalse(recap(app).waitForExistence(timeout: 30), "it came over the sheet; screen: \(app.debugDescription.prefix(3000))")
        XCTAssertEqual(name.value as? String, "Dawn chorus", "what's typed stays")

        app.buttons["Cancel"].firstMatch.tap()
        XCTAssertTrue(recap(app).waitForExistence(timeout: 15), "the recap didn't follow; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertTrue(recap(app).label.contains("2 birds heard"), recap(app).label)
    }

    /// Stop on the Lock Screen leaves a suspended app that iOS can kill. Coming back after that, the recap is still there.
    @MainActor
    func testARecapWaitingWhenTheAppIsKilledIsThereAtTheNextLaunch() throws {
        let album = "recap-\(UUID().uuidString)"
        // Not the helper's in-memory album: this one is on disk, as a birder's is.
        let app = XCUIApplication()
        app.launchArguments = ["-albumFile", album, "-collectionIntroShown", "YES", "-autoPhoneListening", try Self.clip(), "-autoLocation", "griffith", "-autoScreen", "recap"]
        app.launch()
        XCTAssertTrue(recap(app).waitForExistence(timeout: 120), "no recap; screen: \(app.debugDescription.prefix(4000))")
        let label = recap(app).label
        app.terminate()

        app.launchArguments = ["-albumFile", album, "-collectionIntroShown", "YES", "-autoLocation", "griffith"]
        app.launch()
        let card = recap(app)
        XCTAssertTrue(card.waitForExistence(timeout: 30), "the review didn't come back; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertTrue(card.label.contains("birds heard") || card.label.contains("bird heard"), card.label)
        // The city comes from a geocoder, some time after the card: either reading may be from before it.
        let (before, after) = (Self.sentences(label), Self.sentences(card.label))
        XCTAssertEqual(after.dropFirst(), before.dropFirst(), "the same run: \(card.label), \(label)")
        XCTAssertTrue(after[0].hasPrefix(before[0]) || before[0].hasPrefix(after[0]), "on the same day, with or without its city: \(card.label), \(label)")
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'new patch waiting'")).firstMatch.exists, "with its birds; screen: \(app.debugDescription.prefix(4000))")

        app.buttons["Done"].firstMatch.tap()
        XCTAssertFalse(card.waitForExistence(timeout: 3))
        app.terminate()
        app.launch()
        XCTAssertFalse(card.waitForExistence(timeout: 8), "seen and done")
    }

    @MainActor
    func testTheCityCanBeLeftOffAndShareOpensTheSystemShare() throws {
        let app = try launchRecap()
        XCTAssertTrue(recap(app).waitForExistence(timeout: 120), "no recap; screen: \(app.debugDescription.prefix(4000))")
        let explanation = app.staticTexts["recap-place-explanation"]
        let city = app.switches["recap-city"]
        XCTAssertTrue(city.waitForExistence(timeout: 10), "a run with a fix can leave its city off; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertEqual(city.value as? String, "1", "the city is on by default")
        city.switches.firstMatch.tap()
        XCTAssertEqual(city.value as? String, "0")
        XCTAssertTrue(explanation.label.contains("No place goes with it"), explanation.label)
        XCTAssertFalse(recap(app).label.contains("Griffith"), recap(app).label)

        let share = app.buttons["recap-share"]
        XCTAssertTrue(share.waitForExistence(timeout: 20), "the image isn't ready; screen: \(app.debugDescription.prefix(4000))")
        share.tap()
        // The system share runs in its own process and shows as a sheet over the app.
        let sheet = app.otherElements["ActivityListView"]
        let copy = app.buttons["Copy"]
        XCTAssertTrue(sheet.waitForExistence(timeout: 15) || copy.waitForExistence(timeout: 5), "no system share; screen: \(app.debugDescription.prefix(4000))")
    }

    @MainActor
    private func launchBoard() -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-inMemoryAlbum", "YES", "-collectionIntroShown", "YES", "-seedBoard", "YES", "-autoScreen", "listen"]
        app.launch()
        return app
    }

    /// One of the thirty birds `-seedBoard` adds in Griffith Park.
    private static let seeded = "birdjournal://patch?species=\(BundledPack.hawk.label.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? "")&set=\(BundledPack.id)"

    /// A link to the app as it runs, as a widget's tap arrives: `XCUIApplication.open` would launch it again. The system asks
    /// first when a link doesn't come from a widget.
    @MainActor
    private func openWhileRunning(_ url: URL) {
        XCUIDevice.shared.system.open(url)
        let open = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Open"]
        if open.waitForExistence(timeout: 5) { open.tap() }
    }

    @MainActor
    func testTheWidgetsLinkOpensThatPatchsPage() {
        let app = launchBoard()
        XCTAssertTrue(app.tabBars.buttons["Listen"].waitForExistence(timeout: 30))
        openWhileRunning(URL(string: Self.seeded)!)
        XCTAssertTrue(app.buttons["card-flip"].waitForExistence(timeout: 15), "the patch didn't open; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertTrue(app.navigationBars.staticTexts.matching(NSPredicate(format: "label BEGINSWITH '\(BundledPack.setName), '")).firstMatch.exists, "screen: \(app.debugDescription.prefix(4000))")
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS '\(BundledPack.hawk.name)'")).firstMatch.exists, "the right bird; screen: \(app.debugDescription.prefix(4000))")
    }

    @MainActor
    func testALinkToAPatchThatsGoneOpensTheCollection() {
        let app = launchBoard()
        XCTAssertTrue(app.tabBars.buttons["Listen"].waitForExistence(timeout: 30))
        openWhileRunning(URL(string: "birdjournal://patch?species=\(BundledPack.gnatcatcher.label.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? "")&set=\(BundledPack.id)")!)
        XCTAssertTrue(app.tabBars.buttons["Collection"].waitForExistence(timeout: 10))
        let selected = expectation(for: NSPredicate(format: "isSelected == true"), evaluatedWith: app.tabBars.buttons["Collection"])
        wait(for: [selected], timeout: 15)
        XCTAssertFalse(app.buttons["card-flip"].exists, "no page for a patch that isn't there")
    }

    /// The album's on disk, as a birder's is, and the cold start has no `-seedBoard` or `-autoScreen`: those run once the app is
    /// up, after a link that came with the launch has been answered (the launch waits for the collection, issue #175), so with
    /// them the patch wasn't there yet when the link asked for it, and Listen was put back in front.
    @MainActor
    func testTheLinkOpensThePatchFromAColdStartToo() {
        let album = "link-\(UUID().uuidString)"
        let app = XCUIApplication()
        app.launchArguments = ["-albumFile", album, "-collectionIntroShown", "YES", "-seedBoard", "YES", "-autoScreen", "listen"]
        app.launch()
        XCTAssertTrue(app.tabBars.buttons["Listen"].waitForExistence(timeout: 30))
        XCTAssertTrue(app.buttons["board-patch"].firstMatch.waitForExistence(timeout: 30), "no board was seeded; screen: \(app.debugDescription.prefix(4000))")
        app.terminate()

        app.launchArguments = ["-albumFile", album, "-collectionIntroShown", "YES"]
        app.open(URL(string: Self.seeded)!)
        XCTAssertTrue(app.buttons["card-flip"].waitForExistence(timeout: 30), "the patch didn't open; screen: \(app.debugDescription.prefix(4000))")
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS '\(BundledPack.hawk.name)'")).firstMatch.exists, "the right bird; screen: \(app.debugDescription.prefix(4000))")
    }

    @MainActor
    func testALinkWaitsForAnOpenReviewSoItsBirdsAreNotLost() throws {
        let app = try launchRecap(["-seedBoard", "YES"])
        XCTAssertTrue(recap(app).waitForExistence(timeout: 120), "no recap; screen: \(app.debugDescription.prefix(4000))")
        openWhileRunning(URL(string: Self.seeded)!)
        XCTAssertFalse(app.buttons["card-flip"].waitForExistence(timeout: 3), "the review stays until the birder closes it")
        XCTAssertTrue(recap(app).exists, "screen: \(app.debugDescription.prefix(3000))")
        app.buttons["Done"].firstMatch.tap()
        XCTAssertTrue(app.buttons["card-flip"].waitForExistence(timeout: 15), "then the patch opens; screen: \(app.debugDescription.prefix(4000))")
    }
}
