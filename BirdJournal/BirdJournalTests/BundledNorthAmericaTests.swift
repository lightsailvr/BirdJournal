import Album
import Foundation
import Identification
import Pack
import SwiftData
import SwiftUI
import Testing
import UIKit
@testable import BirdJournal

// Issue #220 (of #206): North America is the bundled pack, and Los Angeles a download. On a fresh phone a bird found in
// Chicago, or in Griffith Park, sews a Continental patch with its ceremony, its collector number among the set's 300 and
// "in North America". Once Los Angeles is on the phone again, its sightings are Citrus patches again, with their counts and
// sewn dates as they were and no ceremony replayed; deleting it moves them back. (These were #215's tests of North America as
// a download beside a bundled Los Angeles, turned round.)
//
// The Los Angeles pack here is a stand-in (`us-ca-la-stand-in.zip` among the Pack tests' fixtures, written by
// `packbuilder/tests/make_fixture_pack.py`): its committed set, its 160 birds and its county, with two of its birds, which
// North America lists too, and drawn patches.
@Suite("North America bundled, Los Angeles a download", .serialized)
@MainActor
struct BundledNorthAmericaTests {
    static let setID = BundledPack.id
    static let chicago = LocationFix.fix(latitude: 41.8781, longitude: -87.6298, accuracy: 10, at: Date(timeIntervalSince1970: 1_790_000_000))
    static let griffith = CaptureWhenIdleTests.griffith
    /// A bird both sets list, which the stand-in pack carries.
    static let hawk = BundledPack.hawk
    static let bird = NameableBird(speciesID: hawk.label, scientificName: hawk.scientificName, commonName: hawk.name, isInFieldGuide: true)

    /// The stand-in pack as an index would list it, its zip on this Mac's disk.
    static func losAngeles() throws -> PackDescriptor {
        let zip = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appending(path: "BirdJournalKit/Tests/PackTests/Fixtures/us-ca-la-stand-in.zip")
        let size = try #require(try FileManager.default.attributesOfItem(atPath: zip.path(percentEncoded: false))[.size] as? Int)
        return PackDescriptor(id: LosAngelesSet.id, name: LosAngelesSet.name, version: 12, url: zip, sha256: try PackStorage.sha256(of: zip), byteCount: size, speciesCount: 2, schemaVersion: 5)
    }

    /// A phone with the bundled pack and nothing downloaded: its packs, its album, and the coordinator a capture is named
    /// through, placing sightings among the sets of the packs on the phone as the app does.
    struct Phone {
        let root = URL.temporaryDirectory.appending(path: "BundledNorthAmerica-\(UUID().uuidString)", directoryHint: .isDirectory)
        let library: PackLibrary
        let album: ModelContainer
        let run: ListeningCoordinator
        let location = HeldLocationProvider()

        @MainActor
        init() throws {
            library = PackLibrary(
                bundled: try SpeciesPack.bundled(), storage: PackStorage(directory: root.appending(path: "Packs", directoryHint: .isDirectory)),
                indexURL: root.appending(path: "missing.json"), availableCapacity: { nil }
            )
            album = try AlbumSchema.makeContainer(inMemory: true)
            let recorder = SightingRecorder(container: album, frames: FrameStore(directory: root.appending(path: "Frames", directoryHint: .isDirectory)), rarity: nil)
            recorder.sets = { [library] in library.cardSets }
            let sightings = RunSightings(recorder: recorder)
            let phone = ListeningSession(
                loadEngine: { IdentificationEngine(model: ScriptedBirdModel(), occurrenceModel: SpyOccurrence()) },
                makeSource: { ManualAudioSource() },
                location: ScriptedLocationProvider([.denied])
            )
            let glasses = GlassesListeningSession(recorder: recorder, sightings: sightings, loadEngine: { IdentificationEngine(model: ScriptedBirdModel(), occurrenceModel: SpyOccurrence()) }, location: ScriptedLocationProvider([.denied]))
            run = ListeningCoordinator(
                phone: phone, glasses: glasses, sightings: sightings, levels: LevelSink(), defaultSource: .phone,
                defaults: UserDefaults(suiteName: "bundled-north-america-\(UUID().uuidString)")!, captureLocation: location
            )
        }

