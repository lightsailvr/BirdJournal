import Album
import Foundation
import Pack
import SwiftData
import SwiftUI
import Testing
@testable import BirdJournal

// Issue #224 (of #206): Los Angeles comes back for birders who had it. A birder with a sighting inside Los Angeles's boundary and
// no Los Angeles pack on the phone gets it back by itself on a network that is neither expensive nor constrained, and a card
// that offers it, once, otherwise. The Los Angeles pack is the stand-in (`us-ca-la-stand-in.zip`, #220's), listed in an index
// file this test writes, so a download installs from the zip on this Mac's disk with no network.
@Suite("Los Angeles comes back", .serialized)
@MainActor
struct LosAngelesReturnAppTests {
    static let hawk = BundledPack.hawk
    static let griffith = CaptureWhenIdleTests.griffithPlace
    nonisolated static let chicago = Coordinate(latitude: 41.8781, longitude: -87.6298, accuracy: 10)
    nonisolated static let expensive = LosAngelesReturn.Network(isExpensive: true, isConstrained: false)
    nonisolated static let constrained = LosAngelesReturn.Network(isExpensive: false, isConstrained: true)

    /// A phone after the update: North America bundled, an index listing Los Angeles, and an album with the hawk found where
    /// the test says, twice, a day apart.
    final class Phone {
        let root = URL.temporaryDirectory.appending(path: "LosAngelesReturn-\(UUID().uuidString)", directoryHint: .isDirectory)
        let suite = "los-angeles-return-\(UUID().uuidString)"
        let library: PackLibrary
        let album: ModelContainer
        let store: CollectionStore
        let losAngeles: PackDescriptor
        var network: LosAngelesReturn.Network? = .unmetered

        init(hawkAt place: Coordinate?) async throws {
            try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
            losAngeles = try BundledNorthAmericaTests.losAngeles()
            let indexURL = root.appending(path: "index.json")
            try JSONEncoder().encode(PackIndex(packs: [losAngeles])).write(to: indexURL)
            library = PackLibrary(
                bundled: try SpeciesPack.bundled(), storage: PackStorage(directory: root.appending(path: "Packs", directoryHint: .isDirectory)),
                indexURL: indexURL, availableCapacity: { nil }
            )
            await library.refreshIndex()
            album = try AlbumSchema.makeContainer(inMemory: true)
            let context = ModelContext(album)
            for daysAgo in [2.0, 1.0] {
                context.insert(Sighting(speciesID: LosAngelesReturnAppTests.hawk.label, confirmedAt: Date(timeIntervalSince1970: 1_790_000_000 - daysAgo * 86_400), location: place, soundConfidence: 0.8, source: .phone))
            }
            try context.save()
            store = CollectionStore(container: album, sets: { [library] in library.cardSets })
        }

        var defaults: UserDefaults { UserDefaults(suiteName: suite)! }

        /// The place offers and the return as a launch makes them.
        func launch() -> (offers: FieldGuideOffers, comeback: LosAngelesReturnCenter) {
            let offers = FieldGuideOffers(library: library, place: { nil }, defaults: defaults)
            let comeback = LosAngelesReturnCenter(library: library, collection: { [store] in store.collection }, offers: offers, network: { [unowned self] in network }, defaults: defaults)
            return (offers, comeback)
        }

        /// The index lists `packs` from now on, as a fetch of a newer one would.
        func list(_ packs: [PackDescriptor]) async throws {
            try JSONEncoder().encode(PackIndex(packs: packs)).write(to: root.appending(path: "index.json"))
            await library.refreshIndex()
        }

        /// One more sighting of the hawk, saved as an add saves it.
        func findHawk(at place: Coordinate) throws {
            let context = ModelContext(album)
            context.insert(Sighting(speciesID: LosAngelesReturnAppTests.hawk.label, confirmedAt: Date(timeIntervalSince1970: 1_790_000_000), location: place, soundConfidence: 0.8, source: .phone))
            try context.save()
        }

        /// Waits for a download started by itself to finish.
        func waitForLosAngeles() async throws {
            for _ in 0..<500 where library.pack(id: LosAngelesSet.id) == nil { try await Task.sleep(for: .milliseconds(20)) }
            try #require(library.pack(id: LosAngelesSet.id) != nil, "Los Angeles never came: \(library.status(of: losAngeles))")
        }

        func remove() {
            try? FileManager.default.removeItem(at: root)
            UserDefaults.standard.removePersistentDomain(forName: suite)
        }
    }

