import Foundation

// Foundation rewrites /private/tmp to /tmp. Use the same canonical paths as the recorder.
func directPath(_ file: URL) -> Bool {
    guard let resolved = realpath(file.path, nil) else { return false }
    defer { free(resolved) }
    return String(cString:resolved) == file.path
}

func smallText(_ file: URL, max: Int = 64) -> String? {
    guard let values = try? file.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey, .isSymbolicLinkKey]),
          values.isRegularFile == true, values.isSymbolicLink == false, (values.fileSize ?? max+1) <= max else { return nil }
    return try? String(contentsOf: file, encoding: .utf8).trimmingCharacters(in:.whitespacesAndNewlines)
}
