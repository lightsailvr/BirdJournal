import Foundation
import PackFixture
import Testing
@testable import Pack

/// Issue #224 (of #206): Los Angeles comes back for birders who had it. With a sighting inside its boundary and its pack not on
/// the phone, it downloads by itself on a network that is neither expensive nor constrained, and is offered once on a card
/// otherwise. The choice is made from four facts, with no network.
@Suite("Los Angeles comes back")
struct LosAngelesReturnTests {
    struct Row: Sendable, CustomTestStringConvertible {
        let testDescription: String
        let hasSightingsThere: Bool
        let packOnPhone: Bool
        let alreadyOffered: Bool
        /// What happens on each network: unmetered, expensive, constrained, expensive and constrained.
        let outcomes: [LosAngelesReturn.Action]
    }

    /// Every combination of the four facts, written out: the four networks are the columns.
    static let rows: [Row] = [
        Row(testDescription: "sightings there, no pack, never offered", hasSightingsThere: true, packOnPhone: false, alreadyOffered: false, outcomes: [.download, .offerCard, .offerCard, .offerCard]),
        Row(testDescription: "sightings there, no pack, already offered", hasSightingsThere: true, packOnPhone: false, alreadyOffered: true, outcomes: [.nothing, .nothing, .nothing, .nothing]),
        Row(testDescription: "sightings there, the pack on the phone, never offered", hasSightingsThere: true, packOnPhone: true, alreadyOffered: false, outcomes: [.nothing, .nothing, .nothing, .nothing]),
        Row(testDescription: "sightings there, the pack on the phone, already offered", hasSightingsThere: true, packOnPhone: true, alreadyOffered: true, outcomes: [.nothing, .nothing, .nothing, .nothing]),
        Row(testDescription: "no sightings there, no pack, never offered", hasSightingsThere: false, packOnPhone: false, alreadyOffered: false, outcomes: [.nothing, .nothing, .nothing, .nothing]),
        Row(testDescription: "no sightings there, no pack, already offered", hasSightingsThere: false, packOnPhone: false, alreadyOffered: true, outcomes: [.nothing, .nothing, .nothing, .nothing]),
        Row(testDescription: "no sightings there, the pack on the phone, never offered", hasSightingsThere: false, packOnPhone: true, alreadyOffered: false, outcomes: [.nothing, .nothing, .nothing, .nothing]),
        Row(testDescription: "no sightings there, the pack on the phone, already offered", hasSightingsThere: false, packOnPhone: true, alreadyOffered: true, outcomes: [.nothing, .nothing, .nothing, .nothing]),
    ]

    static let networks: [LosAngelesReturn.Network] = [
        .init(isExpensive: false, isConstrained: false),
        .init(isExpensive: true, isConstrained: false),
        .init(isExpensive: false, isConstrained: true),
        .init(isExpensive: true, isConstrained: true),
    ]

    @Test("every combination: download, offer the card, or nothing", arguments: rows)
    func everyCombination(_ row: Row) {
        for (network, expected) in zip(Self.networks, row.outcomes) {
            let action = LosAngelesReturn.action(hasSightingsThere: row.hasSightingsThere, packOnPhone: row.packOnPhone, network: network, alreadyOffered: row.alreadyOffered)
            #expect(action == expected, "on \(network)")
        }
    }

    @Test("it is Los Angeles's set")
    func itIsLosAngeles() {
        #expect(LosAngelesReturn.setID == LosAngelesSet.id)
    }

    /// The bundled pack, and an index that lists the Los Angeles stand-in beside the fixture pack, another field guide.
    @MainActor
    static func library(root: URL, losAngeles: PackDescriptor) throws -> PackLibrary {
        let other = try Fixtures.descriptor(for: Fixtures.testPackZip(), version: 1)
        let indexURL = root.appending(path: "index.json")
        try JSONEncoder().encode(PackIndex(packs: [other, losAngeles])).write(to: indexURL)
        return PackLibrary(
            bundled: try SpeciesPack.bundled(), storage: PackStorage(directory: root.appending(path: "Packs")), indexURL: indexURL, availableCapacity: { nil }
        )
    }

    @Test("the library hands back Los Angeles's download as the index lists it, with its size, until it is on the phone; never another pack's")
    @MainActor
    func theLibrarysFacts() async throws {
        let root = try Fixtures.temporaryFolder()
        defer { try? FileManager.default.removeItem(at: root) }
        let losAngeles = try LosAngelesDownloadTests.standIn()
        let library = try Self.library(root: root, losAngeles: losAngeles)
        let expensive = LosAngelesReturn.Network(isExpensive: true, isConstrained: false)

        #expect(library.losAngelesReturn(hasSightingsThere: true, network: .unmetered, alreadyOffered: false) == nil, "the index hasn't been read: there's nothing to download yet")

        await library.refreshIndex()

        #expect(losAngeles.byteCount > 0)
        #expect(library.losAngelesReturn(hasSightingsThere: true, network: .unmetered, alreadyOffered: false)?.action == .download)
        #expect(library.losAngelesReturn(hasSightingsThere: true, network: .unmetered, alreadyOffered: false)?.descriptor == losAngeles)
        #expect(library.losAngelesReturn(hasSightingsThere: true, network: expensive, alreadyOffered: false)?.action == .offerCard)
        #expect(library.losAngelesReturn(hasSightingsThere: false, network: .unmetered, alreadyOffered: false)?.action == .nothing)
        #expect(library.losAngelesReturn(hasSightingsThere: true, network: .unmetered, alreadyOffered: true)?.action == .nothing)

        await library.download(losAngeles)

        #expect(library.pack(id: LosAngelesSet.id) != nil)
        #expect(library.losAngelesReturn(hasSightingsThere: true, network: .unmetered, alreadyOffered: false)?.action == .nothing, "it's on the phone")
        #expect(library.pack(id: "test-pack") == nil, "no other pack came with it")
    }

    @Test("a Los Angeles this build can't open is neither downloaded nor offered")
    @MainActor
    func aNewerSchema() async throws {
        let root = try Fixtures.temporaryFolder()
        defer { try? FileManager.default.removeItem(at: root) }
        var losAngeles = try LosAngelesDownloadTests.standIn()
        losAngeles = PackDescriptor(id: losAngeles.id, name: losAngeles.name, version: losAngeles.version, url: losAngeles.url, sha256: losAngeles.sha256, byteCount: losAngeles.byteCount, schemaVersion: SpeciesPack.schemaVersion + 1)
        let library = try Self.library(root: root, losAngeles: losAngeles)
        await library.refreshIndex()

        #expect(library.losAngelesReturn(hasSightingsThere: true, network: .unmetered, alreadyOffered: false) == nil)
    }
}
