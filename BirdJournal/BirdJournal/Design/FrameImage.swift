import Album
import ImageIO
import Pack
import SwiftUI

/// A stored glasses frame, cropped to its centre at the album's zoom and decoded off the main actor; a placeholder
/// while it loads or when the file is gone (iOS can purge frames that fell back to tmp). `zoom` 1 shows the whole frame.
struct FrameImage: View {
    @Environment(\.frameStore) private var frameStore
    let frameImagePath: String?
    var zoom: CGFloat = FrameCrop.albumZoom
    @State private var image: UIImage?

    var body: some View {
        // The picture is an overlay, so the slot keeps the size it was given and a wide frame is cropped, not laid
        // out at its own width. The overflow that the clip hides would still take touches (a portrait glasses frame
        // scaled to fill a wide card reaches far above and below it, over whatever control sits there), so the
        // picture takes none; the slot itself is what a row or card responds to.
        Color.raised
            .overlay {
                if let image {
                    Image(uiImage: image)
                        .resizable()
                        .scaledToFill()
                        .allowsHitTesting(false)
                } else {
                    Image(systemName: "camera")
                        .foregroundStyle(Color.inkSecondary)
                }
            }
            .clipped()
            .task(id: frameImagePath) {
            image = nil
            guard let frameImagePath, let url = frameStore?.url(for: frameImagePath) else { return }
            let zoom = zoom
            image = await Task.detached(priority: .userInitiated) { Self.croppedFrame(at: url, zoom: zoom) }.value
        }
    }

    /// The frame at `url` cropped to its centre, keeping the JPEG's orientation. Read as data, not by path:
    /// `URL.path()` percent-encodes the space in "Application Support".
    nonisolated static func croppedFrame(at url: URL, zoom: CGFloat) -> UIImage? {
        guard let data = try? Data(contentsOf: url), let frame = UIImage(data: data), let cgImage = frame.cgImage,
              let cropped = FrameCrop.centerCrop(cgImage, zoom: zoom)
        else { return nil }
        return UIImage(cgImage: cropped, scale: frame.scale, orientation: frame.imageOrientation)
    }
}

/// A pack photo from disk, decoded off the main actor, filling its slot; a bird placeholder when there is none.
struct PackImage: View {
    let url: URL?
    @State private var image: UIImage?

    var body: some View {
        Color.raised
            .overlay {
                if let image {
                    Image(uiImage: image)
                        .resizable()
                        .scaledToFill()
                        .allowsHitTesting(false)  // see FrameImage: the clipped overflow must not take touches
                } else {
                    Image(systemName: "bird")
                        .foregroundStyle(Color.inkSecondary)
                }
            }
            .clipped()
            .task(id: url) {
            image = nil
            guard let url else { return }
            image = await Task.detached(priority: .userInitiated) { UIImage(contentsOfFile: url.path(percentEncoded: false)) }.value
        }
    }
}

/// The slot a reference photo gets (issue #150, F12): the photo's own shape, so a bird isn't cut off by a fixed one. A 3:2 slot
/// filled from the middle took the head and feet off the portrait crops. Los Angeles's first photos run from 3:4 to 2.2:1,
/// and a slot this side of `tallest` shows them whole. Only the file's header is read, once, so the page lays out at the
/// photo's size the first time, before the picture has decoded.
enum PhotoSlot {
    /// As tall as a slot gets on a phone's page, 9:16, the narrowest of the bundled pack's first photos (3:4 until North
    /// America's 300 came with the app in #220): anything narrower is cropped from the middle.
    static let tallest: CGFloat = 9 / 16
    static let widest: CGFloat = 2.4
    /// A photo whose size can't be read.
    static let standard: CGFloat = 3 / 2

    private nonisolated(unsafe) static let cache = NSCache<NSURL, NSNumber>()

    static func aspect(width: CGFloat, height: CGFloat) -> CGFloat {
        guard width > 0, height > 0 else { return standard }
        return min(max(width / height, tallest), widest)
    }

    static func aspect(of url: URL) -> CGFloat {
        if let known = cache.object(forKey: url as NSURL) { return CGFloat(known.doubleValue) }
        var aspect = standard
        if let source = CGImageSourceCreateWithURL(url as CFURL, nil),
           let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
           let width = properties[kCGImagePropertyPixelWidth] as? CGFloat, let height = properties[kCGImagePropertyPixelHeight] as? CGFloat {
            aspect = Self.aspect(width: width, height: height)
        }
        cache.setObject(NSNumber(value: Double(aspect)), forKey: url as NSURL)
        return aspect
    }
}

/// A pack photo with its credit under it: the attributed image. The credit names the observer and the license and
/// opens the observation, so attribution stays next to the picture wherever it appears.
struct AttributedImage: View {
    let pack: SpeciesPack
    let photo: PackPhoto
    var caption = "Reference photo"

    var body: some View {
        let url = pack.phoneImageURL(for: photo)
        VStack(alignment: .leading, spacing: 6) {
            PackImage(url: url)
                .aspectRatio(PhotoSlot.aspect(of: url), contentMode: .fit)
                .clipShape(RoundedRectangle(cornerRadius: JournalLayout.cornerRadius, style: .continuous))
                .accessibilityLabel("\(caption): \(photo.creditLine)")
            HStack(alignment: .firstTextBaseline) {
                Text(caption)
                    .font(JournalFont.attribution)
                    .foregroundStyle(Color.inkSecondary)
                Spacer(minLength: 8)
                Link(destination: photo.sourceURL) {
                    HStack(spacing: 3) {
                        Text(photo.shortCredit)
                            .lineLimit(2)
                            .multilineTextAlignment(.trailing)
                        Image(systemName: "arrow.up.right")
                            .font(.caption2)
                    }
                    .font(JournalFont.attribution)
                    .foregroundStyle(.tint)
                }
                .accessibilityLabel("Photo credit: \(photo.creditLine). Opens the observation on iNaturalist.")
            }
        }
    }
}
