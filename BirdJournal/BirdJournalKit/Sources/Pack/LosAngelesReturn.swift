import Foundation

/// Los Angeles comes back for birders who had it (issue #224, of #206). Los Angeles was the bundled pack until North America
/// took its place (#220), so a birder who updates with sightings inside its boundary finds them sewn as Continental patches,
/// or the generic one, until its field guide is on the phone again. On a network that is neither expensive nor constrained it
/// downloads by itself; otherwise a card offers it once, with its size. No other pack downloads by itself.
public enum LosAngelesReturn {
    /// The one set this applies to.
    public static let setID = "us-ca-la"

    public enum Action: Equatable, Sendable {
        /// Download it now, through the ordinary download path, with no card.
        case download
        /// Show the card that says Los Angeles is now a download, with its size and a Download button.
        case offerCard
        case nothing
    }

    /// The network the phone is on, as `NWPath` describes it: expensive is cellular or a hotspot, constrained is Low Data Mode.
    public struct Network: Equatable, Sendable, CustomStringConvertible {
        public var isExpensive: Bool
        public var isConstrained: Bool

        public init(isExpensive: Bool, isConstrained: Bool) {
            self.isExpensive = isExpensive
            self.isConstrained = isConstrained
        }

        public static let unmetered = Network(isExpensive: false, isConstrained: false)

        public var description: String {
            switch (isExpensive, isConstrained) {
            case (false, false): "an unmetered network"
            case (true, false): "an expensive network"
            case (false, true): "a constrained network"
            case (true, true): "an expensive, constrained network"
            }
        }
    }

    /// What to do, from facts alone.
    /// - Parameters:
    ///   - hasSightingsThere: the birder has a sighting inside Los Angeles's boundary.
    ///   - packOnPhone: Los Angeles's pack is on the phone.
    ///   - network: the network the phone is on.
    ///   - alreadyOffered: it has already downloaded by itself or been offered, or the birder said "Not now" to it.
    public static func action(hasSightingsThere: Bool, packOnPhone: Bool, network: Network, alreadyOffered: Bool) -> Action {
        guard hasSightingsThere, !packOnPhone, !alreadyOffered else { return .nothing }
        return network == .unmetered ? .download : .offerCard
    }
}

extension PackLibrary {
    /// What to do about Los Angeles, with its download as the index lists it (its size, what `startDownload` takes); nil while
    /// the index doesn't list a Los Angeles this build can open, so there is nothing yet to download or offer.
    /// - Parameters:
    ///   - hasSightingsThere: the birder has a sighting inside Los Angeles's boundary.
    ///   - network: the network the phone is on.
    ///   - alreadyOffered: it has already downloaded by itself or been offered, or the birder said "Not now" to it.
    public func losAngelesReturn(hasSightingsThere: Bool, network: LosAngelesReturn.Network, alreadyOffered: Bool) -> (action: LosAngelesReturn.Action, descriptor: PackDescriptor)? {
        guard let descriptor = index?.descriptor(id: LosAngelesReturn.setID), descriptor.isSupported else { return nil }
        let action = LosAngelesReturn.action(
            hasSightingsThere: hasSightingsThere, packOnPhone: pack(id: LosAngelesReturn.setID) != nil, network: network, alreadyOffered: alreadyOffered
        )
        return (action, descriptor)
    }
}
