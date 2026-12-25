import Album
import Foundation
import Network
import Observation
import Pack

/// Los Angeles comes back for birders who had it (issue #224, of #206). It was the bundled pack until North America took its
/// place (#220), so a birder with sightings inside its boundary finds them sewn as Continental patches, or the generic one, until
/// its field guide is on the phone again. On a network that is neither expensive nor constrained it downloads by itself, through
/// the Atlas's own download; otherwise a card on Listen says it is now a download, with its size, once. The choice is
/// `LosAngelesReturn.action`'s, made once: the first decision on a network with an index listing a Los Angeles this build can
/// open is final, whatever it is, so a birder with no sightings there then never gets it by itself for one found later. This
/// keeps what it needs across launches and acts on it. No other pack downloads by itself.
@MainActor
@Observable
final class LosAngelesReturnCenter {
    @ObservationIgnored private let library: PackLibrary
    @ObservationIgnored private let collection: () -> CardCollection
    @ObservationIgnored private let offers: FieldGuideOffers
    @ObservationIgnored private let network: () -> LosAngelesReturn.Network?
    @ObservationIgnored private let defaults: UserDefaults
    @ObservationIgnored private let isEnabled: Bool

    /// It has been decided (downloaded by itself, offered on the card, or nothing), or its pack was on the phone: it never comes
    /// by itself again.
    private var offered: Bool
    /// The card is up until it is answered: Not now, or the pack on the phone.
    private var cardShown: Bool

    static let offeredKey = "losAngelesReturnOffered"
    static let cardKey = "losAngelesReturnCard"

    /// - Parameters:
    ///   - collection: the birder's collection, whose sightings' places say whether they had Los Angeles.
    ///   - offers: the place offers (#223), so Los Angeles is offered once between the two: the card counts as its offer, and a
    ///     "Not now" to either is the other's too.
    ///   - network: the network the phone is on, nil while it is on none (nothing is decided until it is).
    ///   - isEnabled: false where nothing should come by itself (a test's seeded album with no network named).
    init(
        library: PackLibrary, collection: @escaping () -> CardCollection, offers: FieldGuideOffers,
        network: @escaping () -> LosAngelesReturn.Network?, defaults: UserDefaults = .standard, isEnabled: Bool = true
    ) {
        self.library = library
        self.collection = collection
        self.offers = offers
        self.network = network
        self.defaults = defaults
        self.isEnabled = isEnabled
        #if DEBUG
        if defaults.bool(forKey: "resetLosAngelesReturn") {
            defaults.removeObject(forKey: Self.offeredKey)
            defaults.removeObject(forKey: Self.cardKey)
        }
        #endif
        offered = defaults.bool(forKey: Self.offeredKey)
        cardShown = defaults.bool(forKey: Self.cardKey)
    }

    /// The card's download while it is up: Los Angeles as the index lists it, with its size, and only one this build can open.
    var card: PackDescriptor? {
        guard cardShown, library.pack(id: LosAngelesReturn.setID) == nil, let listed else { return nil }
        return listed
    }

    /// Los Angeles as the index lists it, while it's one this build can open.
    private var listed: PackDescriptor? {
        library.index?.descriptor(id: LosAngelesReturn.setID).flatMap { $0.isSupported ? $0 : nil }
    }

    /// What a decision reads, for a view to decide again when any of it changes.
    struct Facts: Equatable {
        let sightings: Int
        let packs: [String]
        let listed: Bool
        let network: LosAngelesReturn.Network?
    }

    var facts: Facts {
        Facts(
            sightings: collection().sightingCount, packs: library.packs.map(\.info.id),
            listed: listed != nil, network: network()
        )
    }

    /// Decides, once, and acts: downloads, puts the card up, or does nothing. Nothing is decided while the phone is on no network
    /// or the index lists no Los Angeles this build can open; after that, whatever was decided stands.
    func evaluate() {
        guard isEnabled else { return }
        if library.pack(id: LosAngelesReturn.setID) != nil {
            // On the phone, by itself, from the card or from the Atlas: if the birder deletes it, it stays deleted.
            remember(offered: true, cardShown: false)
            return
        }
        guard let network = network() else { return }
        let alreadyOffered = offered || offers.dismissed.contains(LosAngelesReturn.setID)
        guard let decision = library.losAngelesReturn(hasSightingsThere: hasSightingsThere, network: network, alreadyOffered: alreadyOffered) else { return }
        switch decision.action {
        case .download:
            remember(offered: true, cardShown: false)
            library.startDownload(decision.descriptor)
        case .offerCard:
            remember(offered: true, cardShown: true)
            // The card is Los Angeles's offer: the place offer doesn't make it a second time.
            offers.dismiss(setID: LosAngelesReturn.setID)
        case .nothing:
            // Decided: no sightings there now means none by itself later, though the Atlas and the place still offer it.
            remember(offered: true, cardShown: cardShown)
        }
    }

    /// "Not now": the card goes and doesn't come back. The Atlas keeps its Download.
    func dismiss() {
        remember(offered: true, cardShown: false)
    }

    /// Whether any sighting was made inside Los Angeles's boundary, whatever set it is sewn in now.
    private var hasSightingsThere: Bool {
        guard let set = library.set(id: LosAngelesReturn.setID).map(CardSet.init) else { return false }
        return collection().cards.contains { entry in
            entry.location.map { CardSet.containing($0, in: [set]) != nil } ?? false
        }
    }

    private func remember(offered: Bool, cardShown: Bool) {
        if self.offered != offered {
            self.offered = offered
            defaults.set(offered, forKey: Self.offeredKey)
        }
        if self.cardShown != cardShown {
            self.cardShown = cardShown
            defaults.set(cardShown, forKey: Self.cardKey)
        }
    }
}

/// The network the phone is on, as Los Angeles's return reads it: `NWPathMonitor`'s path, nil while it has none.
@MainActor
@Observable
final class NetworkPath {
    private(set) var network: LosAngelesReturn.Network?
    @ObservationIgnored private var monitor: NWPathMonitor?

    /// A path that never changes, for tests and debug launches.
    init(fixed network: LosAngelesReturn.Network?) {
        self.network = network
    }

    /// The phone's own path, followed from now on.
    init() {
        let monitor = NWPathMonitor()
        self.monitor = monitor
        monitor.pathUpdateHandler = { [weak self] path in
            let network = path.status == .satisfied ? LosAngelesReturn.Network(isExpensive: path.isExpensive, isConstrained: path.isConstrained) : nil
            Task { @MainActor in self?.network = network }
        }
        monitor.start(queue: DispatchQueue(label: "com.matthewcelia.mybirdjournal.network-path"))
    }

    isolated deinit {
        monitor?.cancel()
    }
}