    @Test("with Los Angeles sightings and no pack, on an expensive or constrained network the card offers it with its size, and nothing downloads", arguments: [expensive, constrained])
    func theCardOnAnExpensiveNetwork(network: LosAngelesReturn.Network) async throws {
        let phone = try await Phone(hawkAt: Self.griffith)
        defer { phone.remove() }
        phone.network = network
        let comeback = phone.launch().comeback

        comeback.evaluate()

        let card = try #require(comeback.card)
        #expect(card.id == LosAngelesSet.id && card.byteCount == phone.losAngeles.byteCount)
        #expect(phone.library.status(of: phone.losAngeles) == .notInstalled, "nothing downloads without a tap")
    }

    @Test("on an unmetered network it downloads by itself with no card, and the Citrus patch is back with the same count and sewn date")
    func itComesBackByItself() async throws {
        let phone = try await Phone(hawkAt: Self.griffith)
        defer { phone.remove() }
        let before = try #require(phone.store.collection.patches(of: Self.hawk.label).first)
        #expect(before.placement.setID == BundledPack.id && before.count == 2, "meanwhile a Continental patch, never a blank")
        let comeback = phone.launch().comeback

        comeback.evaluate()

        #expect(comeback.card == nil, "no card")
        try await phone.waitForLosAngeles()
        for _ in 0..<100 where phone.store.collection.patches(of: Self.hawk.label).first?.placement.setID != LosAngelesSet.id {
            try await Task.sleep(for: .milliseconds(20))
        }
        let citrus = try #require(phone.store.collection.patches(of: Self.hawk.label).first)
        #expect(citrus.placement == .numbered(setID: LosAngelesSet.id, setName: LosAngelesSet.name, edition: LosAngelesSet.editionName, number: LosAngelesSet.hawkNumber, total: LosAngelesSet.speciesCount))
        #expect(citrus.count == before.count)
        #expect(citrus.sewn.identifier == before.sewn.identifier && citrus.sewn.confirmedAt == before.sewn.confirmedAt)
        #expect(phone.store.collection.patchCount == 1, "moved, not a second patch")
        #expect(phone.library.patch(scientificName: Self.hawk.scientificName, setID: LosAngelesSet.id)?.pack.info.id == LosAngelesSet.id, "its own Citrus painting")
    }

    @Test("the card's Download brings it back, and the card goes once it is on the phone")
    func theCardsDownload() async throws {
        let phone = try await Phone(hawkAt: Self.griffith)
        defer { phone.remove() }
        phone.network = Self.expensive
        let comeback = phone.launch().comeback
        comeback.evaluate()
        let card = try #require(comeback.card)

        phone.library.startDownload(card)
        try await phone.waitForLosAngeles()

        #expect(comeback.card == nil)
        // The root decides again whenever the packs on the phone change.
        comeback.evaluate()
        try phone.library.remove(id: LosAngelesSet.id)
        comeback.evaluate()
        #expect(comeback.card == nil, "deleted later, it isn't offered again")
        #expect(phone.library.status(of: phone.losAngeles) == .notInstalled)
    }

    @Test("the card stays until it is answered; Not now is remembered across launches, and the Atlas still lists the download")
    func theCardShowsOnce() async throws {
        let phone = try await Phone(hawkAt: Self.griffith)
        defer { phone.remove() }
        phone.network = Self.expensive
        var comeback = phone.launch().comeback
        comeback.evaluate()
        #expect(comeback.card != nil)

        comeback = phone.launch().comeback
        #expect(comeback.card != nil, "unanswered, it is there at the next launch")
        comeback.dismiss()
        #expect(comeback.card == nil)

        for network in [Self.expensive, .unmetered] {
            phone.network = network
            let (offers, next) = phone.launch()
            next.evaluate()
            #expect(next.card == nil, "not again on \(network)")
            #expect(phone.library.status(of: phone.losAngeles) == .notInstalled, "nor downloaded by itself")
            #expect(offers.dismissed.contains(LosAngelesSet.id), "the place's offer doesn't make it again either")
        }
        #expect(phone.library.available.map(\.id) == [LosAngelesSet.id], "the Atlas still offers it")
    }

    @Test("while the card is up, the place's offer doesn't make Los Angeles's a second time")
    func oneOffer() async throws {
        let phone = try await Phone(hawkAt: Self.griffith)
        defer { phone.remove() }
        phone.network = Self.expensive
        let offers = FieldGuideOffers(library: phone.library, place: { LosAngelesSet.id }, defaults: phone.defaults)
        #expect(offers.here?.id == LosAngelesSet.id, "standing in Los Angeles, the place would offer it")
        let comeback = LosAngelesReturnCenter(library: phone.library, collection: { [store = phone.store] in store.collection }, offers: offers, network: { Self.expensive }, defaults: phone.defaults)

        comeback.evaluate()

        #expect(comeback.card != nil)
        #expect(offers.here == nil)
    }

