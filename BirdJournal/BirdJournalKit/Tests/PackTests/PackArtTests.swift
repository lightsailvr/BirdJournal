import Foundation
import ImageIO
import Testing
@testable import Pack

/// Pack art (issue #57): a schema-4 pack carries one reviewed painting per species (3:4 AVIF) with the photo it was
/// painted from, and the bundled pack has one for every species but its listed gaps, inside the app's
/// 200 MB budget for the pack.
@Suite("PackArt")
@MainActor
struct PackArtTests {
    /// The bundled pack's budget on disk: the app-size check of #12 (DECISIONS.md, "Species pack").
    static let budgetBytes = 200_000_000
    /// The convention's one stated exception (#216, of spec #206; DECISIONS.md, "The North America pack: the full
    /// build"): North America holds 300 birds where a regional pack holds about 160. Its full build measured 208.4 MB
    /// before patches (2026-11-28) and the tracer's patches and silhouettes weigh about 0.10 MB a bird, so about
    /// 239 MB with them; 250 MB leaves about 4 % of headroom.
    static let budgetExceptions = ["north-america": 250_000_000]

    /// The budget of the pack with this id: 200 MB, or its stated exception.
    static func budget(for packID: String) -> Int {
        budgetExceptions[packID] ?? budgetBytes
    }

    @Test("a species' pack art names its file, the photo it was painted from and the workflow; a gap has none")
    func fixtureArt() throws {
        let root = try Fixtures.temporaryFolder()
        defer { try? FileManager.default.removeItem(at: root) }
        let pack = try PackSetTests.install("test-pack", root: root)

        let phoebe = try #require(pack.species(scientificName: "Sayornis nigricans"))
        let art = try #require(phoebe.packArt)
        #expect(art.file == "art/sayornis-nigricans.avif")
        #expect(art.sourcePhotoIDs == [1])
        #expect(art.workflowVersion == "pack-art@3 bird-isolate@1 prompts@8")
        #expect(Self.pixelSize(of: pack.artURL(for: art)) == CGSize(width: 864, height: 1152), "AVIF decodes on the phone")
        #expect(pack.sourcePhotos(of: art).map(\.inatPhotoID) == [1], "the provenance credits the photo")
        #expect(pack.species(scientificName: "Calypte anna")?.packArt == nil)
    }

    @Test("a card takes the pack art of its set's pack first, then of the first pack that has art for the species")
    func libraryArt() async throws {
        let root = try Fixtures.temporaryFolder()
        defer { try? FileManager.default.removeItem(at: root) }
        let library = try Fixtures.library(root: root)
        await library.refreshIndex()
        await library.download(try #require(library.available.first))

        #expect(library.packArt(scientificName: "Sayornis nigricans", setID: "test-pack")?.pack.info.id == "test-pack")
        #expect(library.packArt(scientificName: "Sayornis nigricans", setID: nil)?.pack.info.id == "test-pack", "the first pack that has art")
        #expect(library.packArt(scientificName: "Calypte anna", setID: "test-pack") == nil, "the test pack's gap, and the bundled pack ships patches instead (#133)")
        #expect(library.packArt(scientificName: "Turdus merula", setID: nil) == nil)
    }

    @Test("a schema-3 pack has no pack art")
    func olderSchemas() throws {
        let root = try Fixtures.temporaryFolder()
        defer { try? FileManager.default.removeItem(at: root) }
        let pack = try PackSetTests.install("test-pack-schema3", root: root)
        #expect(pack.species.allSatisfy { $0.packArt == nil })
    }

    @Test("every species in the bundled pack has its patch and layers on disk, painted from one of its own photos, or is a listed gap; no pack art ships beside them")
    func bundledPatches() throws {
        let pack = try SpeciesPack.bundled()
        let gaps = try Self.patchGaps(in: pack)
        for species in pack.species {
            #expect(species.packArt == nil, "\(species.commonName) still has pack art, which patches replaced (#133)")
            guard let patch = species.patch else {
                #expect(gaps.contains(species.id), "\(species.commonName) has no patch and is not a listed gap")
                continue
            }
            #expect(!gaps.contains(species.id), "\(species.commonName) is a listed gap but has a patch")
            let size = try #require(Self.pixelSize(of: pack.patchURL(for: patch)), "\(patch.file)")
            #expect(size == CGSize(width: patch.width, height: patch.height), "\(patch.file)")
            #expect(max(size.width, size.height) == 720, "\(patch.file)")
            let layers = try #require(Self.pixelSize(of: pack.patchLayersURL(for: patch)), "\(patch.layersFile)")
            #expect(abs(layers.width - size.width / 2) <= 1 && abs(layers.height - size.height / 2) <= 1, "\(patch.layersFile)")
            let photos = patch.sourcePhotoIDs.compactMap { id in species.photos.first { $0.inatPhotoID == id } }
            #expect(photos.count == patch.sourcePhotoIDs.count, "\(species.commonName) was painted from a photo the pack doesn't have")
            for photo in photos {
                #expect(pack.info.licenseText.contains("\(species.commonName): painted from photo \(photo.inatPhotoID)"), "\(species.commonName)'s patch credit")
            }
        }
        #expect(pack.species.filter { $0.patch != nil }.count + gaps.count == pack.species.count)
    }

    @Test("the bundled pack, patches and all, stays inside its budget: 200 MB, or its stated exception", .tags(.bundledPackContent))
    func bundledSize() throws {
        let pack = try SpeciesPack.bundled()
        let bytes = try Self.bytes(in: pack.directory)
        let patches = try Self.bytes(in: pack.directory.appending(path: "patch"))
        let budget = Self.budget(for: pack.info.id)
        print("bundled pack \(pack.info.id) v\(pack.info.version): \(bytes / 1_000_000) MB on disk, \(patches / 1_000_000) MB of it patches, budget \(budget / 1_000_000) MB")
        #expect(bytes <= budget, "\(bytes) bytes")
    }

    private static func patchGaps(in pack: SpeciesPack) throws -> Set<String> {
        let data = try Data(contentsOf: pack.directory.appending(path: "report.json"))
        let report = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        return Set((report?["gaps"] as? [String: [String]])?["patches"] ?? [])
    }

    private static func bytes(in folder: URL) throws -> Int {
        let files = FileManager.default.enumerator(at: folder, includingPropertiesForKeys: [.fileSizeKey, .isRegularFileKey])
        var total = 0
        while let file = files?.nextObject() as? URL {
            let values = try file.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
            if values.isRegularFile == true { total += values.fileSize ?? 0 }
        }
        return total
    }

    private static func pixelSize(of url: URL) -> CGSize? {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let width = properties[kCGImagePropertyPixelWidth] as? Int,
              let height = properties[kCGImagePropertyPixelHeight] as? Int
        else { return nil }
        return CGSize(width: width, height: height)
    }
}
