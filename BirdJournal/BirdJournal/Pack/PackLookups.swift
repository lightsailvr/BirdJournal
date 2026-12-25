import Album
import Identification
import LensSession
import OSLog
import Pack
import UIKit

/// The app's packs: the North America pack compiled into the binary (DECISIONS.md, "Species pack": the first launch
/// works offline) and every pack downloaded from the index (issue #13), read as one. The lens-facing lookups over
/// them live here; the library itself is in the `Pack` module.
extension PackLibrary {
    private static let log = Logger(subsystem: "com.matthewcelia.mybirdjournal", category: "pack")

    /// The library the app runs on: the bundled pack (a missing or broken one is logged, not fatal: every species
    /// stays identifiable by name, spec user story 40), the downloads under Application Support, and the index on
    /// GitHub Releases. In debug builds `-packIndexURL <url>` points the index elsewhere, for simulator runs against a
    /// local server.
    static func forApp(deferred: Bool = false) -> PackLibrary {
        let bundled: SpeciesPack?
        do {
            bundled = deferred ? nil : try SpeciesPack.bundled()
        } catch {
            log.error("bundled pack unavailable: \(String(describing: error))")
            bundled = nil
        }
        let storage: PackStorage
        do {
            storage = try PackStorage.applicationSupport()
        } catch {
            // Downloads into tmp would not survive a purge; the packs screen then shows what it finds there, if anything.
            log.error("Application Support unavailable, packs go to tmp: \(error.localizedDescription)")
            storage = PackStorage(directory: URL.temporaryDirectory.appending(path: "Packs", directoryHint: .isDirectory))
        }
        var indexURL = PackIndex.defaultURL
        #if DEBUG
        if let override = UserDefaults.standard.string(forKey: "packIndexURL").flatMap(URL.init(string:)) { indexURL = override }
        // A fresh install's packs: no downloads and no index read yet, whatever this simulator has seen.
        if UserDefaults.standard.bool(forKey: "freshPackStorage") {
            return PackLibrary(bundled: bundled, storage: PackStorage(directory: URL.temporaryDirectory.appending(path: "FreshPacks-\(UUID().uuidString)", directoryHint: .isDirectory)), indexURL: indexURL, deferred: deferred)
        }
        #endif
        return PackLibrary(bundled: bundled, storage: storage, indexURL: indexURL, deferred: deferred)
    }

    /// What the species card shows: the best photo and the description fields the first pack that has the species
    /// gives (issue #12). A species without field marks falls back to the pack's summary, then (in the renderer) to
    /// the scientific name, and the size-and-habitat line is left out when both are empty. The species' reference
    /// clips, song first, with their credits, are what a tap on its sounds page plays (issue #41).
    func profile(for species: Species) -> SpeciesProfile? {
        guard let entry = self.species(scientificName: species.scientificName)?.species else { return nil }
        let best = entry.photos.first
        return SpeciesProfile(
            photo: best.map { LensImage(id: $0.id) },
            fieldMarks: entry.fieldMarks ?? entry.summary ?? "",
            size: entry.size ?? "",
            habitat: entry.habitat ?? "",
            photoCredit: best?.shortCredit ?? "",
            sounds: entry.sounds.map { LensSound(id: $0.id, kind: LensSoundKind($0.kind), credit: $0.shortCredit) }
        )
    }

    /// The clip a lens card names by id, with its file, from the first pack that has it.
    func soundAndFile(id: String) -> (sound: PackSound, url: URL)? {
        sound(id: id).map { ($0.sound, $0.pack.soundURL(for: $0.sound)) }
    }

    /// The species name the album shows (issue #11): a pack's common name for the sighting's scientific name (the
    /// key the packs and the model share), else the label's own common name, so an unpacked species is still named.
    func commonName(for sighting: Sighting) -> String {
        species(scientificName: sighting.scientificName)?.species.commonName ?? sighting.commonName
    }

    /// The sets that take sightings (issue #207), as the collection places sightings among them: those of the packs on the
    /// phone (`setsTakingSightings`).
    var cardSets: [CardSet] {
        setsTakingSightings.map(CardSet.init)
    }

    /// Every set the phone knows (`sets`), on the phone or not, as a place is found in one of them.
    var knownCardSets: [CardSet] {
        sets.map(CardSet.init)
    }

    /// The lens crop of the first photo any pack has of the species, the thumbnail the lists show.
    func thumbnailURL(scientificName: String) -> URL? {
        species(scientificName: scientificName).flatMap { found in found.species.photos.first.map(found.pack.lensImageURL(for:)) }
    }

    /// The lens crop for a photo a pack names (552 × 368 pixels, laid out at pixel size across the card, issue #24).
    func image(for image: LensImage) -> UIImage? {
        guard let found = photo(id: image.id) else { return nil }
        return UIImage(contentsOfFile: found.pack.lensImageURL(for: found.photo).path(percentEncoded: false))
    }
}

extension CardCollection {
    /// A known set's progress, for the Atlas and the place. A set whose pack isn't on the phone takes no sightings (issue
    /// #207), so the collection wasn't given it: none of its birds are sewn, of as many as it lists.
    func progress(of set: PackSet) -> SetProgress {
        sets.contains { $0.id == set.id } ? progress(of: set.id) : SetProgress(setID: set.id, name: set.name, collected: 0, total: set.species.count)
    }
}

extension CardSet {
    /// The collection's copy of a pack's set definition.
    init(_ set: PackSet) {
        self.init(
            id: set.id, name: set.name, edition: set.edition.name, species: set.species.map(\.scientificName),
            regions: set.regions.map { region in
                CardSet.Region(name: region.name, polygons: region.polygons.map { polygon in
                    polygon.map { ring in ring.compactMap { $0.count >= 2 ? CardSet.Point(longitude: $0[0], latitude: $0[1]) : nil } }
                })
            }
        )
    }
}

extension LensSoundKind {
    init(_ kind: PackSound.Kind) {
        self = switch kind {
        case .song: .song
        case .call: .call
        case .sound: .sound
        }
    }
}