    @Test("a birder who said Not now to the place's offer of Los Angeles doesn't get it by itself")
    func aPlaceDismissalCounts() async throws {
        let phone = try await Phone(hawkAt: Self.griffith)
        defer { phone.remove() }
        let (offers, comeback) = phone.launch()
        offers.dismiss(setID: LosAngelesSet.id)

        comeback.evaluate()

        #expect(comeback.card == nil)
        #expect(phone.library.status(of: phone.losAngeles) == .notInstalled)
    }

    @Test("a birder with no sightings in Los Angeles gets neither a download nor the card", arguments: [chicago, nil] as [Coordinate?])
    func noSightingsThere(place: Coordinate?) async throws {
        let phone = try await Phone(hawkAt: place)
        defer { phone.remove() }
        for network in [LosAngelesReturn.Network.unmetered, Self.expensive, Self.constrained] {
            phone.network = network
            let comeback = phone.launch().comeback
            comeback.evaluate()
            #expect(comeback.card == nil, "on \(network)")
            #expect(phone.library.status(of: phone.losAngeles) == .notInstalled, "on \(network)")
        }
    }

    @Test("decided once: a birder with no sightings there when it was decided doesn't get it by itself for a later one, and the place still offers it")
    func decidedOnce() async throws {
        let phone = try await Phone(hawkAt: Self.chicago)
        defer { phone.remove() }
        phone.launch().comeback.evaluate()

        try phone.findHawk(at: Self.griffith)
        #expect(phone.store.collection.cards.contains { $0.location == Self.griffith }, "the new sighting is in the collection")
        for network in [LosAngelesReturn.Network.unmetered, Self.expensive] {
            phone.network = network
            let comeback = phone.launch().comeback
            comeback.evaluate()
            #expect(comeback.card == nil, "on \(network)")
            #expect(phone.library.status(of: phone.losAngeles) == .notInstalled, "on \(network)")
        }
        // A download started by itself would have landed by now: the stand-in installs from this Mac's disk.
        for _ in 0..<50 where phone.library.pack(id: LosAngelesSet.id) == nil { try await Task.sleep(for: .milliseconds(20)) }
        #expect(phone.library.pack(id: LosAngelesSet.id) == nil, "it came by itself")
        let offers = FieldGuideOffers(library: phone.library, place: { LosAngelesSet.id }, defaults: phone.defaults)
        #expect(offers.here?.id == LosAngelesSet.id, "standing in Los Angeles, the place offers it as it offers any set")
        #expect(phone.library.available.map(\.id) == [LosAngelesSet.id], "and the Atlas lists it")
    }

    @Test("with no index listing Los Angeles yet nothing is decided; once one does, it is")
    func waitsForTheIndex() async throws {
        let phone = try await Phone(hawkAt: Self.chicago)
        defer { phone.remove() }
        try await phone.list([])
        let comeback = phone.launch().comeback
        comeback.evaluate()

        try phone.findHawk(at: Self.griffith)
        try await phone.list([phone.losAngeles])
        comeback.evaluate()

        try await phone.waitForLosAngeles()
    }

    @Test("a later index listing a Los Angeles this build can't open takes the card down")
    func theCardNeedsALosAngelesItCanOpen() async throws {
        let phone = try await Phone(hawkAt: Self.griffith)
        defer { phone.remove() }
        phone.network = Self.expensive
        let comeback = phone.launch().comeback
        comeback.evaluate()
        #expect(comeback.card != nil)

        let la = phone.losAngeles
        try await phone.list([PackDescriptor(id: la.id, name: la.name, version: la.version + 1, url: la.url, sha256: la.sha256, byteCount: la.byteCount, schemaVersion: SpeciesPack.schemaVersion + 1)])

        #expect(comeback.card == nil)
        comeback.evaluate()
        #expect(comeback.card == nil)
    }

    @Test("a Los Angeles that came back by itself and was then deleted stays deleted")
    func deletedStaysDeleted() async throws {
        let phone = try await Phone(hawkAt: Self.griffith)
        defer { phone.remove() }
        phone.launch().comeback.evaluate()
        try await phone.waitForLosAngeles()

        try phone.library.remove(id: LosAngelesSet.id)
        let comeback = phone.launch().comeback
        comeback.evaluate()

        #expect(comeback.card == nil)
        #expect(phone.library.status(of: phone.losAngeles) == .notInstalled)
    }

