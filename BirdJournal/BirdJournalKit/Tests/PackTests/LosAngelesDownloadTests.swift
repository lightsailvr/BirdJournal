import Foundation
import PackFixture
import Testing
@testable import Pack

/// Issue #220 (of #206): North America is the bundled pack and Los Angeles a download like the other regional packs. The
/// pack here is `us-ca-la-stand-in.zip`: Los Angeles's committed set with two of its birds, the hawk and the mallard,
/// which North America lists too.
@Suite("Los Angeles as a download")
@MainActor
struct LosAngelesDownloadTests {
    static func standIn(version: Int = 12) throws -> PackDescriptor {
        let zip = try #require(Bundle.module.url(forResource: "us-ca-la-stand-in", withExtension: "zip", subdirectory: "Fixtures"))
        return try Fixtures.descriptor(for: zip, version: version, id: LosAngelesSet.id)
    }

    /// The bundled pack and an index that offers the Los Angeles stand-in.
    static func library(root: URL, offering descriptor: PackDescriptor) throws -> PackLibrary {
        let indexURL = root.appending(path: "index.json")
        try JSONEncoder().encode(PackIndex(packs: [descriptor])).write(to: indexURL)
        return PackLibrary(
            bundled: try SpeciesPack.bundled(), storage: PackStorage(directory: root.appending(path: "Packs")), indexURL: indexURL, availableCapacity: { nil }
        )
    }

    @Test("the bundled pack is North America, and Los Angeles's set is known but takes no sightings until its pack is on the phone")
    func northAmericaIsBundled() async throws {
        let root = try Fixtures.temporaryFolder()
        defer { try? FileManager.default.removeItem(at: root) }
        let library = try Self.library(root: root, offering: try Self.standIn())
        await library.refreshIndex()

        #expect(PackIndex.bundledPackID == "north-america")
        #expect(library.bundled?.info.id == "north-america" && library.bundled?.set?.edition.name == "Continental edition")
        #expect(library.setsTakingSightings.map(\.id) == ["north-america"])
        #expect(library.set(id: LosAngelesSet.id)?.name == LosAngelesSet.name, "the Atlas still lists Los Angeles")
        #expect(library.available.map(\.id) == [LosAngelesSet.id], "offered as a download, not as the bundled pack's update")
        #expect(library.status(of: try Self.standIn()) == .notInstalled)
    }

    @Test("a Los Angeles download installs as an ordinary pack beside North America: its set takes sightings and its pack is read first for them")
    func anOrdinaryDownload() async throws {
        let root = try Fixtures.temporaryFolder()
        defer { try? FileManager.default.removeItem(at: root) }
        let descriptor = try Self.standIn()
        let library = try Self.library(root: root, offering: descriptor)
        await library.refreshIndex()

        await library.download(descriptor)

        #expect(library.status(of: descriptor) == .installed(version: descriptor.version))
        #expect(library.bundledUpdate == nil, "it replaces nothing")
        #expect(library.packs.map(\.info.id) == ["north-america", LosAngelesSet.id])
        #expect(library.setsTakingSightings.map(\.id) == ["north-america", LosAngelesSet.id])
        #expect(library.species(scientificName: BundledPack.hawk.scientificName, setID: LosAngelesSet.id)?.pack.info.id == LosAngelesSet.id)
        #expect(library.species(scientificName: BundledPack.hawk.scientificName, setID: "north-america")?.pack.info.id == "north-america")
        #expect(library.patch(scientificName: BundledPack.hawk.scientificName, setID: LosAngelesSet.id)?.pack.info.id == LosAngelesSet.id)

        try library.remove(id: LosAngelesSet.id)

        #expect(library.packs.map(\.info.id) == ["north-america"])
        #expect(library.setsTakingSightings.map(\.id) == ["north-america"])
    }

    @Test("a Los Angeles download at a version no newer than North America's is kept at launch: only the bundled pack's own copies are", arguments: [false, true])
    func keptAtLaunch(deferred: Bool) async throws {
        let root = try Fixtures.temporaryFolder()
        defer { try? FileManager.default.removeItem(at: root) }
        let bundled = try SpeciesPack.bundled()
        let storage = PackStorage(directory: root.appending(path: "Packs"))
        let old = try Self.standIn(version: bundled.info.version)
        _ = try storage.install(zip: old.url, as: old)

        let library = PackLibrary(bundled: deferred ? nil : bundled, storage: storage, deferred: deferred)
        if deferred { await library.loadForLaunch() }

        #expect(library.packs.map(\.info.id) == ["north-america", LosAngelesSet.id])
        #expect(storage.installed().map(\.id) == [LosAngelesSet.id])
    }
}
