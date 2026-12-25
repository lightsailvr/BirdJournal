import Testing

extension Tag {
    /// On a test that pins what the bundled pack holds: North America since #220 (Los Angeles before it, #209). How many
    /// birds, its boundary, what it says of a particular bird, its size. These are the tests to re-pin, in one pass, when
    /// the bundled pack changes again; every other test asks `BundledPack` or the pack itself.
    @Tag static var bundledPackContent: Self
}