        /// Downloads the Los Angeles stand-in as the packs screen would, from its zip.
        @MainActor
        func downloadLosAngeles() async throws {
            let descriptor = try BundledNorthAmericaTests.losAngeles()
            await library.download(descriptor)
            try #require(library.pack(id: descriptor.id) != nil, "the stand-in did not install: \(library.status(of: descriptor))")
        }

        /// Takes a photo with no run where the phone is and names it the hawk: the add, as "Capture a sighting" makes it.
        @MainActor
        func findTheHawk(at fix: LocationFix) async throws -> RunSightings.Addition {
            run.isCapturing = true
            location.send(fix)
            let deadline = ContinuousClock.now + .seconds(30)
            while run.capturePlace == nil, ContinuousClock.now < deadline { try await Task.sleep(for: .milliseconds(20)) }
            let unnamed = try #require(run.capture(CaptureWhenIdleTests.photo()))
            run.isCapturing = false
            return try #require(run.name(unnamed, as: BundledNorthAmericaTests.bird))
        }

        func remove() { try? FileManager.default.removeItem(at: root) }
    }

    @Test("on a fresh phone a bird found in Chicago sews a Continental patch: its ceremony, its number among the set's 300, and \"in North America\"")
    func aBirdFoundInChicagoSewsAContinentalPatch() async throws {
        let phone = try Phone()
        defer { phone.remove() }
        #expect(phone.library.cardSets.map(\.id) == [Self.setID], "only the bundled pack's set takes sightings")

        let addition = try await phone.findTheHawk(at: Self.chicago)

        #expect(addition.sewsPatch, "its first sighting there: the patch is sewn")
        #expect(addition.placement == .numbered(setID: Self.setID, setName: "North America", edition: "Continental edition", number: Self.hawk.number, total: 300))
        #expect(addition.placement.collectorNumber == "\(Self.hawk.paddedNumber)/300")
        let reveal = try #require(phone.run.reveal, "the stitch-in and the new patch's page")
        #expect(reveal.addition == addition && !reveal.hasPlayed, "the ceremony plays at the add")
        #expect(reveal.eyebrow == "New patch, Continental edition")
        #expect(reveal.title == "Your first \(Self.hawk.name) in North America")
        #expect(phone.run.acknowledgment?.text == "Your first \(Self.hawk.name) in North America")
        #expect(CardHeading.accessibilityText(placement: addition.placement) == ["Continental edition", "number \(Self.hawk.number) of 300 in North America"])

        // The patch is the bundled pack's own painting, wide as the edition is, and the edition is drawn as Continental.
        let art = try #require(phone.library.patch(scientificName: Self.hawk.scientificName, setID: Self.setID))
        #expect(art.pack.info.id == Self.setID)
        #expect(abs(Double(art.patch.width) / Double(art.patch.height) - 1.42) < 0.02, "\(art.patch.width) x \(art.patch.height)")
        #expect("\(PatchEdition.of(setID: addition.placement.setID).shape)" == "wideRectangle")
    }

