// Run without registering a status item or contacting the user's notification center.
import Foundation

@main enum ReminderTests {
    static func main() throws {
        let dir=URL(fileURLWithPath:"/private/tmp",isDirectory:true).appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false)
        defer {try? FileManager.default.removeItem(at:dir)}
        let file=dir.appendingPathComponent("trail-history-model-alerts")
        func read()->String? {try? String(contentsOf:file,encoding:.utf8)}
        let policy=ReminderPreference(file)
        precondition(!policy.wanted && policy.since==nil)
        try policy.apply(.allowed,now:100)
        precondition(read()==nil && !policy.wanted,"An OS grant alone is not app consent")

        try policy.enable()
        precondition(policy.wanted && policy.since==nil && read()=="0")
        try policy.apply(.denied,now:200)
        precondition(policy.wanted && policy.since==nil && read()=="0")
        let waiting=ReminderPreference(file)
        precondition(waiting.wanted && waiting.since==nil)
        try waiting.apply(.allowed,now:300)
        precondition(waiting.since==301 && read()=="301")
        let before=try file.resourceValues(forKeys:[.fileResourceIdentifierKey])
        try waiting.apply(.allowed,now:360)
        let after=try file.resourceValues(forKeys:[.fileResourceIdentifierKey])
        precondition(waiting.since==301 && read()=="301")
        precondition(before.fileResourceIdentifier?.isEqual(after.fileResourceIdentifier)==true,"Idle checks rewrote preference")
        let running=ReminderPreference(file)
        precondition(running.wanted && running.since==nil,"Never deliver before checking current authority")
        try running.apply(.allowed,now:400)
        precondition(running.since==301,"Restart must preserve the original time")
        try running.apply(.denied,now:500)
        precondition(running.since==nil && read()=="0")
        try running.apply(.allowed,now:700)
        precondition(running.since==701,"Do not backfill the permission gap")
        try running.disable()
        try running.apply(.allowed,now:750)
        precondition(!running.wanted && running.since==nil && read()==nil)
        precondition(!ReminderPreference(file).wanted)

        for bad in ["-1","no","","-0","+0","00","01",String(repeating:"9",count:32)] {
            try bad.write(to:file,atomically:true,encoding:.utf8)
            precondition(!ReminderPreference(file).wanted)
        }
        try "42".write(to:file,atomically:true,encoding:.utf8)
        let legacy=ReminderPreference(file)
        try legacy.apply(.allowed,now:900)
        precondition(legacy.since==42 && read()=="42")
        let link=dir.appendingPathComponent("linked")
        try FileManager.default.createSymbolicLink(at:link,withDestinationURL:file)
        precondition(!ReminderPreference(link).wanted && read()=="42")
        do {try ReminderPreference(link).enable();preconditionFailure("Overwrote symlink")} catch {}
        let alias=dir.appendingPathComponent("alias")
        try FileManager.default.linkItem(at:file,to:alias)
        precondition(!ReminderPreference(alias).wanted)
        try FileManager.default.removeItem(at:alias)
        // An invalid target during revocation must not silently resume the old time range.
        try FileManager.default.removeItem(at:file)
        try FileManager.default.createDirectory(at:file,withIntermediateDirectories:false)
        do {try legacy.apply(.denied,now:950);preconditionFailure("Saved to directory")} catch {}
        precondition(legacy.since==nil && legacy.wanted)
        do {try legacy.disable();preconditionFailure("Deleted directory")} catch {}
        try FileManager.default.removeItem(at:file)
        try legacy.apply(.allowed,now:1000)
        precondition(legacy.since==1001 && read()=="1001")
        print("Reminder opt-in, denial, restart, restore, explicit off, idle I/O and legacy settings OK")
    }
}