    @Test("with no network nothing is decided; on a network, it is")
    func offlineWaits() async throws {
        let phone = try await Phone(hawkAt: Self.griffith)
        defer { phone.remove() }
        phone.network = nil
        let comeback = phone.launch().comeback

        comeback.evaluate()
        #expect(comeback.card == nil)
        #expect(phone.library.status(of: phone.losAngeles) == .notInstalled)

        phone.network = Self.expensive
        comeback.evaluate()
        #expect(comeback.card != nil)
    }

    @Test("the card's words: the set by name, the edition its birds are sewn in meanwhile or Uncharted, and its own")
    func theWords() throws {
        let losAngeles = try PackSet.decode(from: Data(#"{"id":"us-ca-la","name":"Los Angeles","edition":{"name":"Citrus edition","theme":"x"},"taxonomy":"IOC World Bird List 15.1","regions":[],"species":[]}"#.utf8))

        #expect(FieldGuideOfferCard.returnTitle(losAngeles) == "Los Angeles is now a download")
        #expect(FieldGuideOfferCard.returnMessage(losAngeles, meanwhile: "Continental edition") == "Until its field guide is back on your iPhone, the birds you found there are sewn in the Continental edition, or in Uncharted for a bird that edition doesn't list. Download it and they're back in the Citrus edition, with the same counts and sewn dates.")
        ScreenAccessibilityTests.expectOneWordPerThing([FieldGuideOfferCard.returnTitle(losAngeles), FieldGuideOfferCard.returnMessage(losAngeles, meanwhile: "Continental edition"), FieldGuideOfferCard.notNowHint], screen: "Los Angeles's card")
    }
}

/// Issue #224: what VoiceOver reads of Los Angeles's card on Listen, the page hosted and its accessibility tree walked, as
/// `ScreenAccessibilityTests` does. The birder is the harness's seeded journal, around Griffith Park, on an expensive network,
/// with Los Angeles listed as a 194 MB download and not on the phone.
@Suite("Los Angeles's card, read by VoiceOver", .serialized)
@MainActor
struct LosAngelesReturnAccessibilityTests {
    typealias Screens = ScreenAccessibilityTests

    static func harness() throws -> (harness: Screens.Harness, set: PackSet) {
        let definition = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appending(path: "packbuilder/packs/us-ca-la/set.json")
        let set = try PackSet.decode(from: Data(contentsOf: definition))
        let index = PackIndex(packs: [PackDescriptor(id: set.id, name: set.name, version: 12, url: URL(string: "https://example.invalid/la.zip")!, sha256: "ab", byteCount: 194_000_000, set: set)])
        let harness = try Screens.Harness(index: index, network: LosAngelesReturnAppTests.expensive)
        return (harness, set)
    }

    static func card(for set: PackSet) -> [String] {
        [FieldGuideOfferCard.returnTitle(set), FieldGuideOfferCard.returnMessage(set, meanwhile: "Continental edition"), "Download, 194 MB", "Not now"]
    }

    @Test("its words, Download with the size, and Not now, each reached once", arguments: Screens.sizes)
    func onListen(typeSize: DynamicTypeSize) async throws {
        let (harness, set) = try Self.harness()
        harness.losAngelesReturn.evaluate()
        let labels = try await Screens.walk(ListenView(), harness: harness, typeSize: typeSize) { $0.contains("Not now") }
        Screens.expectClean(labels, screen: "Listen with Los Angeles's card")
        Screens.expectOneWordPerThing(labels, screen: "Listen with Los Angeles's card")
        #expect(labels.filter(Self.card(for: set).contains) == Self.card(for: set), "in order: \(labels)")
        #expect(labels.filter { $0 == "Not now" || $0.hasPrefix("Download") }.count == 2, "both actions, once each: \(labels)")
    }

    @Test("dismissed, Listen has neither the card nor a Download")
    func dismissed() async throws {
        let (harness, set) = try Self.harness()
        harness.losAngelesReturn.evaluate()
        harness.losAngelesReturn.dismiss()
        let labels = try await Screens.walk(ListenView(), harness: harness) { $0.contains("Start listening") && $0.contains { $0.hasPrefix("Your local set") } }
        #expect(!labels.contains(FieldGuideOfferCard.returnTitle(set)) && !labels.contains("Not now") && !labels.contains { $0.hasPrefix("Download") }, "\(labels)")
    }
}
