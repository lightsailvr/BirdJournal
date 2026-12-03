// What the tests know of the pack that ships in the app (#209), in one place. Every test target reads it: the package's
// test targets import it as the `PackFixture` module, and the app's two test targets compile this file in.
//
// A test whose subject is the bundled pack, or the app running on it (every UI test), asks here for the pack's id, its
// set's name and its birds, and never names them itself. So a change of bundled pack (#220) edits this file, the app's
// own `SampleBirds`, and the tests tagged `bundledPackContent`, and nothing else. (The types are `nonisolated` because the
// app's test targets are main-actor by default and tests read these from anywhere.)

/// The bundled pack: North America since #220 (Los Angeles before it).
public nonisolated enum BundledPack {
    /// The pack's id, which is also its set's.
    public static let id = "north-america"
    /// Its set's name, as a birder reads it.
    public static let setName = "North America"
    /// Its edition's name.
    public static let editionName = "Continental edition"
    /// How many birds its set lists.
    public static let speciesCount = 300

    /// A bird the bundled pack lists, with a patch.
    public nonisolated struct Bird: Sendable, Equatable {
        public let scientificName: String
        /// Its common name, as the pack spells it.
        public let name: String
        /// Its 1-based place in the set's taxonomic order: its collector number.
        public let number: Int

        public init(_ scientificName: String, _ name: String, number: Int) {
            self.scientificName = scientificName
            self.name = name
            self.number = number
        }

        /// A sighting's species id for it, in the shape of a BirdNET label. The app finds the bird by the scientific name
        /// in it.
        public var label: String { "\(scientificName)_\(name)" }
        /// The first word of the scientific name. Lowercased, it is what a test types to search for the bird.
        public var genus: String { String(scientificName.prefix { $0 != " " }) }
        /// "130", "001": the collector number as a set's page prints it.
        public var paddedNumber: String {
            let digits = String(number)
            return String(repeating: "0", count: max(0, 3 - digits.count)) + digits
        }
    }

    // The birds the tests use, named by kind so that another pack's can stand in. What the tests count on, beyond each
    // being in the pack with a patch:
    // - `-seedJournal` (the app's `SampleBirds`) adds the finch twice, the phoebe and the dove in Griffith Park and the
    //   hummingbird with no location; nothing else here is in the seeded journal. Their collector order is dove,
    //   phoebe, finch. Griffith Park is in Los Angeles, whose pack is a download, so on a fresh phone those are the bundled
    //   set's patches.
    // - BirdNET hears the finch and the junco in the soundscape clip (`fixtures/clips.json`), so those two are the
    //   clip's birds, whatever the pack.
    // - The fake Guild's friends (the app's `SampleBirds`) have the phoebe, the hummingbird, the woodpecker, the finch,
    //   the gnatcatcher, the bluebird, the egret, `firstBird`, `secondBird` and the duck between them.
    // - The fixture `PackTests/Fixtures/<id>-v2.zip` is a two-bird pack under this pack's id, the phoebe and the
    //   hummingbird as `test-pack.zip` has them, and `us-ca-la-stand-in.zip` is Los Angeles as a download with the hawk
    //   and the mallard, which its set lists too (`packbuilder/tests/make_fixture_pack.py` writes them).
    public static let finch = Bird("Haemorhous mexicanus", "House Finch", number: 231)
    public static let phoebe = Bird("Sayornis nigricans", "Black Phoebe", number: 163)
    public static let hummingbird = Bird("Calypte anna", "Anna's Hummingbird", number: 45)
    /// The hummingbird's name as the glasses' speech recognition might hear it, for the lens's dictation.
    public static let hummingbirdAsHeard = "annas humming bird"
    /// The bird after the hummingbird in the set, and a second hummingbird.
    public static let otherHummingbird = Bird("Selasphorus rufus", "Rufous Hummingbird", number: 46)
    public static let dove = Bird("Zenaida macroura", "Mourning Dove", number: 52)
    /// The set's first bird.
    public static let firstBird = Bird("Dendrocygna autumnalis", "Black-bellied Whistling Duck", number: 1)
    /// The bird after `firstBird` in the set, which two of the fake Guild's friends have and the seeded journal doesn't. Of the
    /// thirty birds `-seedBoard` adds, it has the lowest collector number, so it heads that board.
    public static let secondBird = Bird("Branta canadensis", "Canada Goose", number: 2)
    /// Another the fake Guild's friends have and the seeded journal doesn't.
    public static let duck = Bird("Cairina moschata", "Muscovy Duck", number: 10)
    public static let mallard = Bird("Anas platyrhynchos", "Mallard", number: 17)
    public static let egret = Bird("Ardea alba", "Great Egret", number: 121)
    /// Among the thirty birds `-seedBoard` adds, the first in the pack's own order; Los Angeles lists it too.
    public static let hawk = Bird("Buteo jamaicensis", "Red-tailed Hawk", number: 138)
    public static let woodpecker = Bird("Dryobates villosus", "Hairy Woodpecker", number: 155)
    public static let jay = Bird("Cyanocitta cristata", "Blue Jay", number: 182)
    /// The fake Guild's rare find (the app's `SampleBirds.rarity`). It is far down the pack's own order, so the thirty
    /// birds `-seedBoard` adds never include it: the bird for a link to a patch the birder hasn't got.
    public static let gnatcatcher = Bird("Polioptila caerulea", "Blue-grey Gnatcatcher", number: 211)
    public static let bluebird = Bird("Sialia mexicana", "Western Bluebird", number: 220)
    public static let goldfinch = Bird("Spinus psaltria", "Lesser Goldfinch", number: 236)
    public static let junco = Bird("Junco hyemalis", "Dark-eyed Junco", number: 247)
    public static let towhee = Bird("Pipilo maculatus", "Spotted Towhee", number: 255)
    /// The set's first bird by name, so the first of the naming sheet's field-guide rows: a screen walk sees it without
    /// scrolling through the set's 300.
    public static let firstByName = Bird("Recurvirostra americana", "American Avocet", number: 65)

    /// Every bird above, for the test that checks this list against the pack.
    public static let all = [
        finch, phoebe, hummingbird, otherHummingbird, dove, firstBird, secondBird, duck, mallard, egret, hawk, woodpecker, jay, gnatcatcher,
        bluebird, goldfinch, junco, towhee, firstByName,
    ]
}

/// Los Angeles as one regional set among the others, for a test that builds its own sets and wants a real one's id, or
/// installs it as the download it is since #220. It is not the bundled pack: a test that reads the bundled pack, or runs
/// the app, uses `BundledPack`.
public nonisolated enum LosAngelesSet {
    public static let id = "us-ca-la"
    public static let name = "Los Angeles"
    public static let editionName = "Citrus edition"
    /// How many birds its set lists.
    public static let speciesCount = 160
    /// `BundledPack.hawk`'s collector number among them.
    public static let hawkNumber = 69
}