    @Test("a Continental patch's art has the outline the app draws for the edition: the builder's exact shape and the app's wide rectangle agree")
    func theArtAndTheAppAgreeOnTheOutline() async throws {
        let phone = try Phone()
        defer { phone.remove() }
        // The bundled pack's patches are finished by the builder in the edition's exact shape (`packbuilder.patch_shape`).
        let art = try #require(phone.library.patch(scientificName: Self.hawk.scientificName, setID: Self.setID))
        #expect(art.patch.width == 720 && art.patch.height == 507, "1.42 to 1: \(art.patch.width) x \(art.patch.height)")
        let image = try #require(UIImage(contentsOfFile: art.pack.patchURL(for: art.patch).path(percentEncoded: false)))
        let (bytes, width, height) = try ShareCardTests.rgba(image)
        #expect(width == 720 && height == 507)

        let frame = CGRect(x: 0, y: 0, width: width, height: height)
        let outline = PatchOutline(shape: PatchEdition.of(setID: Self.setID).shape).path(in: frame)
        // The shape nearest it, for scale: the rounded square's corners (0.18 of the side) on the same picture.
        let rounder = PatchOutline(shape: .roundedSquare).path(in: frame)
        var (differing, fromRounder) = (0, 0)
        for y in 0..<height {
            for x in 0..<width {
                let opaque = bytes[(y * width + x) * 4 + 3] > 128
                let point = CGPoint(x: Double(x) + 0.5, y: Double(y) + 0.5)
                if opaque != outline.contains(point) { differing += 1 }
                if opaque != rounder.contains(point) { fromRounder += 1 }
            }
        }
        // The pack's picture is lossy along its edge, so a pixel here and there on the corners' arcs falls the other way
        // (168 of 365,040 on #215's drawn stand-in, on about 320 px of arc); corners of another radius differ by thousands.
        #expect(differing < 400, "\(differing) pixels of \(width * height) differ from the app's outline")
        #expect(fromRounder > 3_000 && fromRounder > differing * 10, "against rounder corners: \(fromRounder)")
        #expect(bytes[3] == 0 && bytes[(height / 2 * width + width / 2) * 4 + 3] == 255, "its corners are cut away and its middle is whole")
    }

    @Test("with Los Angeles not on the phone, a bird found in Griffith Park sews a Continental patch")
    func aBirdFoundInLosAngelesWithoutItsFieldGuideSewsAContinentalPatch() async throws {
        let phone = try Phone()
        defer { phone.remove() }
        #expect(phone.library.set(id: LosAngelesSet.id) != nil, "the Atlas knows Los Angeles")

        let addition = try await phone.findTheHawk(at: Self.griffith)

        #expect(addition.sewsPatch)
        #expect(addition.placement == .numbered(setID: Self.setID, setName: "North America", edition: "Continental edition", number: Self.hawk.number, total: 300))
        #expect(try #require(phone.run.reveal).eyebrow == "New patch, Continental edition")
    }

    @Test("a Los Angeles pack installed as a download takes its sightings again, with their count and sewn date unchanged and no ceremony; deleting it hands them back")
    func aLosAngelesDownloadTakesItsSightingsAgain() async throws {
        let phone = try Phone()
        defer { phone.remove() }
        let store = CollectionStore(container: phone.album, sets: { [library = phone.library] in library.cardSets })
        let first = try await phone.findTheHawk(at: Self.griffith)
        phone.run.finishCeremony()
        phone.run.dismissReveal()
        let second = try await phone.findTheHawk(at: Self.griffith)
        #expect(!second.sewsPatch, "the second adds to the patch")
        phone.run.finishCeremony()
        phone.run.dismissReveal()
        let continental = try #require(store.collection.patch(of: second.identifier))
        #expect(continental.placement.setID == Self.setID && continental.count == 2 && continental.sewn.identifier == first.identifier)

        try await phone.downloadLosAngeles()
        #expect(Set(phone.library.cardSets.map(\.id)) == [Self.setID, LosAngelesSet.id])
        for _ in 0..<100 where store.collection.patch(of: second.identifier)?.placement.setID != LosAngelesSet.id {
            try await Task.sleep(for: .milliseconds(20))
        }

        let citrus = try #require(store.collection.patch(of: second.identifier))
        #expect(citrus.placement == .numbered(setID: LosAngelesSet.id, setName: LosAngelesSet.name, edition: LosAngelesSet.editionName, number: LosAngelesSet.hawkNumber, total: LosAngelesSet.speciesCount))
        #expect(citrus.count == 2, "the same sightings")
        #expect(citrus.sewn.identifier == first.identifier && citrus.sewn.confirmedAt == continental.sewn.confirmedAt, "sewn when it was first found")
        #expect(store.collection.patchCount == 1, "one patch, moved, not a second one")
        #expect(store.collection.progress(of: Self.setID).collected == 0)
        #expect(phone.run.reveal == nil, "no ceremony replays when a patch moves")
        #expect(phone.library.patch(scientificName: Self.hawk.scientificName, setID: LosAngelesSet.id)?.pack.info.id == LosAngelesSet.id, "the Citrus patch's own art")

        try phone.library.remove(id: LosAngelesSet.id)
        for _ in 0..<100 where store.collection.patch(of: second.identifier)?.placement.setID != Self.setID {
            try await Task.sleep(for: .milliseconds(20))
        }
        let back = try #require(store.collection.patch(of: second.identifier))
        #expect(back.placement.setID == Self.setID && back.count == 2 && back.sewn.identifier == first.identifier)
    }

