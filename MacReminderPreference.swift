// The existing recorder only produces reminder markers for a positive timestamp.
// Absence is opted out. Zero remembers consent without enabling collection.
import Foundation

final class ReminderPreference {
    enum Permission { case unchecked, unknown, denied, allowed }
    private let file:URL
    private var saved:Int?
    private(set) var permission:Permission = .unchecked
    var wanted:Bool {saved != nil}
    var since:Int? {permission == .allowed ? saved : nil}

    init(_ file:URL) {
        self.file=file
        guard (try? existingFile())==true,let text=smallText(file,max:24),
              let value=Int(text),value>=0,String(value)==text else {return}
        saved=value
    }

    private func existingFile() throws -> Bool {
        guard directPath(file.deletingLastPathComponent()) else {throw CocoaError(.fileWriteNoPermission)}
        var st=stat()
        if lstat(file.path,&st) != 0 {
            if errno==ENOENT {return false}
            throw CocoaError(.fileReadUnknown)
        }
        guard (st.st_mode & S_IFMT)==S_IFREG,st.st_nlink==1 else {throw CocoaError(.fileWriteNoPermission)}
        return true
    }

    private func store(_ value:Int) throws {
        guard value != saved else {return}
        _ = try existingFile()
        try String(value).write(to:file,atomically:true,encoding:.utf8)
        saved=value
    }

    func enable() throws {
        if !wanted {try store(0)}
    }

    func disable() throws {
        if try existingFile(),unlink(file.path) != 0 && errno != ENOENT {throw CocoaError(.fileWriteUnknown)}
        saved=nil
        permission = .unchecked
    }

    func apply(_ permission:Permission,now:Int) throws {
        guard let saved else {return}
        // Suppress delivery immediately even if persisting a revocation fails.
        let resume=self.permission == .unchecked || self.permission == .allowed
        if permission != .allowed {self.permission=permission}
        let start=resume && saved>0 && saved<=now+1 ? saved : now+1
        do {try store(permission == .allowed ? start : 0)}
        catch {
            self.permission = .unknown
            throw error
        }
        self.permission=permission
    }
}