    @Test("with Los Angeles downloaded, a bird both sets list found in Griffith Park sews a Citrus patch from Los Angeles's pack, and one found in Chicago a Continental one")
    func withLosAngelesDownloadedTheSmallerSetWins() async throws {
        let phone = try Phone()
        defer { phone.remove() }
        try await phone.downloadLosAngeles()
        let store = CollectionStore(container: phone.album, sets: { [library = phone.library] in library.cardSets })

        let griffith = try await phone.findTheHawk(at: Self.griffith)
        #expect(griffith.sewsPatch)
        #expect(griffith.placement == .numbered(setID: LosAngelesSet.id, setName: LosAngelesSet.name, edition: LosAngelesSet.editionName, number: LosAngelesSet.hawkNumber, total: LosAngelesSet.speciesCount),
                "the smaller set that lists it takes it: \(griffith.placement)")
        let reveal = try #require(phone.run.reveal)
        #expect(reveal.eyebrow == "New patch, \(LosAngelesSet.editionName)")
        #expect(reveal.title == "Your first \(Self.hawk.name) in \(LosAngelesSet.name)")
        let art = try #require(phone.library.patch(scientificName: Self.hawk.scientificName, setID: griffith.placement.setID))
        #expect(art.pack.info.id == LosAngelesSet.id, "painted by the regional pack, not the continent's")
        #expect(abs(Double(art.patch.width) / Double(art.patch.height) - 1.42) > 0.2, "its own edition's shape, not the continent's wide one: \(art.patch.width) x \(art.patch.height)")
        phone.run.finishCeremony()
        phone.run.dismissReveal()

        let chicago = try await phone.findTheHawk(at: Self.chicago)
        #expect(chicago.sewsPatch && chicago.placement.setID == Self.setID)
        #expect(store.collection.patchCount == 2, "one bird, two patches, one in each set")
        #expect(store.collection.progress(of: Self.setID) == SetProgress(setID: Self.setID, name: "North America", collected: 1, total: 300))
    }

    @Test("Listen's painting outside every regional set is North America's plate; inside one, that set's, whether or not its field guide is on the phone")
    func thePlaceOutsideTheRegionalSets() throws {
        let phone = try Phone()
        defer { phone.remove() }
        let empty = CardCollection([], sets: phone.library.cardSets)
        let kansas = Coordinate(latitude: 38.5, longitude: -98.5, accuracy: 10)
        let chicago = Coordinate(latitude: 41.8781, longitude: -87.6298, accuracy: 10)
        let griffith = Coordinate(latitude: 34.1365, longitude: -118.2942, accuracy: 10)
        let london = Coordinate(latitude: 51.5072, longitude: -0.1276, accuracy: 10)
        for place in [kansas, chicago] {
            #expect(LocalSet.choose(coordinate: place, in: empty, among: phone.library.knownCardSets) == Self.setID, "\(place)")
        }
        #expect(LocalSet.choose(coordinate: griffith, in: empty, among: phone.library.knownCardSets) == LosAngelesSet.id, "the smaller set here")
        #expect(LocalSet.choose(coordinate: london, in: empty, among: phone.library.knownCardSets) == Self.setID, "abroad with no sightings, the bundled set")
        #expect(LocalSet.choose(coordinate: nil, in: empty, among: phone.library.knownCardSets) == Self.setID)
        let local = try #require(LocalSet(setID: Self.setID, library: phone.library, collection: empty))
        #expect(local.isOnPhone && local.set.name == "North America")
    }
}
